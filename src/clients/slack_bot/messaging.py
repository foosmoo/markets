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

    def update(
        self,
        channel_id: str,
        ts: str,
        text: str,
        *,
        blocks: tuple[dict[str, Any], ...] | list[dict[str, Any]] | None = None,
    ) -> None:
        kwargs: dict[str, Any] = {"channel": channel_id, "ts": ts, "text": text}
        if blocks:
            kwargs["blocks"] = list(blocks)
        try:
            response = self.client.chat_update(**kwargs)
        except Exception as exc:
            raise SlackError(f"Slack message update failed: {exc}") from exc
        if not response.get("ok"):
            raise SlackError(f"Slack message update failed: {response.get('error')}")

    def permalink(self, channel_id: str, ts: str) -> str:
        try:
            response = self.client.chat_getPermalink(channel=channel_id, message_ts=ts)
        except Exception as exc:
            raise SlackError(f"Slack permalink failed: {exc}") from exc
        if not response.get("ok"):
            raise SlackError(f"Slack permalink failed: {response.get('error')}")
        permalink = response.get("permalink")
        if not isinstance(permalink, str) or not permalink:
            raise SlackError("Slack permalink failed: missing permalink")
        return permalink
