from __future__ import annotations

import json

import httpx
import pytest

from clients.slack_bot.github import GitHubClient, GitHubError


def issue_payload(
    number: int = 100,
    *,
    title: str = "New issue",
    body: str = "Body",
    pull_request: bool = False,
) -> dict:
    payload = {
        "number": number,
        "title": title,
        "html_url": f"https://github.com/foosmoo/markets/issues/{number}",
        "labels": [{"name": "feature"}],
        "assignees": [{"login": "foosmoo"}],
        "created_at": "2026-12-21T09:00:00Z",
        "body": body,
        "state": "open",
        "user": {"login": "foosmoo"},
    }
    if pull_request:
        payload["pull_request"] = {"url": "https://api.github.com/pulls/1"}
    return payload


def make_client(handler) -> GitHubClient:
    return GitHubClient(
        repo="foosmoo/markets",
        token="github-secret",
        transport=httpx.MockTransport(handler),
    )


def test_create_issue_posts_expected_payload() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if (
            request.method == "POST"
            and request.url.path == "/repos/foosmoo/markets/issues"
        ):
            return httpx.Response(201, json=issue_payload(100))
        return httpx.Response(404, json={"message": "Not Found"})

    issue = make_client(handler).create_issue("New issue", "Body")

    assert issue.number == 100
    assert issue.title == "New issue"
    assert issue.html_url.endswith("/issues/100")
    assert issue.labels == ("feature",)
    assert issue.assignees == ("foosmoo",)
    assert len(requests) == 1
    assert requests[0].method == "POST"
    assert requests[0].headers["authorization"] == "Bearer github-secret"
    assert json.loads(requests[0].content) == {"title": "New issue", "body": "Body"}


def test_find_issue_by_marker_skips_pull_requests() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if (
            request.method == "GET"
            and request.url.path == "/repos/foosmoo/markets/issues"
        ):
            return httpx.Response(
                200,
                json=[
                    issue_payload(
                        1, body="<!-- markets-bot-slack: req -->", pull_request=True
                    ),
                    issue_payload(2, body="unrelated"),
                    issue_payload(3, body="<!-- markets-bot-slack: req -->"),
                ],
            )
        return httpx.Response(404, json={"message": "Not Found"})

    found = make_client(handler).find_issue_by_marker("<!-- markets-bot-slack: req -->")

    assert found is not None
    assert found.number == 3
    assert requests[0].url.params["state"] == "all"
    assert requests[0].url.params["per_page"] == "100"


def test_find_issue_by_marker_missing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[issue_payload(2, body="unrelated")])

    assert make_client(handler).find_issue_by_marker("marker") is None


@pytest.mark.parametrize(
    ("response", "match"),
    [
        (lambda request: httpx.Response(401, json={}), "authentication"),
        (lambda request: httpx.Response(403, json={}), "access denied"),
        (
            lambda request: httpx.Response(
                403, headers={"x-ratelimit-remaining": "0"}, json={}
            ),
            "rate limit",
        ),
        (lambda request: httpx.Response(422, json={}), "HTTP 422"),
        (lambda request: httpx.Response(429, json={}), "rate limit"),
        (lambda request: httpx.Response(500, json={}), "unavailable"),
    ],
)
def test_create_issue_failures_are_safe(response, match) -> None:
    client = make_client(response)
    with pytest.raises(GitHubError, match=match) as exc:
        client.create_issue("Title", "Body")
    assert "github-secret" not in str(exc.value)


def test_create_issue_timeout_is_safe() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(GitHubError, match="timed out") as exc:
        make_client(handler).create_issue("Title", "Body")
    assert "github-secret" not in str(exc.value)
