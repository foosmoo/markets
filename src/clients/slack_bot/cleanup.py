"""Retention cleanup for failed, cancelled and orphaned build worktrees."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from clients.slack_bot.formatting import escape_mrkdwn
from clients.slack_bot.harness import HarnessHandle, HarnessNotFound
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
    def __init__(
        self,
        store,
        worktree,
        *,
        retention_days: int,
        harness=None,
    ) -> None:
        if retention_days <= 0:
            raise ValueError("retention_days must be positive")
        self.store = store
        self.worktree = worktree
        self.retention_days = retention_days
        self.harness = harness

    def cleanup(self, now: datetime) -> CleanupResult:
        jobs = self.store.list_jobs()
        protected_paths = {
            str(Path(job.worktree_path).resolve())
            for job in jobs
            if job.worktree_path
            and (job.state == "queued" or job.state in ACTIVE_STATES)
        }
        protected_branches = {
            job.branch
            for job in jobs
            if job.state == "queued" or job.state in ACTIVE_STATES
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
            failures: list[str] = []
            action_taken = False
            worktree_exists = target.exists()
            worktree_removed = False
            if worktree_exists:
                try:
                    self.worktree.remove(target)
                except WorktreeError as exc:
                    failures.append(str(exc))
                except Exception as exc:
                    failures.append(type(exc).__name__)
                else:
                    worktree_removed = True
                    action_taken = True
            if not worktree_exists or worktree_removed:
                if job.branch in protected_branches:
                    failures.append("active job uses this branch")
                else:
                    try:
                        if self.worktree.delete_branch(job.branch):
                            action_taken = True
                    except WorktreeError as exc:
                        failures.append(str(exc))
                    except Exception as exc:
                        failures.append(type(exc).__name__)
                try:
                    record = self.store.get_harness(job.id)
                except Exception as exc:
                    failures.append(type(exc).__name__)
                else:
                    if record is not None and record.external_ref:
                        if self.harness is None:
                            failures.append("harness not configured")
                        else:
                            handle = HarnessHandle(
                                external_ref=record.external_ref,
                                metadata=dict(record.metadata),
                            )
                            try:
                                self.harness.delete(handle)
                            except HarnessNotFound:
                                pass
                            except Exception as exc:
                                reason = str(exc) or type(exc).__name__
                                failures.append(f"session delete failed: {reason}")
                            else:
                                action_taken = True
            if failures:
                failed.append(CleanupIssue(job.id, "; ".join(failures)))
            elif action_taken:
                removed.append(job.id)
            else:
                skipped.append(CleanupIssue(job.id, "worktree missing"))

        return CleanupResult(
            removed=tuple(removed),
            skipped=tuple(skipped),
            failed=tuple(failed),
        )
