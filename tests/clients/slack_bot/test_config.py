from __future__ import annotations

from pathlib import Path

import pytest

from clients.slack_bot.config import (
    BotConfig,
    ConfigError,
    default_config_path,
    load_config,
)


def test_config_file_load(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        'repo = "foosmoo/markets"\nchannel_ids = ["C1", "C2"]\nuser_ids = ["U1"]\n'
    )

    config = load_config(path, env={"XDG_STATE_HOME": str(tmp_path / "state")})

    assert config == BotConfig(
        repo="foosmoo/markets",
        channel_ids=frozenset({"C1", "C2"}),
        user_ids=frozenset({"U1"}),
        config_path=path,
        job_timeout_minutes=30,
        heartbeat_minutes=10,
        state_db=tmp_path / "state" / "markets-bot" / "jobs.sqlite3",
    )
    assert config.config_path == path


def test_config_env_override_and_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        'repo = "foosmoo/markets"\nchannel_ids = ["C1"]\nuser_ids = ["U1"]\n'
    )

    config = load_config(
        path,
        env={
            "MARKETS_BOT_REPO": "other/repo",
            "MARKETS_BOT_CHANNEL_IDS": " C2, C3 ",
            "MARKETS_BOT_USER_IDS": " U2 ",
        },
    )
    assert config.repo == "other/repo"
    assert config.channel_ids == frozenset({"C2", "C3"})
    assert config.user_ids == frozenset({"U2"})

    missing = tmp_path / "missing.toml"
    with pytest.raises(ConfigError, match=str(missing)):
        load_config(missing, env={})

    path.write_text('repo = "foosmoo/markets"\nchannel_ids = ["C1"]\n')
    with pytest.raises(ConfigError, match="user_ids"):
        load_config(path, env={})

    path.write_text("not = [valid")
    with pytest.raises(ConfigError):
        load_config(path, env={})

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert default_config_path() == tmp_path / "markets-bot" / "config.toml"


def test_worktree_retention_config(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        'repo = "foosmoo/markets"\n'
        'channel_ids = ["C1"]\n'
        'user_ids = ["U1"]\n'
        "worktree_retention_days = 14\n"
    )
    config = load_config(path, env={"XDG_STATE_HOME": str(tmp_path / "state")})
    assert config.worktree_retention_days == 14

    for bad in (
        "worktree_retention_days = 0",
        "worktree_retention_days = -1",
        "worktree_retention_days = true",
        "worktree_retention_days = 'soon'",
    ):
        path.write_text(
            'repo = "foosmoo/markets"\n'
            'channel_ids = ["C1"]\n'
            'user_ids = ["U1"]\n'
            f"{bad}\n"
        )
        with pytest.raises(ConfigError, match="worktree_retention_days"):
            load_config(path, env={"XDG_STATE_HOME": str(tmp_path / "state")})


def test_job_config_defaults_and_overrides(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        'repo = "foosmoo/markets"\nchannel_ids = ["C1"]\nuser_ids = ["U1"]\n'
    )
    state_home = tmp_path / "state"

    config = load_config(path, env={"XDG_STATE_HOME": str(state_home)})
    assert config.job_timeout_minutes == 30
    assert config.heartbeat_minutes == 10
    assert config.worktree_retention_days == 7
    assert config.state_db == state_home / "markets-bot" / "jobs.sqlite3"

    custom_db = tmp_path / "custom" / "jobs.sqlite3"
    path.write_text(
        'repo = "foosmoo/markets"\n'
        'channel_ids = ["C1"]\n'
        'user_ids = ["U1"]\n'
        "job_timeout_minutes = 45\n"
        "heartbeat_minutes = 5\n"
        f'state_db = "{custom_db}"\n'
    )
    config = load_config(path, env={"XDG_STATE_HOME": str(state_home)})
    assert config.job_timeout_minutes == 45
    assert config.heartbeat_minutes == 5
    assert config.state_db == custom_db

    for bad in (
        "job_timeout_minutes = 0",
        "job_timeout_minutes = true",
        "job_timeout_minutes = 'soon'",
        "heartbeat_minutes = 0",
        "heartbeat_minutes = -1",
        "state_db = 42",
    ):
        path.write_text(
            'repo = "foosmoo/markets"\n'
            'channel_ids = ["C1"]\n'
            'user_ids = ["U1"]\n'
            f"{bad}\n"
        )
        with pytest.raises(ConfigError, match=bad.split(" =")[0]):
            load_config(path, env={"XDG_STATE_HOME": str(state_home)})
