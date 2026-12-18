"""Slack Bolt adapter for the markets bot."""

from __future__ import annotations

import logging

from clients.slack_bot.commands import CommandHandler
from clients.slack_bot.config import load_config
from clients.slack_bot.github import GitHubClient
from clients.slack_bot.secrets import RedactingFilter, load_tokens


def build_app(handler, bot_token: str, app_factory=None):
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
        )
        respond(text=reply.text, response_type=reply.response_type)

    return app


def serve() -> None:
    config = load_config()
    tokens = load_tokens()
    logger = logging.getLogger("clients.slack_bot")
    if not any(isinstance(item, RedactingFilter) for item in logger.filters):
        logger.addFilter(RedactingFilter(tokens))
    logger.info("Starting markets bot for %s", config.repo)

    github = GitHubClient(config.repo, tokens.github_token)
    handler = CommandHandler(config, github)
    app = build_app(handler, tokens.slack_bot_token)

    from slack_bolt.adapter.socket_mode import SocketModeHandler

    SocketModeHandler(app, tokens.slack_app_token).start()
