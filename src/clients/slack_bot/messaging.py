"""Slack message helpers for the job runner."""

from __future__ import annotations

from typing import Any


class SlackError(Exception):
    """Raised when posting a Slack message fails."""


class SlackMessenger:
    def __init__(self, client: Any) -> None:
        self.client = client

    def post(
        self,
        channel_id: str,
        text: str,
        *,
        thread_ts: str | None = None,
        blocks: tuple[dict[str, Any], ...] | list[dict[str, Any]] | None = None,
    ) -> str:
        kwargs: dict[str, Any] = {"channel": channel_id, "text": text}
        if thread_ts:
            kwargs["thread_ts"] = thread_ts
        if blocks:
            kwargs["blocks"] = list(blocks)
        try:
            response = self.client.chat_postMessage(**kwargs)
        except Exception as exc:
            raise SlackError(f"Slack message failed: {exc}") from exc
        if not response.get("ok"):
            raise SlackError(f"Slack message failed: {response.get('error')}")
        return str(response.get("ts") or "")
