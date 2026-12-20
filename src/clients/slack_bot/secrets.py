"""Keyring token lookup and log redaction."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

KEYRING_SERVICE = "markets-slack-bot"
SLACK_BOT_TOKEN = "slack-bot-token"
SLACK_APP_TOKEN = "slack-app-token"
GITHUB_TOKEN = "github-token"
CREDENTIAL_ACCOUNTS = (SLACK_BOT_TOKEN, SLACK_APP_TOKEN, GITHUB_TOKEN)


class SecretsError(Exception):
    """Raised when a required keyring token is missing."""


@dataclass(frozen=True)
class Tokens:
    slack_bot_token: str = field(repr=False)
    slack_app_token: str = field(repr=False)
    github_token: str = field(repr=False)

    def values(self) -> tuple[str, str, str]:
        return (self.slack_bot_token, self.slack_app_token, self.github_token)


def load_tokens(
    keyring_module: Any | None = None,
    env: Mapping[str, str] | None = None,
) -> Tokens:
    values = os.environ if env is None else env
    found: dict[str, str] = {}
    credentials_dir = values.get("CREDENTIALS_DIRECTORY")
    if credentials_dir:
        directory = Path(credentials_dir)
        for account in CREDENTIAL_ACCOUNTS:
            path = directory / account
            try:
                value = path.read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise SecretsError(
                    f"Missing credential {account} in {directory}."
                ) from exc
            if not value:
                raise SecretsError(f"Empty credential {account} in {directory}.")
            found[account] = value
    else:
        if keyring_module is None:
            import keyring

            keyring_module = keyring
        for account in CREDENTIAL_ACCOUNTS:
            value = keyring_module.get_password(KEYRING_SERVICE, account)
            if not value:
                raise SecretsError(
                    f"Missing keyring entry {account} in service {KEYRING_SERVICE}."
                )
            found[account] = value
    return Tokens(
        slack_bot_token=found[SLACK_BOT_TOKEN],
        slack_app_token=found[SLACK_APP_TOKEN],
        github_token=found[GITHUB_TOKEN],
    )


def credential_presence(
    keyring_module: Any | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, bool]:
    values = os.environ if env is None else env
    present = {account: False for account in CREDENTIAL_ACCOUNTS}
    credentials_dir = values.get("CREDENTIALS_DIRECTORY")
    if credentials_dir:
        directory = Path(credentials_dir)
        for account in CREDENTIAL_ACCOUNTS:
            try:
                value = (directory / account).read_text(encoding="utf-8").strip()
            except OSError:
                continue
            present[account] = bool(value)
        return present
    if keyring_module is None:
        try:
            import keyring
        except Exception:
            return present
        keyring_module = keyring
    for account in CREDENTIAL_ACCOUNTS:
        try:
            value = keyring_module.get_password(KEYRING_SERVICE, account)
        except Exception:
            continue
        present[account] = bool(value)
    return present


def redact(text: str, secrets: Iterable[str]) -> str:
    result = text
    for secret in secrets:
        if secret:
            result = result.replace(secret, "[REDACTED]")
    return result


def _redact_value(value: Any, secrets: tuple[str, ...]) -> Any:
    if isinstance(value, str):
        return redact(value, secrets)
    if isinstance(value, tuple):
        return tuple(_redact_value(item, secrets) for item in value)
    if isinstance(value, list):
        return [_redact_value(item, secrets) for item in value]
    if isinstance(value, dict):
        return {key: _redact_value(item, secrets) for key, item in value.items()}
    return value


class RedactingFilter(logging.Filter):
    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        self.secrets = tuple(value for value in tokens.values() if value)

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact(record.msg, self.secrets)
        if record.args:
            record.args = _redact_value(record.args, self.secrets)
        for name in ("http_headers", "headers", "token"):
            if hasattr(record, name):
                setattr(
                    record, name, _redact_value(getattr(record, name), self.secrets)
                )
        return True
