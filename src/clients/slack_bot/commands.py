"""Slash command parsing and reply construction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from clients.slack_bot.formatting import (
    format_issue_list,
    format_pull_detail,
    format_pull_list,
)
from clients.slack_bot.github import CiEntry, GitHubError

HELP_TEXT = """*Markets bot commands*
`/markets prs` - open pull requests
`/markets pr <number>` - pull request status
`/markets issues` - open issues"""

USAGE_TEXT = f"Usage: /markets prs | pr <number> | issues\n{HELP_TEXT}"


@dataclass(frozen=True)
class Reply:
    text: str
    response_type: str


class CommandHandler:
    def __init__(
        self,
        config,
        github,
        now=None,
    ) -> None:
        self.config = config
        self.github = github
        self.now = now or (lambda: datetime.now(timezone.utc))

    def handle(self, text: str, *, channel_id: str, user_id: str) -> Reply:
        if (
            channel_id not in self.config.channel_ids
            or user_id not in self.config.user_ids
        ):
            return Reply(
                "Not authorized to use this command in this channel.", "ephemeral"
            )

        parts = text.strip().split()
        if not parts or parts[0].lower() == "help":
            return Reply(HELP_TEXT, "ephemeral")

        command = parts[0].lower()
        if command == "prs":
            return self._prs(parts)
        if command == "pr":
            return self._pr(parts)
        if command == "issues":
            return self._issues(parts)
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
        raw = parts[1]
        if raw.startswith("#"):
            raw = raw[1:]
        if not raw.isdigit() or int(raw) <= 0:
            return Reply(USAGE_TEXT, "ephemeral")
        number = int(raw)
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
