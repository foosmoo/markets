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

    config = load_config(path, env={})

    assert config == BotConfig(
        repo="foosmoo/markets",
        channel_ids=frozenset({"C1", "C2"}),
        user_ids=frozenset({"U1"}),
        config_path=path,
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
