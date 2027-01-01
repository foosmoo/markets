"""Tests for pluggable LLM config, OS keyring secrets, and secret redaction."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.openrouter import OpenRouterModel

from agents.paradex import config as cfg
from tests.paradex.fakes import FakeKeyring as MemoryKeyring, UnavailableKeyring


def test_save_and_load_config_mode_0600_and_rejects_prod(tmp_path: Path) -> None:
    """cfg-1: config.toml persists non-secret settings at mode 0600 and rejects prod."""
    path = tmp_path / "config.toml"
    saved = cfg.save_config(
        path,
        cfg.AgentConfig(
            provider="openai-compatible",
            model="qwen/qwen2.5-72b",
            base_url="http://localhost:11434/v1",
            default_env="testnet",
            require_api_key=False,
        ),
    )
    assert saved == path
    assert stat.S_IMODE(path.stat().st_mode) == 0o600

    loaded = cfg.load_config(path)
    assert loaded.provider == "openai-compatible"
    assert loaded.model == "qwen/qwen2.5-72b"
    assert loaded.base_url == "http://localhost:11434/v1"
    assert loaded.default_env == "testnet"
    assert loaded.require_api_key is False

    bad_env = tmp_path / "bad_env.toml"
    bad_env.write_text('default_env = "prod"\n', encoding="utf-8")
    with pytest.raises(cfg.AgentConfigError, match="mainnet"):
        cfg.load_config(bad_env)


@pytest.mark.parametrize(
    "body",
    [
        'api_key = "sk-plaintext"\n',
        'openrouter_api_key = "sk-or-secret"\n',
        '[auth]\ntoken = "abc"\n',
        '[wallet]\nprivate_key = "0x123"\n',
    ],
)
def test_load_config_rejects_secret_fields(tmp_path: Path, body: str) -> None:
    """cfg-1: config.toml carrying any secret key fails loudly."""
    path = tmp_path / "config.toml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(cfg.AgentConfigError, match="secret|keyring"):
        cfg.load_config(path)


def test_keyring_and_credentials_directory_and_unavailable_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """cfg-1: API keys use markets.paradex_agent keyring or CREDENTIALS_DIRECTORY."""
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    kr = MemoryKeyring()

    cfg.save_api_key("openrouter", "sk-or-test-1234567890", keyring_module=kr)
    assert kr.store[(cfg.KEYRING_SERVICE, "openrouter")] == "sk-or-test-1234567890"
    assert cfg.load_api_key("openrouter", keyring_module=kr) == "sk-or-test-1234567890"
    assert cfg.clear_api_key("openrouter", keyring_module=kr) is True
    assert cfg.clear_api_key("openrouter", keyring_module=kr) is False

    with pytest.raises(cfg.AgentConfigError, match="auth set"):
        cfg.load_api_key("openrouter", keyring_module=kr)

    cred_dir = tmp_path / "creds"
    cred_dir.mkdir()
    (cred_dir / "openrouter").write_text("sk-or-systemd-999999\n", encoding="utf-8")
    assert (
        cfg.load_api_key(
            "openrouter",
            keyring_module=UnavailableKeyring(),
            env={"CREDENTIALS_DIRECTORY": str(cred_dir)},
        )
        == "sk-or-systemd-999999"
    )

    with pytest.raises(cfg.AgentConfigError, match="keyring"):
        cfg.load_api_key("openrouter", keyring_module=UnavailableKeyring(), env={})


def test_build_pydantic_model_swaps_openrouter_and_openai_compatible() -> None:
    """cfg-1: provider/model/base_url swaps cleanly between OpenRouter and OpenAI-compatible."""
    or_model = cfg.build_pydantic_model(
        cfg.AgentConfig(provider="openrouter", model="openai/gpt-4o-mini"),
        api_key="sk-or-fake-key",
    )
    assert isinstance(or_model, OpenRouterModel)
    assert or_model.model_name == "openai/gpt-4o-mini"

    compat_model = cfg.build_pydantic_model(
        cfg.AgentConfig(
            provider="openai-compatible",
            model="llama3.2",
            base_url="http://localhost:11434/v1",
            require_api_key=False,
        ),
        api_key=None,
    )
    assert isinstance(compat_model, OpenAIChatModel)
    assert compat_model.model_name == "llama3.2"

    with pytest.raises(cfg.AgentConfigError, match="base_url"):
        cfg.build_pydantic_model(
            cfg.AgentConfig(provider="openai-compatible", model="llama3.2"),
            api_key="sk-fake",
        )


def test_mask_and_redact_never_leak_raw_keys() -> None:
    """cfg-1: secret helpers mask and redact API keys."""
    secret = "sk-or-v1-supersecret9876"
    masked = cfg.mask_secret(secret)
    assert secret not in masked
    assert masked.endswith("9876")
    assert cfg.mask_secret(None) == "(not set)"
    assert cfg.mask_secret("abcd") == "****"
    assert cfg.redact_secrets(f"error with {secret}", [secret]) == (
        "error with [REDACTED]"
    )


def test_config_validation_and_keyring_edge_errors(tmp_path: Path) -> None:
    """cfg-1 / deg-1: invalid config, bad TOML, empty creds, and keyring errors fail loudly."""
    with pytest.raises(cfg.AgentConfigError, match="unknown provider"):
        cfg.AgentConfig(provider="bogus").validate()
    with pytest.raises(cfg.AgentConfigError, match="non-empty"):
        cfg.AgentConfig(model="  ").validate()
    with pytest.raises(cfg.AgentConfigError, match="unknown default_env"):
        cfg.AgentConfig(default_env="staging").validate()

    bad_toml = tmp_path / "broken.toml"
    bad_toml.write_text("provider = [unterminated", encoding="utf-8")
    with pytest.raises(cfg.AgentConfigError, match="failed to read config"):
        cfg.load_config(bad_toml)

    kr = MemoryKeyring()
    with pytest.raises(cfg.AgentConfigError, match="unknown provider"):
        cfg.save_api_key("bogus", "secret", keyring_module=kr)
    with pytest.raises(cfg.AgentConfigError, match="empty"):
        cfg.save_api_key("openrouter", "   ", keyring_module=kr)

    with pytest.raises(cfg.AgentConfigError, match="requires an API key"):
        cfg.build_pydantic_model(cfg.AgentConfig(provider="openrouter"), api_key=None)
    with pytest.raises(cfg.AgentConfigError, match="requires an API key"):
        cfg.build_pydantic_model(
            cfg.AgentConfig(
                provider="openai-compatible",
                model="llama3.2",
                base_url="http://localhost:11434/v1",
                require_api_key=True,
            ),
            api_key=None,
        )

    cred_dir = tmp_path / "empty_creds"
    cred_dir.mkdir()
    assert (
        cfg.load_api_key(
            "openrouter",
            env={"CREDENTIALS_DIRECTORY": str(cred_dir)},
            required=False,
        )
        is None
    )
    with pytest.raises(cfg.AgentConfigError, match="missing credential"):
        cfg.load_api_key(
            "openrouter",
            env={"CREDENTIALS_DIRECTORY": str(cred_dir)},
            required=True,
        )
    (cred_dir / "openrouter").write_text("   \n", encoding="utf-8")
    assert (
        cfg.load_api_key(
            "openrouter",
            env={"CREDENTIALS_DIRECTORY": str(cred_dir)},
            required=False,
        )
        is None
    )
    with pytest.raises(cfg.AgentConfigError, match="empty credential"):
        cfg.load_api_key(
            "openrouter",
            env={"CREDENTIALS_DIRECTORY": str(cred_dir)},
            required=True,
        )

    class _ExplodingKeyring:
        def get_keyring(self):
            return object()

        def set_password(self, *_a):
            raise RuntimeError("set boom")

        def get_password(self, *_a):
            raise RuntimeError("get boom")

        def delete_password(self, *_a):
            raise RuntimeError("del boom")

    with pytest.raises(cfg.AgentConfigError, match="set boom"):
        cfg.save_api_key("openrouter", "sk-x", keyring_module=_ExplodingKeyring())
    with pytest.raises(cfg.AgentConfigError, match="get boom"):
        cfg.load_api_key("openrouter", keyring_module=_ExplodingKeyring(), env={})
    with pytest.raises(cfg.AgentConfigError, match="get boom"):
        cfg.clear_api_key("openrouter", keyring_module=_ExplodingKeyring())
