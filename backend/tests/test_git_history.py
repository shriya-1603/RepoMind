import os
import subprocess

from app.services.git_history_service import extract_git_history


def _git(repo, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "Ada", "GIT_AUTHOR_EMAIL": "ada@example.test",
           "GIT_COMMITTER_NAME": "Ada", "GIT_COMMITTER_EMAIL": "ada@example.test"}
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


def _write(repo, name, text):
    (repo / name).write_text(text)


def test_all_commits_in_log_order_with_merge_diffed_against_first_parent(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _write(repo, "a.py", "x = 1\n")
    _git(repo, "add", "-A"); _git(repo, "commit", "-q", "-m", "first")
    _git(repo, "checkout", "-q", "-b", "feature")
    _write(repo, "b.py", "y = 2\nz = 3\n")
    _git(repo, "add", "-A"); _git(repo, "commit", "-q", "-m", "add b")
    _git(repo, "checkout", "-q", "main")
    _write(repo, "a.py", "x = 10\n")
    _git(repo, "add", "-A"); _git(repo, "commit", "-q", "-m", "change a")
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge feature", "feature")

    commits = extract_git_history(str(repo))
    assert [c["message"] for c in commits][0] == "merge feature"
    assert len(commits) == 4
    assert [c["seq"] for c in commits] == [0, 1, 2, 3]

    merge = commits[0]
    assert merge["is_merge"] and merge["stats_recorded"]
    # Against its first parent (main), the merge brings in b.py
    assert [f["path"] for f in merge["changed_files"]] == ["b.py"]
    assert (merge["insertions"], merge["deletions"]) == (2, 0)

    first = commits[-1]
    assert first["changed_files"][0]["change_type"] == "added"


def test_stats_only_for_newest_commits(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    for i in range(3):
        _write(repo, "f.txt", f"{i}\n")
        _git(repo, "add", "-A"); _git(repo, "commit", "-q", "-m", f"c{i}")
    commits = extract_git_history(str(repo), stats_commits=2)
    assert [c["stats_recorded"] for c in commits] == [True, True, False]
    assert commits[2]["changed_files"] == []
