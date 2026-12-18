from __future__ import annotations

import httpx

from clients.slack_bot.commands import CommandHandler
from clients.slack_bot.github import GitHubClient
from tests.clients.slack_bot.conftest import NOW


def make_handler(config, handler) -> CommandHandler:
    client = GitHubClient(
        repo="foosmoo/markets",
        token="github_pat_test",
        transport=httpx.MockTransport(handler),
    )
    return CommandHandler(config, client, now=lambda: NOW)


def test_github_failures_degrade(config) -> None:
    cases = [
        (
            "timeout",
            lambda request: (_ for _ in ()).throw(
                httpx.ReadTimeout("timed out", request=request)
            ),
            ["unavailable", "timed out"],
        ),
        (
            "500",
            lambda request: httpx.Response(500, json={"message": "boom"}),
            ["unavailable", "500"],
        ),
        (
            "401",
            lambda request: httpx.Response(401, json={"message": "Bad credentials"}),
            ["authentication failed"],
        ),
        (
            "403",
            lambda request: httpx.Response(403, json={"message": "Forbidden"}),
            ["access denied"],
        ),
        (
            "rate",
            lambda request: httpx.Response(
                403,
                json={"message": "API rate limit exceeded"},
                headers={"x-ratelimit-remaining": "0"},
            ),
            ["rate limit"],
        ),
        (
            "429",
            lambda request: httpx.Response(429, json={"message": "slow down"}),
            ["rate limit"],
        ),
        (
            "bad json",
            lambda request: httpx.Response(200, content=b"not json"),
            ["invalid response"],
        ),
    ]

    for label, handler, expected in cases:
        reply = make_handler(config, handler).handle(
            "prs", channel_id="C1", user_id="U1"
        )
        assert reply.response_type == "ephemeral", label
        text = reply.text.lower()
        for phrase in expected:
            assert phrase in text, (label, text)
        assert "github_pat_test" not in reply.text
        assert "Open pull requests" not in reply.text
