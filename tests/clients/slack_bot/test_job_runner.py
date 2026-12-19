from __future__ import annotations

import json
import logging
from pathlib import Path

from clients.slack_bot.commands import CommandHandler
from clients.slack_bot.harness import (
    HarnessNotFound,
    HarnessStatus,
    PendingForm,
    PendingPermission,
)
from clients.slack_bot.job_runner import JobRunner
from clients.slack_bot.job_store import JobStore
from tests.clients.slack_bot.fakes import FakeHarness, FakeMessenger
from tests.clients.slack_bot.job_helpers import (
    action_values,
    branch_for,
    confirm_build,
    default_pr_url,
    issue_env,
    make_issue,
    setup_env,
    start_job,
)


def test_job_success_to_pr_and_cleanup(tmp_path: Path) -> None:
    issue = make_issue(42)
    env = issue_env(tmp_path, issue)

    job = start_job(env)

    assert job.state == "running"
    assert job.worktree_path is not None
    assert env.worktree.created == [(1, branch_for(issue), "develop")]
    assert len(env.harness.started) == 1
    assert env.harness.started[0].job_id == 1
    assert env.harness.started[0].issue_number == 42
    texts = [message["text"] for message in env.messenger.messages]
    assert any("Job #1" in text and "queued" in text.lower() for text in texts)
    assert any("started" in text.lower() for text in texts)
    assert any("Harness running" in text for text in texts)

    env.harness.status_result = HarnessStatus(state="succeeded")
    env.runner.tick()

    done = env.store.get_job(1)
    assert done.state == "succeeded"
    assert done.pr_url == default_pr_url(42)
    assert env.worktree.removed == [Path(job.worktree_path)]
    updates = [
        message
        for message in env.messenger.messages
        if message["thread_ts"] == job.thread_ts
    ]
    assert any(default_pr_url(42) in message["text"] for message in updates)


def test_job_harness_failure(tmp_path: Path) -> None:
    env = issue_env(tmp_path)
    job = start_job(env)
    env.harness.status_result = HarnessStatus(state="failed", message="tests failed")

    env.runner.tick()

    failed = env.store.get_job(1)
    assert failed.state == "failed"
    assert "tests failed" in failed.error
    assert env.worktree.removed == []
    updates = [
        message
        for message in env.messenger.messages
        if message["thread_ts"] == job.thread_ts
    ]
    assert any(
        "failed" in message["text"].lower() and "tests failed" in message["text"]
        for message in updates
    )


def test_job_timeout_cancels_and_fails(tmp_path: Path) -> None:
    env = issue_env(tmp_path)
    job = start_job(env)
    env.clock.advance(minutes=31)

    env.runner.tick()

    failed = env.store.get_job(1)
    assert failed.state == "failed"
    assert "timed out" in failed.error.lower()
    assert env.harness.cancelled == [env.harness.handles[0]]
    assert env.worktree.removed == []
    updates = [
        message
        for message in env.messenger.messages
        if message["thread_ts"] == job.thread_ts
    ]
    assert any("timed out" in message["text"].lower() for message in updates)


def test_job_cancel_command(tmp_path: Path) -> None:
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
    confirm_build(env, 43)
    queued = env.store.get_job(2)

    queued_cancel = env.runner.cancel_job(2, channel_id="C1", user_id="U1")
    assert queued_cancel.response_type == "ephemeral"
    assert env.store.get_job(2).state == "cancelled"
    assert env.harness.cancelled == []
    assert any(
        "cancelled" in message["text"].lower()
        for message in env.messenger.messages
        if message["thread_ts"] == queued.thread_ts
    )

    env.runner.tick()
    running_job = env.store.get_job(1)
    assert running_job.state == "running"
    running_cancel = env.runner.cancel_job(1, channel_id="C1", user_id="U1")
    assert running_cancel.response_type == "ephemeral"
    assert env.store.get_job(1).state == "cancelled"
    assert env.harness.cancelled == [env.harness.handles[0]]
    assert env.worktree.removed == []
    assert any(
        "cancelled" in message["text"].lower()
        for message in env.messenger.messages
        if message["thread_ts"] == running_job.thread_ts
    )

    missing = env.runner.cancel_job(999, channel_id="C1", user_id="U1")
    assert missing.response_type == "ephemeral"
    assert "not found" in missing.text.lower()
    finished = env.runner.cancel_job(1, channel_id="C1", user_id="U1")
    assert finished.response_type == "ephemeral"
    assert "cancelled" in finished.text.lower()


