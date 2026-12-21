"""Offline doubles for the Slack bot tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from clients.slack_bot.github import CiStatus, GitHubError, Issue, Pull
from clients.slack_bot.harness import (
    HarnessHandle,
    HarnessRequest,
    HarnessStatus,
)


@dataclass
class FakeKeyring:
    values: dict[tuple[str, str], str] = field(default_factory=dict)
    calls: list[tuple[str, str]] = field(default_factory=list)

    def get_password(self, service: str, account: str) -> str | None:
        self.calls.append((service, account))
        return self.values.get((service, account))


@dataclass
class FakeGitHub:
    pulls: list[Pull] = field(default_factory=list)
    pull_details: dict[int, Pull] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)
    issue_details: dict[int, Issue] = field(default_factory=dict)
    ci_by_sha: dict[str, CiStatus] = field(default_factory=dict)
    review_by_number: dict[int, str] = field(default_factory=dict)
    open_pr_by_branch: dict[str, str | None] = field(default_factory=dict)
    list_pulls_error: Exception | None = None
    list_issues_error: Exception | None = None
    get_pull_errors: dict[int, Exception] = field(default_factory=dict)
    issue_errors: dict[int, Exception] = field(default_factory=dict)
    pr_lookup_error: Exception | None = None
    ci_errors: dict[str, Exception] = field(default_factory=dict)
    review_errors: dict[int, Exception] = field(default_factory=dict)
    create_issue_error: Exception | None = None
    create_issue_save_then_error: Exception | None = None
    find_issue_error: Exception | None = None
    next_issue_number: int = 100
    calls: list[tuple[str, Any]] = field(default_factory=list)

    def list_open_pulls(self) -> list[Pull]:
        self.calls.append(("list_open_pulls", None))
        if self.list_pulls_error:
            raise self.list_pulls_error
        return sorted(self.pulls, key=lambda pull: pull.number)

    def get_pull(self, number: int) -> Pull:
        self.calls.append(("get_pull", number))
        if number in self.get_pull_errors:
            raise self.get_pull_errors[number]
        if number in self.pull_details:
            return self.pull_details[number]
        for pull in self.pulls:
            if pull.number == number:
                return pull
        raise GitHubError.not_found(f"Pull request #{number} not found.")

    def list_open_issues(self) -> list[Issue]:
        self.calls.append(("list_open_issues", None))
        if self.list_issues_error:
            raise self.list_issues_error
        return sorted(self.issues, key=lambda issue: issue.number)

    def get_issue(self, number: int) -> Issue:
        self.calls.append(("get_issue", number))
        if number in self.issue_errors:
            raise self.issue_errors[number]
        if number in self.issue_details:
            return self.issue_details[number]
        for issue in self.issues:
            if issue.number == number:
                return issue
        raise GitHubError.not_found(f"Issue #{number} not found.")

    def create_issue(self, title: str, body: str) -> Issue:
        self.calls.append(("create_issue", {"title": title, "body": body}))
        if self.create_issue_error:
            raise self.create_issue_error
        number = self.next_issue_number
        self.next_issue_number += 1
        issue = Issue(
            number=number,
            title=title,
            html_url=f"https://github.com/foosmoo/markets/issues/{number}",
            labels=(),
            assignees=(),
            created_at=datetime(2026, 12, 21, 10, 30, tzinfo=timezone.utc),
            body=body,
            state="open",
        )
        self.issues.append(issue)
        self.issue_details[number] = issue
        if self.create_issue_save_then_error:
            raise self.create_issue_save_then_error
        return issue

    def find_issue_by_marker(self, marker: str) -> Issue | None:
        self.calls.append(("find_issue_by_marker", marker))
        if self.find_issue_error:
            raise self.find_issue_error
        for issue in sorted(self.issues, key=lambda item: item.number, reverse=True):
            if marker in issue.body:
                return issue
        return None

    def find_open_pr_for_branch(self, branch: str) -> str | None:
        self.calls.append(("find_open_pr_for_branch", branch))
        if self.pr_lookup_error:
            raise self.pr_lookup_error
        return self.open_pr_by_branch.get(branch)

    def ci_status(self, sha: str) -> CiStatus:
        self.calls.append(("ci_status", sha))
        if sha in self.ci_errors:
            raise self.ci_errors[sha]
        return self.ci_by_sha.get(sha, CiStatus(overall="no checks", entries=()))

    def review_state(self, number: int) -> str:
        self.calls.append(("review_state", number))
        if number in self.review_errors:
            raise self.review_errors[number]
        return self.review_by_number.get(number, "pending")


@dataclass
class FakeHarness:
    name: str = "fake"
    status_result: HarnessStatus = field(
        default_factory=lambda: HarnessStatus(state="running")
    )
    start_error: Exception | None = None
    status_error: Exception | None = None
    cancel_error: Exception | None = None
    delete_error: Exception | None = None
    answer_error: Exception | None = None
    permission_error: Exception | None = None
    started: list[HarnessRequest] = field(default_factory=list)
    cancelled: list[HarnessHandle] = field(default_factory=list)
    deleted: list[HarnessHandle] = field(default_factory=list)
    form_answers: list[tuple[HarnessHandle, str, dict[str, Any]]] = field(
        default_factory=list
    )
    permission_replies: list[tuple[HarnessHandle, str, str]] = field(
        default_factory=list
    )
    handles: list[HarnessHandle] = field(default_factory=list)

    def start(self, request: HarnessRequest) -> HarnessHandle:
        self.started.append(request)
        if self.start_error:
            raise self.start_error
        handle = HarnessHandle(
            external_ref=f"ref-{len(self.handles) + 1}",
            metadata={"kind": "fake"},
        )
        self.handles.append(handle)
        return handle

    def status(self, handle: HarnessHandle) -> HarnessStatus:
        if self.status_error:
            raise self.status_error
        return self.status_result

    def cancel(self, handle: HarnessHandle) -> None:
        self.cancelled.append(handle)
        if self.cancel_error:
            raise self.cancel_error

    def delete(self, handle: HarnessHandle) -> None:
        self.deleted.append(handle)
        if self.delete_error:
            raise self.delete_error

    def answer_form(
        self, handle: HarnessHandle, form_id: str, answer: dict[str, Any]
    ) -> None:
        self.form_answers.append((handle, form_id, answer))
        if self.answer_error:
            raise self.answer_error

    def reply_permission(
        self, handle: HarnessHandle, request_id: str, decision: str
    ) -> None:
        self.permission_replies.append((handle, request_id, decision))
        if self.permission_error:
            raise self.permission_error


@dataclass
class FakeWorktree:
    root: Path = Path("/tmp/markets-bot-worktrees")
    error: Exception | None = None
    branch_error: Exception | None = None
    created: list[tuple[int, str, str]] = field(default_factory=list)
    removed: list[Path] = field(default_factory=list)
    branches: set[str] = field(default_factory=set)
    deleted_branches: list[str] = field(default_factory=list)

    def create(self, job_id: int, branch: str, base_ref: str = "develop") -> Path:
        self.created.append((job_id, branch, base_ref))
        if self.error:
            raise self.error
        self.branches.add(branch)
        path = self.root / f"job-{job_id}"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def remove(self, path: Path | str) -> None:
        self.removed.append(Path(path))

    def delete_branch(self, branch: str) -> bool:
        self.deleted_branches.append(branch)
        if self.branch_error:
            raise self.branch_error
        if branch not in self.branches:
            return False
        self.branches.remove(branch)
        return True


@dataclass
class FakeMessenger:
    messages: list[dict[str, Any]] = field(default_factory=list)
    updates: list[dict[str, Any]] = field(default_factory=list)
    permalink_calls: list[tuple[str, str]] = field(default_factory=list)
    post_error: Exception | None = None
    update_error: Exception | None = None
    permalink_error: Exception | None = None
    next_ts: int = 0

    def post(
        self,
        channel_id: str,
        text: str,
        *,
        thread_ts: str | None = None,
        blocks: tuple[dict[str, Any], ...] | list[dict[str, Any]] | None = None,
    ) -> str:
        if self.post_error:
            raise self.post_error
        self.next_ts += 1
        ts = f"1700.{self.next_ts:04d}"
        self.messages.append(
            {
                "channel_id": channel_id,
                "text": text,
                "thread_ts": thread_ts,
                "blocks": list(blocks) if blocks else None,
                "ts": ts,
            }
        )
        return ts

    def update(
        self,
        channel_id: str,
        ts: str,
        text: str,
        *,
        blocks: tuple[dict[str, Any], ...] | list[dict[str, Any]] | None = None,
    ) -> None:
        if self.update_error:
            raise self.update_error
        self.updates.append(
            {
                "channel_id": channel_id,
                "ts": ts,
                "text": text,
                "blocks": list(blocks) if blocks else None,
            }
        )

    def permalink(self, channel_id: str, ts: str) -> str:
        if self.permalink_error:
            raise self.permalink_error
        self.permalink_calls.append((channel_id, ts))
        return f"https://slack.test/archives/{channel_id}/p{ts.replace('.', '')}"


class Clock:
    def __init__(self, start: datetime | None = None) -> None:
        self.value = start or datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.value

    def advance(self, *, minutes: int = 0, seconds: int = 0) -> None:
        self.value += timedelta(minutes=minutes, seconds=seconds)
