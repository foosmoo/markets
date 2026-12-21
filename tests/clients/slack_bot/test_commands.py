from __future__ import annotations

from datetime import datetime, timedelta, timezone

from clients.slack_bot.commands import CommandHandler
from clients.slack_bot.github import CiEntry, CiStatus, GitHubError, Issue, Pull
from tests.clients.slack_bot.conftest import NOW
from tests.clients.slack_bot.fakes import FakeGitHub

URL = "https://github.com/foosmoo/markets"


def make_pull(
    number: int = 42,
    *,
    title: str = "Add Slack status bot",
    author: str = "foosmoo",
    head_branch: str = "feat/slack-bot",
    base_branch: str = "develop",
    head_sha: str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    state: str = "open",
    draft: bool = False,
    merged: bool = False,
    created_at: datetime | None = None,
) -> Pull:
    return Pull(
        number=number,
        title=title,
        author=author,
        head_branch=head_branch,
        base_branch=base_branch,
        head_sha=head_sha,
        html_url=f"{URL}/pull/{number}",
        state=state,
        draft=draft,
        merged=merged,
        created_at=created_at or datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc),
    )


def make_issue(
    number: int = 7,
    *,
    title: str = "Add Slack status commands",
    labels: tuple[str, ...] = ("backlog",),
    assignees: tuple[str, ...] = ("foosmoo",),
    created_at: datetime | None = None,
) -> Issue:
    return Issue(
        number=number,
        title=title,
        html_url=f"{URL}/issues/{number}",
        labels=labels,
        assignees=assignees,
        created_at=created_at or datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc),
    )


def handler(config, github) -> CommandHandler:
    return CommandHandler(config, github, now=lambda: NOW)


def test_unauthorized_channel_and_user_refused(config) -> None:
    github = FakeGitHub()
    bot = handler(config, github)

    for channel_id, user_id in [("C2", "U1"), ("C1", "U2")]:
        reply = bot.handle("prs", channel_id=channel_id, user_id=user_id)
        assert reply.response_type == "ephemeral"
        assert "not authorized" in reply.text.lower()

    assert github.calls == []


def test_help_and_unknown_command(config) -> None:
    github = FakeGitHub()
    bot = handler(config, github)

    for text in ["", "help", "bogus"]:
        reply = bot.handle(text, channel_id="C1", user_id="U1")
        assert reply.response_type == "ephemeral"
        assert "/markets prs" in reply.text
        assert "/markets pr <number>" in reply.text
        assert "/markets issues" in reply.text
        assert "/markets health" in reply.text
        assert "/markets cleanup" in reply.text
        if text == "bogus":
            assert "unknown" in reply.text.lower()

    assert github.calls == []


def test_pr_argument_validation(config) -> None:
    github = FakeGitHub(pull_details={42: make_pull(42)})
    bot = handler(config, github)

    for text in ["pr", "pr abc", "pr #", "pr 0"]:
        reply = bot.handle(text, channel_id="C1", user_id="U1")
        assert reply.response_type == "ephemeral"
        assert "usage" in reply.text.lower()

    assert github.calls == []

    for text in ["pr 42", "pr #42"]:
        reply = bot.handle(text, channel_id="C1", user_id="U1")
        assert reply.response_type == "in_channel"
        assert "#42" in reply.text

    assert [call for call in github.calls if call[0] == "get_pull"] == [
        ("get_pull", 42),
        ("get_pull", 42),
    ]


def test_open_prs_list(config) -> None:
    pull_42 = make_pull(42)
    pull_12 = make_pull(
        12,
        title="Fix risk metric edge case",
        head_branch="fix/risk-edge",
        head_sha="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        created_at=datetime(2026, 12, 17, 8, 0, tzinfo=timezone.utc),
    )
    github = FakeGitHub(
        pulls=[pull_42, pull_12],
        ci_by_sha={
            pull_42.head_sha: CiStatus("passing", (CiEntry("ci", "passing"),)),
            pull_12.head_sha: CiStatus("running", (CiEntry("ci", "running"),)),
        },
        review_by_number={42: "approved", 12: "pending"},
    )

    reply = handler(config, github).handle("prs", channel_id="C1", user_id="U1")

    assert reply.response_type == "in_channel"
    assert "*Open pull requests (2)*" in reply.text
    assert reply.text.index("#12") < reply.text.index("#42")
    assert "Add Slack status bot" in reply.text
    assert "foosmoo" in reply.text
    assert "feat/slack-bot → develop" in reply.text
    assert "CI passing" in reply.text
    assert "Review approved" in reply.text
    assert "2h old" in reply.text
    assert f"<{URL}/pull/42|#42 Add Slack status bot>" in reply.text


def test_open_prs_limit_and_empty(config) -> None:
    pulls = [
        make_pull(
            number=number,
            title=f"PR {number}",
            head_sha=f"{number:040d}",
            created_at=NOW - timedelta(hours=number),
        )
        for number in range(1, 13)
    ]
    github = FakeGitHub(pulls=pulls)

    reply = handler(config, github).handle("prs", channel_id="C1", user_id="U1")

    assert "*Open pull requests (12)*" in reply.text
    assert "#10 " in reply.text
    assert "#11" not in reply.text
    assert "#12" not in reply.text
    assert "... and 2 more." in reply.text

    empty = handler(config, FakeGitHub()).handle("prs", channel_id="C1", user_id="U1")
    assert empty.response_type == "in_channel"
    assert "No open pull requests." in empty.text


