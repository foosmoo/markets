"""Local credential store for the Paradex CLI.

Credentials live in a JSON file, by default
``$XDG_CONFIG_HOME/paradex/credentials.json`` (falling back to
``~/.config/paradex/credentials.json``). Each environment gets its own entry so
one file can hold both mainnet and testnet keys.

The file is written atomically with mode ``0600`` and its parent directory is
created with mode ``0700``. This module has no Paradex SDK dependency, so it can
be tested without network access.

Security note (interim): keys are stored in plaintext, protected only by file
mode. See the ``paradex-cli`` section of the repository README for the planned
remediation (read-only tokens, OS keyring, external signer).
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

# Version 1 stored the live environment under the key "prod". Version 2 calls it
# "mainnet" to match the L1 vocabulary. The old key is renamed by `auth migrate`,
# never silently.
CREDENTIALS_VERSION: Final[int] = 2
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

    ``auth migrate`` needs this: it is the one caller that must see a version 1
    store rather than reject it.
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
            f"'prod'; run `paradex-cli auth migrate` to update it"
        )
    if version != CREDENTIALS_VERSION:
        raise CredentialError(
            f"{path} uses credential format version {version!r}; this tool expects {CREDENTIALS_VERSION}"
        )

    environments = document.get("environments", {})
    if not isinstance(environments, dict):
        raise CredentialError(f"{path}: 'environments' must be a JSON object")

    return {"version": CREDENTIALS_VERSION, "environments": environments}


def load_credential(path: Path, env: str) -> Credential:
    """Load and validate the credential for *env* from *path*."""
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

    missing = [
        field for field in ("l2_address", "l2_private_key") if field not in entry
    ]
    if missing:
        raise CredentialError(f"{path}: {env!r} entry is missing {', '.join(missing)}")

    return Credential(
        l2_address=entry["l2_address"],
        l2_private_key=entry["l2_private_key"],
        l1_address=entry.get("l1_address"),
    )


def save_credential(
    path: Path, env: str, credential: Credential, *, force: bool = False
) -> None:
    """Write *credential* for *env*, preserving other environments unless *force* is set."""
    env = normalise_env(env)

    document = _empty_document() if force else _read_document(path)
    existing = document["environments"].get(env)
    # Replacing a key (e.g. rotating it) must not silently drop the address.
    l1_address = credential.l1_address
    if l1_address is None and isinstance(existing, dict):
        l1_address = existing.get("l1_address")

    entry = {
        "l2_address": credential.l2_address,
        "l2_private_key": credential.l2_private_key,
    }
    if l1_address:
        entry["l1_address"] = l1_address
    document["environments"][env] = entry
    _write_document(path, document)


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
    """Remove *env* from the store. Returns True when the file was deleted."""
    document = _read_document(path)
    if env not in document["environments"]:
        raise CredentialError(f"no {env!r} credentials in {path}")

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
    """Delete the credential file entirely. Returns True when a file was removed."""
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True


def migrate_store(path: Path, *, dry_run: bool = False) -> dict:
    """Rename a version 1 store's live key (``prod``) to ``mainnet``.

    The rewrite is explicit and atomic, and refuses rather than guesses when the
    store is ambiguous. A report is returned so the caller can print what
    happened; with *dry_run* the file is left byte-identical.
    """
    if not path.exists():
        return {"status": "absent", "path": str(path), "changes": []}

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
        }
    if version != 1:
        raise CredentialError(
            f"{path} uses credential format version {version!r}; only version 1 can be migrated "
            f"(this tool expects {CREDENTIALS_VERSION})"
        )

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

    changes = []
    for old, new in RENAMED_ENVIRONMENTS.items():
        if old in environments:
            environments[new] = environments.pop(old)
            changes.append({"from": old, "to": new})

    report = {
        "status": "would-migrate" if dry_run else "migrated",
        "path": str(path),
        "version": CREDENTIALS_VERSION,
        "changes": changes,
    }
    if dry_run:
        return report

    _write_document(
        path, {"version": CREDENTIALS_VERSION, "environments": environments}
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
