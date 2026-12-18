"""Opt-in live test for the Slack bot.

Requires MARKETS_E2E=1, the local config file and keyring tokens. It checks
Slack credentials, reads live GitHub status and posts then deletes one test
message in the configured channel.
"""

from __future__ import annotations

import httpx
import pytest
from slack_sdk import WebClient

from clients.slack_bot.commands import CommandHandler
from clients.slack_bot.config import load_config
from clients.slack_bot.github import GitHubClient
from clients.slack_bot.secrets import load_tokens
from tests.e2e_gate import LIVE

pytestmark = LIVE


def test_live_status_round_trip() -> None:
    try:
        config = load_config()
        tokens = load_tokens()
    except Exception as exc:
        pytest.skip(f"live prerequisites missing: {exc}")

    bot = WebClient(token=tokens.slack_bot_token)
    auth = bot.auth_test()
    assert auth["ok"]

    response = httpx.post(
        "https://slack.com/api/apps.connections.open",
        headers={"Authorization": f"Bearer {tokens.slack_app_token}"},
        timeout=10.0,
    )
    assert response.status_code == 200
    assert response.json().get("ok"), response.json().get("error")

    github = GitHubClient(config.repo, tokens.github_token)
    channel_id = sorted(config.channel_ids)[0]
    user_id = sorted(config.user_ids)[0]
    reply = CommandHandler(config, github).handle(
        "prs", channel_id=channel_id, user_id=user_id
    )
    assert reply.response_type == "in_channel"

    posted = bot.chat_postMessage(
        channel=channel_id,
        text=f"[live test] {reply.text}",
    )
    assert posted["ok"]
    try:
        assert posted["ts"]
    finally:
        deleted = bot.chat_delete(channel=channel_id, ts=posted["ts"])
        assert deleted["ok"]
