"""Opt-in live tests for the Slack bot.

Requires MARKETS_E2E=1. The Slack status test also needs the local config file
and keyring tokens. The OpenCode tests need the local OpenCode service. The
cleanup test uses real git worktrees and SQLite in a temporary directory.
"""

from __future__ import annotations

import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from slack_sdk import WebClient

from clients.slack_bot.commands import CommandHandler
from clients.slack_bot.config import BotConfig, load_config
from clients.slack_bot.github import GitHubClient
from clients.slack_bot.harness import HarnessRequest
from clients.slack_bot.job_runner import JobRunner
from clients.slack_bot.job_store import JobStore
from clients.slack_bot.opencode import OpenCodeHarness, discover_opencode_service
from clients.slack_bot.secrets import load_tokens
from clients.slack_bot.worktree import WorktreeManager, branch_name
from tests.clients.slack_bot.fakes import FakeGitHub, FakeHarness, FakeMessenger
from tests.e2e_gate import LIVE

pytestmark = LIVE


def _run_git(path: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=path,
        capture_output=True,
        text=True,
        check=True,
    )


def _branch_exists(path: Path, branch: str) -> bool:
    result = subprocess.run(
        ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
        cwd=path,
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def _make_repo(tmp_path: Path) -> Path:
    remote = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--bare", str(remote)],
        capture_output=True,
        text=True,
        check=True,
    )
    repo = tmp_path / "repo"
    subprocess.run(
        ["git", "init", "-b", "develop", str(repo)],
        capture_output=True,
        text=True,
        check=True,
    )
    _run_git(repo, "config", "user.email", "test@example.com")
    _run_git(repo, "config", "user.name", "Test")
    (repo / "README.md").write_text("hello\n")
    _run_git(repo, "add", "README.md")
    _run_git(repo, "commit", "-m", "initial")
    _run_git(repo, "remote", "add", "origin", str(remote))
    _run_git(repo, "push", "-u", "origin", "develop")
    return repo


def test_live_status_round_trip() -> None:
    try:
        config = load_config()
        tokens = load_tokens()
    except Exception as exc:
        pytest.skip(f"live prerequisites missing: {exc}")

    bot = WebClient(token=tokens.slack_bot_token)
    auth = bot.auth_test()
    assert auth["ok"]

    response = httpx.post(
        "https://slack.com/api/apps.connections.open",
        headers={"Authorization": f"Bearer {tokens.slack_app_token}"},
        timeout=10.0,
    )
    assert response.status_code == 200
    assert response.json().get("ok"), response.json().get("error")

    github = GitHubClient(config.repo, tokens.github_token)
    channel_id = sorted(config.channel_ids)[0]
    user_id = sorted(config.user_ids)[0]
    reply = CommandHandler(config, github).handle(
        "prs", channel_id=channel_id, user_id=user_id
    )
    assert reply.response_type == "in_channel"

    posted = bot.chat_postMessage(
        channel=channel_id,
        text=f"[live test] {reply.text}",
    )
    assert posted["ok"]
    try:
        assert posted["ts"]
    finally:
        deleted = bot.chat_delete(channel=channel_id, ts=posted["ts"])
        assert deleted["ok"]


def test_live_opencode_info_probe() -> None:
    try:
        service = discover_opencode_service()
    except Exception as exc:
        pytest.skip(f"local OpenCode service not available: {exc}")

    harness = OpenCodeHarness(
        base_url=service.url,
        password=service.password,
    )
    try:
        info = harness.info()
    finally:
        harness.close()

    assert info.version


def test_live_cleanup_round_trip(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=8)
    clock = [old]
    repo = _make_repo(tmp_path)
    worktrees = tmp_path / "worktrees"
    manager = WorktreeManager(repo_root=repo, worktrees_root=worktrees)
    db_path = tmp_path / "jobs.sqlite3"
    store = JobStore(db_path, now=lambda: clock[0])
    config = BotConfig(
        repo="foosmoo/markets",
        channel_ids=frozenset({"C1"}),
        user_ids=frozenset({"U1"}),
        state_db=db_path,
    )
    job = store.create_job(
        repo=config.repo,
        issue_number=88,
        requester_id="U1",
        channel_id="C1",
        branch=branch_name(88, "live cleanup smoke"),
    )
    path = manager.create(job_id=job.id, branch=job.branch, base_ref="develop")
    store.set_worktree(job.id, str(path))
    store.set_harness(job.id, adapter="fake", external_ref="ses_live_cleanup")
    store.mark_failed(job.id, "simulated failure")
    _run_git(repo, "push", "origin", job.branch)
    clock[0] = now
    github = FakeGitHub()
    harness = FakeHarness()
    runner = JobRunner(
        config,
        store,
        github,
        harness,
        FakeMessenger(),
        manager,
        now=lambda: clock[0],
    )
    handler = CommandHandler(config, github, jobs=runner, now=lambda: clock[0])

    assert path.exists()
    reply = handler.handle("cleanup", channel_id="C1", user_id="U1")

    assert reply.response_type == "ephemeral"
    assert f"Removed: #{job.id}" in reply.text
    assert not path.exists()
    assert path not in manager.list_worktrees()
    persisted = store.get_job(job.id)
    assert persisted.state == "failed"
    assert persisted.error == "simulated failure"
    assert not _branch_exists(repo, job.branch)
    assert _branch_exists(tmp_path / "origin.git", job.branch)
    assert [item.external_ref for item in harness.deleted] == ["ses_live_cleanup"]


def test_live_opencode_job_round_trip(tmp_path: Path) -> None:
    try:
        service = discover_opencode_service()
    except Exception as exc:
        pytest.skip(f"local OpenCode service not available: {exc}")

    repo = _make_repo(tmp_path)
    worktrees = tmp_path / "worktrees"
    manager = WorktreeManager(repo_root=repo, worktrees_root=worktrees)
    branch = branch_name(99, "live smoke")
    path = manager.create(job_id=99, branch=branch, base_ref="develop")
    harness = OpenCodeHarness(
        base_url=service.url,
        password=service.password,
    )
    try:
        handle = harness.start(
            HarnessRequest(
                job_id=99,
                repo="foosmoo/markets",
                issue_number=99,
                issue_title="Live smoke",
                prompt=(
                    "Do not modify any files. Wait for further instructions "
                    "without taking action."
                ),
                worktree=path,
            )
        )
        status = harness.status(handle)
        assert status.state in (
            "running",
            "waiting_input",
            "waiting_permission",
            "succeeded",
            "failed",
            "cancelled",
            "unknown",
        )
        harness.cancel(handle)
        deadline = time.monotonic() + 30
        final_state = harness.status(handle).state
        while (
            final_state not in ("cancelled", "succeeded", "failed", "unknown")
            and time.monotonic() < deadline
        ):
            time.sleep(1)
            final_state = harness.status(handle).state
        assert final_state in ("cancelled", "succeeded", "failed", "unknown")
    finally:
        manager.remove(path)

    assert not path.exists()
