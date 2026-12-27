"""Local credential metadata store and OS keyring secrets for the Paradex CLI.

Public metadata (``l2_address`` and optional ``l1_address``) is stored in
``$XDG_CONFIG_HOME/paradex/credentials.json`` (falling back to
``~/.config/paradex/credentials.json``) at format version 3 with mode ``0600``.
Layer 2 (L2) private keys are stored in the operating system's keyring under
service ``markets.paradex`` and never written to disk.
"""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Sequence

import keyring
from keyring.backends import fail as _fail_backend
from keyring.errors import PasswordDeleteError

# Version 1 stored live credentials under "prod" with plaintext keys on disk.
# Version 2 renamed "prod" to "mainnet" with plaintext keys on disk.
# Version 3 keeps only public addresses on disk and stores L2 private keys in
# the OS keyring. `auth migrate` upgrades version 1 and version 2 stores.
CREDENTIALS_VERSION: Final[int] = 3
KEYRING_SERVICE: Final[str] = "markets.paradex"
SIGNER_RECOVERY_REMINDER: Final[str] = (
    "Reminder: wallet-derived main signers can be re-imported from the Paradex Wallet "
    "menu with `paradex auth set`; standalone Starknet keys need an offline backup."
)
DEFAULT_ENV: Final[str] = "mainnet"
VALID_ENVIRONMENTS: Final[tuple[str, ...]] = ("mainnet", "testnet", "nightly")
DEFAULT_AUTH_MODE: Final[str] = "interactive"
VALID_AUTH_MODES: Final[tuple[str, ...]] = ("interactive", "pro")
# The live environment was named prod. Paradex's API still says prod, but its L1
# is Ethereum, which says mainnet. One name is kept and the old one is refused
# with a pointer rather than aliased.
RENAMED_ENVIRONMENTS: Final[dict[str, str]] = {"prod": "mainnet"}

_HEX_RE: Final[re.Pattern[str]] = re.compile(r"^0x[0-9a-fA-F]{1,64}$")
_ADDRESS_RE: Final[re.Pattern[str]] = re.compile(r"^0x[0-9a-fA-F]{40}$")

# Dotenv variable names accepted by `auth import`, lowercased for matching.
ENV_FILE_ALIASES: Final[dict[str, tuple[str, ...]]] = {
    "l1_address": (
        "l1_eth_address",
        "l1_metamask_eth_address",
        "l1_address",
        "paradex_l1_address",
    ),
    "l2_address": (
        "l2_paradex_address",
        "l2_address",
        "paradex_l2_address",
        "paradex_starknet_account",
    ),
    "l2_private_key": ("l2_paradex_key", "l2_private_key", "paradex_l2_private_key"),
}


class CredentialError(Exception):
    """Raised when credentials cannot be read, validated, or written."""


@dataclass(frozen=True)
class Credential:
    """An environment's addresses plus the L2 private key that signs for them.

    ``l1_address`` is public and optional; ``l2_address`` and ``l2_private_key``
    are required. When ``is_subkey`` is True, ``l2_private_key`` is the subkey's
    secret and ``l2_address`` remains the parent account address.
    """

    l2_address: str
    l2_private_key: str
    l1_address: str | None = None
    is_subkey: bool = False
    subkey_public_key: str | None = None
    auth_mode: str = DEFAULT_AUTH_MODE

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "l2_address", _normalise_hex(self.l2_address, "l2_address")
        )
        object.__setattr__(
            self,
            "l2_private_key",
            _normalise_hex(self.l2_private_key, "l2_private_key"),
        )
        if self.l1_address is not None:
            object.__setattr__(self, "l1_address", _normalise_l1(self.l1_address))
        if self.subkey_public_key is not None:
            object.__setattr__(
                self,
                "subkey_public_key",
                canonical_hex(self.subkey_public_key, "subkey_public_key"),
            )
            object.__setattr__(self, "is_subkey", True)
        object.__setattr__(self, "auth_mode", normalise_auth_mode(self.auth_mode))


def _normalise_l1(value: object) -> str:
    if not isinstance(value, str):
        raise CredentialError("l1_address must be a 0x-prefixed 20-byte address")
    value = value.strip()
    if not _ADDRESS_RE.match(value):
        raise CredentialError(
            f"{value!r} is not a 0x-prefixed 20-byte Ethereum address"
        )
    return value