def test_pr_detail(config) -> None:
    pull = make_pull(42)
    github = FakeGitHub(
        pull_details={42: pull},
        ci_by_sha={
            pull.head_sha: CiStatus(
                "passing", (CiEntry("ci", "passing"), CiEntry("audit", "passing"))
            )
        },
        review_by_number={42: "approved"},
    )

    reply = handler(config, github).handle("pr 42", channel_id="C1", user_id="U1")

    assert reply.response_type == "in_channel"
    assert "State: open" in reply.text
    assert "Author: foosmoo" in reply.text
    assert "Branch: feat/slack-bot → develop" in reply.text
    assert "CI: passing" in reply.text
    assert "ci: passing" in reply.text
    assert "audit: passing" in reply.text
    assert "Review: approved" in reply.text
    assert "2h old" in reply.text
    assert f"<{URL}/pull/42|#42 Add Slack status bot>" in reply.text


def test_pr_not_found(config) -> None:
    github = FakeGitHub(
        get_pull_errors={99: GitHubError.not_found("Pull request #99 not found.")}
    )

    reply = handler(config, github).handle("pr 99", channel_id="C1", user_id="U1")

    assert reply.response_type == "ephemeral"
    assert "not found" in reply.text.lower()
    assert "Traceback" not in reply.text


def test_open_issues(config) -> None:
    github = FakeGitHub(
        issues=[
            make_issue(7, created_at=datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc)),
            make_issue(
                5,
                title="Document risk metric",
                labels=("ready",),
                assignees=(),
                created_at=datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc),
            ),
        ]
    )

    reply = handler(config, github).handle("issues", channel_id="C1", user_id="U1")

    assert reply.response_type == "in_channel"
    assert "*Open issues (2)*" in reply.text
    assert reply.text.index("#5") < reply.text.index("#7")
    assert "labels: backlog" in reply.text
    assert "assignees: foosmoo" in reply.text
    assert "assignees: none" in reply.text
    assert "3d old" in reply.text

    empty = handler(config, FakeGitHub()).handle(
        "issues", channel_id="C1", user_id="U1"
    )
    assert empty.response_type == "in_channel"
    assert "No open issues." in empty.text


def test_ci_workflow_detail(config) -> None:
    pull = make_pull(42)
    github = FakeGitHub(
        pulls=[pull],
        pull_details={42: pull},
        ci_by_sha={
            pull.head_sha: CiStatus(
                "failing", (CiEntry("ci", "passing"), CiEntry("audit", "failing"))
            )
        },
        review_by_number={42: "pending"},
    )
    bot = handler(config, github)

    detail = bot.handle("pr 42", channel_id="C1", user_id="U1")
    assert "CI: failing" in detail.text
    assert "ci: passing" in detail.text
    assert "audit: failing" in detail.text

    listing = bot.handle("prs", channel_id="C1", user_id="U1")
    assert "CI failing" in listing.text
    assert "audit: failing" not in listing.text


def test_pr_detail_partial_degradation(config) -> None:
    pull = make_pull(42)
    github = FakeGitHub(
        pull_details={42: pull},
        ci_errors={
            pull.head_sha: GitHubError.unavailable("GitHub unavailable (timed out).")
        },
        review_by_number={42: "approved"},
    )

    reply = handler(config, github).handle("pr 42", channel_id="C1", user_id="U1")

    assert reply.response_type == "in_channel"
    assert "Add Slack status bot" in reply.text
    assert "CI: unavailable" in reply.text
    assert "timed out" in reply.text
    assert "Review: approved" in reply.text
    assert "CI: failing" not in reply.text
    assert "CI: passing" not in reply.text


def test_slack_text_escaping(config) -> None:
    pull = make_pull(
        42,
        title="Ship <!channel> & <@U1>",
        head_branch="feat/<script>&",
    )
    github = FakeGitHub(
        pull_details={42: pull},
        pulls=[pull],
        issues=[
            make_issue(
                7,
                title="Use <b> tags",
                labels=("<b>",),
                assignees=("<@U1>",),
            )
        ],
    )
    bot = handler(config, github)

    detail = bot.handle("pr 42", channel_id="C1", user_id="U1")
    assert "<!channel>" not in detail.text
    assert "<@U1>" not in detail.text
    assert "&lt;!channel&gt;" in detail.text
    assert "&lt;@U1&gt;" in detail.text
    assert "&amp;" in detail.text
    assert "&lt;script&gt;" in detail.text

    listing = bot.handle("prs", channel_id="C1", user_id="U1")
    assert "<!channel>" not in listing.text
    assert "&lt;!channel&gt;" in listing.text

    issues = bot.handle("issues", channel_id="C1", user_id="U1")
    assert "<b>" not in issues.text
    assert "<@U1>" not in issues.text
    assert "&lt;b&gt;" in issues.text
    assert "&lt;@U1&gt;" in issues.text
