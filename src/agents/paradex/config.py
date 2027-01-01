"""Configuration, OS keyring secret management, and pluggable LLM model builder."""

from __future__ import annotations

import os
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

import keyring as _keyring_mod
from keyring.backends import fail as _fail_backend
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.openrouter import OpenRouterModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.providers.openrouter import OpenRouterProvider

KEYRING_SERVICE = "markets.paradex_agent"
DEFAULT_PROVIDER = "openrouter"
DEFAULT_OPENROUTER_MODEL = "anthropic/claude-sonnet-4.5"
DEFAULT_PARADEX_ENV = "testnet"
VALID_PROVIDERS: tuple[str, ...] = ("openrouter", "openai-compatible")
VALID_ENVS: tuple[str, ...] = ("testnet", "mainnet", "nightly")

# Expose keyring module as a module-level seam so tests can monkeypatch it.
keyring: Any = _keyring_mod

_FORBIDDEN_KEY_NAMES = frozenset(
    {
        "api_key",
        "apikey",
        "openrouter_api_key",
        "openai_api_key",
        "anthropic_api_key",
        "token",
        "access_token",
        "secret",
        "password",
        "private_key",
        "l2_private_key",
        "l1_private_key",
    }
)
_ALLOWED_KEY_NAMES = frozenset({"require_api_key"})
_FORBIDDEN_SUFFIXES = ("_api_key", "_apikey", "_secret", "_token", "_private_key")


class AgentConfigError(ValueError):
    """Raised on invalid agent configuration, plaintext secrets, or keyring errors."""


@dataclass(frozen=True)
class AgentConfig:
    """Non-secret LLM endpoint and default environment settings."""

    provider: str = DEFAULT_PROVIDER
    model: str = DEFAULT_OPENROUTER_MODEL
    base_url: str | None = None
    default_env: str = DEFAULT_PARADEX_ENV
    require_api_key: bool = True

    def validate(self) -> AgentConfig:
        provider = (self.provider or "").strip().lower()
        if provider not in VALID_PROVIDERS:
            raise AgentConfigError(
                f"unknown provider {self.provider!r}; expected one of {', '.join(VALID_PROVIDERS)}"
            )
        model = (self.model or "").strip()
        if not model:
            raise AgentConfigError("model must be a non-empty string")
        default_env = (self.default_env or "").strip().lower()
        if default_env == "prod":
            raise AgentConfigError(
                "environment name 'prod' is not supported; use 'mainnet' instead"
            )
        if default_env not in VALID_ENVS:
            raise AgentConfigError(
                f"unknown default_env {self.default_env!r}; expected one of {', '.join(VALID_ENVS)}"
            )
        base_url = (
            self.base_url.strip()
            if isinstance(self.base_url, str) and self.base_url.strip()
            else None
        )
        return AgentConfig(
            provider=provider,
            model=model,
            base_url=base_url,
            default_env=default_env,
            require_api_key=bool(self.require_api_key),
        )


def default_config_path() -> Path:
    """Return ``$XDG_CONFIG_HOME/paradex-agent/config.toml``."""
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "paradex-agent" / "config.toml"


def _reject_secret_keys(mapping: Mapping[str, Any], prefix: str = "") -> None:
    for key, value in mapping.items():
        name = str(key).strip().lower()
        full = f"{prefix}.{name}" if prefix else name
        if name not in _ALLOWED_KEY_NAMES and (
            name in _FORBIDDEN_KEY_NAMES or name.endswith(_FORBIDDEN_SUFFIXES)
        ):
            raise AgentConfigError(
                f"secret field {full!r} is forbidden in config.toml; "
                "store API keys in the OS keyring via `paradex-agent auth set`"
            )
        if isinstance(value, Mapping):
            _reject_secret_keys(value, full)


