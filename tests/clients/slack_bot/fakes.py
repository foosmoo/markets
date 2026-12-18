"""Offline doubles for the Slack bot tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from clients.slack_bot.github import CiStatus, GitHubError, Issue, Pull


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
    ci_by_sha: dict[str, CiStatus] = field(default_factory=dict)
    review_by_number: dict[int, str] = field(default_factory=dict)
    list_pulls_error: Exception | None = None
    list_issues_error: Exception | None = None
    get_pull_errors: dict[int, Exception] = field(default_factory=dict)
    ci_errors: dict[str, Exception] = field(default_factory=dict)
    review_errors: dict[int, Exception] = field(default_factory=dict)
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
