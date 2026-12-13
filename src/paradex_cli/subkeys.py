"""Pure validation, Starknet key generation, and registration signing for subkeys."""

from __future__ import annotations

import ipaddress
import time
from typing import Any, Final, Sequence

from paradex_py.account.utils import (
    compute_hash_on_elements,
    message_signature,
    private_to_stark_key,
)
from starknet_py.net.signer.key_pair import KeyPair

from paradex_cli.credentials import CredentialError, canonical_hex

MAX_ALLOWED_CIDRS: Final[int] = 50
DEFAULT_SIGNATURE_TTL_SECONDS: Final[int] = 300


def validate_cidrs(cidrs: Sequence[str]) -> list[str]:
    """Validate, canonicalise, and deduplicate IPv4/IPv6 CIDR allowlist entries."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in cidrs:
        for part in str(raw).split(","):
            token = part.strip()
            if not token:
                continue
            try:
                network = ipaddress.ip_network(token, strict=False)
            except ValueError as exc:
                raise ValueError(
                    f"invalid CIDR {token!r}; expected IPv4 or IPv6 network such as 203.0.113.0/24"
                ) from exc
            canonical = str(network)
            if canonical not in seen:
                seen.add(canonical)
                cleaned.append(canonical)
    if len(cleaned) > MAX_ALLOWED_CIDRS:
        raise ValueError(
            f"too many allowed CIDRs ({len(cleaned)}); maximum is {MAX_ALLOWED_CIDRS}"
        )
    return cleaned


def generate_subkey_pair() -> tuple[str, str]:
    """Generate a fresh Starknet private/public keypair for a trading subkey."""
    keypair = KeyPair.generate()
    return hex(keypair.private_key), hex(keypair.public_key)


def derive_public_key(private_key: str) -> str:
    """Derive canonical Starknet public key hex from a private key hex string."""
    priv_hex = canonical_hex(private_key, "l2_private_key")
    priv_int = int(priv_hex, 16)
    if priv_int <= 0:
        raise CredentialError("l2_private_key must be a non-zero Starknet private key")
    return hex(private_to_stark_key(priv_int))


def sign_subkey_registration(
    *,
    account_address: str,
    public_key: str,
    main_private_key: str,
    timestamp: int | None = None,
    ttl_seconds: int = DEFAULT_SIGNATURE_TTL_SECONDS,
) -> tuple[list[str], int, int]:
    """Sign active subkey registration using the main Starknet private key."""
    ts = int(time.time()) if timestamp is None else int(timestamp)
    expiry = ts + int(ttl_seconds)
    account_int = int(canonical_hex(account_address, "l2_address"), 16)
    pubkey_int = int(canonical_hex(public_key, "public_key"), 16)
    main_priv_int = int(canonical_hex(main_private_key, "l2_private_key"), 16)
    msg_hash = compute_hash_on_elements([account_int, pubkey_int, ts, expiry])
    r, s = message_signature(msg_hash=msg_hash, priv_key=main_priv_int)
    return [hex(r), hex(s)], ts, expiry


def build_create_subkey_payload(
    *,
    name: str,
    public_key: str,
    account_address: str,
    main_private_key: str,
    allowed_cidrs: Sequence[str] = (),
    timestamp: int | None = None,
    ttl_seconds: int = DEFAULT_SIGNATURE_TTL_SECONDS,
) -> dict[str, Any]:
    """Build and sign a ``POST /v1/account/keys/subkeys`` payload for an active subkey."""
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("subkey name must not be empty")
    canonical_pub = canonical_hex(public_key, "public_key")
    cleaned_cidrs = validate_cidrs(allowed_cidrs)
    signature, ts, expiry = sign_subkey_registration(
        account_address=account_address,
        public_key=canonical_pub,
        main_private_key=main_private_key,
        timestamp=timestamp,
        ttl_seconds=ttl_seconds,
    )
    payload: dict[str, Any] = {
        "name": clean_name,
        "public_key": canonical_pub,
        "state": "active",
        "signature": signature,
        "signature_timestamp": ts,
        "signature_expiry": expiry,
    }
    if cleaned_cidrs:
        payload["allowed_cidrs"] = cleaned_cidrs
    return payload


__all__ = [
    "DEFAULT_SIGNATURE_TTL_SECONDS",
    "MAX_ALLOWED_CIDRS",
    "build_create_subkey_payload",
    "derive_public_key",
    "generate_subkey_pair",
    "sign_subkey_registration",
    "validate_cidrs",
]
