"""Git worktree and branch management for build jobs."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path


class WorktreeError(Exception):
    """Raised when a git worktree operation fails."""


def _slugify(title: str, max_length: int = 50) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    slug = slug[:max_length].strip("-")
    return slug


def branch_name(issue_number: int, title: str) -> str:
    slug = _slugify(title)
    if not slug:
        return f"feat/issue-{issue_number}"
    return f"feat/issue-{issue_number}-{slug}"


class WorktreeManager:
    def __init__(
        self,
        *,
        repo_root: Path | str,
        worktrees_root: Path | str,
    ) -> None:
        self.repo_root = Path(repo_root)
        self.worktrees_root = Path(worktrees_root)

    def _git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        try:
            result = subprocess.run(
                ["git", *args],
                cwd=self.repo_root,
                capture_output=True,
                text=True,
            )
        except OSError as exc:
            raise WorktreeError(f"Could not run git: {exc}") from exc
        if check and result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise WorktreeError(f"git {' '.join(args)} failed: {detail}")
        return result

    def _branch_exists(self, branch: str) -> bool:
        result = self._git(
            "show-ref", "--verify", "--quiet", f"refs/heads/{branch}", check=False
        )
        return result.returncode == 0

    def list_worktrees(self) -> list[Path]:
        result = self._git("worktree", "list", "--porcelain")
        paths = []
        for line in result.stdout.splitlines():
            if line.startswith("worktree "):
                paths.append(Path(line.removeprefix("worktree ").strip()))
        return paths

    def create(self, *, job_id: int, branch: str, base_ref: str = "develop") -> Path:
        path = self.worktrees_root / f"job-{job_id}"
        if path.exists():
            raise WorktreeError(f"Worktree path already exists: {path}")
        if self._branch_exists(branch):
            raise WorktreeError(f"Branch already exists: {branch}")

        self._git("fetch", "origin", base_ref)
        self.worktrees_root.mkdir(parents=True, exist_ok=True)
        self._git(
            "worktree",
            "add",
            "-b",
            branch,
            str(path),
            f"origin/{base_ref}",
        )
        return path

    def remove(self, path: Path | str) -> None:
        target = Path(path)
        self._git("worktree", "remove", "--force", str(target))

    def delete_branch(self, branch: str) -> bool:
        if not self._branch_exists(branch):
            return False
        self._git("branch", "-D", branch)
        return True