def test_job_missing_pr_fails(tmp_path: Path) -> None:
    env = setup_env(
        tmp_path,
        issues={42: make_issue(42)},
        pr_urls={branch_for(make_issue(42)): None},
    )
    job = start_job(env)
    env.harness.status_result = HarnessStatus(state="succeeded")

    env.runner.tick()

    failed = env.store.get_job(1)
    assert failed.state == "failed"
    assert "pull request" in failed.error.lower()
    assert env.worktree.removed == []
    updates = [
        message
        for message in env.messenger.messages
        if message["thread_ts"] == job.thread_ts
    ]
    assert any("failed" in message["text"].lower() for message in updates)


def _restarted_runner(env, status: HarnessStatus, *, pr_url: str | None = None):
    if pr_url is not None:
        env.github.open_pr_by_branch[branch_for(make_issue(42))] = pr_url
    store = JobStore(env.config.state_db, now=env.clock)
    harness = FakeHarness(status_result=status)
    harness.handles = list(env.harness.handles)
    messenger = FakeMessenger()
    runner = JobRunner(
        env.config,
        store,
        env.github,
        harness,
        messenger,
        env.worktree,
        now=env.clock,
    )
    return runner, store, harness, messenger


def test_job_restart_recovery(tmp_path: Path) -> None:
    env = issue_env(tmp_path / "running")
    job = start_job(env)
    runner, store, harness, messenger = _restarted_runner(
        env, HarnessStatus(state="running")
    )

    runner.recover()

    assert store.get_active_job().id == job.id
    assert store.get_job(job.id).state == "running"
    assert any(
        "reattached" in message["text"].lower() for message in messenger.messages
    )

    env_done = issue_env(tmp_path / "done")
    done_job = start_job(env_done)
    runner, store, harness, messenger = _restarted_runner(
        env_done,
        HarnessStatus(state="succeeded"),
        pr_url=default_pr_url(42),
    )
    runner.recover()
    done = store.get_job(done_job.id)
    assert done.state == "succeeded"
    assert done.pr_url == default_pr_url(42)
    assert any(default_pr_url(42) in message["text"] for message in messenger.messages)

    env_lost = issue_env(tmp_path / "lost")
    lost_job = start_job(env_lost)
    runner, store, harness, messenger = _restarted_runner(
        env_lost, HarnessStatus(state="unknown")
    )
    runner.recover()
    lost = store.get_job(lost_job.id)
    assert lost.state == "orphaned"
    assert "missing" in lost.error.lower() or "orphan" in lost.error.lower()
    assert any("orphaned" in message["text"].lower() for message in messenger.messages)


def test_job_restart_recovery_missing_session_and_queue(tmp_path: Path) -> None:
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
    confirm_build(env, 43)
    assert env.store.get_next_queued().id == 2

    store = JobStore(env.config.state_db, now=env.clock)
    harness = FakeHarness()
    harness.status_error = HarnessNotFound("session missing")
    messenger = FakeMessenger()
    runner = JobRunner(
        env.config,
        store,
        env.github,
        harness,
        messenger,
        env.worktree,
        now=env.clock,
    )
    runner.recover()

    assert store.get_job(1).state == "orphaned"
    assert store.get_next_queued().id == 2
    assert store.get_job(2).state == "queued"
    assert any("orphaned" in message["text"].lower() for message in messenger.messages)


