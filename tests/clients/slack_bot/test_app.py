from __future__ import annotations

import io
import logging

from clients.slack_bot.app import build_app, configure_logging
from clients.slack_bot.commands import Reply
from clients.slack_bot.secrets import Tokens


class StubHandler:
    def __init__(self) -> None:
        self.calls = []

    def handle(
        self, text: str, *, channel_id: str, user_id: str, trigger_id: str = ""
    ) -> Reply:
        self.calls.append((text, channel_id, user_id, trigger_id))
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
        command={
            "text": "prs",
            "channel_id": "C1",
            "user_id": "U1",
            "trigger_id": "T1",
        },
        respond=lambda **kwargs: events.append(("respond", kwargs)),
    )

    assert events[0] == "ack"
    assert events[1] == ("respond", {"text": "ok", "response_type": "ephemeral"})
    assert handler.calls == [("prs", "C1", "U1", "T1")]


class FakeActionApp:
    def __init__(self, token: str) -> None:
        self.token = token
        self.commands = {}
        self.actions = {}
        self.events = {}

    def command(self, name: str):
        def decorator(fn):
            self.commands[name] = fn
            return fn

        return decorator

    def action(self, name: str):
        def decorator(fn):
            self.actions[name] = fn
            return fn

        return decorator

    def event(self, name: str):
        def decorator(fn):
            self.events[name] = fn
            return fn

        return decorator


class StubJobService:
    def __init__(self) -> None:
        self.actions = []
        self.messages = []

    def handle_action(
        self,
        action_id: str,
        value: str,
        *,
        channel_id: str,
        user_id: str,
    ) -> Reply:
        self.actions.append((action_id, value, channel_id, user_id))
        return Reply("action ok", "ephemeral")

    def handle_thread_reply(
        self,
        channel_id: str,
        thread_ts: str,
        user_id: str,
        text: str,
    ) -> None:
        self.messages.append((channel_id, thread_ts, user_id, text))


class StubIssueService:
    def __init__(self) -> None:
        self.actions = []

    def handle_action(
        self,
        action_id: str,
        value: str,
        *,
        channel_id: str,
        user_id: str,
    ) -> Reply:
        self.actions.append((action_id, value, channel_id, user_id))
        return Reply("issue action ok", "ephemeral")


def test_app_action_and_message_wiring() -> None:
    handler = StubHandler()
    jobs = StubJobService()
    issues = StubIssueService()
    app = build_app(
        handler,
        "xoxb-test",
        app_factory=FakeActionApp,
        job_service=jobs,
        issue_service=issues,
    )

    for action_id in (
        "markets_confirm_build",
        "markets_cancel_build",
        "markets_permission_decision",
        "markets_issue_confirm",
        "markets_issue_cancel",
    ):
        assert action_id in app.actions

    events = []
    app.actions["markets_confirm_build"](
        ack=lambda: events.append("ack"),
        body={"user": {"id": "U1"}, "channel": {"id": "C1"}},
        action={"value": "confirmation-1"},
        respond=lambda **kwargs: events.append(("respond", kwargs)),
    )
    assert events[0] == "ack"
    assert events[1] == (
        "respond",
        {"text": "action ok", "response_type": "ephemeral"},
    )
    assert jobs.actions == [("markets_confirm_build", "confirmation-1", "C1", "U1")]

    app.actions["markets_issue_confirm"](
        ack=lambda: events.append("ack"),
        body={"user": {"id": "U1"}, "channel": {"id": "C1"}},
        action={"value": "request-1"},
        respond=lambda **kwargs: events.append(("respond", kwargs)),
    )
    assert issues.actions == [("markets_issue_confirm", "request-1", "C1", "U1")]

    app.events["message"](
        {
            "channel": "C1",
            "thread_ts": "1700.0001",
            "user": "U1",
            "text": "my answer",
        }
    )
    assert jobs.messages == [("C1", "1700.0001", "U1", "my answer")]

    app.events["message"](
        {
            "channel": "C1",
            "thread_ts": "1700.0001",
            "user": "U1",
            "text": "bot text",
            "bot_id": "B1",
        }
    )
    assert len(jobs.messages) == 1


def test_configure_logging_outputs_redacted_stdout() -> None:
    stream = io.StringIO()
    tokens = Tokens(
        slack_bot_token="xoxb-secret",
        slack_app_token="xapp-secret",
        github_token="github_pat_secret",
    )
    logger = logging.getLogger("clients.slack_bot")
    old_handlers = list(logger.handlers)
    old_filters = list(logger.filters)
    old_propagate = logger.propagate
    old_level = logger.level
    try:
        logger.handlers.clear()
        logger.filters.clear()
        logger.propagate = True
        logger = configure_logging(tokens, stream=stream)
        logger.info("Job #1 used token=%s", tokens.github_token)
        output = stream.getvalue()
        assert "INFO" in output
        assert "Job #1" in output
        assert "github_pat_secret" not in output
        assert "[REDACTED]" in output
    finally:
        logger.handlers[:] = old_handlers
        logger.filters[:] = old_filters
        logger.propagate = old_propagate
        logger.setLevel(old_level)