def load_config(path: Path | None = None) -> AgentConfig:
    """Load non-secret agent settings from TOML, returning defaults when absent."""
    target = path or default_config_path()
    if not target.exists():
        return AgentConfig()
    try:
        raw = tomllib.loads(target.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise AgentConfigError(f"failed to read config {target}: {exc}") from exc
    _reject_secret_keys(raw)
    cfg = AgentConfig(
        provider=str(raw.get("provider", DEFAULT_PROVIDER)),
        model=str(raw.get("model", DEFAULT_OPENROUTER_MODEL)),
        base_url=raw.get("base_url"),
        default_env=str(raw.get("default_env", DEFAULT_PARADEX_ENV)),
        require_api_key=bool(raw.get("require_api_key", True)),
    )
    return cfg.validate()


def _toml_str(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def save_config(path: Path, config: AgentConfig) -> Path:
    """Atomically write non-secret config TOML with file mode 0600."""
    clean = config.validate()
    lines = [
        f"provider = {_toml_str(clean.provider)}",
        f"model = {_toml_str(clean.model)}",
    ]
    if clean.base_url:
        lines.append(f"base_url = {_toml_str(clean.base_url)}")
    lines.append(f"default_env = {_toml_str(clean.default_env)}")
    lines.append(f"require_api_key = {'true' if clean.require_api_key else 'false'}")
    content = "\n".join(lines) + "\n"

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".config-", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        os.chmod(tmp_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise
    os.chmod(path, 0o600)
    return path


def _require_keyring_backend(keyring_module: Any) -> Any:
    try:
        backend = keyring_module.get_keyring()
    except Exception as exc:  # noqa: BLE001
        raise AgentConfigError(
            f"OS keyring backend unavailable for {KEYRING_SERVICE}: {exc}"
        ) from exc
    if isinstance(backend, _fail_backend.Keyring):
        raise AgentConfigError(
            f"OS keyring backend unavailable for {KEYRING_SERVICE}; unlock a keyring backend"
        )
    return keyring_module


def save_api_key(
    provider: str,
    api_key: str,
    *,
    keyring_module: Any | None = None,
) -> None:
    """Store an LLM API key in the OS keyring under ``markets.paradex_agent``."""
    account = (provider or "").strip().lower()
    if account not in VALID_PROVIDERS:
        raise AgentConfigError(
            f"unknown provider {provider!r}; expected one of {', '.join(VALID_PROVIDERS)}"
        )
    cleaned = (api_key or "").strip()
    if not cleaned:
        raise AgentConfigError("API key must not be empty")
    kr = _require_keyring_backend(keyring_module or keyring)
    try:
        kr.set_password(KEYRING_SERVICE, account, cleaned)
    except Exception as exc:  # noqa: BLE001
        raise AgentConfigError(
            f"failed to store API key in OS keyring ({KEYRING_SERVICE}): {exc}"
        ) from exc


def load_api_key(
    provider: str,
    *,
    keyring_module: Any | None = None,
    env: Mapping[str, str] | None = None,
    required: bool = True,
) -> str | None:
    """Load an API key from ``$CREDENTIALS_DIRECTORY`` or OS keyring."""
    account = (provider or "").strip().lower()
    values = os.environ if env is None else env
    cred_dir = values.get("CREDENTIALS_DIRECTORY")
    if cred_dir:
        path = Path(cred_dir) / account
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            if not required:
                return None
            raise AgentConfigError(
                f"missing credential {account} in CREDENTIALS_DIRECTORY ({cred_dir})"
            ) from exc
        if value:
            return value
        if not required:
            return None
        raise AgentConfigError(f"empty credential {account} in {cred_dir}")

    kr = _require_keyring_backend(keyring_module or keyring)
    try:
        value = kr.get_password(KEYRING_SERVICE, account)
    except Exception as exc:  # noqa: BLE001
        raise AgentConfigError(
            f"failed to read API key from OS keyring ({KEYRING_SERVICE}): {exc}"
        ) from exc
    if value:
        return str(value).strip()
    if not required:
        return None
    raise AgentConfigError(
        f"no API key stored for provider {account!r} in OS keyring ({KEYRING_SERVICE}); "
        f"run `paradex-agent auth set --provider {account}`"
    )


def clear_api_key(
    provider: str,
    *,
    keyring_module: Any | None = None,
) -> bool:
    """Remove an LLM API key from the OS keyring; returns True if removed."""
    account = (provider or "").strip().lower()
    kr = _require_keyring_backend(keyring_module or keyring)
    try:
        existing = kr.get_password(KEYRING_SERVICE, account)
        if not existing:
            return False
        kr.delete_password(KEYRING_SERVICE, account)
    except KeyError:
        return False
    except Exception as exc:  # noqa: BLE001
        raise AgentConfigError(
            f"failed to delete API key from OS keyring ({KEYRING_SERVICE}): {exc}"
        ) from exc
    return True


def mask_secret(value: str | None) -> str:
    """Return a masked display string showing at most the final 4 characters."""
    if not value:
        return "(not set)"
    if len(value) <= 4:
        return "****"
    return f"…{value[-4:]}"


def redact_secrets(text: str, secrets: Iterable[str | None]) -> str:
    """Replace any non-empty secret substrings in *text* with ``[REDACTED]``."""
    output = text
    for item in secrets:
        if item:
            output = output.replace(item, "[REDACTED]")
    return output


def build_pydantic_model(
    config: AgentConfig,
    *,
    api_key: str | None = None,
) -> OpenRouterModel | OpenAIChatModel:
    """Construct a PydanticAI model instance from pluggable config."""
    clean = config.validate()
    if clean.provider == "openrouter":
        if not api_key and clean.require_api_key:
            raise AgentConfigError(
                "openrouter requires an API key; run `paradex-agent auth set --provider openrouter`"
            )
        provider = OpenRouterProvider(
            api_key=api_key,
            base_url=clean.base_url,
        )
        return OpenRouterModel(clean.model, provider=provider)

    if not clean.base_url:
        raise AgentConfigError(
            "openai-compatible provider requires base_url in config.toml or --base-url"
        )
    if not api_key and clean.require_api_key:
        raise AgentConfigError(
            "openai-compatible provider requires an API key (or set require_api_key = false)"
        )
    key_value = api_key if api_key else "local-no-auth"
    compat_provider = OpenAIProvider(base_url=clean.base_url, api_key=key_value)
    return OpenAIChatModel(clean.model, provider=compat_provider)


__all__ = [
    "DEFAULT_OPENROUTER_MODEL",
    "DEFAULT_PARADEX_ENV",
    "DEFAULT_PROVIDER",
    "KEYRING_SERVICE",
    "VALID_ENVS",
    "VALID_PROVIDERS",
    "AgentConfig",
    "AgentConfigError",
    "build_pydantic_model",
    "clear_api_key",
    "default_config_path",
    "keyring",
    "load_api_key",
    "load_config",
    "mask_secret",
    "redact_secrets",
    "save_api_key",
    "save_config",
]
