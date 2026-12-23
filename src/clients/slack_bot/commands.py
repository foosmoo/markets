"""Slash command parsing and reply construction."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from clients.slack_bot.formatting import (
    format_issue_list,
    format_pull_detail,
    format_pull_list,
)
from clients.slack_bot.github import CiEntry, GitHubError

HELP_TEXT = """*Markets bot commands*
`/markets prs` - open pull requests
`/markets pr <number>` - pull request status
`/markets issues` - open issues
`/markets new-issue <title> [| <body>]` - create an issue
`/markets build <issue>` - start a build job
`/markets job [id]` - job status
`/markets cancel <id>` - cancel a job
`/markets cleanup` - remove old failed, cancelled or orphaned worktrees
`/markets health` - service health"""

USAGE_TEXT = f"Usage: /markets prs | pr <number> | issues | new-issue <title> [| <body>] | build <issue> | job [id] | cancel <id> | cleanup | health\n{HELP_TEXT}"


@dataclass(frozen=True)
class Reply:
    text: str
    response_type: str
    blocks: tuple[dict[str, Any], ...] = field(default_factory=tuple)


def _parse_positive_int(raw: str) -> int | None:
    value = raw[1:] if raw.startswith("#") else raw
    if not value.isdigit():
        return None
    number = int(value)
    return number if number > 0 else None


class CommandHandler:
    def __init__(
        self,
        config,
        github,
        jobs=None,
        health=None,
        issue_intake=None,
        now=None,
    ) -> None:
        self.config = config
        self.github = github
        self.jobs = jobs
        self.health = health
        self.issue_intake = issue_intake
        self.now = now or (lambda: datetime.now(timezone.utc))

    def handle(
        self,
        text: str,
        *,
        channel_id: str,
        user_id: str,
        trigger_id: str = "",
    ) -> Reply:
        if (
            channel_id not in self.config.channel_ids
            or user_id not in self.config.user_ids
        ):
            return Reply(
                "Not authorized to use this command in this channel.", "ephemeral"
            )

        stripped = text.strip()
        parts = stripped.split()
        if not parts or parts[0].lower() == "help":
            return Reply(HELP_TEXT, "ephemeral")

        command = parts[0].lower()
        if command == "prs":
            return self._prs(parts)
        if command == "pr":
            return self._pr(parts)
        if command == "issues":
            return self._issues(parts)
        if command == "new-issue":
            if self.issue_intake is None:
                return Reply("Issue creation is not configured.", "ephemeral")
            payload = stripped[len(parts[0]) :].strip()
            return self.issue_intake.request_creation(
                payload,
                channel_id=channel_id,
                user_id=user_id,
                trigger_id=trigger_id,
            )
        if command == "build":
            return self._build(parts, channel_id=channel_id, user_id=user_id)
        if command == "job":
            return self._job(parts)
        if command == "cancel":
            return self._cancel(parts, channel_id=channel_id, user_id=user_id)
        if command == "cleanup":
            return self._cleanup(parts)
        if command == "health":
            return self._health(parts)
        return Reply(f"Unknown command. {USAGE_TEXT}", "ephemeral")

    def _ci(self, sha: str) -> tuple[str, tuple[CiEntry, ...]]:
        try:
            status = self.github.ci_status(sha)
        except GitHubError as exc:
            return f"unavailable ({exc})", ()
        return status.overall, status.entries

    def _review(self, number: int) -> str:
        try:
            return self.github.review_state(number)
        except GitHubError as exc:
            return f"unavailable ({exc})"

    def _prs(self, parts: list[str]) -> Reply:
        if len(parts) != 1:
            return Reply(USAGE_TEXT, "ephemeral")
        try:
            pulls = self.github.list_open_pulls()
        except GitHubError as exc:
            return Reply(str(exc), "ephemeral")
        rows = []
        for pull in pulls[:10]:
            ci, _ = self._ci(pull.head_sha)
            rows.append((pull, ci, self._review(pull.number)))
        return Reply(format_pull_list(rows, len(pulls), self.now()), "in_channel")

    def _pr(self, parts: list[str]) -> Reply:
        if len(parts) != 2:
            return Reply(USAGE_TEXT, "ephemeral")
        number = _parse_positive_int(parts[1])
        if number is None:
            return Reply(USAGE_TEXT, "ephemeral")
        try:
            pull = self.github.get_pull(number)
        except GitHubError as exc:
            return Reply(str(exc), "ephemeral")
        ci_summary, ci_entries = self._ci(pull.head_sha)
        review = self._review(number)
        return Reply(
            format_pull_detail(pull, ci_summary, ci_entries, review, self.now()),
            "in_channel",
        )

    def _issues(self, parts: list[str]) -> Reply:
        if len(parts) != 1:
            return Reply(USAGE_TEXT, "ephemeral")
        try:
            issues = self.github.list_open_issues()
        except GitHubError as exc:
            return Reply(str(exc), "ephemeral")
        return Reply(format_issue_list(issues, self.now()), "in_channel")

    def _build(self, parts: list[str], *, channel_id: str, user_id: str) -> Reply:
        if self.jobs is None:
            return Reply("Build jobs are not configured.", "ephemeral")
        if len(parts) != 2:
            return Reply(USAGE_TEXT, "ephemeral")
        number = _parse_positive_int(parts[1])
        if number is None:
            return Reply(USAGE_TEXT, "ephemeral")
        return self.jobs.request_build(number, channel_id=channel_id, user_id=user_id)

    def _job(self, parts: list[str]) -> Reply:
        if self.jobs is None:
            return Reply("Build jobs are not configured.", "ephemeral")
        if len(parts) > 2:
            return Reply(USAGE_TEXT, "ephemeral")
        if len(parts) == 1:
            return self.jobs.job_status()
        number = _parse_positive_int(parts[1])
        if number is None:
            return Reply(USAGE_TEXT, "ephemeral")
        return self.jobs.job_status(number)

    def _cancel(self, parts: list[str], *, channel_id: str, user_id: str) -> Reply:
        if self.jobs is None:
            return Reply("Build jobs are not configured.", "ephemeral")
        if len(parts) != 2:
            return Reply(USAGE_TEXT, "ephemeral")
        number = _parse_positive_int(parts[1])
        if number is None:
            return Reply(USAGE_TEXT, "ephemeral")
        return self.jobs.cancel_job(number, channel_id=channel_id, user_id=user_id)

    def _cleanup(self, parts: list[str]) -> Reply:
        if self.jobs is None:
            return Reply("Build jobs are not configured.", "ephemeral")
        if len(parts) != 1:
            return Reply(USAGE_TEXT, "ephemeral")
        return self.jobs.cleanup_worktrees()

    def _health(self, parts: list[str]) -> Reply:
        if self.health is None:
            return Reply("Health check is not configured.", "ephemeral")
        if len(parts) != 1:
            return Reply(USAGE_TEXT, "ephemeral")
        return self.health.check()
