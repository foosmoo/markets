"""Retention cleanup for failed, cancelled and orphaned build worktrees."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from clients.slack_bot.formatting import escape_mrkdwn
from clients.slack_bot.job_store import ACTIVE_STATES
from clients.slack_bot.worktree import WorktreeError

CLEANUP_STATES = frozenset({"failed", "cancelled", "orphaned"})
CLEANUP_INTERVAL = timedelta(hours=1)


@dataclass(frozen=True)
class CleanupIssue:
    job_id: int
    reason: str


@dataclass(frozen=True)
class CleanupResult:
    removed: tuple[int, ...] = ()
    skipped: tuple[CleanupIssue, ...] = ()
    failed: tuple[CleanupIssue, ...] = ()

    def render(self) -> str:
        removed = ", ".join(f"#{job_id}" for job_id in self.removed) or "none"
        lines = ["*Worktree cleanup*", f"Removed: {removed}"]
        if self.skipped:
            details = ", ".join(
                f"#{issue.job_id} ({escape_mrkdwn(issue.reason)})"
                for issue in self.skipped
            )
            lines.append(f"Skipped: {details}")
        else:
            lines.append("Skipped: none")
        if self.failed:
            details = ", ".join(
                f"#{issue.job_id} ({escape_mrkdwn(issue.reason)})"
                for issue in self.failed
            )
            lines.append(f"Failed: {details}")
        else:
            lines.append("Failed: none")
        return "\n".join(lines)


class WorktreeCleaner:
    def __init__(self, store, worktree, *, retention_days: int) -> None:
        if retention_days <= 0:
            raise ValueError("retention_days must be positive")
        self.store = store
        self.worktree = worktree
        self.retention_days = retention_days

    def cleanup(self, now: datetime) -> CleanupResult:
        jobs = self.store.list_jobs()
        protected_paths = {
            str(Path(job.worktree_path).resolve())
            for job in jobs
            if job.worktree_path
            and (job.state == "queued" or job.state in ACTIVE_STATES)
        }
        threshold = now - timedelta(days=self.retention_days)
        removed: list[int] = []
        skipped: list[CleanupIssue] = []
        failed: list[CleanupIssue] = []

        for job in jobs:
            if job.state not in CLEANUP_STATES:
                continue
            if not job.worktree_path or job.finished_at is None:
                continue
            if job.finished_at > threshold:
                continue
            target = Path(job.worktree_path)
            if str(target.resolve()) in protected_paths:
                skipped.append(
                    CleanupIssue(job.id, "active job uses this worktree path")
                )
                continue
            if not target.exists():
                skipped.append(CleanupIssue(job.id, "worktree missing"))
                continue
            try:
                self.worktree.remove(target)
            except WorktreeError as exc:
                failed.append(CleanupIssue(job.id, str(exc)))
            except Exception as exc:
                failed.append(CleanupIssue(job.id, type(exc).__name__))
            else:
                removed.append(job.id)

        return CleanupResult(
            removed=tuple(removed),
            skipped=tuple(skipped),
            failed=tuple(failed),
        )
