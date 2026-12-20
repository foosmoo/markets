from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest

from clients.slack_bot.job_store import JobStore, StoreError
from tests.clients.slack_bot.fakes import Clock


def make_store(tmp_path: Path) -> tuple[JobStore, Clock]:
    clock = Clock()
    return JobStore(tmp_path / "jobs.sqlite3", now=clock), clock


def test_job_store_schema_and_round_trip(tmp_path: Path) -> None:
    store, clock = make_store(tmp_path)
    job = store.create_job(
        repo="foosmoo/markets",
        issue_number=42,
        requester_id="U1",
        channel_id="C1",
        branch="feat/issue-42-add-slack-build-trigger",
        base_ref="develop",
    )

    assert job.id == 1
    assert job.state == "queued"
    assert job.created_at == clock.value
    assert job.thread_ts is None
    assert job.worktree_path is None
    assert job.started_at is None
    assert job.timeout_at is None
    assert job.pr_url is None
    assert job.error is None

    store.set_thread_ts(job.id, "1700.0001")
    store.set_worktree(job.id, "/tmp/worktree")
    store.set_harness(
        job.id,
        adapter="fake",
        external_ref="ref-1",
        metadata={"session": "ref-1"},
    )

    loaded = store.get_job(job.id)
    assert loaded is not None
    assert loaded.thread_ts == "1700.0001"
    assert loaded.worktree_path == "/tmp/worktree"
    assert loaded.branch == "feat/issue-42-add-slack-build-trigger"
    assert loaded.base_ref == "develop"

    harness = store.get_harness(job.id)
    assert harness is not None
    assert harness.adapter == "fake"
    assert harness.external_ref == "ref-1"
    assert harness.metadata == {"session": "ref-1"}

    with closing(sqlite3.connect(tmp_path / "jobs.sqlite3")) as conn:
        job_columns = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
        harness_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(job_harness)")
        }
    assert "external_ref" not in job_columns
    assert "adapter" in harness_columns
    assert "external_ref" in harness_columns
    assert "metadata" in harness_columns


def test_job_store_transitions_and_fifo(tmp_path: Path) -> None:
    store, clock = make_store(tmp_path)
    first = store.create_job(
        repo="foosmoo/markets",
        issue_number=42,
        requester_id="U1",
        channel_id="C1",
        branch="feat/issue-42-a",
        base_ref="develop",
    )
    second = store.create_job(
        repo="foosmoo/markets",
        issue_number=43,
        requester_id="U1",
        channel_id="C1",
        branch="feat/issue-43-b",
        base_ref="develop",
    )
    third = store.create_job(
        repo="foosmoo/markets",
        issue_number=44,
        requester_id="U1",
        channel_id="C1",
        branch="feat/issue-44-c",
        base_ref="develop",
    )

    assert store.get_next_queued().id == first.id
    assert store.get_active_job() is None

    running = store.start_job(first.id, timeout_minutes=30)
    assert running.state == "running"
    assert running.started_at == clock.value
    assert running.timeout_at == clock.value + timedelta(minutes=30)
    assert running.heartbeat_at == clock.value

    with pytest.raises(StoreError, match="active job"):
        store.start_job(second.id, timeout_minutes=30)

    waiting = store.mark_waiting(first.id, "waiting_input")
    assert waiting.state == "waiting_input"
    assert store.get_active_job().id == first.id
    with pytest.raises(StoreError):
        store.mark_waiting(first.id, "succeeded")

    resumed = store.mark_resumed(first.id)
    assert resumed.state == "running"

    clock.advance(minutes=5)
    heartbeat = store.set_heartbeat(first.id)
    assert heartbeat.heartbeat_at == clock.value

    finished = store.mark_succeeded(
        first.id, "https://github.com/foosmoo/markets/pull/142"
    )
    assert finished.state == "succeeded"
    assert finished.pr_url == "https://github.com/foosmoo/markets/pull/142"
    assert finished.finished_at == clock.value
    assert store.get_active_job() is None

    assert [job.id for job in store.list_jobs()] == [first.id, second.id, third.id]
    assert store.get_next_queued().id == second.id
    store.start_job(second.id, timeout_minutes=30)
    assert store.get_next_queued().id == third.id

    with pytest.raises(StoreError):
        store.mark_failed(first.id, "late failure")
    with pytest.raises(StoreError):
        store.get_job(999)

    cancelled = store.mark_cancelled(third.id, error="Cancelled before start.")
    assert cancelled.state == "cancelled"
    assert cancelled.error == "Cancelled before start."
    with pytest.raises(StoreError):
        store.mark_cancelled(third.id)


def test_job_store_state_counts(tmp_path: Path) -> None:
    store = JobStore(tmp_path / "jobs.sqlite3")
    first = store.create_job(
        repo="foosmoo/markets",
        issue_number=1,
        requester_id="U1",
        channel_id="C1",
        branch="feat/one",
    )
    store.create_job(
        repo="foosmoo/markets",
        issue_number=2,
        requester_id="U1",
        channel_id="C1",
        branch="feat/two",
    )
    store.start_job(first.id, timeout_minutes=30)

    assert store.state_counts() == {"queued": 1, "running": 1}


def test_job_store_restart_reload(tmp_path: Path) -> None:
    path = tmp_path / "jobs.sqlite3"
    store, clock = make_store(tmp_path)
    first = store.create_job(
        repo="foosmoo/markets",
        issue_number=42,
        requester_id="U1",
        channel_id="C1",
        branch="feat/issue-42-a",
        base_ref="develop",
    )
    second = store.create_job(
        repo="foosmoo/markets",
        issue_number=43,
        requester_id="U1",
        channel_id="C1",
        branch="feat/issue-43-b",
        base_ref="develop",
    )
    store.set_thread_ts(first.id, "1700.0001")
    store.start_job(first.id, timeout_minutes=30)
    store.set_harness(first.id, adapter="fake", external_ref="ref-1")

    restarted = JobStore(path, now=clock)
    active = restarted.get_active_job()
    assert active is not None
    assert active.id == first.id
    assert active.state == "running"
    assert active.thread_ts == "1700.0001"
    assert restarted.get_harness(first.id).external_ref == "ref-1"
    assert restarted.get_next_queued().id == second.id
    assert [job.id for job in restarted.list_jobs()] == [first.id, second.id]

    restarted.mark_waiting(first.id, "waiting_permission")
    restarted_again = JobStore(path, now=clock)
    assert restarted_again.get_active_job().state == "waiting_permission"
    assert restarted_again.get_next_queued().id == second.id
    assert len(restarted_again.list_jobs()) == 2
    assert restarted_again.find_job_by_thread("C1", "1700.0001").id == first.id