def test_build_prompt_contains_issue_and_guardrails(tmp_path: Path) -> None:
    issue = make_issue(
        42,
        title="Add a feature",
        body="Scope: add it.\nAcceptance criteria:\n- tests pass",
        labels=("ready", "feature"),
    )
    env = issue_env(tmp_path, issue)

    start_job(env, 42)

    prompt = env.harness.started[0].prompt
    assert "Add a feature" in prompt
    assert "Scope: add it." in prompt
    assert "tests pass" in prompt
    assert "ready" in prompt
    assert "feature" in prompt
    assert ".agents/skills/build-feature" in prompt
    assert "form" in prompt.lower()
    assert "question" in prompt.lower()
    assert "develop" in prompt
    assert "never merge" in prompt.lower() or "do not merge" in prompt.lower()


def test_job_status_commands(tmp_path: Path) -> None:
    env = issue_env(tmp_path)
    handler = CommandHandler(env.config, env.github, jobs=env.runner, now=env.clock)
    confirm_build(env, 42)
    env.runner.tick()
    running = env.store.get_job(1)

    listing = handler.handle("job", channel_id="C1", user_id="U1")
    assert listing.response_type == "in_channel"
    assert "Job #1" in listing.text
    assert "running" in listing.text
    assert running.branch in listing.text

    detail = handler.handle("job 1", channel_id="C1", user_id="U1")
    assert detail.response_type == "in_channel"
    assert "Job #1" in detail.text
    assert "#42" in detail.text
    assert running.branch in detail.text
    assert "running" in detail.text

    missing = handler.handle("job 999", channel_id="C1", user_id="U1")
    assert missing.response_type == "ephemeral"
    assert "not found" in missing.text.lower()

    refused = handler.handle("job 1", channel_id="C1", user_id="U2")
    assert refused.response_type == "ephemeral"
    assert "not authorized" in refused.text.lower()


def test_question_bridge_round_trip(tmp_path: Path) -> None:
    env = issue_env(tmp_path)
    job = start_job(env)
    form = PendingForm(
        id="form_1",
        title="Need scope",
        fields=(
            {
                "key": "scope",
                "type": "string",
                "title": "What is the scope?",
                "required": True,
            },
            {
                "key": "days",
                "type": "integer",
                "title": "How many days?",
                "required": True,
            },
        ),
    )
    env.harness.status_result = HarnessStatus(state="waiting_input", form=form)

    env.runner.tick()

    waiting = env.store.get_job(job.id)
    assert waiting.state == "waiting_input"
    assert any(
        "Need scope" in message["text"] and "What is the scope?" in message["text"]
        for message in env.messenger.messages
        if message["thread_ts"] == waiting.thread_ts
    )

    env.runner.handle_thread_reply("C1", waiting.thread_ts, "U2", "wrong user")
    assert env.harness.form_answers == []
    assert env.store.get_job(job.id).state == "waiting_input"

    env.runner.handle_thread_reply("C1", waiting.thread_ts, "U1", "   ")
    assert env.harness.form_answers == []
    assert any(
        "invalid" in message["text"].lower()
        for message in env.messenger.messages
        if message["thread_ts"] == waiting.thread_ts
    )

    env.runner.handle_thread_reply("C1", waiting.thread_ts, "U1", "Build the feature")
    assert env.harness.form_answers == []
    assert any(
        "How many days?" in message["text"]
        for message in env.messenger.messages
        if message["thread_ts"] == waiting.thread_ts
    )

    env.runner.handle_thread_reply("C1", waiting.thread_ts, "U1", "soon")
    assert env.harness.form_answers == []

    env.runner.handle_thread_reply("C1", waiting.thread_ts, "U1", "3")
    assert len(env.harness.form_answers) == 1
    handle, form_id, answer = env.harness.form_answers[0]
    assert handle.external_ref == "ref-1"
    assert form_id == "form_1"
    assert answer == {"scope": "Build the feature", "days": 3}
    assert env.store.get_job(job.id).state == "running"


