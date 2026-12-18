from __future__ import annotations

from pathlib import Path

from clients.slack_bot.commands import CommandHandler
from clients.slack_bot.github import GitHubError
from tests.clients.slack_bot.job_helpers import (
    action_values,
    branch_for,
    confirm_build,
    default_pr_url,
    issue_env,
    make_issue,
    setup_env,
    submit_build,
)


def test_build_trigger_confirmation_prompt(tmp_path: Path) -> None:
    env = issue_env(tmp_path)
    handler = CommandHandler(env.config, env.github, jobs=env.runner, now=env.clock)

    reply = handler.handle("build 42", channel_id="C1", user_id="U1")

    assert reply.response_type == "ephemeral"
    assert "#42" in reply.text
    assert "Add Slack build trigger" in reply.text
    assert action_values(reply.blocks, "markets_confirm_build")
    assert action_values(reply.blocks, "markets_cancel_build")
    assert env.store.list_jobs() == []
    assert env.messenger.messages == []


def test_build_trigger_validation(tmp_path: Path) -> None:
    env = setup_env(
        tmp_path,
        issues={
            2: make_issue(2, state="closed"),
            3: make_issue(3, is_pull_request=True),
            4: make_issue(4, labels=("backlog",)),
        },
        pr_urls={},
    )
    handler = CommandHandler(env.config, env.github, jobs=env.runner, now=env.clock)

    for text in ["build", "build abc", "build #", "build 0"]:
        reply = handler.handle(text, channel_id="C1", user_id="U1")
        assert reply.response_type == "ephemeral"
        assert "usage" in reply.text.lower()

    env.github.issue_errors[5] = GitHubError.not_found("Issue #5 not found.")
    for number in (2, 3, 4, 5):
        reply = env.runner.request_build(number, channel_id="C1", user_id="U1")
        assert reply.response_type == "ephemeral"
        assert reply.text
        assert not action_values(reply.blocks, "markets_confirm_build")

    assert env.store.list_jobs() == []


def test_confirmation_authorization_expiry_and_cancel(tmp_path: Path) -> None:
    env = issue_env(tmp_path)
    confirmation_id = submit_build(env)

    other = env.runner.confirm_build(confirmation_id, channel_id="C1", user_id="U2")
    assert other.response_type == "ephemeral"
    assert "requester" in other.text.lower()
    assert env.store.list_jobs() == []

    cancelled = env.runner.cancel_build_confirmation(
        confirmation_id, channel_id="C1", user_id="U1"
    )
    assert cancelled.response_type == "ephemeral"
    after_cancel = env.runner.confirm_build(
        confirmation_id, channel_id="C1", user_id="U1"
    )
    assert after_cancel.response_type == "ephemeral"
    assert env.store.list_jobs() == []

    expired_id = submit_build(env)
    env.clock.advance(minutes=10, seconds=1)
    expired = env.runner.confirm_build(expired_id, channel_id="C1", user_id="U1")
    assert expired.response_type == "ephemeral"
    assert "expired" in expired.text.lower()
    assert env.store.list_jobs() == []

    fresh_id = submit_build(env)
    confirmed = env.runner.confirm_build(fresh_id, channel_id="C1", user_id="U1")
    assert confirmed.response_type == "ephemeral"
    job = env.store.get_job(1)
    assert job.state == "queued"
    assert job.thread_ts is not None
    root = env.messenger.messages[0]
    assert root["channel_id"] == "C1"
    assert root["thread_ts"] is None
    assert root["ts"] == job.thread_ts
    assert "Job #1" in root["text"]
    assert "#42" in root["text"]


def test_fifo_queue_accepts_while_active(tmp_path: Path) -> None:
    issue_a = make_issue(42)
    issue_b = make_issue(43, title="Second feature")
    env = setup_env(
        tmp_path,
        issues={42: issue_a, 43: issue_b},
        pr_urls={
            branch_for(issue_a): default_pr_url(42),
            branch_for(issue_b): default_pr_url(43),
        },
    )

    confirm_build(env, 42)
    env.runner.tick()
    first = env.store.get_job(1)
    assert first.state == "running"

    confirm_build(env, 43)
    second = env.store.get_job(2)
    assert second.state == "queued"

    env.runner.tick()
    assert env.store.get_job(1).state == "running"
    assert env.store.get_job(2).state == "queued"

    env.harness.status_result = env.harness.status_result.__class__(state="succeeded")
    env.runner.tick()
    assert env.store.get_job(1).state == "succeeded"
    assert env.store.get_job(2).state == "queued"

    env.runner.tick()
    assert env.store.get_job(2).state == "running"
    assert [entry[0] for entry in env.worktree.created] == [1, 2]
    assert [entry.job_id for entry in env.harness.started] == [1, 2]
