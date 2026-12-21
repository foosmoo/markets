"""Local configuration for the Slack bot."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


class ConfigError(Exception):
    """Raised when the local configuration is missing or invalid."""


@dataclass(frozen=True)
class BotConfig:
    repo: str
    channel_ids: frozenset[str]
    user_ids: frozenset[str]
    config_path: Path | None = None
    job_timeout_minutes: int = 30
    heartbeat_minutes: int = 10
    worktree_retention_days: int = 7
    state_db: Path | None = None


def default_config_path(env: Mapping[str, str] | None = None) -> Path:
    values = os.environ if env is None else env
    base = values.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "markets-bot" / "config.toml"


def default_state_db_path(env: Mapping[str, str] | None = None) -> Path:
    values = os.environ if env is None else env
    base = values.get("XDG_STATE_HOME")
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / "markets-bot" / "jobs.sqlite3"


def _parse_id_list(value: Any, field: str, source: str) -> frozenset[str]:
    if not isinstance(value, list) or not value:
        raise ConfigError(f"{source}: {field} must be a non-empty list of strings")
    result: set[str] = set()
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ConfigError(f"{source}: {field} must contain non-empty strings")
        result.add(item.strip())
    return frozenset(result)


def _parse_env_list(value: str, field: str) -> frozenset[str]:
    items = frozenset(part.strip() for part in value.split(",") if part.strip())
    if not items:
        raise ConfigError(f"{field} must contain at least one id")
    return items


def _validate_repo(value: Any, source: str) -> str:
    if not isinstance(value, str) or "/" not in value:
        raise ConfigError(f"{source}: repo must be in owner/name form")
    owner, name = value.split("/", 1)
    if not owner.strip() or not name.strip():
        raise ConfigError(f"{source}: repo must be in owner/name form")
    return value.strip()


def _positive_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConfigError(f"{field} must be a positive integer")
    return value


def _parse_state_db(value: Any, field: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{field} must be a non-empty path string")
    return Path(value).expanduser()


def load_config(
    path: Path | None = None, env: Mapping[str, str] | None = None
) -> BotConfig:
    values = os.environ if env is None else env
    config_path = Path(path) if path is not None else default_config_path(values)
    try:
        raw = config_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Cannot read config file {config_path}: {exc}") from exc
    try:
        data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"Invalid TOML in {config_path}: {exc}") from exc

    source = str(config_path)
    for field in ("repo", "channel_ids", "user_ids"):
        if field not in data:
            raise ConfigError(f"{source}: missing required field {field}")

    repo = _validate_repo(data["repo"], source)
    channel_ids = _parse_id_list(data["channel_ids"], "channel_ids", source)
    user_ids = _parse_id_list(data["user_ids"], "user_ids", source)

    job_timeout_minutes = _positive_int(
        data.get("job_timeout_minutes", 30), "job_timeout_minutes"
    )
    heartbeat_minutes = _positive_int(
        data.get("heartbeat_minutes", 10), "heartbeat_minutes"
    )
    worktree_retention_days = _positive_int(
        data.get("worktree_retention_days", 7), "worktree_retention_days"
    )
    if "state_db" in data:
        state_db = _parse_state_db(data["state_db"], "state_db")
    else:
        state_db = default_state_db_path(values)

    override_repo = values.get("MARKETS_BOT_REPO")
    if override_repo:
        repo = _validate_repo(override_repo, "MARKETS_BOT_REPO")
    override_channels = values.get("MARKETS_BOT_CHANNEL_IDS")
    if override_channels:
        channel_ids = _parse_env_list(override_channels, "MARKETS_BOT_CHANNEL_IDS")
    override_users = values.get("MARKETS_BOT_USER_IDS")
    if override_users:
        user_ids = _parse_env_list(override_users, "MARKETS_BOT_USER_IDS")

    return BotConfig(
        repo=repo,
        channel_ids=channel_ids,
        user_ids=user_ids,
        config_path=config_path,
        job_timeout_minutes=job_timeout_minutes,
        heartbeat_minutes=heartbeat_minutes,
        worktree_retention_days=worktree_retention_days,
        state_db=state_db,
    )