def test_permission_bridge_round_trip(tmp_path: Path) -> None:
    env = issue_env(tmp_path)
    job = start_job(env)
    permission = PendingPermission(
        id="perm_1",
        action="bash",
        resources=("rm -rf build",),
    )
    env.harness.status_result = HarnessStatus(
        state="waiting_permission", permission=permission
    )

    env.runner.tick()

    waiting = env.store.get_job(job.id)
    assert waiting.state == "waiting_permission"
    prompt = next(
        message
        for message in env.messenger.messages
        if message["thread_ts"] == waiting.thread_ts and message["blocks"]
    )
    values = action_values(prompt["blocks"], "markets_permission_decision")
    assert len(values) == 3
    decisions = {json.loads(value)["decision"] for value in values}
    assert decisions == {"once", "always", "reject"}

    env.runner.handle_action(
        "markets_permission_decision",
        values[0],
        channel_id="C1",
        user_id="U2",
    )
    assert env.harness.permission_replies == []

    decision_value = next(
        value for value in values if json.loads(value)["decision"] == "once"
    )
    reply = env.runner.handle_action(
        "markets_permission_decision",
        decision_value,
        channel_id="C1",
        user_id="U1",
    )
    assert reply.response_type == "ephemeral"
    assert env.harness.permission_replies == [
        (env.harness.handles[0], "perm_1", "once")
    ]
    assert env.store.get_job(job.id).state == "running"


def test_heartbeat_updates(tmp_path: Path) -> None:
    env = issue_env(tmp_path)
    job = start_job(env)
    initial = len(env.messenger.messages)

    env.clock.advance(minutes=5)
    env.runner.tick()
    assert len(env.messenger.messages) == initial

    env.clock.advance(minutes=5)
    env.runner.tick()
    assert len(env.messenger.messages) == initial + 1
    heartbeat = env.messenger.messages[-1]
    assert heartbeat["thread_ts"] == job.thread_ts
    assert "still" in heartbeat["text"].lower()

    env.clock.advance(minutes=10)
    env.runner.tick()
    assert len(env.messenger.messages) == initial + 2

    env.harness.status_result = HarnessStatus(state="succeeded")
    env.runner.tick()
    after_finish = len(env.messenger.messages)
    env.clock.advance(minutes=20)
    env.runner.tick()
    assert len(env.messenger.messages) == after_finish


def test_job_progress_logs(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="clients.slack_bot")
    env = issue_env(tmp_path)

    job = start_job(env)
    assert job.state == "running"
    env.harness.status_result = HarnessStatus(state="succeeded")
    env.runner.tick()

    messages = [record.getMessage() for record in caplog.records]
    assert any("Queued job #1" in message for message in messages)
    assert any("Starting job #1" in message for message in messages)
    assert any("worktree ready" in message for message in messages)
    assert any("harness running" in message for message in messages)
    assert any("Job #1 succeeded" in message for message in messages)


def test_job_output_redacts_secrets_and_escapes_slack(tmp_path: Path) -> None:
    issue = make_issue(
        42,
        title="Ship <!channel> & <@U1>",
        body="Body with <script>",
    )
    env = issue_env(tmp_path, issue)

    prompt_reply = env.runner.request_build(42, channel_id="C1", user_id="U1")
    assert "<!channel>" not in prompt_reply.text
    assert "&lt;!channel&gt;" in prompt_reply.text
    assert "&amp;" in prompt_reply.text

    job = start_job(env, 42)
    messages = env.messenger.messages
    assert all("<!channel>" not in message["text"] for message in messages)
    assert any("&lt;!channel&gt;" in message["text"] for message in messages)

    form = PendingForm(
        id="form_1",
        title="Question <!channel> & <@U1>",
        fields=(
            {
                "key": "scope",
                "type": "string",
                "title": "Scope <@U1>?",
                "required": True,
            },
        ),
    )
    env.harness.status_result = HarnessStatus(state="waiting_input", form=form)
    env.runner.tick()
    question = next(
        message
        for message in env.messenger.messages
        if message["thread_ts"] == job.thread_ts and "Question" in message["text"]
    )
    assert "<!channel>" not in question["text"]
    assert "<@U1>" not in question["text"]
    assert "&lt;!channel&gt;" in question["text"]
    assert "&lt;@U1&gt;" in question["text"]

    env.harness.status_result = HarnessStatus(state="failed", message="<@U1> & boom")
    env.runner.tick()
    failure = env.messenger.messages[-1]
    assert "<@U1>" not in failure["text"]
    assert "&lt;@U1&gt;" in failure["text"]
