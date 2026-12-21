from __future__ import annotations

import pytest

from clients.slack_bot.messaging import SlackError, SlackMessenger


class FakeSlackClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.response: dict = {"ok": True}
        self.error: Exception | None = None

    def _call(self, method: str, **kwargs):
        self.calls.append((method, kwargs))
        if self.error:
            raise self.error
        return self.response

    def chat_postMessage(self, **kwargs):
        return self._call("chat_postMessage", **kwargs)

    def chat_update(self, **kwargs):
        return self._call("chat_update", **kwargs)

    def chat_getPermalink(self, **kwargs):
        return self._call("chat_getPermalink", **kwargs)


def test_messenger_post_update_and_permalink() -> None:
    client = FakeSlackClient()
    client.response = {"ok": True, "ts": "1700.0001"}
    messenger = SlackMessenger(client)
    assert messenger.post("C1", "hello") == "1700.0001"

    client.response = {"ok": True}
    messenger.update("C1", "1700.0001", "updated")

    client.response = {"ok": True, "permalink": "https://slack.test/p1"}
    assert messenger.permalink("C1", "1700.0001") == "https://slack.test/p1"
    assert client.calls == [
        ("chat_postMessage", {"channel": "C1", "text": "hello"}),
        ("chat_update", {"channel": "C1", "ts": "1700.0001", "text": "updated"}),
        ("chat_getPermalink", {"channel": "C1", "message_ts": "1700.0001"}),
    ]


def test_messenger_errors_are_wrapped() -> None:
    client = FakeSlackClient()
    messenger = SlackMessenger(client)
    client.response = {"ok": False, "error": "channel_not_found"}
    with pytest.raises(SlackError, match="channel_not_found"):
        messenger.post("C1", "hello")
    with pytest.raises(SlackError, match="channel_not_found"):
        messenger.update("C1", "1.0", "hello")
    with pytest.raises(SlackError, match="channel_not_found"):
        messenger.permalink("C1", "1.0")
