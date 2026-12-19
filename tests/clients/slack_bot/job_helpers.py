"""Helpers shared by the Phase 2 job runner tests."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from clients.slack_bot.config import BotConfig
from clients.slack_bot.github import Issue
from clients.slack_bot.job_store import JobStore
from clients.slack_bot.job_runner import JobRunner
from clients.slack_bot.worktree import branch_name
from tests.clients.slack_bot.fakes import (
    Clock,
    FakeGitHub,
    FakeHarness,
    FakeMessenger,
    FakeWorktree,
)

NOW = datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc)


def make_issue(
    number: int = 42,
    *,
    title: str = "Add Slack build trigger",
    body: str = (
        "Scope: add /markets build <issue>.\n\n"
        "Acceptance criteria:\n- Jobs run in a worktree.\n- A PR targets develop."
    ),
    state: str = "open",
    labels: tuple[str, ...] = ("ready",),
    is_pull_request: bool = False,
) -> Issue:
    return Issue(
        number=number,
        title=title,
        html_url=f"https://github.com/foosmoo/markets/issues/{number}",
        labels=labels,
        assignees=("foosmoo",),
        created_at=datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc),
        body=body,
        is_pull_request=is_pull_request,
        state=state,
    )


def make_config(
    tmp_path: Path,
    *,
    job_timeout_minutes: int = 30,
    heartbeat_minutes: int = 10,
) -> BotConfig:
    return BotConfig(
        repo="foosmoo/markets",
        channel_ids=frozenset({"C1"}),
        user_ids=frozenset({"U1"}),
        config_path=None,
        job_timeout_minutes=job_timeout_minutes,
        heartbeat_minutes=heartbeat_minutes,
        state_db=tmp_path / "jobs.sqlite3",
    )


def setup_env(
    tmp_path: Path,
    *,
    issues: dict[int, Issue] | None = None,
    pr_urls: dict[str, str | None] | None = None,
    timeout: int = 30,
    heartbeat: int = 10,
):
    config = make_config(
        tmp_path, job_timeout_minutes=timeout, heartbeat_minutes=heartbeat
    )
    clock = Clock(NOW)
    store = JobStore(config.state_db, now=clock)
    github = FakeGitHub(
        issue_details=issues if issues is not None else {42: make_issue(42)},
        open_pr_by_branch=pr_urls if pr_urls is not None else {},
    )
    harness = FakeHarness()
    messenger = FakeMessenger()
    worktree = FakeWorktree(root=tmp_path / "worktrees")
    runner = JobRunner(
        config,
        store,
        github,
        harness,
        messenger,
        worktree,
        now=clock,
    )
    return SimpleNamespace(
        config=config,
        store=store,
        github=github,
        harness=harness,
        messenger=messenger,
        worktree=worktree,
        clock=clock,
        runner=runner,
    )


def action_values(
    blocks: tuple[dict[str, Any], ...] | list[dict[str, Any]] | None,
    action_id: str,
) -> list[str]:
    found: list[str] = []
    for block in blocks or ():
        for element in block.get("elements", ()):
            if element.get("action_id") == action_id:
                found.append(str(element.get("value", "")))
    return found


def first_action_value(
    blocks: tuple[dict[str, Any], ...] | list[dict[str, Any]] | None,
    action_id: str,
) -> str:
    values = action_values(blocks, action_id)
    assert values, f"action {action_id} not found"
    return values[0]


def submit_build(
    env,
    issue_number: int = 42,
    *,
    channel_id: str = "C1",
    user_id: str = "U1",
) -> str:
    reply = env.runner.request_build(
        issue_number, channel_id=channel_id, user_id=user_id
    )
    assert reply.response_type == "ephemeral"
    return first_action_value(reply.blocks, "markets_confirm_build")


def confirm_build(
    env,
    issue_number: int = 42,
    *,
    channel_id: str = "C1",
    user_id: str = "U1",
):
    confirmation_id = submit_build(
        env, issue_number, channel_id=channel_id, user_id=user_id
    )
    return env.runner.confirm_build(
        confirmation_id, channel_id=channel_id, user_id=user_id
    )


def start_job(
    env,
    issue_number: int = 42,
    *,
    channel_id: str = "C1",
    user_id: str = "U1",
):
    confirm_build(env, issue_number, channel_id=channel_id, user_id=user_id)
    env.runner.tick()
    active = env.store.get_active_job()
    assert active is not None
    return active


def default_pr_url(issue_number: int = 42) -> str:
    return f"https://github.com/foosmoo/markets/pull/{issue_number + 100}"


def branch_for(issue: Issue) -> str:
    return branch_name(issue.number, issue.title)


def issue_env(tmp_path: Path, issue: Issue | None = None, **kwargs):
    issue = issue or make_issue(42)
    env = setup_env(
        tmp_path,
        issues={issue.number: issue},
        pr_urls={branch_for(issue): default_pr_url(issue.number)},
        **kwargs,
    )
    return env
