"""GitHub REST client and status reducers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

API_URL = "https://api.github.com"


class GitHubError(Exception):
    """A user-facing GitHub read failure."""

    @classmethod
    def not_found(cls, message: str) -> "GitHubError":
        return cls(message)

    @classmethod
    def unavailable(cls, message: str) -> "GitHubError":
        return cls(message)


@dataclass(frozen=True)
class Pull:
    number: int
    title: str
    author: str
    head_branch: str
    base_branch: str
    head_sha: str
    html_url: str
    state: str
    draft: bool
    merged: bool
    created_at: datetime


@dataclass(frozen=True)
class Issue:
    number: int
    title: str
    html_url: str
    labels: tuple[str, ...]
    assignees: tuple[str, ...]
    created_at: datetime
    body: str = ""
    is_pull_request: bool = False
    state: str = "open"


@dataclass(frozen=True)
class CiEntry:
    name: str
    state: str


@dataclass(frozen=True)
class CiStatus:
    overall: str
    entries: tuple[CiEntry, ...]


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_pull(item: dict[str, Any]) -> Pull:
    return Pull(
        number=int(item["number"]),
        title=str(item["title"]),
        author=str((item.get("user") or {}).get("login") or ""),
        head_branch=str((item.get("head") or {}).get("ref") or ""),
        base_branch=str((item.get("base") or {}).get("ref") or ""),
        head_sha=str((item.get("head") or {}).get("sha") or ""),
        html_url=str(item["html_url"]),
        state=str(item.get("state") or ""),
        draft=bool(item.get("draft")),
        merged=bool(item.get("merged")),
        created_at=_parse_time(str(item["created_at"])),
    )


def _parse_issue(item: dict[str, Any]) -> Issue:
    labels = tuple(
        str(label.get("name") or "")
        for label in item.get("labels") or []
        if isinstance(label, dict) and label.get("name")
    )
    assignees = tuple(
        str(user.get("login") or "")
        for user in item.get("assignees") or []
        if isinstance(user, dict) and user.get("login")
    )
    return Issue(
        number=int(item["number"]),
        title=str(item["title"]),
        html_url=str(item["html_url"]),
        labels=labels,
        assignees=assignees,
        created_at=_parse_time(str(item["created_at"])),
        body=str(item.get("body") or ""),
        is_pull_request="pull_request" in item,
        state=str(item.get("state") or "open"),
    )


def _run_state(run: dict[str, Any]) -> str:
    if run.get("status") != "completed":
        return "running"
    conclusion = run.get("conclusion")
    if conclusion in ("success", "neutral", "skipped"):
        return "passing"
    return "failing"


def _status_state(state: str) -> str:
    if state == "success":
        return "passing"
    if state == "pending":
        return "running"
    return "failing"


def _overall(entries: list[CiEntry]) -> str:
    states = {entry.state for entry in entries}
    if not entries:
        return "no checks"
    for state in ("failing", "running", "passing"):
        if state in states:
            return state
    return "no checks"


def compute_ci_status(
    runs_payload: dict[str, Any], commit_status_payload: dict[str, Any]
) -> CiStatus:
    entries: dict[str, CiEntry] = {}

    by_workflow: dict[str, dict[str, Any]] = {}
    for run in runs_payload.get("workflow_runs") or []:
        if not isinstance(run, dict):
            continue
        name = str(run.get("name") or run.get("workflow_id") or "")
        if not name:
            continue
        key = (int(run.get("run_number") or 0), str(run.get("created_at") or ""))
        current = by_workflow.get(name)
        if current is None or key >= (
            int(current.get("run_number") or 0),
            str(current.get("created_at") or ""),
        ):
            by_workflow[name] = run
    for name, run in by_workflow.items():
        entries[name] = CiEntry(name=name, state=_run_state(run))

    latest_statuses: dict[str, str] = {}
    for status in commit_status_payload.get("statuses") or []:
        if not isinstance(status, dict):
            continue
        context = str(status.get("context") or "")
        if not context:
            continue
        latest_statuses[context] = _status_state(str(status.get("state") or ""))
    for context, state in latest_statuses.items():
        entries[context] = CiEntry(name=context, state=state)

    ordered = tuple(entries[name] for name in sorted(entries))
    return CiStatus(overall=_overall(list(ordered)), entries=ordered)


def review_state_from_reviews(reviews: list[dict[str, Any]]) -> str:
    latest: dict[str, tuple[str, str]] = {}
    for index, review in enumerate(reviews):
        if not isinstance(review, dict):
            continue
        state = str(review.get("state") or "")
        if state == "DISMISSED":
            continue
        login = str((review.get("user") or {}).get("login") or "")
        if not login:
            continue
        submitted = str(review.get("submitted_at") or "")
        previous = latest.get(login)
        if previous is None or (submitted, index) >= previous:
            latest[login] = (submitted, state)

    states = [state for _, state in latest.values()]
    if any(state == "CHANGES_REQUESTED" for state in states):
        return "changes requested"
    if any(state == "APPROVED" for state in states):
        return "approved"
    return "pending"


class GitHubClient:
    def __init__(
        self,
        repo: str,
        token: str,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 10.0,
    ) -> None:
        self.repo = repo
        self.token = token
        self._client = httpx.Client(
            base_url=API_URL,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "markets-slack-bot",
            },
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "GitHubClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _is_rate_limited(self, response: httpx.Response) -> bool:
        if response.headers.get("x-ratelimit-remaining") == "0":
            return True
        return "rate limit" in response.text.lower()

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        not_found_message: str | None = None,
    ) -> Any:
        try:
            response = self._client.request(method, path, params=params, json=json_body)
        except httpx.TimeoutException as exc:
            raise GitHubError("GitHub unavailable (timed out).") from exc
        except httpx.HTTPError as exc:
            raise GitHubError(f"GitHub unavailable ({type(exc).__name__}).") from exc

        status = response.status_code
        if status == 404:
            if not_found_message:
                raise GitHubError.not_found(not_found_message)
            raise GitHubError("GitHub resource not found.")
        if status == 401:
            raise GitHubError("GitHub authentication failed.")
        if status == 429 or (status == 403 and self._is_rate_limited(response)):
            raise GitHubError("GitHub rate limit reached. Try again later.")
        if status == 403:
            raise GitHubError("GitHub access denied.")
        if status >= 500:
            raise GitHubError(f"GitHub unavailable (HTTP {status}).")
        if status >= 400:
            raise GitHubError(f"GitHub request failed (HTTP {status}).")
        if status == 204 or not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise GitHubError("GitHub returned an invalid response.") from exc

    def _get_json(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        not_found_message: str | None = None,
    ) -> Any:
        return self._request_json(
            "GET",
            path,
            params=params,
            not_found_message=not_found_message,
        )

    def list_open_pulls(self) -> list[Pull]:
        data = self._get_json(
            f"/repos/{self.repo}/pulls", params={"state": "open", "per_page": 100}
        )
        return sorted(
            (_parse_pull(item) for item in data), key=lambda pull: pull.number
        )

    def get_pull(self, number: int) -> Pull:
        data = self._get_json(
            f"/repos/{self.repo}/pulls/{number}",
            not_found_message=f"Pull request #{number} not found.",
        )
        return _parse_pull(data)

    def list_open_issues(self) -> list[Issue]:
        data = self._get_json(
            f"/repos/{self.repo}/issues", params={"state": "open", "per_page": 100}
        )
        issues = [
            _parse_issue(item)
            for item in data
            if isinstance(item, dict) and "pull_request" not in item
        ]
        return sorted(issues, key=lambda issue: issue.number)

    def get_issue(self, number: int) -> Issue:
        data = self._get_json(
            f"/repos/{self.repo}/issues/{number}",
            not_found_message=f"Issue #{number} not found.",
        )
        return _parse_issue(data)

    def create_issue(self, title: str, body: str) -> Issue:
        data = self._request_json(
            "POST",
            f"/repos/{self.repo}/issues",
            json_body={"title": title, "body": body},
        )
        if not isinstance(data, dict):
            raise GitHubError("GitHub returned an invalid response.")
        return _parse_issue(data)

    def find_issue_by_marker(self, marker: str) -> Issue | None:
        page = 1
        while True:
            data = self._get_json(
                f"/repos/{self.repo}/issues",
                params={"state": "all", "per_page": 100, "page": page},
            )
            if not isinstance(data, list):
                raise GitHubError("GitHub returned an invalid response.")
            for item in data:
                if not isinstance(item, dict) or "pull_request" in item:
                    continue
                if marker in str(item.get("body") or ""):
                    return _parse_issue(item)
            if len(data) < 100:
                return None
            page += 1

    def find_open_pr_for_branch(self, branch: str) -> str | None:
        owner = self.repo.split("/", 1)[0]
        data = self._get_json(
            f"/repos/{self.repo}/pulls",
            params={"state": "open", "head": f"{owner}:{branch}", "per_page": 100},
        )
        for item in data:
            if not isinstance(item, dict):
                continue
            if str((item.get("head") or {}).get("ref") or "") == branch:
                return str(item.get("html_url") or "") or None
        return None

    def ci_status(self, sha: str) -> CiStatus:
        runs = self._get_json(
            f"/repos/{self.repo}/actions/runs",
            params={"head_sha": sha, "per_page": 100},
        )
        statuses = self._get_json(f"/repos/{self.repo}/commits/{sha}/status")
        return compute_ci_status(runs, statuses)

    def review_state(self, number: int) -> str:
        reviews = self._get_json(
            f"/repos/{self.repo}/pulls/{number}/reviews", params={"per_page": 100}
        )
        return review_state_from_reviews(reviews)
