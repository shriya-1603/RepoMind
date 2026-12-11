"""Versioned, filtered copy of each analysed repository's source.

The clone is deleted after analysis, but search, the AI assistant and citations
need the exact code that the graph was built from. This cache keeps it:

* **Pinned to a commit.** A snapshot is one repository at one commit
  (``<repo>@<sha>``). Every analysis records the snapshot it was built from, so
  the graph, the embeddings and any line a citation points at are the same
  version of the code.
* **Filtered.** Only text files RepoMind uses: source, tests, docs and config.
  No ``.git``, dependencies, build output, binaries or files over the size cap.
* **Secret-filtered.** Credential files (``.env``, keys, certificates…) are
  never stored, and lines that look like secrets are redacted before storing.
* **Deduplicated.** File contents are stored once, by SHA-256 (``blobs/``);
  re-analysing the same commit reuses the snapshot, and files that did not
  change between commits share storage.
* **Bounded.** Per-repository and total size caps; when the total is exceeded
  the least recently used snapshots are evicted. Deleting an analysis removes
  its reference; a snapshot with no analyses left is deleted with its blobs.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_SKIP_DIRS = {
    ".git", "node_modules", "vendor", "dist", "build", "out", "target", "coverage", "__pycache__",
    ".venv", "venv", "env", ".tox", ".mypy_cache", ".pytest_cache", ".next", ".nuxt", ".gradle",
    ".idea", ".vscode", "bower_components", "site-packages", ".terraform",
}
_TEXT_EXTS = {
    # code
    ".py", ".pyi", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".java", ".kt", ".kts", ".go", ".rs",
    ".rb", ".php", ".cs", ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".swift", ".scala", ".sql",
    ".sh", ".bash", ".vue", ".svelte",
    # docs
    ".md", ".rst", ".txt", ".adoc",
    # config
    ".json", ".yaml", ".yml", ".toml", ".cfg", ".ini", ".xml", ".gradle", ".properties", ".html", ".css",
}
_TEXT_NAMES = {"Dockerfile", "Makefile", "README", "LICENSE", "Procfile", "Gemfile", "Rakefile"}
_SKIP_NAMES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Cargo.lock", "composer.lock"}

# Files that hold credentials by convention: never stored.
_SECRET_FILE_RE = re.compile(
    r"(^|/)(\.env(\..*)?|.*\.(pem|key|p12|pfx|jks|keystore|crt|cer|der)|id_(rsa|dsa|ecdsa|ed25519)(\.pub)?|"
    r"\.npmrc|\.pypirc|\.netrc|credentials(\.json)?|secrets?\.(json|ya?ml|toml))$",
    re.IGNORECASE,
)
_EXAMPLE_ENV_RE = re.compile(r"(^|/)\.env\.(example|sample|template|dist)$", re.IGNORECASE)

# Values that look like credentials; the match is replaced by a marker.
_SECRET_VALUE_RES = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),                                    # AWS access key id
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),                          # GitHub tokens
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{60,}\b"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}"),                             # Anthropic
    re.compile(r"\bsk-[A-Za-z0-9]{32,}\b"),                                  # OpenAI-style
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),                         # Slack
    re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),                               # Google API key
    # password = "literal" / api_key: 'literal' (8+ chars, not a placeholder)
    re.compile(r"""(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|private[_-]?key)\b(\s*[:=]\s*)(["'])(?!\s*(?:\$|\{|<|changeme|your|example|xxx|\*{3}))[^"'\n]{8,}\3"""),
]
REDACTED = "<redacted by RepoMind>"


def redact_secrets(text: str) -> Tuple[str, int]:
    count = 0
    for rx in _SECRET_VALUE_RES[:-1]:
        text, n = rx.subn(REDACTED, text)
        count += n
    text, n = _SECRET_VALUE_RES[-1].subn(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}{REDACTED}{m.group(3)}", text)
    return text, count + n


def is_secret_file(rel_path: str) -> bool:
    return bool(_SECRET_FILE_RE.search(rel_path)) and not _EXAMPLE_ENV_RE.search(rel_path)


def wanted_file(rel_path: str) -> bool:
    parts = rel_path.split("/")
    if any(p in _SKIP_DIRS for p in parts[:-1]):
        return False
    name = parts[-1]
    if name in _SKIP_NAMES or name.endswith((".min.js", ".min.css", ".map")):
        return False
    ext = os.path.splitext(name)[1].lower()
    return ext in _TEXT_EXTS or name in _TEXT_NAMES or bool(_EXAMPLE_ENV_RE.search(rel_path))


def repo_key(repo_url: str) -> str:
    """Filesystem-safe key for a repository URL or path."""
    cleaned = re.sub(r"^https?://", "", repo_url.strip().rstrip("/")).removesuffix(".git")
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", cleaned)[-80:]
    return f"{slug}-{hashlib.sha256(cleaned.encode()).hexdigest()[:8]}"


def head_commit(repo_path: str) -> Optional[str]:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo_path, capture_output=True, text=True, timeout=15)
        sha = out.stdout.strip()
        return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else None
    except Exception:
        return None


