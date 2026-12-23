"""SQLite state for Slack issue creation, mappings and deduplication."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator


class IssueStoreError(Exception):
    """Raised when issue request state cannot be read or updated."""


@dataclass(frozen=True)
class IssueRequest:
    request_id: str
    repo: str
    kind: str
    source_key: str | None
    channel_id: str
    user_id: str
    title: str
    body: str
    state: str
    issue_number: int | None
    issue_url: str | None
    anchor_ts: str | None
    anchor_permalink: str | None
    error: str | None
    created_at: datetime
    expires_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class IssueLink:
    repo: str
    issue_number: int
    channel_id: str
    thread_ts: str
    request_id: str
    user_id: str
    created_at: datetime


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(timezone.utc)


class IssueStore:
    def __init__(
        self,
        path: Path | str,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.path = Path(path)
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30.0)
        conn.row_factory = sqlite3.Row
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
                CREATE TABLE IF NOT EXISTS issue_requests (
                    request_id TEXT PRIMARY KEY,
                    repo TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    source_key TEXT UNIQUE,
                    channel_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    state TEXT NOT NULL,
                    issue_number INTEGER,
                    issue_url TEXT,
                    anchor_ts TEXT,
                    anchor_permalink TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS slack_issue_links (
                    repo TEXT NOT NULL,
                    issue_number INTEGER NOT NULL,
                    channel_id TEXT NOT NULL,
                    thread_ts TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (repo, issue_number)
                );
                """
            )

    def _row_to_request(self, row: sqlite3.Row) -> IssueRequest:
        return IssueRequest(
            request_id=str(row["request_id"]),
            repo=str(row["repo"]),
            kind=str(row["kind"]),
            source_key=row["source_key"],
            channel_id=str(row["channel_id"]),
            user_id=str(row["user_id"]),
            title=str(row["title"]),
            body=str(row["body"]),
            state=str(row["state"]),
            issue_number=(
                int(row["issue_number"]) if row["issue_number"] is not None else None
            ),
            issue_url=row["issue_url"],
            anchor_ts=row["anchor_ts"],
            anchor_permalink=row["anchor_permalink"],
            error=row["error"],
            created_at=_dt(str(row["created_at"])),
            expires_at=_dt(str(row["expires_at"])),
            updated_at=_dt(str(row["updated_at"])),
        )

    def create_request(
        self,
        *,
        request_id: str,
        repo: str,
        source_key: str | None,
        channel_id: str,
        user_id: str,
        title: str,
        body: str,
        expires_at: datetime,
        kind: str = "create",
    ) -> IssueRequest:
        now = self.now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO issue_requests (
                    request_id, repo, kind, source_key, channel_id, user_id,
                    title, body, state, issue_number, issue_url, anchor_ts,
                    anchor_permalink, error, created_at, expires_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL, NULL, NULL, NULL, NULL, ?, ?, ?)
                """,
                (
                    request_id,
                    repo,
                    kind,
                    source_key,
                    channel_id,
                    user_id,
                    title,
                    body,
                    _iso(now),
                    _iso(expires_at),
                    _iso(now),
                ),
            )
            return self._fetch_request(conn, request_id)

    def _fetch_request(self, conn: sqlite3.Connection, request_id: str) -> IssueRequest:
        row = conn.execute(
            "SELECT * FROM issue_requests WHERE request_id = ?", (request_id,)
        ).fetchone()
        if row is None:
            raise IssueStoreError(f"Issue request {request_id} not found.")
        return self._row_to_request(row)

    def get(self, request_id: str) -> IssueRequest | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM issue_requests WHERE request_id = ?", (request_id,)
            ).fetchone()
            return self._row_to_request(row) if row is not None else None

    def find_by_source_key(self, source_key: str) -> IssueRequest | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM issue_requests WHERE source_key = ?", (source_key,)
            ).fetchone()
            return self._row_to_request(row) if row is not None else None

    def list_requests(self) -> list[IssueRequest]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM issue_requests ORDER BY created_at ASC, request_id ASC"
            ).fetchall()
            return [self._row_to_request(row) for row in rows]

    def update_anchor(
        self,
        request_id: str,
        *,
        anchor_ts: str | None = None,
        anchor_permalink: str | None = None,
    ) -> IssueRequest:
        now = self.now()
        with self._connect() as conn:
            current = self._fetch_request(conn, request_id)
            ts = anchor_ts if anchor_ts is not None else current.anchor_ts
            permalink = (
                anchor_permalink
                if anchor_permalink is not None
                else current.anchor_permalink
            )
            conn.execute(
                """
                UPDATE issue_requests
                SET anchor_ts = ?, anchor_permalink = ?, updated_at = ?
                WHERE request_id = ?
                """,
                (ts, permalink, _iso(now), request_id),
            )
            return self._fetch_request(conn, request_id)

    def mark_sending(
        self,
        request_id: str,
        *,
        allowed_states: tuple[str, ...] = ("pending", "failed"),
    ) -> bool:
        now = self.now()
        with self._connect() as conn:
            current = self._fetch_request(conn, request_id)
            if current.state not in allowed_states:
                return False
            conn.execute(
                "UPDATE issue_requests SET state = 'sending', updated_at = ? WHERE request_id = ?",
                (_iso(now), request_id),
            )
            return True

    def mark_failed(self, request_id: str, error: str) -> IssueRequest:
        now = self.now()
        with self._connect() as conn:
            self._fetch_request(conn, request_id)
            conn.execute(
                "UPDATE issue_requests SET state = 'failed', error = ?, updated_at = ? WHERE request_id = ?",
                (error, _iso(now), request_id),
            )
            return self._fetch_request(conn, request_id)

    def mark_cancelled(self, request_id: str) -> IssueRequest:
        now = self.now()
        with self._connect() as conn:
            self._fetch_request(conn, request_id)
            conn.execute(
                "UPDATE issue_requests SET state = 'cancelled', updated_at = ? WHERE request_id = ?",
                (_iso(now), request_id),
            )
            return self._fetch_request(conn, request_id)

    def complete_request(
        self,
        request_id: str,
        *,
        repo: str,
        issue_number: int,
        issue_url: str,
        channel_id: str,
        thread_ts: str,
        user_id: str,
    ) -> IssueRequest:
        now = self.now()
        with self._connect() as conn:
            self._fetch_request(conn, request_id)
            conn.execute(
                """
                UPDATE issue_requests
                SET state = 'done', issue_number = ?, issue_url = ?, error = NULL, updated_at = ?
                WHERE request_id = ?
                """,
                (issue_number, issue_url, _iso(now), request_id),
            )
            conn.execute(
                """
                INSERT INTO slack_issue_links (
                    repo, issue_number, channel_id, thread_ts, request_id, user_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(repo, issue_number) DO UPDATE SET
                    channel_id = excluded.channel_id,
                    thread_ts = excluded.thread_ts,
                    request_id = excluded.request_id,
                    user_id = excluded.user_id
                """,
                (
                    repo,
                    issue_number,
                    channel_id,
                    thread_ts,
                    request_id,
                    user_id,
                    _iso(now),
                ),
            )
            return self._fetch_request(conn, request_id)

    def get_link(self, repo: str, issue_number: int) -> IssueLink | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM slack_issue_links WHERE repo = ? AND issue_number = ?",
                (repo, issue_number),
            ).fetchone()
            if row is None:
                return None
            return IssueLink(
                repo=str(row["repo"]),
                issue_number=int(row["issue_number"]),
                channel_id=str(row["channel_id"]),
                thread_ts=str(row["thread_ts"]),
                request_id=str(row["request_id"]),
                user_id=str(row["user_id"]),
                created_at=_dt(str(row["created_at"])),
            )
