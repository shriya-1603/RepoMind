"""
Git History Service — Extracts commit history, developers, and file change metrics
from a git repository using subprocess git CLI calls.
"""

import os
import subprocess
import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

def _run_git(args: List[str], cwd: str, timeout: int = 15) -> str:
    """Execute a git command in the target directory and return stdout."""
    try:
        res = subprocess.run(
            ["git"] + args,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if res.returncode != 0:
            logger.debug("git %s failed: %s", args[0], res.stderr[:200])
            return ""
        return res.stdout.strip()
    except Exception as e:
        logger.warning("git subprocess error: %s", e)
        return ""

def is_git_repository(repo_path: str) -> bool:
    """Check if the given path is inside a valid git repository work tree."""
    if not os.path.isdir(repo_path):
        return False
    return bool(_run_git(["rev-parse", "--is-inside-work-tree"], cwd=repo_path))

STATS_COMMITS = 100   # the clone holds file contents for the newest ~100 commits only

_SEP = "\x1f"
_REC = "\x1e"


def extract_git_history(repo_path: str, max_commits: int = 0, stats_commits: int = STATS_COMMITS) -> List[Dict[str, Any]]:
    """Every commit on the current branch, newest first, in `git log` order.

    Author, date, message and parents come from one `git log` (cheap even on a
    blobless clone). Per-file changes and line counts are added for the newest
    `stats_commits` commits; merge commits are diffed against their first
    parent, which is what GitHub shows. Older commits have stats_recorded=False.
    `max_commits` (0 = all) caps the list.
    """
    if not is_git_repository(repo_path):
        logger.warning("Path %s is not a valid git repository", repo_path)
        return []

    fmt = _SEP.join(["%H", "%h", "%aN", "%aE", "%cN", "%aI", "%P", "%s"]) + _REC
    args = ["log", f"--format={fmt}"]
    if max_commits:
        args.insert(1, f"-{max_commits}")
    raw = _run_git(args, cwd=repo_path, timeout=120)

    commits: List[Dict[str, Any]] = []
    for seq, rec in enumerate(r for r in raw.split(_REC) if r.strip()):
        parts = rec.strip("\n").split(_SEP)
        if len(parts) < 8:
            continue
        full_hash, short_hash, author_name, author_email, committer_name, timestamp, parents_str, message = parts[:8]
        parents = parents_str.split()
        commits.append({
            "seq": seq,
            "hash": full_hash,
            "short_hash": short_hash,
            "message": message,
            "author_name": author_name,
            "author_email": author_email.strip().lower(),
            "committer_name": committer_name,
            "timestamp": timestamp,
            "parent_hashes": parents,
            "is_merge": len(parents) > 1,
            "insertions": 0,
            "deletions": 0,
            "changed_files": [],
            "stats_recorded": False,
        })

    _add_file_stats(repo_path, commits[:stats_commits])
    return commits


def _add_file_stats(repo_path: str, commits: List[Dict[str, Any]]) -> None:
    if not commits:
        return
    n = len(commits)
    common = ["log", f"-{n}", "--no-renames", "--diff-merges=first-parent", f"--format={_REC}%H"]
    numstat = _run_git(common + ["--numstat"], cwd=repo_path, timeout=120)
    status = _run_git(common + ["--name-status"], cwd=repo_path, timeout=120)

    def blocks(raw: str):
        for block in raw.split(_REC):
            lines = [l for l in block.strip("\n").splitlines()]
            if lines and len(lines[0].strip()) == 40:
                yield lines[0].strip(), lines[1:]

    kinds = {"A": "added", "D": "deleted", "M": "modified", "T": "modified", "R": "renamed", "C": "copied"}
    files: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for h, lines in blocks(status):
        per = files.setdefault(h, {})
        for line in lines:
            p = line.split("\t")
            if len(p) >= 2 and p[0]:
                per[p[-1]] = {"path": p[-1], "change_type": kinds.get(p[0][0], "modified"), "insertions": 0, "deletions": 0}
    for h, lines in blocks(numstat):
        per = files.setdefault(h, {})
        for line in lines:
            p = line.split("\t")
            if len(p) == 3:
                f = per.setdefault(p[2], {"path": p[2], "change_type": "modified", "insertions": 0, "deletions": 0})
                f["insertions"] = int(p[0]) if p[0].isdigit() else 0   # "-" for binary files
                f["deletions"] = int(p[1]) if p[1].isdigit() else 0
    for c in commits:
        per = files.get(c["hash"])
        if per is None:
            continue
        c["changed_files"] = list(per.values())
        c["insertions"] = sum(f["insertions"] for f in per.values())
        c["deletions"] = sum(f["deletions"] for f in per.values())
        c["stats_recorded"] = True
