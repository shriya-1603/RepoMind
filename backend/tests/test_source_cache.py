import subprocess

from app.services.source_cache import REDACTED, SourceCache, is_secret_file, redact_secrets, wanted_file


def _repo(tmp_path, files):
    repo = tmp_path / "repo"
    repo.mkdir()
    for rel, content in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content if isinstance(content, bytes) else content.encode())
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    return repo


def _cache(tmp_path, total=10_000_000, repo=5_000_000):
    return SourceCache(tmp_path / "cache", total, repo)


FILES = {
    "src/app.py": "def main():\n    return 1\n",
    "src/util.py": "API_KEY = 'abcd1234efgh5678'\nx = 1\n",
    "tests/test_app.py": "def test_main():\n    assert True\n",
    "README.md": "# Demo\n",
    ".env": "SECRET=hunter2\n",
    ".env.example": "SECRET=\n",
    "certs/server.pem": "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n",
    "node_modules/lib/index.js": "module.exports = 1\n",
    "logo.png": b"\x89PNG\x00\x00binary",
    "package-lock.json": "{}",
}


def test_filters_and_redacts(tmp_path):
    cache = _cache(tmp_path)
    snap = cache.store(str(_repo(tmp_path, FILES)), "https://github.com/o/demo", "a" * 40, "analysis-1")
    files = set(cache.manifest(snap["key"])["files"])
    assert files == {"src/app.py", "src/util.py", "tests/test_app.py", "README.md", ".env.example"}
    assert snap["skipped"]["secret_file"] == 2  # .env and server.pem
    assert REDACTED in cache.read_file(snap["key"], "src/util.py")
    assert "abcd1234efgh5678" not in cache.read_file(snap["key"], "src/util.py")
    assert snap["redactions"] == 1


def test_read_file_lines_and_unknown_paths(tmp_path):
    cache = _cache(tmp_path)
    snap = cache.store(str(_repo(tmp_path, FILES)), "https://github.com/o/demo", "b" * 40, "analysis-1")
    assert cache.read_file(snap["key"], "src/app.py", 2, 2) == "    return 1"
    assert cache.read_file(snap["key"], ".env") is None            # never stored
    assert cache.read_file(snap["key"], "../../etc/passwd") is None  # only manifest paths


def test_same_commit_is_reused_and_deleted_with_last_reference(tmp_path):
    cache = _cache(tmp_path)
    repo = str(_repo(tmp_path, FILES))
    s1 = cache.store(repo, "https://github.com/o/demo", "c" * 40, "analysis-1")
    s2 = cache.store(repo, "https://github.com/o/demo", "c" * 40, "analysis-2")
    assert s1["key"] == s2["key"]
    assert cache.release(s1["key"], "analysis-1") is False   # still used by analysis-2
    assert cache.read_file(s1["key"], "src/app.py")
    assert cache.release(s1["key"], "analysis-2") is True
    assert cache.manifest(s1["key"]) is None
    assert cache.usage()["bytes_on_disk"] == 0                # blobs garbage-collected


def test_total_limit_evicts_least_recently_used(tmp_path):
    big = {f"src/m{i}.py": ("x = 1\n" * 2000) + f"# {i}\n" for i in range(5)}  # ~60 KB per snapshot
    cache = _cache(tmp_path, total=80_000)
    repo = str(_repo(tmp_path, big))
    old = cache.store(repo, "https://github.com/o/a", "d" * 40, "analysis-old")
    new = cache.store(repo, "https://github.com/o/b", "e" * 40, "analysis-new")
    # identical file contents are stored once, so both fit
    assert cache.manifest(old["key"]) and cache.manifest(new["key"])
    other = {f"src/n{i}.py": ("y = 2\n" * 2000) + f"# {i}\n" for i in range(5)}
    (tmp_path / "t").mkdir()
    third = cache.store(str(_repo(tmp_path / "t", other)), "https://github.com/o/c", "f" * 40, "analysis-3")
    assert cache.manifest(third["key"])
    assert cache.usage()["bytes_on_disk"] <= 80_000 or cache.manifest(old["key"]) is None


def test_helpers():
    assert is_secret_file("config/.env.production") and not is_secret_file(".env.example")
    assert wanted_file("lib/app.ts") and not wanted_file("dist/app.js") and not wanted_file("img/a.png")
    text, n = redact_secrets('token = "ghp_' + "a" * 36 + '"\npassword = "changeme"')
    assert n == 1 and "changeme" in text
