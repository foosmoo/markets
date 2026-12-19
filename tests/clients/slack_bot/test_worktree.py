from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from clients.slack_bot.worktree import WorktreeError, WorktreeManager, branch_name


def run_git(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=path,
        capture_output=True,
        text=True,
        check=True,
    )


def make_repo(tmp_path: Path) -> Path:
    remote = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--bare", str(remote)],
        capture_output=True,
        text=True,
        check=True,
    )
    repo = tmp_path / "repo"
    subprocess.run(
        ["git", "init", "-b", "develop", str(repo)],
        capture_output=True,
        text=True,
        check=True,
    )
    run_git(repo, "config", "user.email", "test@example.com")
    run_git(repo, "config", "user.name", "Test")
    (repo / "README.md").write_text("hello\n")
    run_git(repo, "add", "README.md")
    run_git(repo, "commit", "-m", "initial")
    run_git(repo, "remote", "add", "origin", str(remote))
    run_git(repo, "push", "-u", "origin", "develop")
    return repo


def test_branch_name() -> None:
    assert branch_name(42, "Add Slack build trigger!") == (
        "feat/issue-42-add-slack-build-trigger"
    )
    assert branch_name(7, "   ") == "feat/issue-7"
    long = branch_name(9, "a" * 100)
    assert len(long) <= len("feat/issue-9-") + 50


def test_worktree_create_remove_and_conflict(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    worktrees = tmp_path / "state" / "worktrees"
    manager = WorktreeManager(repo_root=repo, worktrees_root=worktrees)

    branch = branch_name(42, "Add Slack build trigger")
    path = manager.create(job_id=7, branch=branch, base_ref="develop")

    assert path == worktrees / "job-7"
    assert path.exists()
    current = run_git(path, "branch", "--show-current").stdout.strip()
    assert current == branch

    with pytest.raises(WorktreeError, match="already exists"):
        manager.create(job_id=8, branch=branch, base_ref="develop")

    manager.remove(path)
    assert not path.exists()
    assert not manager.list_worktrees() or path.name not in {
        item.name for item in manager.list_worktrees()
    }
