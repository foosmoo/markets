from __future__ import annotations

from clients.slack_bot.app import build_app
from clients.slack_bot.commands import Reply


class StubHandler:
    def __init__(self) -> None:
        self.calls = []

    def handle(self, text: str, *, channel_id: str, user_id: str) -> Reply:
        self.calls.append((text, channel_id, user_id))
        return Reply("ok", "ephemeral")


class FakeApp:
    def __init__(self, token: str) -> None:
        self.token = token
        self.commands = {}

    def command(self, name: str):
        def decorator(fn):
            self.commands[name] = fn
            return fn

        return decorator


def test_app_wiring() -> None:
    handler = StubHandler()
    app = build_app(handler, "xoxb-test", app_factory=FakeApp)
    assert app.token == "xoxb-test"
    callback = app.commands["/markets"]

    events = []
    callback(
        ack=lambda: events.append("ack"),
        command={"text": "prs", "channel_id": "C1", "user_id": "U1"},
        respond=lambda **kwargs: events.append(("respond", kwargs)),
    )

    assert events[0] == "ack"
    assert events[1] == ("respond", {"text": "ok", "response_type": "ephemeral"})
    assert handler.calls == [("prs", "C1", "U1")]
