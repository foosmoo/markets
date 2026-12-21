from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from clients.slack_bot.commands import CommandHandler
from clients.slack_bot.config import BotConfig
from clients.slack_bot.github import GitHubError
from clients.slack_bot.issue_intake import (
    ACTION_ISSUE_CANCEL,
    ACTION_ISSUE_CONFIRM,
    IssueIntakeService,
)
from clients.slack_bot.issue_store import IssueStore
from clients.slack_bot.messaging import SlackError
from tests.clients.slack_bot.fakes import (
    Clock,
    FakeGitHub,
    FakeMessenger,
)
from tests.clients.slack_bot.job_helpers import first_action_value

NOW = datetime(2026, 12, 21, 10, 30, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[3]


def make_config(*, user_ids=("U1",), channel_ids=("C1",)) -> BotConfig:
    return BotConfig(
        repo="foosmoo/markets",
        channel_ids=frozenset(channel_ids),
        user_ids=frozenset(user_ids),
    )


def make_env(tmp_path: Path, *, user_ids=("U1",), channel_ids=("C1",)):
    config = make_config(user_ids=user_ids, channel_ids=channel_ids)
    clock = Clock(NOW)
    store = IssueStore(tmp_path / "state.sqlite3", now=clock)
    github = FakeGitHub()
    messenger = FakeMessenger()
    service = IssueIntakeService(
        config,
        store,
        github,
        messenger,
        now=clock,
    )
    handler = CommandHandler(
        config,
        github,
        issue_intake=service,
        now=clock,
    )
    return {
        "config": config,
        "clock": clock,
        "store": store,
        "github": github,
        "messenger": messenger,
        "service": service,
        "handler": handler,
    }


def create_confirmation(
    env,
    payload: str = "Clean up old worktrees",
    *,
    channel_id: str = "C1",
    user_id: str = "U1",
    trigger_id: str = "",
):
    reply = env["handler"].handle(
        f"new-issue {payload}",
        channel_id=channel_id,
        user_id=user_id,
        trigger_id=trigger_id,
    )
    return reply


def test_new_issue_confirmation_has_no_side_effects(tmp_path: Path) -> None:
    env = make_env(tmp_path)

    reply = create_confirmation(env, "Clean up old worktrees", trigger_id="T1")

    assert reply.response_type == "ephemeral"
    assert "Clean up old worktrees" in reply.text
    request_id = first_action_value(reply.blocks, ACTION_ISSUE_CONFIRM)
    first_action_value(reply.blocks, ACTION_ISSUE_CANCEL)
    request = env["store"].get(request_id)
    assert request is not None
    assert request.state == "pending"
    assert request.title == "Clean up old worktrees"
    assert request.body == ""
    assert request.source_key == "T1"
    assert [call for call in env["github"].calls if call[0] == "create_issue"] == []
    assert env["messenger"].messages == []


def test_new_issue_confirmed_creates_issue_and_mapping(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    reply = create_confirmation(
        env,
        "Clean up old worktrees | Remove expired failed worktrees after 7 days.",
        trigger_id="T1",
    )
    request_id = first_action_value(reply.blocks, ACTION_ISSUE_CONFIRM)

    confirmed = env["service"].handle_action(
        ACTION_ISSUE_CONFIRM,
        request_id,
        channel_id="C1",
        user_id="U1",
    )

    assert confirmed.response_type == "ephemeral"
    issue = env["github"].issues[0]
    assert issue.number == 100
    assert issue.title == "Clean up old worktrees"
    assert issue.body.startswith("Remove expired failed worktrees after 7 days.")
    assert "Slack thread: https://slack.test/archives/C1/p17000001" in issue.body
    assert f"<!-- markets-bot-slack: {request_id} -->" in issue.body
    assert issue.html_url in confirmed.text
    assert env["messenger"].messages == [
        {
            "channel_id": "C1",
            "text": "Creating issue: Clean up old worktrees",
            "thread_ts": None,
            "blocks": None,
            "ts": "1700.0001",
        }
    ]
    assert env["messenger"].updates == [
        {
            "channel_id": "C1",
            "ts": "1700.0001",
            "text": f"Issue #{issue.number} created: {issue.html_url}",
            "blocks": None,
        }
    ]
    link = env["store"].get_link("foosmoo/markets", issue.number)
    assert link is not None
    assert link.channel_id == "C1"
    assert link.thread_ts == "1700.0001"
    assert link.request_id == request_id
    request = env["store"].get(request_id)
    assert request is not None
    assert request.state == "done"
    assert request.issue_number == issue.number
    assert request.issue_url == issue.html_url
    assert request.anchor_ts == "1700.0001"
    assert request.anchor_permalink == "https://slack.test/archives/C1/p17000001"


def test_new_issue_body_parsing_and_validation(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    title_only = create_confirmation(env, "Title only", trigger_id="T1")
    title_only_id = first_action_value(title_only.blocks, ACTION_ISSUE_CONFIRM)
    env["service"].handle_action(
        ACTION_ISSUE_CONFIRM, title_only_id, channel_id="C1", user_id="U1"
    )
    body_only = env["github"].issues[0].body
    assert body_only.startswith("Slack thread:")
    assert "Title only" not in body_only

    with_body = create_confirmation(env, "Title | part one | part two", trigger_id="T2")
    with_body_id = first_action_value(with_body.blocks, ACTION_ISSUE_CONFIRM)
    env["service"].handle_action(
        ACTION_ISSUE_CONFIRM, with_body_id, channel_id="C1", user_id="U1"
    )
    assert (
        env["github"].issues[1].body.startswith("part one | part two\n\nSlack thread:")
    )

    for payload in ("", "   ", "| body", "a" * 257, f"Title | {'b' * 65001}"):
        reply = create_confirmation(env, payload)
        assert reply.response_type == "ephemeral"
        assert "usage" in reply.text.lower()
        assert reply.blocks == ()

    assert len(env["store"].list_requests()) == 2
    assert len(env["github"].issues) == 2


def test_new_issue_retries_are_idempotent(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    first = create_confirmation(env, "Retry safety", trigger_id="T1")
    request_id = first_action_value(first.blocks, ACTION_ISSUE_CONFIRM)
    second = create_confirmation(env, "Retry safety", trigger_id="T1")
    assert first_action_value(second.blocks, ACTION_ISSUE_CONFIRM) == request_id
    assert len(env["store"].list_requests()) == 1

    confirmed = env["service"].handle_action(
        ACTION_ISSUE_CONFIRM, request_id, channel_id="C1", user_id="U1"
    )
    again = env["service"].handle_action(
        ACTION_ISSUE_CONFIRM, request_id, channel_id="C1", user_id="U1"
    )
    assert confirmed.text.endswith(env["github"].issues[0].html_url)
    assert "already" in again.text.lower()
    assert env["github"].issues[0].html_url in again.text
    assert len([call for call in env["github"].calls if call[0] == "create_issue"]) == 1
    assert len(env["messenger"].messages) == 1
    assert len(env["messenger"].updates) == 1

    retry_env = make_env(tmp_path / "timeout")
    retry_env["github"].create_issue_save_then_error = GitHubError(
        "GitHub unavailable (timed out)."
    )
    reply = create_confirmation(retry_env, "Timeout recovery", trigger_id="T9")
    retry_id = first_action_value(reply.blocks, ACTION_ISSUE_CONFIRM)
    failed = retry_env["service"].handle_action(
        ACTION_ISSUE_CONFIRM, retry_id, channel_id="C1", user_id="U1"
    )
    assert "timed out" in failed.text.lower()
    request = retry_env["store"].get(retry_id)
    assert request is not None
    assert request.state == "failed"
    retry_env["github"].create_issue_save_then_error = None

    recovered = retry_env["service"].handle_action(
        ACTION_ISSUE_CONFIRM, retry_id, channel_id="C1", user_id="U1"
    )
    assert retry_env["github"].issues[0].html_url in recovered.text
    assert len(retry_env["github"].issues) == 1
    assert (
        len([call for call in retry_env["github"].calls if call[0] == "create_issue"])
        == 1
    )
    assert any(call[0] == "find_issue_by_marker" for call in retry_env["github"].calls)


@pytest.mark.parametrize(
    "error",
    [
        GitHubError("GitHub authentication failed."),
        GitHubError("GitHub access denied."),
        GitHubError("GitHub rate limit reached. Try again later."),
        GitHubError("GitHub request failed (HTTP 422)."),
        GitHubError("GitHub unavailable (timed out)."),
    ],
)
def test_new_issue_github_failures_are_safe(tmp_path: Path, error) -> None:
    env = make_env(tmp_path)
    env["github"].create_issue_error = error
    reply = create_confirmation(env, "Failure test", trigger_id="T1")
    request_id = first_action_value(reply.blocks, ACTION_ISSUE_CONFIRM)

    failed = env["service"].handle_action(
        ACTION_ISSUE_CONFIRM, request_id, channel_id="C1", user_id="U1"
    )

    assert failed.response_type == "ephemeral"
    assert str(error) in failed.text
    assert "Traceback" not in failed.text
    request = env["store"].get(request_id)
    assert request is not None
    assert request.state == "failed"
    assert request.issue_number is None
    assert env["store"].get_link("foosmoo/markets", 100) is None

    env["github"].create_issue_error = None
    retried = env["service"].handle_action(
        ACTION_ISSUE_CONFIRM, request_id, channel_id="C1", user_id="U1"
    )
    assert env["github"].issues[0].html_url in retried.text


def test_new_issue_slack_anchor_failures_are_safe(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    reply = create_confirmation(env, "Slack down", trigger_id="T1")
    request_id = first_action_value(reply.blocks, ACTION_ISSUE_CONFIRM)
    env["messenger"].post_error = SlackError("Slack message failed")

    failed = env["service"].handle_action(
        ACTION_ISSUE_CONFIRM, request_id, channel_id="C1", user_id="U1"
    )

    assert failed.response_type == "ephemeral"
    assert "slack" in failed.text.lower()
    assert env["github"].issues == []
    request = env["store"].get(request_id)
    assert request is not None
    assert request.state == "failed"


def test_new_issue_cancel_and_expiry(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    reply = create_confirmation(env, "Cancel me", trigger_id="T1")
    request_id = first_action_value(reply.blocks, ACTION_ISSUE_CONFIRM)
    cancelled = env["service"].handle_action(
        ACTION_ISSUE_CANCEL, request_id, channel_id="C1", user_id="U1"
    )
    assert "cancelled" in cancelled.text.lower()
    after_cancel = env["service"].handle_action(
        ACTION_ISSUE_CONFIRM, request_id, channel_id="C1", user_id="U1"
    )
    assert (
        "cancelled" in after_cancel.text.lower()
        or "expired" in after_cancel.text.lower()
    )
    assert env["github"].issues == []

    expiring = create_confirmation(env, "Expire me", trigger_id="T2")
    expiring_id = first_action_value(expiring.blocks, ACTION_ISSUE_CONFIRM)
    env["clock"].advance(minutes=10, seconds=1)
    expired = env["service"].handle_action(
        ACTION_ISSUE_CONFIRM, expiring_id, channel_id="C1", user_id="U1"
    )
    assert "expired" in expired.text.lower()
    assert env["github"].issues == []
    assert env["store"].get(expiring_id).state == "cancelled"


def test_issue_auth_refuses_before_writes(tmp_path: Path) -> None:
    env = make_env(tmp_path, user_ids=("U1", "U2"))
    refused = create_confirmation(
        env, "No access", channel_id="C2", user_id="U1", trigger_id="T1"
    )
    assert refused.response_type == "ephemeral"
    assert "not authorized" in refused.text.lower()
    assert env["store"].list_requests() == []
    assert env["github"].calls == []

    reply = create_confirmation(env, "Owner only", trigger_id="T2")
    request_id = first_action_value(reply.blocks, ACTION_ISSUE_CONFIRM)
    other_user = env["service"].handle_action(
        ACTION_ISSUE_CONFIRM, request_id, channel_id="C1", user_id="U2"
    )
    assert "requester" in other_user.text.lower()
    other_channel = env["service"].handle_action(
        ACTION_ISSUE_CONFIRM, request_id, channel_id="C2", user_id="U1"
    )
    assert other_channel.response_type == "ephemeral"
    assert env["github"].calls == []
    assert env["store"].get(request_id).state == "pending"

    env["config"] = make_config()
    outsider = IssueIntakeService(
        make_config(),
        env["store"],
        env["github"],
        env["messenger"],
        now=env["clock"],
    )
    denied = outsider.handle_action(
        ACTION_ISSUE_CONFIRM, request_id, channel_id="C1", user_id="U3"
    )
    assert "not authorized" in denied.text.lower()
    assert env["github"].calls == []


def test_issue_store_restart_reload(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    reply = create_confirmation(env, "Persist me", trigger_id="T1")
    request_id = first_action_value(reply.blocks, ACTION_ISSUE_CONFIRM)
    env["service"].handle_action(
        ACTION_ISSUE_CONFIRM, request_id, channel_id="C1", user_id="U1"
    )

    reloaded = IssueStore(tmp_path / "state.sqlite3")
    request = reloaded.get(request_id)
    assert request is not None
    assert request.state == "done"
    assert request.issue_number == 100
    link = reloaded.get_link("foosmoo/markets", 100)
    assert link is not None
    assert link.thread_ts == "1700.0001"


def test_issue_commands_documented() -> None:
    readme = (ROOT / "src" / "clients" / "slack_bot" / "README.md").read_text()
    runbook = (ROOT / "docs" / "runbooks" / "slack-bot.md").read_text()
    manifest = (
        ROOT / "docs" / "specs" / "common" / "slack-bot-app-manifest.yaml"
    ).read_text()

    assert "/markets new-issue" in readme
    assert "Issues" in readme and "write" in readme
    assert "Issues" in runbook and "read and write" in runbook
    assert "new-issue" in manifest
