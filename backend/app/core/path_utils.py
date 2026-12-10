"""Canonical repository-relative path normalization utility.

Guarantees that all file paths returned by RepoMind search, ingestion, and APIs
are clean, forward-slash, repository-relative paths, never exposing temporary
clone directories (/tmp, /var/folders), absolute user paths, or machine artifacts.
"""

from __future__ import annotations

import os
import re
from typing import Optional


# Known temp or OS prefixes to strip
_TEMP_PREFIX_PATTERNS = [
    re.compile(r"^/var/folders/[^/]+/[^/]+/[^/]+/[^/]+/(?:repo/)?", re.IGNORECASE),
    re.compile(r"^/private/var/folders/[^/]+/[^/]+/[^/]+/[^/]+/(?:repo/)?", re.IGNORECASE),
    re.compile(r"^/private/tmp/[^/]+/(?:repo/)?", re.IGNORECASE),
    re.compile(r"^/tmp/[^/]+/(?:repo/)?", re.IGNORECASE),
    re.compile(r"^.*(?:/T/|/tmp/)[^/]+/(?:repo/)?", re.IGNORECASE),
]

_COMMON_REPO_ROOT_MARKERS = [
    "/src/", "/app/", "/backend/", "/frontend/", "/lib/", "/pkg/",
    "/packages/", "/tests/", "/test/", "/utils/", "/internal/", "/cmd/",
]


def normalize_relative_path(path: Optional[str]) -> str:
    """Normalize any path to a canonical repository-relative path.

    Rules:
    1. If None or empty -> returns ""
    2. Converts backslashes to forward slashes
    3. Strips machine-specific temp clone prefixes (/var/folders/..., /tmp/...)
    4. Strips leading ./ or /
    5. Strips redundant path segments (e.g. repo/src/ -> src/)
    6. Never exposes absolute filesystem roots
    """
    if not path:
        return ""

    p = str(path).strip().replace("\\", "/")

    # Check regex temp patterns first
    for pat in _TEMP_PREFIX_PATTERNS:
        match = pat.match(p)
        if match:
            p = p[match.end():]
            break

    # If still starts with /var/folders or /tmp or /private
    for prefix in ("/var/folders/", "/private/var/", "/tmp/", "/private/tmp/"):
        if prefix in p:
            if "/repo/" in p:
                p = p.split("/repo/", 1)[1]
            elif "/T/" in p:
                try:
                    p = p.split("/T/", 1)[1].split("/", 1)[-1]
                except Exception:
                    pass

    # If path still contains an absolute root, try to slice from common repo root markers
    if p.startswith("/"):
        found = False
        for marker in _COMMON_REPO_ROOT_MARKERS:
            idx = p.find(marker)
            if idx != -1:
                p = p[idx + 1:]  # strip leading slash, leaving e.g. "src/..."
                found = True
                break
        if not found:
            # Strip absolute parts up to the last 2-3 components if it looks like a path
            parts = [part for part in p.split("/") if part]
            if len(parts) > 2:
                # If path contains 'repo' directory, slice after it
                if "repo" in parts:
                    repo_idx = parts.index("repo")
                    p = "/".join(parts[repo_idx + 1:])
                else:
                    p = "/".join(parts[-2:])
            elif parts:
                p = "/".join(parts)

    # Clean up leading dots and slashes
    p = re.sub(r"^\.+/", "", p)
    p = p.lstrip("/")

    return p
