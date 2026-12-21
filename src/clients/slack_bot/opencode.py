"""OpenCode service adapter for the local build runner."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from clients.slack_bot.harness import (
    HarnessError,
    HarnessHandle,
    HarnessNotFound,
    HarnessRequest,
    HarnessStatus,
    PendingForm,
    PendingPermission,
)


@dataclass(frozen=True)
class OpenCodeService:
    url: str
    password: str


@dataclass(frozen=True)
class OpenCodeInfo:
    version: str | None = None


def default_service_file() -> Path:
    base = os.environ.get("XDG_STATE_HOME")
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / "opencode" / "service.json"


def discover_opencode_service(path: Path | None = None) -> OpenCodeService:
    service_path = Path(path) if path is not None else default_service_file()
    try:
        data = json.loads(service_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HarnessError(
            f"Cannot read OpenCode service file {service_path}."
        ) from exc
    url = data.get("url") if isinstance(data, dict) else None
    password = data.get("password") if isinstance(data, dict) else None
    if (
        not isinstance(url, str)
        or not url
        or not isinstance(password, str)
        or not password
    ):
        raise HarnessError(f"Invalid OpenCode service file {service_path}.")
    return OpenCodeService(url=url, password=password)


class OpenCodeHarness:
    name = "opencode"

    def __init__(
        self,
        base_url: str,
        password: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._password = password
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            auth=("opencode", password),
            timeout=timeout,
            transport=transport,
        )

    @classmethod
    def from_service_file(cls, path: Path | None = None) -> "OpenCodeHarness":
        service = discover_opencode_service(path)
        return cls(service.url, service.password)

    def close(self) -> None:
        self._client.close()

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        try:
            response = self._client.request(method, path, params=params, json=json_body)
        except httpx.TimeoutException as exc:
            raise HarnessError("OpenCode unavailable (timed out).") from exc
        except httpx.HTTPError as exc:
            raise HarnessError(f"OpenCode unavailable ({type(exc).__name__}).") from exc

        if response.status_code == 404:
            raise HarnessNotFound("OpenCode session or request was not found.")
        if response.status_code in (401, 403):
            raise HarnessError("OpenCode authentication failed or access denied.")
        if response.status_code >= 500:
            raise HarnessError(f"OpenCode unavailable (HTTP {response.status_code}).")
        if response.status_code >= 400:
            raise HarnessError(
                f"OpenCode request failed (HTTP {response.status_code})."
            )
        if response.status_code == 204 or not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise HarnessError("OpenCode returned an invalid response.") from exc

    def info(self) -> OpenCodeInfo:
        payload = self._request("GET", "/api/info")
        if not isinstance(payload, dict):
            raise HarnessError("OpenCode returned an invalid response.")
        version = payload.get("version")
        if version is not None and not isinstance(version, str):
            version = str(version)
        return OpenCodeInfo(version=version or None)

    def start(self, request: HarnessRequest) -> HarnessHandle:
        payload = {
            "title": f"Issue #{request.issue_number}: {request.issue_title}",
            "agent": "build",
            "location": {"directory": str(request.worktree)},
            "metadata": {
                "markets_bot_job_id": request.job_id,
                "repo": request.repo,
                "issue_number": request.issue_number,
            },
        }
        created = self._request("POST", "/api/session", json_body=payload)
        try:
            session_id = str(created["data"]["id"])
        except (TypeError, KeyError) as exc:
            raise HarnessError(
                "OpenCode returned an invalid session response."
            ) from exc
        self._request(
            "POST",
            f"/api/session/{session_id}/prompt",
            json_body={"text": request.prompt},
        )
        return HarnessHandle(
            external_ref=session_id,
            metadata={"session_id": session_id},
        )

    def status(self, handle: HarnessHandle) -> HarnessStatus:
        session_id = handle.external_ref
        permissions = self._request("GET", f"/api/session/{session_id}/permission")
        permission_items = (
            permissions.get("data", []) if isinstance(permissions, dict) else []
        )
        if permission_items:
            item = permission_items[0]
            return HarnessStatus(
                state="waiting_permission",
                permission=PendingPermission(
                    id=str(item.get("id") or ""),
                    action=str(item.get("action") or ""),
                    resources=tuple(
                        str(value) for value in item.get("resources") or []
                    ),
                ),
            )

        forms = self._request("GET", f"/api/session/{session_id}/form")
        form_items = forms.get("data", []) if isinstance(forms, dict) else []
        if form_items:
            item = form_items[0]
            return HarnessStatus(
                state="waiting_input",
                form=PendingForm(
                    id=str(item.get("id") or ""),
                    title=str(item.get("title") or ""),
                    fields=tuple(
                        field
                        for field in item.get("fields") or []
                        if isinstance(field, dict)
                    ),
                ),
            )

        active = self._request("GET", "/api/session/active")
        active_data = active.get("data", {}) if isinstance(active, dict) else {}
        if session_id in active_data:
            return HarnessStatus(state="running")

        session = self._request("GET", f"/api/session/{session_id}")
        info = session.get("data", {}) if isinstance(session, dict) else {}
        outcome = info.get("outcome")
        if outcome == "succeeded":
            return HarnessStatus(state="succeeded")
        if outcome == "failed":
            return HarnessStatus(state="failed", message="OpenCode session failed.")
        if outcome == "interrupted":
            return HarnessStatus(state="cancelled")
        return HarnessStatus(state="unknown")

    def cancel(self, handle: HarnessHandle) -> None:
        self._request(
            "POST",
            f"/api/session/{handle.external_ref}/interrupt",
            params={"resume": "false"},
        )

    def delete(self, handle: HarnessHandle) -> None:
        self._request("DELETE", f"/api/session/{handle.external_ref}")

    def answer_form(
        self, handle: HarnessHandle, form_id: str, answer: dict[str, Any]
    ) -> None:
        self._request(
            "POST",
            f"/api/session/{handle.external_ref}/form/{form_id}/reply",
            json_body={"answer": answer},
        )

    def reply_permission(
        self, handle: HarnessHandle, request_id: str, decision: str
    ) -> None:
        self._request(
            "POST",
            f"/api/session/{handle.external_ref}/permission/{request_id}/reply",
            json_body={"decision": decision},
        )