def normalise_env(value: str) -> str:
    """Validate and canonicalise an environment name."""
    if not isinstance(value, str):
        raise CredentialError(f"environment must be a string, got {value!r}")
    name = value.strip().lower()
    if name in RENAMED_ENVIRONMENTS:
        raise CredentialError(
            f"the environment formerly named {name!r} is now {RENAMED_ENVIRONMENTS[name]!r}; "
            f"use --env {RENAMED_ENVIRONMENTS[name]}"
        )
    if name not in VALID_ENVIRONMENTS:
        raise CredentialError(
            f"unknown environment {value!r}; expected one of {', '.join(VALID_ENVIRONMENTS)}"
        )
    return name


def normalise_auth_mode(value: object) -> str:
    """Validate and canonicalise an auth mode (``interactive`` or ``pro``)."""
    if not isinstance(value, str):
        raise CredentialError(
            f"unknown auth mode {value!r}; expected one of {', '.join(VALID_AUTH_MODES)}"
        )
    mode = value.strip().lower()
    if mode not in VALID_AUTH_MODES:
        raise CredentialError(
            f"unknown auth mode {value!r}; expected one of {', '.join(VALID_AUTH_MODES)}"
        )
    return mode


def _normalise_hex(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise CredentialError(f"{field} must be a 0x-prefixed hex string")
    value = value.strip()
    if not _HEX_RE.match(value):
        raise CredentialError(
            f"{field} must be a 0x-prefixed hex string of 1-64 hex characters"
        )
    return value


def canonical_hex(value: object, field: str = "public_key") -> str:
    """Return lowercase 0x hex without leading zeros for address/key comparison."""
    return hex(int(_normalise_hex(value, field), 16))


def keyring_available() -> bool:
    """Return True when keyring has a real backend (not its fail stub)."""
    try:
        backend = keyring.get_keyring()
    except Exception:  # noqa: BLE001 - treat broken backend lookup as unavailable
        return False
    return not isinstance(backend, _fail_backend.Keyring)


def _require_keyring() -> None:
    if not keyring_available():
        raise CredentialError(
            "no OS keyring backend is available; enable Secret Service / GNOME Keyring "
            "or macOS Keychain (private keys are never stored in plaintext)"
        )


def keyring_account(env: str, l2_address: str) -> str:
    """Canonical OS keyring username for an environment and L2 address."""
    return f"{normalise_env(env)}:{canonical_hex(l2_address, 'l2_address')}"


def keyring_subkey_account(env: str, public_key: str) -> str:
    """Canonical OS keyring username for a subkey under an environment."""
    return f"{normalise_env(env)}:subkey:{canonical_hex(public_key, 'public_key')}"


def _keyring_get_account(account: str) -> str | None:
    _require_keyring()
    try:
        return keyring.get_password(KEYRING_SERVICE, account)
    except Exception as exc:  # noqa: BLE001 - wrap backend-specific keyring failures
        raise CredentialError(f"OS keyring read failed: {exc}") from exc


def _keyring_set_account(account: str, private_key: str) -> None:
    _require_keyring()
    try:
        keyring.set_password(KEYRING_SERVICE, account, private_key)
    except Exception as exc:  # noqa: BLE001 - wrap backend-specific keyring failures
        raise CredentialError(f"OS keyring write failed: {exc}") from exc


def _keyring_delete_account(account: str) -> None:
    _require_keyring()
    try:
        keyring.delete_password(KEYRING_SERVICE, account)
    except KeyError, PasswordDeleteError:
        return
    except Exception as exc:  # noqa: BLE001 - wrap backend-specific keyring failures
        raise CredentialError(f"OS keyring delete failed: {exc}") from exc


def _keyring_get(env: str, l2_address: str) -> str | None:
    return _keyring_get_account(keyring_account(env, l2_address))


def _keyring_set(env: str, l2_address: str, private_key: str) -> None:
    _keyring_set_account(keyring_account(env, l2_address), private_key)


def _keyring_delete(env: str, l2_address: str) -> None:
    _keyring_delete_account(keyring_account(env, l2_address))


def default_credentials_path() -> Path:
    """Return the credential file path, honouring the environment overrides."""
    override = os.environ.get("PARADEX_CREDENTIALS")
    if override:
        return Path(override).expanduser()

    config_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(config_home).expanduser() if config_home else Path.home() / ".config"
    return base / "paradex" / "credentials.json"


def _empty_document() -> dict:
    return {"version": CREDENTIALS_VERSION, "environments": {}}


def _load_raw(path: Path) -> dict:
    """Read the credential file as JSON, without judging its version.

    ``auth migrate`` needs this: it is the one caller that must see older
    store versions rather than reject them.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CredentialError(f"cannot read {path}: {exc}") from exc

    if not raw.strip():
        return _empty_document()

    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CredentialError(f"{path} is not valid JSON: {exc}") from exc

    if not isinstance(document, dict):
        raise CredentialError(f"{path} must contain a JSON object")

    return document


def _read_document(path: Path) -> dict:
    if not path.exists():
        return _empty_document()

    document = _load_raw(path)
    version = document.get("version", CREDENTIALS_VERSION)
    if version == 1:
        raise CredentialError(
            f"{path} uses credential format version 1, where the live environment was named "
            "'prod' and keys were stored in plaintext; run `paradex auth migrate` to update it"
        )
    if version == 2:
        raise CredentialError(
            f"{path} uses credential format version 2 with plaintext keys on disk; "
            "run `paradex auth migrate` to move keys into the OS keyring"
        )
    if version != CREDENTIALS_VERSION:
        raise CredentialError(
            f"{path} uses credential format version {version!r}; this tool expects {CREDENTIALS_VERSION}"
        )

    environments = document.get("environments", {})
    if not isinstance(environments, dict):
        raise CredentialError(f"{path}: 'environments' must be a JSON object")

    for env_name, entry in environments.items():
        if isinstance(entry, dict):
            for secret_field in (
                "l2_private_key",
                "subkey_private_key",
                "private_key",
            ):
                if secret_field in entry:
                    raise CredentialError(
                        f"{path}: {env_name!r} entry contains a plaintext {secret_field} on disk; "
                        "run `paradex auth migrate` or `paradex auth set` to scrub it"
                    )

    return {"version": CREDENTIALS_VERSION, "environments": environments}


def _stored_subkeys(entry: object) -> list[str]:
    """Return canonical deduplicated subkey public keys recorded in an entry."""
    if not isinstance(entry, dict):
        return []
    raw_list = entry.get("subkeys")
    keys: set[str] = set()
    if raw_list is not None:
        if not isinstance(raw_list, list):
            raise CredentialError("'subkeys' in credential metadata must be a list")
        for item in raw_list:
            keys.add(canonical_hex(item, "subkey_public_key"))
    active = entry.get("subkey_public_key")
    if active is not None:
        keys.add(canonical_hex(active, "subkey_public_key"))
    return sorted(keys)


def _build_entry(
    l2_address: str,
    *,
    l1_address: str | None = None,
    subkey_public_key: str | None = None,
    subkeys: Sequence[str] = (),
) -> dict[str, Any]:
    """Build a minimal version 3 environment entry without extra empty keys."""
    entry: dict[str, Any] = {"l2_address": l2_address}
    if l1_address:
        entry["l1_address"] = l1_address
    normalised_subkeys = sorted(
        {canonical_hex(item, "subkey_public_key") for item in subkeys}
    )
    if subkey_public_key is not None:
        active_pub = canonical_hex(subkey_public_key, "subkey_public_key")
        entry["subkey_public_key"] = active_pub
        if active_pub not in normalised_subkeys:
            normalised_subkeys = sorted([*normalised_subkeys, active_pub])
    if normalised_subkeys:
        entry["subkeys"] = normalised_subkeys
    return entry


def _require_entry(path: Path, env: str) -> tuple[dict, str, dict[str, Any]]:
    env = normalise_env(env)
    document = _read_document(path)
    entry = document["environments"].get(env)
    if entry is None:
        available = ", ".join(sorted(document["environments"])) or "none"
        raise CredentialError(
            f"no {env!r} credentials in {path} (found: {available}). "
            f"Run `paradex --env {env} auth set --address 0x...` first."
        )
    if not isinstance(entry, dict):
        raise CredentialError(f"{path}: {env!r} entry must be a JSON object")
    if "l2_address" not in entry:
        raise CredentialError(f"{path}: {env!r} entry is missing l2_address")
    l2_address = _normalise_hex(entry["l2_address"], "l2_address")
    return document, l2_address, entry


def load_credential(path: Path, env: str) -> Credential:
    """Load metadata for *env* from *path* and its active L2 key from the OS keyring."""
    env = normalise_env(env)
    _, l2_address, entry = _require_entry(path, env)

    raw_subkey = entry.get("subkey_public_key")
    if raw_subkey is not None:
        pub = canonical_hex(raw_subkey, "subkey_public_key")
        private_key = _keyring_get_account(keyring_subkey_account(env, pub))
        if not private_key:
            raise CredentialError(
                f"no subkey private key in OS keyring ({KEYRING_SERVICE}) for {env!r} ({pub}). "
                f"Switch back with `paradex --env {env} auth subkey use --main` "
                f"or set a subkey with `auth set --subkey`."
            )
        return Credential(
            l2_address=l2_address,
            l2_private_key=private_key,
            l1_address=entry.get("l1_address"),
            is_subkey=True,
            subkey_public_key=pub,
        )

    private_key = _keyring_get(env, l2_address)
    if not private_key:
        raise CredentialError(
            f"no private key in OS keyring ({KEYRING_SERVICE}) for {env!r} ({l2_address}). "
            f"Run `paradex --env {env} auth set --address {l2_address}` first."
        )

    return Credential(
        l2_address=l2_address,
        l2_private_key=private_key,
        l1_address=entry.get("l1_address"),
    )


def load_main_credential(
    path: Path, env: str, *, purpose: str = "subkey management"
) -> Credential:
    """Load the main-signer credential for *env* regardless of active subkey."""
    env = normalise_env(env)
    _, l2_address, entry = _require_entry(path, env)
    private_key = _keyring_get(env, l2_address)
    if not private_key:
        raise CredentialError(
            f"main account private key is not in OS keyring ({KEYRING_SERVICE}) for {env!r} ({l2_address}); "
            f"{purpose} requires the main L2 signer. "
            f"Restore it with `paradex --env {env} auth set --address {l2_address}`."
        )
    return Credential(
        l2_address=l2_address,
        l2_private_key=private_key,
        l1_address=entry.get("l1_address"),
    )


def load_l1_address(path: Path, env: str) -> str | None:
    """Return the stored public L1 address for *env* without touching the OS keyring."""
    env = normalise_env(env)
    try:
        document = _read_document(path)
    except CredentialError:
        return None
    entry = document["environments"].get(env)
    if not isinstance(entry, dict):
        return None
    l1_address = entry.get("l1_address")
    if l1_address is None:
        return None
    return _normalise_l1(l1_address)


def save_credential(
    path: Path, env: str, credential: Credential, *, force: bool = False
) -> None:
    """Store the L2 secret in the OS keyring and write public metadata to *path*."""
    env = normalise_env(env)

    document = _empty_document() if force else _read_document(path)
    existing = document["environments"].get(env)
    old_l2 = existing.get("l2_address") if isinstance(existing, dict) else None
    old_subkeys = _stored_subkeys(existing) if not force else []

    # Replacing a key (e.g. rotating it) must not silently drop the address.
    l1_address = credential.l1_address
    if l1_address is None and isinstance(existing, dict):
        l1_address = existing.get("l1_address")

    _keyring_set(env, credential.l2_address, credential.l2_private_key)

    new_account = keyring_account(env, credential.l2_address)
    old_account = keyring_account(env, old_l2) if old_l2 else None
    same_account = old_account == new_account
    kept_subkeys = old_subkeys if same_account else []
    kept_active: str | None = None
    if not force and same_account and isinstance(existing, dict):
        raw_active = existing.get("subkey_public_key")
        if raw_active is not None:
            prior_active = canonical_hex(raw_active, "subkey_public_key")
            if _keyring_get_account(keyring_subkey_account(env, prior_active)):
                kept_active = prior_active
    document["environments"][env] = _build_entry(
        credential.l2_address,
        l1_address=l1_address,
        subkey_public_key=kept_active,
        subkeys=kept_subkeys,
    )

    try:
        _write_document(path, document)
    except CredentialError:
        if old_account != new_account:
            try:
                _keyring_delete(env, credential.l2_address)
            except CredentialError:
                pass
        raise

    if old_l2 and old_account != new_account:
        _keyring_delete(env, old_l2)
        for pk in old_subkeys:
            _keyring_delete_account(keyring_subkey_account(env, pk))


def save_subkey_credential(
    path: Path,
    env: str,
    *,
    public_key: str,
    private_key: str,
    activate: bool = False,
    scrub_main: bool = False,
    l2_address: str | None = None,
    l1_address: str | None = None,
    force: bool = False,
) -> str:
    """Store a subkey secret in the OS keyring and record public metadata in *path*."""
    if scrub_main and not activate:
        raise CredentialError(
            "cannot scrub the main signer without activating the subkey; "
            "pass --preserve-signer with --no-use"
        )

    env = normalise_env(env)
    pub = canonical_hex(public_key, "public_key")
    priv = _normalise_hex(private_key, "l2_private_key")

    document = _empty_document() if force else _read_document(path)
    existing = document["environments"].get(env)
    existing_l2 = (
        _normalise_hex(existing["l2_address"], "l2_address")
        if isinstance(existing, dict) and existing.get("l2_address")
        else None
    )
    resolved_l2 = (
        _normalise_hex(l2_address, "l2_address")
        if l2_address is not None
        else existing_l2
    )
    if not resolved_l2:
        raise CredentialError(
            f"no {env!r} account address stored in {path}; pass --address 0x... first"
        )

    resolved_l1 = (
        _normalise_l1(l1_address)
        if l1_address is not None
        else (existing.get("l1_address") if isinstance(existing, dict) else None)
    )

    account_changed = bool(
        existing_l2
        and keyring_account(env, existing_l2) != keyring_account(env, resolved_l2)
    )
    prior_subkeys = [] if (force or account_changed) else _stored_subkeys(existing)
    prior_active = (
        existing.get("subkey_public_key")
        if isinstance(existing, dict) and not account_changed and not force
        else None
    )

    subkey_account = keyring_subkey_account(env, pub)
    _keyring_set_account(subkey_account, priv)
    if _keyring_get_account(subkey_account) != priv:
        raise CredentialError(
            f"failed to verify OS keyring write for {env!r} subkey ({pub})"
        )

    active_pub = pub if activate else prior_active
    next_subkeys = sorted({*prior_subkeys, pub})
    document["environments"][env] = _build_entry(
        resolved_l2,
        l1_address=resolved_l1,
        subkey_public_key=active_pub,
        subkeys=next_subkeys,
    )

    try:
        _write_document(path, document)
    except CredentialError:
        if pub not in prior_subkeys:
            try:
                _keyring_delete_account(subkey_account)
            except CredentialError:
                pass
        raise

    if account_changed and existing_l2:
        _keyring_delete(env, existing_l2)
        for old_pk in _stored_subkeys(existing):
            if old_pk != pub:
                _keyring_delete_account(keyring_subkey_account(env, old_pk))

    if scrub_main:
        _keyring_delete(env, resolved_l2)

    return pub


def use_subkey(
    path: Path,
    env: str,
    *,
    public_key: str | None = None,
    use_main: bool = False,
) -> Credential:
    """Switch the active credential for *env* between a stored subkey and main key."""
    if bool(public_key) == bool(use_main):
        raise CredentialError("pass either public_key or use_main=True")

    env = normalise_env(env)
    document, l2_address, entry = _require_entry(path, env)
    subkeys = _stored_subkeys(entry)
    l1_address = entry.get("l1_address")

    if use_main:
        if not _keyring_get(env, l2_address):
            raise CredentialError(
                f"main account private key is not in OS keyring ({KEYRING_SERVICE}) for {env!r} ({l2_address}). "
                f"Restore it with `paradex --env {env} auth set --address {l2_address}`."
            )
        document["environments"][env] = _build_entry(
            l2_address, l1_address=l1_address, subkey_public_key=None, subkeys=subkeys
        )
    else:
        pub = canonical_hex(public_key, "public_key")
        if not _keyring_get_account(keyring_subkey_account(env, pub)):
            raise CredentialError(
                f"no subkey private key in OS keyring ({KEYRING_SERVICE}) for {env!r} ({pub})"
            )
        document["environments"][env] = _build_entry(
            l2_address,
            l1_address=l1_address,
            subkey_public_key=pub,
            subkeys=[*subkeys, pub],
        )

    _write_document(path, document)
    return load_credential(path, env)


def remove_subkey_credential(path: Path, env: str, public_key: str) -> dict[str, Any]:
    """Delete a subkey secret from OS keyring and remove its metadata from *path*."""
    env = normalise_env(env)
    pub = canonical_hex(public_key, "public_key")
    subkey_account = keyring_subkey_account(env, pub)
    removed_from_keyring = _keyring_get_account(subkey_account) is not None
    _keyring_delete_account(subkey_account)

    was_active = False
    main_key_stored = False
    if path.exists():
        document = _read_document(path)
        entry = document["environments"].get(env)
        if isinstance(entry, dict) and entry.get("l2_address"):
            l2_address = _normalise_hex(entry["l2_address"], "l2_address")
            l1_address = entry.get("l1_address")
            raw_active = entry.get("subkey_public_key")
            active_pub = (
                canonical_hex(raw_active, "subkey_public_key")
                if raw_active is not None
                else None
            )
            was_active = active_pub == pub
            next_active = None if was_active else active_pub
            remaining = [pk for pk in _stored_subkeys(entry) if pk != pub]
            document["environments"][env] = _build_entry(
                l2_address,
                l1_address=l1_address,
                subkey_public_key=next_active,
                subkeys=remaining,
            )
            _write_document(path, document)
            main_key_stored = _keyring_get(env, l2_address) is not None

    return {
        "public_key": pub,
        "removed_from_keyring": removed_from_keyring,
        "was_active": was_active,
        "main_key_stored": main_key_stored,
    }


def clear_main_signer(path: Path, env: str, *, force: bool = False) -> dict[str, Any]:
    """Delete only the main signer secret for *env* from the OS keyring.

    Refuses when no active subkey secret is present in the OS keyring unless
    *force* is True. Idempotent when the main signer is already absent.
    """
    env = normalise_env(env)
    _, l2_address, entry = _require_entry(path, env)
    raw_subkey = entry.get("subkey_public_key")
    active_pub = (
        canonical_hex(raw_subkey, "subkey_public_key")
        if raw_subkey is not None
        else None
    )
    has_active_subkey = bool(
        active_pub and _keyring_get_account(keyring_subkey_account(env, active_pub))
    )
    if not has_active_subkey and not force:
        raise CredentialError(
            f"refusing to clear main signer for {env!r} ({l2_address}) without an active "
            f"subkey in the OS keyring; activate a subkey first or pass --force"
        )

    main_present = _keyring_get(env, l2_address) is not None
    _keyring_delete(env, l2_address)
    return {
        "environment": env,
        "l2_address": l2_address,
        "cleared": main_present,
        "subkey_public_key": active_pub,
    }


def credential_store_status(path: Path, env: str) -> dict[str, Any]:
    """Return active credential plus keyring and subkey metadata for *env*."""
    env = normalise_env(env)
    _, l2_address, entry = _require_entry(path, env)
    if entry.get("subkey_public_key") is not None:
        active = load_credential(path, env)
        return {
            "credential": active,
            "l2_address": active.l2_address,
            "l1_address": active.l1_address,
            "key_type": "subkey",
            "subkey_public_key": active.subkey_public_key,
            "stored_subkeys": _stored_subkeys(entry),
            "main_key_stored": _keyring_get(env, active.l2_address) is not None,
        }

    main_secret = _keyring_get(env, l2_address)
    l1_raw = entry.get("l1_address")
    if main_secret:
        active = Credential(
            l2_address=l2_address,
            l2_private_key=main_secret,
            l1_address=l1_raw,
        )
        return {
            "credential": active,
            "l2_address": active.l2_address,
            "l1_address": active.l1_address,
            "key_type": "main",
            "subkey_public_key": None,
            "stored_subkeys": _stored_subkeys(entry),
            "main_key_stored": True,
        }

    return {
        "credential": None,
        "l2_address": l2_address,
        "l1_address": _normalise_l1(l1_raw) if l1_raw is not None else None,
        "key_type": "none",
        "subkey_public_key": None,
        "stored_subkeys": _stored_subkeys(entry),
        "main_key_stored": False,
    }


def parse_env_file(path: Path) -> dict[str, str]:
    """Read a dotenv-style file into ``{field: value}`` using the known aliases."""
    if not path.exists():
        raise CredentialError(f"{path} does not exist")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CredentialError(f"cannot read {path}: {exc}") from exc

    lookup = {
        alias: field for field, aliases in ENV_FILE_ALIASES.items() for alias in aliases
    }
    found: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if name.startswith("export "):
            name = name[len("export ") :].strip()
        field = lookup.get(name.lower())
        if field:
            found.setdefault(field, value.strip().strip('"').strip("'"))
    if not found:
        raise CredentialError(
            f"{path}: no recognised credential variables (expected names like "
            + ", ".join(
                sorted({a for aliases in ENV_FILE_ALIASES.values() for a in aliases})
            )
            + ")"
        )
    return found


def credential_from_env_file(path: Path) -> tuple[Credential, dict[str, str]]:
    """Build a Credential from a dotenv file. Returns it plus the fields found."""
    fields = parse_env_file(path)
    missing = [f for f in ("l2_address", "l2_private_key") if f not in fields]
    if missing:
        raise CredentialError(f"{path}: missing {', '.join(missing)}")
    return Credential(
        l2_address=fields["l2_address"],
        l2_private_key=fields["l2_private_key"],
        l1_address=fields.get("l1_address"),
    ), fields


def clear_credential(path: Path, env: str) -> bool:
    """Remove *env* from *path* and its secrets from the OS keyring."""
    env = normalise_env(env)
    document = _read_document(path)
    if env not in document["environments"]:
        raise CredentialError(f"no {env!r} credentials in {path}")

    entry = document["environments"][env]
    if isinstance(entry, dict) and entry.get("l2_address"):
        _keyring_delete(env, entry["l2_address"])
    for pk in _stored_subkeys(entry):
        _keyring_delete_account(keyring_subkey_account(env, pk))

    del document["environments"][env]
    if document["environments"]:
        _write_document(path, document)
        return False

    try:
        path.unlink()
    except FileNotFoundError:
        pass
    return True


def clear_all(path: Path) -> bool:
    """Delete the credential file and any associated OS keyring secrets."""
    if not path.exists():
        return False

    document = _load_raw(path)
    environments = document.get("environments")
    if isinstance(environments, dict) and environments:
        _require_keyring()
        for env_name, entry in environments.items():
            if not isinstance(entry, dict):
                continue
            target_env = RENAMED_ENVIRONMENTS.get(env_name, env_name)
            if target_env not in VALID_ENVIRONMENTS:
                continue
            if entry.get("l2_address"):
                _keyring_delete(target_env, entry["l2_address"])
            for pk in _stored_subkeys(entry):
                _keyring_delete_account(keyring_subkey_account(target_env, pk))

    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True


def migrate_store(path: Path, *, dry_run: bool = False) -> dict:
    """Upgrade a version 1 or version 2 store to version 3 with OS keyring secrets.

    For version 1, ``prod`` is renamed to ``mainnet`` (refusing ambiguous files).
    For both version 1 and version 2, L2 private keys are written to the OS
    keyring, verified by readback, and removed from ``credentials.json``.
    With *dry_run*, both the file and keyring are left untouched.
    """
    if not path.exists():
        return {
            "status": "absent",
            "path": str(path),
            "changes": [],
            "migrated_keys": [],
        }

    document = _load_raw(path)
    version = document.get("version", CREDENTIALS_VERSION)
    environments = document.get("environments", {})
    if not isinstance(environments, dict):
        raise CredentialError(f"{path}: 'environments' must be a JSON object")

    if version == CREDENTIALS_VERSION:
        return {
            "status": "current",
            "path": str(path),
            "version": version,
            "changes": [],
            "migrated_keys": [],
        }
    if version not in (1, 2):
        raise CredentialError(
            f"{path} uses credential format version {version!r}; only versions 1 and 2 "
            f"can be migrated (this tool expects {CREDENTIALS_VERSION})"
        )

    changes: list[dict[str, str]] = []
    if version == 1:
        conflicting = [
            (old, new)
            for old, new in RENAMED_ENVIRONMENTS.items()
            if old in environments and new in environments
        ]
        if conflicting:
            pairs = " and ".join(f"{old!r} and {new!r}" for old, new in conflicting)
            raise CredentialError(
                f"{path} holds both {pairs}; remove one before migrating so the rename is not a guess"
            )

    _require_keyring()

    new_environments: dict[str, dict[str, str]] = {}
    keys_to_migrate: list[tuple[str, Credential]] = []
    for raw_env, entry in environments.items():
        target_env = (
            RENAMED_ENVIRONMENTS.get(raw_env, raw_env) if version == 1 else raw_env
        )
        if target_env != raw_env:
            changes.append({"from": raw_env, "to": target_env})
        target_env = normalise_env(target_env)
        if not isinstance(entry, dict):
            raise CredentialError(f"{path}: {raw_env!r} entry must be a JSON object")
        if "l2_address" not in entry:
            raise CredentialError(f"{path}: {raw_env!r} entry is missing l2_address")

        l2_address = _normalise_hex(entry["l2_address"], "l2_address")
        l1_raw = entry.get("l1_address")
        l1_address = _normalise_l1(l1_raw) if l1_raw is not None else None

        if "l2_private_key" in entry:
            cred = Credential(
                l2_address=l2_address,
                l2_private_key=entry["l2_private_key"],
                l1_address=l1_address,
            )
            keys_to_migrate.append((target_env, cred))

        clean_entry: dict[str, str] = {"l2_address": l2_address}
        if l1_address:
            clean_entry["l1_address"] = l1_address
        new_environments[target_env] = clean_entry

    migrated_keys = [env_name for env_name, _ in keys_to_migrate]
    report = {
        "status": "would-migrate" if dry_run else "migrated",
        "path": str(path),
        "version": CREDENTIALS_VERSION,
        "changes": changes,
        "migrated_keys": migrated_keys,
    }
    if dry_run:
        return report

    for target_env, cred in keys_to_migrate:
        _keyring_set(target_env, cred.l2_address, cred.l2_private_key)
        read_back = _keyring_get(target_env, cred.l2_address)
        if read_back != cred.l2_private_key:
            raise CredentialError(
                f"failed to verify OS keyring write for {target_env!r} ({cred.l2_address}); "
                "disk file was left untouched"
            )

    _write_document(
        path, {"version": CREDENTIALS_VERSION, "environments": new_environments}
    )
    return report


def _write_document(path: Path, document: dict) -> None:
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError as exc:
        raise CredentialError(
            f"cannot create credential directory {path.parent}: {exc}"
        ) from exc

    fd = -1
    temporary: str | None = None
    try:
        fd, temporary = tempfile.mkstemp(
            prefix=".credentials.", suffix=".tmp", dir=path.parent
        )
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            json.dump(document, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        temporary = None
        os.chmod(path, 0o600)
    except OSError as exc:
        raise CredentialError(f"cannot write {path}: {exc}") from exc
    finally:
        if fd >= 0:
            os.close(fd)
        if temporary is not None:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass


def credential_file_warning(path: Path) -> str | None:
    """Return a warning when the credential file is readable by other users."""
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return None

    if mode & 0o077:
        return (
            f"{path} has mode {stat.filemode(mode)}; it is readable by other users. "
            f"Run `chmod 600 {path}`."
        )
    return None


def file_mode(path: Path) -> str | None:
    """Return the credential file mode as e.g. ``-rw-------``, or None if absent."""
    try:
        return stat.filemode(path.stat().st_mode)
    except FileNotFoundError:
        return None


def mask_private_key(private_key: str) -> str:
    """Render a private key for display without revealing it."""
    if len(private_key) <= 8:
        return "0x…"
    return f"0x…{private_key[-4:]}"
