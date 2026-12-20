from __future__ import annotations

import logging

import pytest

from clients.slack_bot.secrets import (
    GITHUB_TOKEN,
    KEYRING_SERVICE,
    SLACK_APP_TOKEN,
    SLACK_BOT_TOKEN,
    RedactingFilter,
    SecretsError,
    Tokens,
    credential_presence,
    load_tokens,
)
from tests.clients.slack_bot.fakes import FakeKeyring


def test_tokens_come_from_keyring() -> None:
    fake = FakeKeyring(
        values={
            (KEYRING_SERVICE, SLACK_BOT_TOKEN): "xoxb-secret-bot",
            (KEYRING_SERVICE, SLACK_APP_TOKEN): "xapp-secret-app",
            (KEYRING_SERVICE, GITHUB_TOKEN): "github_pat_secret",
        }
    )

    tokens = load_tokens(fake)

    assert tokens.slack_bot_token == "xoxb-secret-bot"
    assert tokens.slack_app_token == "xapp-secret-app"
    assert tokens.github_token == "github_pat_secret"
    assert fake.calls == [
        (KEYRING_SERVICE, SLACK_BOT_TOKEN),
        (KEYRING_SERVICE, SLACK_APP_TOKEN),
        (KEYRING_SERVICE, GITHUB_TOKEN),
    ]
    assert "secret" not in repr(tokens)

    fake.values = {(KEYRING_SERVICE, SLACK_BOT_TOKEN): "xoxb-only"}
    with pytest.raises(SecretsError, match="slack-app-token") as exc:
        load_tokens(fake)
    assert "xoxb-only" not in str(exc.value)


def test_tokens_come_from_credentials_directory(tmp_path) -> None:
    for account, value in (
        (SLACK_BOT_TOKEN, "xoxb-cred"),
        (SLACK_APP_TOKEN, "xapp-cred"),
        (GITHUB_TOKEN, "github_pat_cred"),
    ):
        (tmp_path / account).write_text(value + "\n")

    fake = FakeKeyring()
    tokens = load_tokens(fake, env={"CREDENTIALS_DIRECTORY": str(tmp_path)})

    assert tokens.slack_bot_token == "xoxb-cred"
    assert tokens.slack_app_token == "xapp-cred"
    assert tokens.github_token == "github_pat_cred"
    assert fake.calls == []

    (tmp_path / GITHUB_TOKEN).unlink()
    with pytest.raises(SecretsError, match="github-token"):
        load_tokens(fake, env={"CREDENTIALS_DIRECTORY": str(tmp_path)})
    assert fake.calls == []


def test_credential_presence_reports_only_booleans(tmp_path) -> None:
    for account, value in (
        (SLACK_BOT_TOKEN, "xoxb-secret"),
        (SLACK_APP_TOKEN, "xapp-secret"),
        (GITHUB_TOKEN, "github_pat_secret"),
    ):
        (tmp_path / account).write_text(value + "\n")

    presence = credential_presence(env={"CREDENTIALS_DIRECTORY": str(tmp_path)})

    assert presence == {
        SLACK_BOT_TOKEN: True,
        SLACK_APP_TOKEN: True,
        GITHUB_TOKEN: True,
    }
    assert all(isinstance(value, bool) for value in presence.values())

    (tmp_path / GITHUB_TOKEN).unlink()
    missing = credential_presence(env={"CREDENTIALS_DIRECTORY": str(tmp_path)})
    assert missing == {
        SLACK_BOT_TOKEN: True,
        SLACK_APP_TOKEN: True,
        GITHUB_TOKEN: False,
    }


def test_credential_presence_keyring_and_failures() -> None:
    fake = FakeKeyring(
        values={
            ("markets-slack-bot", SLACK_BOT_TOKEN): "xoxb-secret",
            ("markets-slack-bot", SLACK_APP_TOKEN): "xapp-secret",
        }
    )
    assert credential_presence(fake, env={}) == {
        SLACK_BOT_TOKEN: True,
        SLACK_APP_TOKEN: True,
        GITHUB_TOKEN: False,
    }

    class BrokenKeyring:
        def get_password(self, service: str, account: str) -> str | None:
            raise RuntimeError("keyring locked")

    assert credential_presence(BrokenKeyring(), env={}) == {
        SLACK_BOT_TOKEN: False,
        SLACK_APP_TOKEN: False,
        GITHUB_TOKEN: False,
    }


def test_logs_redact_tokens() -> None:
    tokens = Tokens(
        slack_bot_token="xoxb-secret-bot",
        slack_app_token="xapp-secret-app",
        github_token="github_pat_secret",
    )
    record = logging.LogRecord(
        name="clients.slack_bot",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="failed with token=%s",
        args=(tokens.github_token,),
        exc_info=None,
    )
    record.http_headers = {"Authorization": f"Bearer {tokens.slack_bot_token}"}

    assert RedactingFilter(tokens).filter(record) is True
    assert "github_pat_secret" not in record.getMessage()
    assert "xoxb-secret-bot" not in record.http_headers["Authorization"]
    assert "[REDACTED]" in record.getMessage()
    assert "[REDACTED]" in record.http_headers["Authorization"]