class SourceCache:
    _lock = threading.RLock()

    def __init__(self, root: Path, max_total_bytes: int, max_repo_bytes: int, max_file_bytes: int = 1_000_000):
        self.root = Path(root)
        self.blobs = self.root / "blobs"
        self.snapshots = self.root / "snapshots"
        self.max_total = max_total_bytes
        self.max_repo = max_repo_bytes
        self.max_file = max_file_bytes

    # ── paths ────────────────────────────────────────────────────────────

    def _manifest_path(self, key: str) -> Path:
        return self.snapshots / f"{key}.json"

    def _blob_path(self, digest: str) -> Path:
        return self.blobs / digest[:2] / digest

    @staticmethod
    def snapshot_key(repo_url: str, commit: str) -> str:
        return f"{repo_key(repo_url)}@{commit[:12]}"

    # ── write ────────────────────────────────────────────────────────────

    def store(self, repo_path: str, repo_url: str, commit: str, analysis_id: str) -> Dict[str, Any]:
        """Copy the filtered source of `repo_path` at `commit` (or reuse it) and
        record that `analysis_id` uses it. Returns the snapshot summary."""
        key = self.snapshot_key(repo_url, commit)
        with self._lock:
            manifest = self._load(key)
            if manifest is None:
                manifest = self._build(repo_path, repo_url, commit, key)
            if analysis_id not in manifest["analyses"]:
                manifest["analyses"].append(analysis_id)
            manifest["last_used"] = time.time()
            self._save(key, manifest)
            self._enforce_total_limit(protect=key)
        return {k: manifest[k] for k in ("key", "commit", "file_count", "bytes", "skipped", "redactions", "truncated")}

    def _tracked_files(self, repo_path: str) -> List[str]:
        try:
            out = subprocess.run(["git", "ls-files", "-z"], cwd=repo_path, capture_output=True, timeout=120)
            if out.returncode == 0:
                return [p for p in out.stdout.decode("utf-8", "replace").split("\0") if p]
        except Exception:
            pass
        files = []
        for dp, dns, fns in os.walk(repo_path):
            dns[:] = [d for d in dns if d not in _SKIP_DIRS]
            files += [os.path.relpath(os.path.join(dp, f), repo_path).replace(os.sep, "/") for f in fns]
        return files

    def _build(self, repo_path: str, repo_url: str, commit: str, key: str) -> Dict[str, Any]:
        files: Dict[str, Dict[str, Any]] = {}
        skipped = {"filtered": 0, "secret_file": 0, "too_large": 0, "binary": 0, "over_repo_cap": 0}
        total = redactions = 0
        truncated = False
        for rel in sorted(self._tracked_files(repo_path)):
            if is_secret_file(rel):          # checked first: secrets.json etc. have allowed extensions
                skipped["secret_file"] += 1
                continue
            if not wanted_file(rel):
                skipped["filtered"] += 1
                continue
            full = os.path.join(repo_path, rel)
            try:
                size = os.path.getsize(full)
                if size > self.max_file:
                    skipped["too_large"] += 1
                    continue
                raw = open(full, "rb").read()
            except OSError:
                continue
            if b"\0" in raw[:8192]:
                skipped["binary"] += 1
                continue
            if total + len(raw) > self.max_repo:
                skipped["over_repo_cap"] += 1
                truncated = True
                continue
            text, n = redact_secrets(raw.decode("utf-8", "replace"))
            redactions += n
            data = text.encode("utf-8")
            digest = hashlib.sha256(data).hexdigest()
            blob = self._blob_path(digest)
            if not blob.exists():
                blob.parent.mkdir(parents=True, exist_ok=True)
                tmp = blob.with_suffix(".tmp")
                tmp.write_bytes(data)
                tmp.replace(blob)
            files[rel] = {"blob": digest, "size": len(data), "lines": text.count("\n") + 1}
            total += len(data)
        logger.info("[source-cache] %s: %d files, %.1f MB, %d redactions, skipped %s",
                    key, len(files), total / 1e6, redactions, skipped)
        return {"key": key, "repo_url": repo_url, "commit": commit, "files": files, "file_count": len(files),
                "bytes": total, "skipped": skipped, "redactions": redactions, "truncated": truncated,
                "analyses": [], "created": time.time(), "last_used": time.time()}

    # ── read ─────────────────────────────────────────────────────────────

    def manifest(self, key: str) -> Optional[Dict[str, Any]]:
        return self._load(key)

    def read_file(self, key: str, rel_path: str, start: Optional[int] = None, end: Optional[int] = None) -> Optional[str]:
        """Text of one cached file (optionally lines start..end, 1-based, inclusive).
        Only paths recorded in the snapshot can be read."""
        manifest = self._load(key)
        if not manifest:
            return None
        entry = manifest["files"].get(rel_path)
        if not entry:
            return None
        try:
            text = self._blob_path(entry["blob"]).read_text(encoding="utf-8")
        except OSError:
            return None
        if start is None and end is None:
            return text
        lines = text.split("\n")
        s = max(1, start or 1)
        e = min(len(lines), end or len(lines))
        return "\n".join(lines[s - 1:e])

    # ── delete / limits ──────────────────────────────────────────────────

    def release(self, key: str, analysis_id: str) -> bool:
        """Remove an analysis's reference; delete the snapshot when none remain.
        Returns True when the snapshot was deleted."""
        with self._lock:
            manifest = self._load(key)
            if not manifest:
                return False
            if analysis_id in manifest["analyses"]:
                manifest["analyses"].remove(analysis_id)
            if manifest["analyses"]:
                self._save(key, manifest)
                return False
            self._manifest_path(key).unlink(missing_ok=True)
            self._gc_blobs()
            return True

    def usage(self) -> Dict[str, Any]:
        manifests = self._all_manifests()
        blob_bytes = sum(p.stat().st_size for p in self.blobs.rglob("*") if p.is_file()) if self.blobs.exists() else 0
        return {"snapshots": len(manifests), "bytes_on_disk": blob_bytes,
                "logical_bytes": sum(m["bytes"] for m in manifests), "limit_bytes": self.max_total}

    def _enforce_total_limit(self, protect: str) -> None:
        usage = self.usage()["bytes_on_disk"]
        if usage <= self.max_total:
            return
        for m in sorted(self._all_manifests(), key=lambda m: m.get("last_used", 0)):
            if m["key"] == protect:
                continue
            logger.info("[source-cache] evicting %s (cache %.1f MB > limit %.1f MB)", m["key"], usage / 1e6, self.max_total / 1e6)
            self._manifest_path(m["key"]).unlink(missing_ok=True)
            self._gc_blobs()
            usage = self.usage()["bytes_on_disk"]
            if usage <= self.max_total:
                break

    def _gc_blobs(self) -> None:
        live = {f["blob"] for m in self._all_manifests() for f in m["files"].values()}
        if not self.blobs.exists():
            return
        for p in self.blobs.rglob("*"):
            if p.is_file() and p.name not in live:
                p.unlink(missing_ok=True)

    # ── storage helpers ──────────────────────────────────────────────────

    def _load(self, key: str) -> Optional[Dict[str, Any]]:
        try:
            return json.loads(self._manifest_path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _save(self, key: str, manifest: Dict[str, Any]) -> None:
        self.snapshots.mkdir(parents=True, exist_ok=True)
        tmp = self._manifest_path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(manifest), encoding="utf-8")
        tmp.replace(self._manifest_path(key))

    def _all_manifests(self) -> List[Dict[str, Any]]:
        if not self.snapshots.exists():
            return []
        out = []
        for p in self.snapshots.glob("*.json"):
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        return out

    def clear(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)


_default: Optional[SourceCache] = None


def default_cache() -> SourceCache:
    global _default
    if _default is None:
        from app.core.config import settings
        _default = SourceCache(settings.source_cache_dir, settings.source_cache_max_bytes, settings.source_cache_repo_max_bytes)
    return _default
