from __future__ import annotations

import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from clients.slack_bot.cleanup import WorktreeCleaner
from clients.slack_bot.commands import CommandHandler
from clients.slack_bot.harness import HarnessError
from clients.slack_bot.job_store import JobStore
from clients.slack_bot.worktree import WorktreeError, WorktreeManager, branch_name
from tests.clients.slack_bot.fakes import Clock, FakeGitHub, FakeHarness
from tests.clients.slack_bot.job_helpers import confirm_build, setup_env

NOW = datetime(2026, 12, 21, 10, 30, tzinfo=timezone.utc)
OLD = NOW - timedelta(days=8)
RECENT = NOW - timedelta(days=6)
ROOT = Path(__file__).resolve().parents[3]


def run_git(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=path,
        capture_output=True,
        text=True,
        check=True,
    )


def branch_exists(path: Path, branch: str) -> bool:
    result = subprocess.run(
        ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
        cwd=path,
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def make_repo(tmp_path: Path) -> Path:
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
    run_git(repo, "config", "user.email", "test@example.com")
    run_git(repo, "config", "user.name", "Test")
    (repo / "README.md").write_text("hello\n")
    run_git(repo, "add", "README.md")
    run_git(repo, "commit", "-m", "initial")
    run_git(repo, "remote", "add", "origin", str(remote))
    run_git(repo, "push", "-u", "origin", "develop")
    return repo


def create_job(
    store: JobStore,
    manager: WorktreeManager,
    clock: Clock,
    *,
    issue_number: int,
    state: str,
    finished_at: datetime | None,
):
    clock.value = finished_at or NOW
    job = store.create_job(
        repo="foosmoo/markets",
        issue_number=issue_number,
        requester_id="U1",
        channel_id="C1",
        branch=branch_name(issue_number, f"cleanup {state}"),
    )
    path = manager.create(job_id=job.id, branch=job.branch, base_ref="develop")
    store.set_worktree(job.id, str(path))
    if state == "running":
        store.start_job(job.id, timeout_minutes=30)
    elif state == "failed":
        store.mark_failed(job.id, "tests failed")
    elif state == "cancelled":
        store.mark_cancelled(job.id, error="Cancelled by requester.")
    elif state == "orphaned":
        store.start_job(job.id, timeout_minutes=30)
        store.mark_orphaned(job.id, "session missing")
    elif state == "succeeded":
        store.start_job(job.id, timeout_minutes=30)
        store.mark_succeeded(job.id, "https://github.com/foosmoo/markets/pull/1")
        manager.remove(path)
    clock.value = NOW
    return store.get_job(job.id), path


def test_cleanup_removes_eligible_worktrees_branches_and_sessions(
    tmp_path: Path,
) -> None:
    repo = make_repo(tmp_path)
    worktrees = tmp_path / "worktrees"
    manager = WorktreeManager(repo_root=repo, worktrees_root=worktrees)
    clock = Clock(NOW)
    store = JobStore(tmp_path / "jobs.sqlite3", now=clock)
    harness = FakeHarness()

    jobs = []
    for issue_number, state in (
        (101, "failed"),
        (102, "cancelled"),
        (103, "orphaned"),
    ):
        job, path = create_job(
            store,
            manager,
            clock,
            issue_number=issue_number,
            state=state,
            finished_at=OLD,
        )
        store.set_harness(
            job.id,
            adapter="fake",
            external_ref=f"ses_{issue_number}",
            metadata={"issue": issue_number},
        )
        jobs.append((job, path))
    remote_branch = jobs[0][0].branch
    run_git(repo, "push", "origin", remote_branch)

    result = WorktreeCleaner(store, manager, retention_days=7, harness=harness).cleanup(
        NOW
    )

    assert result.removed == tuple(job.id for job, _ in jobs)
    assert result.skipped == ()
    assert result.failed == ()
    for job, path in jobs:
        assert not path.exists()
        assert not branch_exists(repo, job.branch)
        assert store.get_job(job.id).state == job.state
        assert store.get_job(job.id).error == job.error
        assert store.get_harness(job.id) is not None
    remote = tmp_path / "origin.git"
    assert branch_exists(remote, remote_branch)
    assert sorted(item.external_ref for item in harness.deleted) == [
        "ses_101",
        "ses_102",
        "ses_103",
    ]


def test_cleanup_skips_active_recent_and_succeeded_jobs(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    worktrees = tmp_path / "worktrees"
    manager = WorktreeManager(repo_root=repo, worktrees_root=worktrees)
    clock = Clock(NOW)
    store = JobStore(tmp_path / "jobs.sqlite3", now=clock)

    succeeded_job, succeeded_path = create_job(
        store,
        manager,
        clock,
        issue_number=203,
        state="succeeded",
        finished_at=OLD,
    )
    recent_job, recent_path = create_job(
        store,
        manager,
        clock,
        issue_number=202,
        state="failed",
        finished_at=RECENT,
    )
    active_job, active_path = create_job(
        store,
        manager,
        clock,
        issue_number=201,
        state="running",
        finished_at=NOW,
    )
    queued = store.create_job(
        repo="foosmoo/markets",
        issue_number=204,
        requester_id="U1",
        channel_id="C1",
        branch=branch_name(204, "queued"),
    )
    queued_path = manager.create(
        job_id=queued.id, branch=queued.branch, base_ref="develop"
    )
    store.set_worktree(queued.id, str(queued_path))
    clock.value = OLD
    collision_job = store.create_job(
        repo="foosmoo/markets",
        issue_number=205,
        requester_id="U1",
        channel_id="C1",
        branch=branch_name(205, "collision"),
    )
    store.set_worktree(collision_job.id, str(active_path))
    store.mark_failed(collision_job.id, "old failure")
    clock.value = NOW
    unmanaged = worktrees / "job-999"
    unmanaged.mkdir(parents=True)

    result = WorktreeCleaner(store, manager, retention_days=7).cleanup(NOW)

    assert result.removed == ()
    assert result.failed == ()
    assert active_path.exists()
    assert recent_path.exists()
    assert queued_path.exists()
    assert unmanaged.exists()
    assert store.get_job(active_job.id).state == "running"
    assert store.get_job(recent_job.id).state == "failed"
    assert store.get_job(succeeded_job.id).state == "succeeded"
    assert any(
        issue.job_id == collision_job.id and "active" in issue.reason
        for issue in result.skipped
    )


def test_cleanup_reports_missing_and_failed_removals(tmp_path: Path) -> None:
    clock = Clock(NOW)
    store = JobStore(tmp_path / "jobs.sqlite3", now=clock)
    root = tmp_path / "worktrees"
    root.mkdir()
    removed: list[Path] = []
    branch_failure = branch_name(304, "missing or fail")

    class SelectiveWorktree:
        def remove(self, path: Path | str) -> None:
            target = Path(path)
            if target.name == "job-2":
                raise WorktreeError("git worktree remove failed: boom")
            removed.append(target)
            target.rmdir()

        def delete_branch(self, branch: str) -> bool:
            if branch == branch_failure:
                raise WorktreeError("git branch -D failed: locked")
            return False

    jobs = []
    for issue_number, name in (
        (301, "job-1"),
        (302, "job-2"),
        (303, "job-3"),
        (304, "job-4"),
    ):
        clock.value = OLD
        job = store.create_job(
            repo="foosmoo/markets",
            issue_number=issue_number,
            requester_id="U1",
            channel_id="C1",
            branch=branch_name(issue_number, "missing or fail"),
        )
        path = root / name
        if name != "job-3":
            path.mkdir()
        store.set_worktree(job.id, str(path))
        store.mark_failed(job.id, "tests failed")
        jobs.append(job)
    clock.value = NOW

    result = WorktreeCleaner(store, SelectiveWorktree(), retention_days=7).cleanup(NOW)

    assert result.removed == (jobs[0].id,)
    assert removed == [root / "job-1", root / "job-4"]
    assert any(
        issue.job_id == jobs[2].id and "missing" in issue.reason
        for issue in result.skipped
    )
    assert any(
        issue.job_id == jobs[1].id and "boom" in issue.reason for issue in result.failed
    )
    assert any(
        issue.job_id == jobs[3].id and "locked" in issue.reason
        for issue in result.failed
    )
    assert "Failed:" in result.render()
    assert f"#{jobs[1].id}" in result.render()


def test_cleanup_session_delete_failure_keeps_retrying(tmp_path: Path) -> None:
    env = setup_env(tmp_path)
    path = env.worktree.root / "job-1"
    path.mkdir(parents=True)
    branch = branch_name(42, "session failure")
    env.worktree.branches.add(branch)
    env.clock.value = OLD
    job = env.store.create_job(
        repo="foosmoo/markets",
        issue_number=42,
        requester_id="U1",
        channel_id="C1",
        branch=branch,
    )
    env.store.set_worktree(job.id, str(path))
    env.store.set_harness(job.id, adapter="fake", external_ref="ses_1")
    env.store.mark_failed(job.id, "tests failed")
    env.clock.value = NOW
    env.harness.delete_error = HarnessError("OpenCode unavailable")

    first = env.runner.cleanup_worktrees(NOW)
    assert "Failed:" in first.text
    assert f"#{job.id}" in first.text
    assert "session delete failed" in first.text
    assert [item.external_ref for item in env.harness.deleted] == ["ses_1"]
    assert env.worktree.removed == [path]
    assert env.worktree.deleted_branches == [branch]
    path.rmdir()

    env.harness.delete_error = None
    second = env.runner.cleanup_worktrees(NOW)
    assert f"Removed: #{job.id}" in second.text
    assert "Failed: none" in second.text
    assert [item.external_ref for item in env.harness.deleted] == ["ses_1", "ses_1"]


def test_cleanup_command_authorization_and_reply(tmp_path: Path) -> None:
    env = setup_env(tmp_path)
    path = env.worktree.root / "job-1"
    path.mkdir(parents=True)
    branch = branch_name(42, "cleanup")
    env.worktree.branches.add(branch)
    env.clock.value = OLD
    job = env.store.create_job(
        repo="foosmoo/markets",
        issue_number=42,
        requester_id="U1",
        channel_id="C1",
        branch=branch,
    )
    env.store.set_worktree(job.id, str(path))
    env.store.set_harness(job.id, adapter="fake", external_ref="ses_42")
    env.store.mark_failed(job.id, "tests failed")
    env.clock.value = NOW
    handler = CommandHandler(env.config, FakeGitHub(), jobs=env.runner, now=env.clock)

    refused = handler.handle("cleanup", channel_id="C2", user_id="U1")
    assert refused.response_type == "ephemeral"
    assert "not authorized" in refused.text.lower()
    assert env.worktree.removed == []

    usage = handler.handle("cleanup now", channel_id="C1", user_id="U1")
    assert usage.response_type == "ephemeral"
    assert "usage" in usage.text.lower()
    assert env.worktree.removed == []

    reply = handler.handle("cleanup", channel_id="C1", user_id="U1")
    assert reply.response_type == "ephemeral"
    assert "*Worktree cleanup*" in reply.text
    assert f"Removed: #{job.id}" in reply.text
    assert "Skipped: none" in reply.text
    assert "Failed: none" in reply.text
    assert env.worktree.removed == [path]
    assert env.worktree.deleted_branches == [branch]
    assert [item.external_ref for item in env.harness.deleted] == ["ses_42"]

    env.runner.tick(NOW + timedelta(minutes=30))
    assert env.worktree.removed == [path]


def test_automatic_cleanup_sweep_runs_hourly(tmp_path: Path) -> None:
    env = setup_env(tmp_path)
    first_path = env.worktree.root / "job-1"
    first_path.mkdir(parents=True)
    env.clock.value = OLD
    first = env.store.create_job(
        repo="foosmoo/markets",
        issue_number=42,
        requester_id="U1",
        channel_id="C1",
        branch=branch_name(42, "first"),
    )
    env.store.set_worktree(first.id, str(first_path))
    env.store.mark_failed(first.id, "old failure")
    env.clock.value = NOW

    env.runner.tick(NOW)
    assert env.worktree.removed == [first_path]
    first_path.rmdir()

    second_path = env.worktree.root / "job-2"
    second_path.mkdir(parents=True)
    env.clock.value = OLD
    second = env.store.create_job(
        repo="foosmoo/markets",
        issue_number=43,
        requester_id="U1",
        channel_id="C1",
        branch=branch_name(43, "second"),
    )
    env.store.set_worktree(second.id, str(second_path))
    env.store.mark_failed(second.id, "old failure")
    env.clock.value = NOW

    env.runner.tick(NOW + timedelta(minutes=30))
    assert env.worktree.removed == [first_path]

    env.runner.tick(NOW + timedelta(minutes=60))
    assert env.worktree.removed == [first_path, second_path]


def test_automatic_cleanup_failure_does_not_stop_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = setup_env(tmp_path)
    confirm_build(env)

    def fail_list(self):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(env.store, "list_jobs", fail_list)

    env.runner.tick(NOW)

    assert env.store.get_job(1).state == "running"


def test_cleanup_policy_documented() -> None:
    readme = (ROOT / "src" / "clients" / "slack_bot" / "README.md").read_text()
    runbook = (ROOT / "docs" / "runbooks" / "slack-bot.md").read_text()

    for expected in (
        "/markets cleanup",
        "worktree_retention_days",
        "7 days",
        "hourly",
        "branches",
    ):
        assert expected in readme
        assert expected in runbook
    assert "\u2014" not in runbook
