"""Harness adapter boundary for build jobs."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


class HarnessError(Exception):
    """Raised when a harness operation fails."""


class HarnessNotFound(HarnessError):
    """Raised when a harness session or reference no longer exists."""


@dataclass(frozen=True)
class HarnessRequest:
    job_id: int
    repo: str
    issue_number: int
    issue_title: str
    prompt: str
    worktree: Path


@dataclass(frozen=True)
class HarnessHandle:
    external_ref: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PendingForm:
    id: str
    title: str
    fields: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class PendingPermission:
    id: str
    action: str
    resources: tuple[str, ...]


@dataclass(frozen=True)
class HarnessStatus:
    state: str
    message: str | None = None
    form: PendingForm | None = None
    permission: PendingPermission | None = None


class HarnessAdapter(Protocol):
    name: str

    def start(self, request: HarnessRequest) -> HarnessHandle: ...

    def status(self, handle: HarnessHandle) -> HarnessStatus: ...

    def cancel(self, handle: HarnessHandle) -> None: ...

    def delete(self, handle: HarnessHandle) -> None: ...

    def answer_form(
        self, handle: HarnessHandle, form_id: str, answer: dict[str, Any]
    ) -> None: ...

    def reply_permission(
        self, handle: HarnessHandle, request_id: str, decision: str
    ) -> None: ...
