"""Slack Bolt adapter for the markets bot."""

from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path

from clients.slack_bot.commands import CommandHandler
from clients.slack_bot.config import default_state_db_path, load_config
from clients.slack_bot.github import GitHubClient
from clients.slack_bot.health import HealthChecker, WorkerMonitor
from clients.slack_bot.issue_intake import (
    ACTION_ISSUE_CANCEL,
    ACTION_ISSUE_CONFIRM,
    IssueIntakeService,
)
from clients.slack_bot.issue_store import IssueStore
from clients.slack_bot.job_runner import (
    ACTION_CANCEL_BUILD,
    ACTION_CONFIRM_BUILD,
    ACTION_PERMISSION_DECISION,
    JobRunner,
)
from clients.slack_bot.job_store import JobStore
from clients.slack_bot.messaging import SlackMessenger
from clients.slack_bot.opencode import OpenCodeHarness
from clients.slack_bot.secrets import (
    RedactingFilter,
    credential_presence,
    load_tokens,
)
from clients.slack_bot.worktree import WorktreeManager


def build_app(
    handler,
    bot_token: str,
    app_factory=None,
    job_service=None,
    issue_service=None,
):
    if app_factory is None:
        from slack_bolt import App

        app_factory = App
    app = app_factory(token=bot_token)

    @app.command("/markets")
    def handle_command(ack, command, respond):
        ack()
        reply = handler.handle(
            command.get("text", ""),
            channel_id=command.get("channel_id", ""),
            user_id=command.get("user_id", ""),
            trigger_id=str(command.get("trigger_id") or ""),
        )
        kwargs = {"text": reply.text, "response_type": reply.response_type}
        if reply.blocks:
            kwargs["blocks"] = list(reply.blocks)
        respond(**kwargs)

    if job_service is not None:

        def make_action_handler(action_id: str):
            def handle_action(ack, body, action, respond):
                ack()
                reply = job_service.handle_action(
                    action_id,
                    str(action.get("value") or ""),
                    channel_id=str((body.get("channel") or {}).get("id") or ""),
                    user_id=str((body.get("user") or {}).get("id") or ""),
                )
                respond(
                    text=reply.text,
                    response_type=reply.response_type,
                )

            return handle_action

        for action_id in (
            ACTION_CONFIRM_BUILD,
            ACTION_CANCEL_BUILD,
            ACTION_PERMISSION_DECISION,
        ):
            app.action(action_id)(make_action_handler(action_id))

        @app.event("message")
        def handle_message(event):
            if event.get("bot_id") or event.get("subtype"):
                return
            thread_ts = event.get("thread_ts")
            channel_id = event.get("channel")
            user_id = event.get("user")
            text = event.get("text")
            if thread_ts and channel_id and user_id and text:
                job_service.handle_thread_reply(
                    str(channel_id), str(thread_ts), str(user_id), str(text)
                )

    if issue_service is not None:

        def make_issue_action_handler(action_id: str):
            def handle_action(ack, body, action, respond):
                ack()
                reply = issue_service.handle_action(
                    action_id,
                    str(action.get("value") or ""),
                    channel_id=str((body.get("channel") or {}).get("id") or ""),
                    user_id=str((body.get("user") or {}).get("id") or ""),
                )
                kwargs = {"text": reply.text, "response_type": reply.response_type}
                if reply.blocks:
                    kwargs["blocks"] = list(reply.blocks)
                respond(**kwargs)

            return handle_action

        for action_id in (ACTION_ISSUE_CONFIRM, ACTION_ISSUE_CANCEL):
            app.action(action_id)(make_issue_action_handler(action_id))

    return app


def configure_logging(tokens=None, stream=None) -> logging.Logger:
    logger = logging.getLogger("clients.slack_bot")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S")
    )
    logger.addHandler(handler)
    if tokens is not None and not any(
        isinstance(item, RedactingFilter) for item in logger.filters
    ):
        logger.addFilter(RedactingFilter(tokens))
    return logger


def serve() -> None:
    config = load_config()
    tokens = load_tokens()
    logger = configure_logging(tokens)
    logger.info("Starting markets bot for %s", config.repo)

    github = GitHubClient(config.repo, tokens.github_token)
    state_db = config.state_db or default_state_db_path()
    store = JobStore(state_db)
    harness = OpenCodeHarness.from_service_file()

    from slack_sdk import WebClient

    messenger = SlackMessenger(WebClient(token=tokens.slack_bot_token))
    issue_service = IssueIntakeService(
        config,
        IssueStore(state_db),
        github,
        messenger,
    )
    worktree = WorktreeManager(
        repo_root=Path.cwd(),
        worktrees_root=Path(state_db).parent / "worktrees",
    )
    runner = JobRunner(
        config,
        store,
        github,
        harness,
        messenger,
        worktree,
    )
    runner.recover()

    stop = threading.Event()
    worker_monitor = WorkerMonitor()

    def worker_loop() -> None:
        while not stop.is_set():
            try:
                runner.tick()
            except Exception as exc:
                logger.exception("Build worker tick failed")
                worker_monitor.failure(exc)
            else:
                worker_monitor.tick()
            stop.wait(1.0)

    worker_monitor.started()
    threading.Thread(
        target=worker_loop,
        name="markets-bot-worker",
        daemon=True,
    ).start()

    health = HealthChecker(
        config,
        store,
        opencode_probe=lambda: harness.info().version,
        worker=worker_monitor,
        credentials_probe=credential_presence,
    )
    handler = CommandHandler(
        config,
        github,
        jobs=runner,
        health=health,
        issue_intake=issue_service,
    )
    app = build_app(
        handler,
        tokens.slack_bot_token,
        job_service=runner,
        issue_service=issue_service,
    )

    from slack_bolt.adapter.socket_mode import SocketModeHandler

    SocketModeHandler(app, tokens.slack_app_token).start()
