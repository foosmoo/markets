"""Slack mrkdwn rendering for repo status."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Sequence

from clients.slack_bot.github import CiEntry, Issue, Pull


def escape_mrkdwn(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def format_age(now: datetime, then: datetime) -> str:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    seconds = int((now - then).total_seconds())
    if seconds <= 0:
        return "0m"
    if seconds < 60:
        return "<1m"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def _link(url: str, text: str) -> str:
    return f"<{escape_mrkdwn(url)}|{escape_mrkdwn(text)}>"


def format_pull_list(
    rows: Sequence[tuple[Pull, str, str]],
    total: int,
    now: datetime,
    limit: int = 10,
) -> str:
    if total == 0:
        return "No open pull requests."
    lines = [f"*Open pull requests ({total})*"]
    for pull, ci, review in rows[:limit]:
        line = (
            f"- {_link(pull.html_url, f'#{pull.number} {pull.title}')}"
            f" · {escape_mrkdwn(pull.author)}"
            f" · {escape_mrkdwn(pull.head_branch)} → {escape_mrkdwn(pull.base_branch)}"
            f" · CI {escape_mrkdwn(ci)}"
            f" · Review {escape_mrkdwn(review)}"
            f" · {format_age(now, pull.created_at)} old"
        )
        lines.append(line)
    if total > len(rows[:limit]):
        lines.append(f"... and {total - len(rows[:limit])} more.")
    return "\n".join(lines)


def format_pull_detail(
    pull: Pull,
    ci_summary: str,
    ci_entries: Sequence[CiEntry] | None,
    review_summary: str,
    now: datetime,
) -> str:
    state = "merged" if pull.merged else pull.state
    if pull.draft:
        state = f"{state} (draft)"
    lines = [
        f"*{_link(pull.html_url, f'#{pull.number} {pull.title}')}*",
        f"State: {escape_mrkdwn(state)}",
        f"Author: {escape_mrkdwn(pull.author)}",
        f"Branch: {escape_mrkdwn(pull.head_branch)} → {escape_mrkdwn(pull.base_branch)}",
        f"CI: {escape_mrkdwn(ci_summary)}",
    ]
    for entry in ci_entries or ():
        lines.append(f"  - {escape_mrkdwn(entry.name)}: {escape_mrkdwn(entry.state)}")
    lines.extend(
        [
            f"Review: {escape_mrkdwn(review_summary)}",
            f"Age: {format_age(now, pull.created_at)} old",
        ]
    )
    return "\n".join(lines)


def format_issue_list(issues: Sequence[Issue], now: datetime, limit: int = 10) -> str:
    if not issues:
        return "No open issues."
    total = len(issues)
    lines = [f"*Open issues ({total})*"]
    for issue in issues[:limit]:
        labels = ", ".join(issue.labels) if issue.labels else "none"
        assignees = ", ".join(issue.assignees) if issue.assignees else "none"
        line = (
            f"- {_link(issue.html_url, f'#{issue.number} {issue.title}')}"
            f" · labels: {escape_mrkdwn(labels)}"
            f" · assignees: {escape_mrkdwn(assignees)}"
            f" · {format_age(now, issue.created_at)} old"
        )
        lines.append(line)
    if total > limit:
        lines.append(f"... and {total - limit} more.")
    return "\n".join(lines)
