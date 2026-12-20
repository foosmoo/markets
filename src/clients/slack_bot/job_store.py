"""SQLite job store for the local build runner."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator


class StoreError(Exception):
    """Raised for invalid job operations or missing jobs."""


@dataclass(frozen=True)
class Job:
    id: int
    repo: str
    issue_number: int
    requester_id: str
    channel_id: str
    thread_ts: str | None
    state: str
    branch: str
    base_ref: str
    worktree_path: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    timeout_at: datetime | None
    heartbeat_at: datetime | None
    pr_url: str | None
    error: str | None


@dataclass(frozen=True)
class HarnessRecord:
    job_id: int
    adapter: str
    external_ref: str | None
    metadata: dict[str, Any]


ACTIVE_STATES = frozenset({"running", "waiting_input", "waiting_permission"})
WAITING_STATES = frozenset({"waiting_input", "waiting_permission"})
FINAL_STATES = frozenset({"succeeded", "failed", "cancelled", "orphaned"})
_UNCHANGED = object()

_ALLOWED_TRANSITIONS = {
    "queued": frozenset({"running", "failed", "cancelled"}),
    "running": frozenset(
        {
            "waiting_input",
            "waiting_permission",
            "succeeded",
            "failed",
            "cancelled",
            "orphaned",
        }
    ),
    "waiting_input": frozenset({"running", "failed", "cancelled", "orphaned"}),
    "waiting_permission": frozenset({"running", "failed", "cancelled", "orphaned"}),
    "succeeded": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
    "orphaned": frozenset(),
}


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _dt(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value).astimezone(timezone.utc)


def _row_to_job(row: sqlite3.Row) -> Job:
    return Job(
        id=int(row["id"]),
        repo=str(row["repo"]),
        issue_number=int(row["issue_number"]),
        requester_id=str(row["requester_id"]),
        channel_id=str(row["channel_id"]),
        thread_ts=row["thread_ts"],
        state=str(row["state"]),
        branch=str(row["branch"]),
        base_ref=str(row["base_ref"]),
        worktree_path=row["worktree_path"],
        created_at=_dt(row["created_at"]),
        started_at=_dt(row["started_at"]),
        finished_at=_dt(row["finished_at"]),
        timeout_at=_dt(row["timeout_at"]),
        heartbeat_at=_dt(row["heartbeat_at"]),
        pr_url=row["pr_url"],
        error=row["error"],
    )


class JobStore:
    def __init__(
        self, path: Path | str, now: Callable[[], datetime] | None = None
    ) -> None:
        self.path = Path(path)
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    repo TEXT NOT NULL,
                    issue_number INTEGER NOT NULL,
                    requester_id TEXT NOT NULL,
                    channel_id TEXT NOT NULL,
                    thread_ts TEXT,
                    state TEXT NOT NULL,
                    branch TEXT NOT NULL,
                    base_ref TEXT NOT NULL,
                    worktree_path TEXT,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    timeout_at TEXT,
                    heartbeat_at TEXT,
                    pr_url TEXT,
                    error TEXT
                );
                CREATE TABLE IF NOT EXISTS job_harness (
                    job_id INTEGER PRIMARY KEY,
                    adapter TEXT NOT NULL,
                    external_ref TEXT,
                    metadata TEXT NOT NULL,
                    FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
                );
                """
            )

    def _fetch(self, conn: sqlite3.Connection, job_id: int) -> Job:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise StoreError(f"Job #{job_id} not found.")
        return _row_to_job(row)

    def create_job(
        self,
        *,
        repo: str,
        issue_number: int,
        requester_id: str,
        channel_id: str,
        branch: str,
        base_ref: str = "develop",
    ) -> Job:
        created = self.now()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO jobs (
                    repo, issue_number, requester_id, channel_id, thread_ts,
                    state, branch, base_ref, worktree_path, created_at,
                    started_at, finished_at, timeout_at, heartbeat_at, pr_url, error
                ) VALUES (?, ?, ?, ?, NULL, 'queued', ?, ?, NULL, ?, NULL, NULL, NULL, NULL, NULL, NULL)
                """,
                (
                    repo,
                    issue_number,
                    requester_id,
                    channel_id,
                    branch,
                    base_ref,
                    _iso(created),
                ),
            )
            job_id = int(cursor.lastrowid)
            return self._fetch(conn, job_id)

    def get_job(self, job_id: int) -> Job:
        with self._connect() as conn:
            return self._fetch(conn, job_id)

    def list_jobs(self) -> list[Job]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM jobs ORDER BY id ASC").fetchall()
            return [_row_to_job(row) for row in rows]

    def list_recent(self, limit: int = 10) -> list[Job]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [_row_to_job(row) for row in rows]

    def state_counts(self) -> dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT state, COUNT(*) AS count FROM jobs GROUP BY state"
            ).fetchall()
            return {str(row["state"]): int(row["count"]) for row in rows}

    def get_active_job(self) -> Job | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM jobs
                WHERE state IN ('running', 'waiting_input', 'waiting_permission')
                ORDER BY id ASC LIMIT 1
                """
            ).fetchone()
            return _row_to_job(row) if row else None

    def get_next_queued(self) -> Job | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE state = 'queued' ORDER BY id ASC LIMIT 1"
            ).fetchone()
            return _row_to_job(row) if row else None

    def find_job_by_thread(self, channel_id: str, thread_ts: str) -> Job | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM jobs
                WHERE channel_id = ? AND thread_ts = ?
                ORDER BY id DESC LIMIT 1
                """,
                (channel_id, thread_ts),
            ).fetchone()
            return _row_to_job(row) if row else None

    def set_thread_ts(self, job_id: int, thread_ts: str) -> Job:
        with self._connect() as conn:
            self._fetch(conn, job_id)
            conn.execute(
                "UPDATE jobs SET thread_ts = ? WHERE id = ?", (thread_ts, job_id)
            )
            return self._fetch(conn, job_id)

    def set_worktree(self, job_id: int, worktree_path: str) -> Job:
        with self._connect() as conn:
            self._fetch(conn, job_id)
            conn.execute(
                "UPDATE jobs SET worktree_path = ? WHERE id = ?",
                (worktree_path, job_id),
            )
            return self._fetch(conn, job_id)

    def set_harness(
        self,
        job_id: int,
        *,
        adapter: str,
        external_ref: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> HarnessRecord:
        payload = json.dumps(metadata or {}, sort_keys=True)
        with self._connect() as conn:
            self._fetch(conn, job_id)
            conn.execute(
                """
                INSERT INTO job_harness (job_id, adapter, external_ref, metadata)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    adapter = excluded.adapter,
                    external_ref = excluded.external_ref,
                    metadata = excluded.metadata
                """,
                (job_id, adapter, external_ref, payload),
            )
        return HarnessRecord(
            job_id=job_id,
            adapter=adapter,
            external_ref=external_ref,
            metadata=dict(metadata or {}),
        )

    def get_harness(self, job_id: int) -> HarnessRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM job_harness WHERE job_id = ?", (job_id,)
            ).fetchone()
            if row is None:
                return None
            try:
                metadata = json.loads(row["metadata"] or "{}")
            except ValueError:
                metadata = {}
            return HarnessRecord(
                job_id=int(row["job_id"]),
                adapter=str(row["adapter"]),
                external_ref=row["external_ref"],
                metadata=metadata if isinstance(metadata, dict) else {},
            )

    def _transition(
        self,
        job_id: int,
        new_state: str,
        *,
        started_at: Any = _UNCHANGED,
        finished_at: Any = _UNCHANGED,
        timeout_at: Any = _UNCHANGED,
        heartbeat_at: Any = _UNCHANGED,
        pr_url: Any = _UNCHANGED,
        error: Any = _UNCHANGED,
        require_no_other_active: bool = False,
    ) -> Job:
        with self._connect() as conn:
            job = self._fetch(conn, job_id)
            if new_state not in _ALLOWED_TRANSITIONS.get(job.state, frozenset()):
                raise StoreError(
                    f"Invalid transition for job #{job_id}: {job.state} -> {new_state}"
                )
            if require_no_other_active:
                row = conn.execute(
                    """
                    SELECT id FROM jobs
                    WHERE state IN ('running', 'waiting_input', 'waiting_permission')
                      AND id != ?
                    LIMIT 1
                    """,
                    (job_id,),
                ).fetchone()
                if row is not None:
                    raise StoreError(
                        f"Cannot start job #{job_id}; active job #{row['id']} exists."
                    )
            values = (
                new_state,
                _iso(job.started_at) if started_at is _UNCHANGED else _iso(started_at),
                _iso(job.finished_at)
                if finished_at is _UNCHANGED
                else _iso(finished_at),
                _iso(job.timeout_at) if timeout_at is _UNCHANGED else _iso(timeout_at),
                _iso(job.heartbeat_at)
                if heartbeat_at is _UNCHANGED
                else _iso(heartbeat_at),
                job.pr_url if pr_url is _UNCHANGED else pr_url,
                job.error if error is _UNCHANGED else error,
                job_id,
            )
            conn.execute(
                """
                UPDATE jobs
                SET state = ?, started_at = ?, finished_at = ?,
                    timeout_at = ?, heartbeat_at = ?, pr_url = ?, error = ?
                WHERE id = ?
                """,
                values,
            )
            return self._fetch(conn, job_id)

    def start_job(self, job_id: int, *, timeout_minutes: int) -> Job:
        now = self.now()
        return self._transition(
            job_id,
            "running",
            started_at=now,
            timeout_at=now + timedelta(minutes=timeout_minutes),
            heartbeat_at=now,
            require_no_other_active=True,
        )

    def mark_waiting(self, job_id: int, state: str) -> Job:
        if state not in WAITING_STATES:
            raise StoreError(f"Invalid waiting state: {state}")
        return self._transition(job_id, state)

    def mark_resumed(self, job_id: int) -> Job:
        return self._transition(job_id, "running")

    def set_heartbeat(self, job_id: int) -> Job:
        now = self.now()
        with self._connect() as conn:
            job = self._fetch(conn, job_id)
            if job.state not in ACTIVE_STATES:
                raise StoreError(
                    f"Cannot update heartbeat for job #{job_id} in state {job.state}."
                )
            conn.execute(
                "UPDATE jobs SET heartbeat_at = ? WHERE id = ?",
                (_iso(now), job_id),
            )
            return self._fetch(conn, job_id)

    def mark_succeeded(self, job_id: int, pr_url: str) -> Job:
        return self._transition(
            job_id,
            "succeeded",
            finished_at=self.now(),
            pr_url=pr_url,
            error=None,
        )

    def mark_failed(self, job_id: int, error: str) -> Job:
        return self._transition(
            job_id,
            "failed",
            finished_at=self.now(),
            error=error,
        )

    def mark_cancelled(self, job_id: int, error: str | None = None) -> Job:
        return self._transition(
            job_id,
            "cancelled",
            finished_at=self.now(),
            error=error,
        )

    def mark_orphaned(self, job_id: int, error: str) -> Job:
        return self._transition(
            job_id,
            "orphaned",
            finished_at=self.now(),
            error=error,
        )
