from __future__ import annotations


import httpx

from clients.slack_bot.github import (
    CiEntry,
    CiStatus,
    GitHubClient,
    compute_ci_status,
    review_state_from_reviews,
)
from tests.clients.slack_bot.conftest import load_fixture


def make_client(handler) -> GitHubClient:
    return GitHubClient(
        repo="foosmoo/markets",
        token="github_pat_test",
        transport=httpx.MockTransport(handler),
    )


def test_open_issues() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/repos/foosmoo/markets/issues"
        return httpx.Response(200, json=load_fixture("issues.json"))

    issues = make_client(handler).list_open_issues()

    assert [issue.number for issue in issues] == [5, 7]
    assert issues[0].title == "Document risk metric"
    assert issues[1].labels == ("backlog",)
    assert issues[1].assignees == ("foosmoo",)


def test_ci_state_aggregation() -> None:
    def runs(*items):
        return {"workflow_runs": list(items)}

    def run(name: str, status: str, conclusion: str | None = None):
        return {
            "name": name,
            "workflow_id": 1,
            "status": status,
            "conclusion": conclusion,
            "run_number": 1,
            "created_at": "2026-12-18T08:00:00Z",
        }

    def statuses(context: str, state: str):
        return {"state": "success", "statuses": [{"context": context, "state": state}]}

    assert compute_ci_status(runs(), {"state": "pending", "statuses": []}) == CiStatus(
        overall="no checks", entries=()
    )
    assert (
        compute_ci_status(
            runs(run("ci", "completed", "success")), statuses("check", "success")
        ).overall
        == "passing"
    )
    assert (
        compute_ci_status(
            runs(run("ci", "in_progress")), statuses("check", "success")
        ).overall
        == "running"
    )
    assert (
        compute_ci_status(
            runs(run("ci", "completed", "failure"), run("audit", "in_progress")),
            statuses("check", "success"),
        ).overall
        == "failing"
    )
    assert (
        compute_ci_status(
            runs(run("ci", "completed", "success")), statuses("check", "pending")
        ).overall
        == "running"
    )

    status = compute_ci_status(
        load_fixture("actions_runs.json"), load_fixture("commit_status.json")
    )
    assert status.overall == "passing"
    assert status.entries == (
        CiEntry("audit", "passing"),
        CiEntry("buildkite/check", "passing"),
        CiEntry("ci", "passing"),
    )


def test_review_state() -> None:
    def review(login: str, state: str, submitted_at: str):
        return {
            "user": {"login": login},
            "state": state,
            "submitted_at": submitted_at,
        }

    assert review_state_from_reviews([]) == "pending"
    assert (
        review_state_from_reviews([review("alice", "APPROVED", "2026-12-18T09:00:00Z")])
        == "approved"
    )
    assert (
        review_state_from_reviews(
            [
                review("alice", "APPROVED", "2026-12-18T09:00:00Z"),
                review("bob", "CHANGES_REQUESTED", "2026-12-18T09:05:00Z"),
            ]
        )
        == "changes requested"
    )
    assert (
        review_state_from_reviews(
            [
                review("alice", "CHANGES_REQUESTED", "2026-12-18T09:00:00Z"),
                review("alice", "APPROVED", "2026-12-18T09:10:00Z"),
            ]
        )
        == "approved"
    )
    assert (
        review_state_from_reviews(
            [
                review("alice", "APPROVED", "2026-12-18T09:00:00Z"),
                review("alice", "DISMISSED", "2026-12-18T09:10:00Z"),
            ]
        )
        == "approved"
    )
    assert (
        review_state_from_reviews(
            [review("alice", "COMMENTED", "2026-12-18T09:00:00Z")]
        )
        == "pending"
    )


def test_github_requests_are_read_only() -> None:
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        path = request.url.path
        if path == "/repos/foosmoo/markets/pulls":
            return httpx.Response(200, json=load_fixture("pulls.json"))
        if path == "/repos/foosmoo/markets/pulls/42":
            return httpx.Response(200, json=load_fixture("pull_42.json"))
        if path == "/repos/foosmoo/markets/pulls/42/reviews":
            return httpx.Response(200, json=load_fixture("reviews_42.json"))
        if path == "/repos/foosmoo/markets/actions/runs":
            return httpx.Response(200, json=load_fixture("actions_runs.json"))
        if path.endswith("/commits/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/status"):
            return httpx.Response(200, json=load_fixture("commit_status.json"))
        if path == "/repos/foosmoo/markets/issues":
            return httpx.Response(200, json=load_fixture("issues.json"))
        return httpx.Response(404, json={"message": "Not Found"})

    client = make_client(handler)
    client.list_open_pulls()
    client.get_pull(42)
    client.review_state(42)
    client.ci_status("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
    client.list_open_issues()

    assert methods
    assert set(methods) == {"GET"}
