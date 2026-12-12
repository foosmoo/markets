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
from typing import Final

import keyring
from keyring.backends import fail as _fail_backend
from keyring.errors import PasswordDeleteError

# Version 1 stored live credentials under "prod" with plaintext keys on disk.
# Version 2 renamed "prod" to "mainnet" with plaintext keys on disk.
# Version 3 keeps only public addresses on disk and stores L2 private keys in
# the OS keyring. `auth migrate` upgrades version 1 and version 2 stores.
CREDENTIALS_VERSION: Final[int] = 3
KEYRING_SERVICE: Final[str] = "markets.paradex"
DEFAULT_ENV: Final[str] = "mainnet"
VALID_ENVIRONMENTS: Final[tuple[str, ...]] = ("mainnet", "testnet", "nightly")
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
    are required. Keeping the L1 address here means one file answers "how is
    this environment configured".
    """

    l2_address: str
    l2_private_key: str
    l1_address: str | None = None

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


def _normalise_hex(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise CredentialError(f"{field} must be a 0x-prefixed hex string")
    value = value.strip()
    if not _HEX_RE.match(value):
        raise CredentialError(
            f"{field} must be a 0x-prefixed hex string of 1-64 hex characters"
        )
    return value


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
    canonical = hex(int(_normalise_hex(l2_address, "l2_address"), 16))
    return f"{normalise_env(env)}:{canonical}"


def _keyring_get(env: str, l2_address: str) -> str | None:
    _require_keyring()
    account = keyring_account(env, l2_address)
    try:
        return keyring.get_password(KEYRING_SERVICE, account)
    except Exception as exc:  # noqa: BLE001 - wrap backend-specific keyring failures
        raise CredentialError(f"OS keyring read failed: {exc}") from exc


def _keyring_set(env: str, l2_address: str, private_key: str) -> None:
    _require_keyring()
    account = keyring_account(env, l2_address)
    try:
        keyring.set_password(KEYRING_SERVICE, account, private_key)
    except Exception as exc:  # noqa: BLE001 - wrap backend-specific keyring failures
        raise CredentialError(f"OS keyring write failed: {exc}") from exc


def _keyring_delete(env: str, l2_address: str) -> None:
    _require_keyring()
    account = keyring_account(env, l2_address)
    try:
        keyring.delete_password(KEYRING_SERVICE, account)
    except KeyError, PasswordDeleteError:
        return
    except Exception as exc:  # noqa: BLE001 - wrap backend-specific keyring failures
        raise CredentialError(f"OS keyring delete failed: {exc}") from exc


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
            "'prod' and keys were stored in plaintext; run `paradex-cli auth migrate` to update it"
        )
    if version == 2:
        raise CredentialError(
            f"{path} uses credential format version 2 with plaintext keys on disk; "
            "run `paradex-cli auth migrate` to move keys into the OS keyring"
        )
    if version != CREDENTIALS_VERSION:
        raise CredentialError(
            f"{path} uses credential format version {version!r}; this tool expects {CREDENTIALS_VERSION}"
        )

    environments = document.get("environments", {})
    if not isinstance(environments, dict):
        raise CredentialError(f"{path}: 'environments' must be a JSON object")

    for env_name, entry in environments.items():
        if isinstance(entry, dict) and "l2_private_key" in entry:
            raise CredentialError(
                f"{path}: {env_name!r} entry contains a plaintext l2_private_key on disk; "
                "run `paradex-cli auth migrate` or `paradex-cli auth set` to scrub it"
            )

    return {"version": CREDENTIALS_VERSION, "environments": environments}


def load_credential(path: Path, env: str) -> Credential:
    """Load metadata for *env* from *path* and its L2 private key from the OS keyring."""
    env = normalise_env(env)
    document = _read_document(path)
    entry = document["environments"].get(env)
    if entry is None:
        available = ", ".join(sorted(document["environments"])) or "none"
        raise CredentialError(
            f"no {env!r} credentials in {path} (found: {available}). "
            f"Run `paradex-cli --env {env} auth set --address 0x...` first."
        )
    if not isinstance(entry, dict):
        raise CredentialError(f"{path}: {env!r} entry must be a JSON object")

    if "l2_address" not in entry:
        raise CredentialError(f"{path}: {env!r} entry is missing l2_address")

    l2_address = _normalise_hex(entry["l2_address"], "l2_address")
    private_key = _keyring_get(env, l2_address)
    if not private_key:
        raise CredentialError(
            f"no private key in OS keyring ({KEYRING_SERVICE}) for {env!r} ({l2_address}). "
            f"Run `paradex-cli --env {env} auth set --address {l2_address}` first."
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

    # Replacing a key (e.g. rotating it) must not silently drop the address.
    l1_address = credential.l1_address
    if l1_address is None and isinstance(existing, dict):
        l1_address = existing.get("l1_address")

    _keyring_set(env, credential.l2_address, credential.l2_private_key)

    entry: dict[str, str] = {"l2_address": credential.l2_address}
    if l1_address:
        entry["l1_address"] = l1_address
    document["environments"][env] = entry

    new_account = keyring_account(env, credential.l2_address)
    old_account = keyring_account(env, old_l2) if old_l2 else None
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
    """Remove *env* from *path* and its secret from the OS keyring."""
    env = normalise_env(env)
    document = _read_document(path)
    if env not in document["environments"]:
        raise CredentialError(f"no {env!r} credentials in {path}")

    entry = document["environments"][env]
    if isinstance(entry, dict) and entry.get("l2_address"):
        _keyring_delete(env, entry["l2_address"])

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
            if not isinstance(entry, dict) or not entry.get("l2_address"):
                continue
            target_env = RENAMED_ENVIRONMENTS.get(env_name, env_name)
            if target_env in VALID_ENVIRONMENTS:
                _keyring_delete(target_env, entry["l2_address"])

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
