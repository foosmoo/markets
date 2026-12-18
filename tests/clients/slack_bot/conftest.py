"""Shared fixtures for the Slack bot tests."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from clients.slack_bot.config import BotConfig

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc)


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture
def config() -> BotConfig:
    return BotConfig(
        repo="foosmoo/markets",
        channel_ids=frozenset({"C1"}),
        user_ids=frozenset({"U1"}),
    )


@pytest.fixture
def now() -> datetime:
    return NOW
