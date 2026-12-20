from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from clients.slack_bot.commands import CommandHandler, Reply
from clients.slack_bot.health import HealthChecker, WorkerMonitor
from clients.slack_bot.harness import HarnessError
from clients.slack_bot.job_store import JobStore
from clients.slack_bot.secrets import (
    GITHUB_TOKEN,
    SLACK_APP_TOKEN,
    SLACK_BOT_TOKEN,
    credential_presence,
)
from tests.clients.slack_bot.fakes import FakeGitHub

NOW = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
ALL_PRESENT = {
    SLACK_BOT_TOKEN: True,
    SLACK_APP_TOKEN: True,
    GITHUB_TOKEN: True,
}


def make_store(tmp_path: Path) -> JobStore:
    store = JobStore(tmp_path / "jobs.sqlite3", now=lambda: NOW)
    active = store.create_job(
        repo="foosmoo/markets",
        issue_number=1,
        requester_id="U1",
        channel_id="C1",
        branch="feat/one",
    )
    store.start_job(active.id, timeout_minutes=30)
    store.create_job(
        repo="foosmoo/markets",
        issue_number=2,
        requester_id="U1",
        channel_id="C1",
        branch="feat/two",
    )
    return store


def make_monitor() -> WorkerMonitor:
    monitor = WorkerMonitor(now=lambda: NOW)
    monitor.started()
    return monitor


def test_health_reports_all_components_ok_ephemeral(config, tmp_path: Path) -> None:
    github = FakeGitHub()
    health = HealthChecker(
        config,
        make_store(tmp_path),
        opencode_probe=lambda: "2.6.6",
        worker=make_monitor(),
        credentials_probe=lambda: dict(ALL_PRESENT),
    )
    handler = CommandHandler(config, github, health=health)

    reply = handler.handle("health", channel_id="C1", user_id="U1")

    assert reply.response_type == "ephemeral"
    assert reply.blocks == ()
    assert "*Markets bot health: ok*" in reply.text
    assert "- Bot: ok (repo foosmoo/markets)" in reply.text
    assert "- Worker: ok (last tick 0s ago)" in reply.text
    assert "- Job store: ok (queued 1, active 1)" in reply.text
    assert "- OpenCode: ok (version 2.6.6)" in reply.text
    assert "- Credentials: ok (3 of 3 present)" in reply.text
    assert github.calls == []


def test_health_reports_degraded_dependencies(config, tmp_path: Path) -> None:
    clock = [NOW]
    monitor = WorkerMonitor(now=lambda: clock[0])
    monitor.started()
    clock[0] = NOW + timedelta(seconds=60)

    class FailingStore:
        def state_counts(self):
            raise sqlite3.OperationalError("database is locked")

    def failing_opencode() -> str:
        raise HarnessError("OpenCode unavailable (timed out).")

    health = HealthChecker(
        config,
        FailingStore(),
        opencode_probe=failing_opencode,
        worker=monitor,
        credentials_probe=lambda: {
            SLACK_BOT_TOKEN: True,
            SLACK_APP_TOKEN: True,
            GITHUB_TOKEN: False,
        },
    )

    reply = health.check()

    assert reply.response_type == "ephemeral"
    assert "*Markets bot health: degraded*" in reply.text
    assert "- Worker: unavailable (no tick for 60s)" in reply.text
    assert "- Job store: unavailable (OperationalError)" in reply.text
    assert "- OpenCode: unavailable (" in reply.text
    assert "timed out" in reply.text
    assert "- Credentials: unavailable (missing github-token)" in reply.text


def test_health_reports_worker_tick_failure(config, tmp_path: Path) -> None:
    monitor = WorkerMonitor(now=lambda: NOW)
    monitor.started()
    monitor.failure(RuntimeError("boom"))
    health = HealthChecker(
        config,
        make_store(tmp_path),
        opencode_probe=lambda: None,
        worker=monitor,
        credentials_probe=lambda: dict(ALL_PRESENT),
    )

    degraded = health.check()
    assert "*Markets bot health: degraded*" in degraded.text
    assert "- Worker: unavailable (last tick failed (RuntimeError))" in degraded.text

    monitor.tick()
    recovered = health.check()
    assert "*Markets bot health: ok*" in recovered.text
    assert "- Worker: ok (last tick 0s ago)" in recovered.text


def test_health_never_exposes_credentials(config, tmp_path: Path) -> None:
    credentials = tmp_path / "credentials"
    credentials.mkdir()
    secrets = {
        SLACK_BOT_TOKEN: "xoxb-super-secret",
        SLACK_APP_TOKEN: "xapp-super-secret",
        GITHUB_TOKEN: "github_pat_super_secret",
    }
    for name, value in secrets.items():
        (credentials / name).write_text(value + "\n")

    health = HealthChecker(
        config,
        make_store(tmp_path),
        opencode_probe=lambda: None,
        worker=make_monitor(),
        credentials_probe=lambda: credential_presence(
            env={"CREDENTIALS_DIRECTORY": str(credentials)}
        ),
    )

    healthy = health.check()
    assert "- Credentials: ok (3 of 3 present)" in healthy.text
    for value in secrets.values():
        assert value not in healthy.text

    (credentials / GITHUB_TOKEN).unlink()
    degraded = health.check()
    assert "- Credentials: unavailable (missing github-token)" in degraded.text
    for value in secrets.values():
        assert value not in degraded.text


def test_health_authorization_and_arguments(config) -> None:
    calls: list[str] = []

    class FakeHealth:
        def check(self) -> Reply:
            calls.append("check")
            return Reply("health ok", "ephemeral")

    handler = CommandHandler(config, FakeGitHub(), health=FakeHealth())

    refused = handler.handle("health", channel_id="C2", user_id="U1")
    assert refused.response_type == "ephemeral"
    assert "not authorized" in refused.text.lower()
    assert calls == []

    usage = handler.handle("health extra", channel_id="C1", user_id="U1")
    assert usage.response_type == "ephemeral"
    assert "usage" in usage.text.lower()
    assert calls == []

    ok = handler.handle("health", channel_id="C1", user_id="U1")
    assert ok.response_type == "ephemeral"
    assert calls == ["check"]
