"""Guarded Layer 2 (L2) USDC fund moves over Paradex Starknet fullnode RPC."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum
import json
import re
import time
import types
from typing import Any

import aiohttp
from paradex_py.account.account import (
    FULLNODE_SIGNATURE_VERSION,
    CustomStarknetChainId,
)
from paradex_py.account.starknet import Account as StarknetAccount, get_proxy_config
from paradex_py.message.auth import build_fullnode_message
from starknet_py.common import int_from_bytes
from starknet_py.contract import Contract
from starknet_py.net.client_errors import ClientError
from starknet_py.net.client_models import TransactionExecutionStatus
from starknet_py.net.full_node_client import FullNodeClient
from starknet_py.net.signer.key_pair import KeyPair
from starknet_py.proxy.contract_abi_resolver import ProxyResolutionError

from paradex.credentials import Credential

STARK_FIELD_PRIME = 2**251 + 17 * 2**192 + 1
DEFAULT_POLL_ATTEMPTS = 20
DEFAULT_POLL_INTERVAL = 3.0
NO_WALLET_USDC_TO_SWEEP = "no L2 wallet USDC balance to sweep (have 0 USDC)"
# JSON-RPC codes the fullnode returns for a just-submitted tx it has not indexed.
_TRANSIENT_STATUS_CODES = frozenset({-32603, 29})

CLEAR_SIGNER_REMINDER_TEMPLATE = (
    "Reminder: run `paradex --env {env} auth clear signer` once fund moves are "
    "complete so the main L2 signer does not remain in the OS keyring."
)
STAGE2_CLAIM_REMINDER = (
    "Stage-2 L1 claim: complete the Ethereum L1 bridge withdrawal claim in "
    "app.paradex.trade after Starknet L1 finality."
)

_ETH_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_HEX_RE = re.compile(r"^0x[0-9a-fA-F]+$")


class FundError(ValueError):
    """User-facing error raised by L2 fund-move validation, RPC, or execution."""


class AccountKind(Enum):
    """Supported Argent Starknet account contract families."""

    CAIRO0 = "cairo0"
    CAIRO1 = "cairo1"
    CAIRO1_MULTIOWNER = "cairo1_multiowner"


@dataclass(frozen=True)
class UsdcAmount:
    """Validated USDC amount scaled for both ERC-20/bridge and Paraclear."""

    amount: str
    decimal_value: Decimal
    token_decimals: int
    paraclear_decimals: int
    token_units: int
    paraclear_units: int


@dataclass(frozen=True)
class AccountInspection:
    """Detected account contract family and verified single-signer ownership."""

    kind: AccountKind
    owner_pubkey: int
    owner_type: str
    guardian: int = 0
    guardian_backup: int = 0
    guardian_guids: tuple[int, ...] = ()


@dataclass(frozen=True)
class FundMoveResult:
    """Structured result for both read-only plans and submitted L2 fund moves."""

    operation: str
    env: str
    account: str
    account_kind: str
    owner_type: str
    amount: str
    token_units: int
    paraclear_units: int
    usdc_l2_address: str
    paraclear_address: str
    submitted: bool = False
    blocked: str | None = None
    recipient_l1: str | None = None
    recipient_l2: str | None = None
    bridge_address: str | None = None
    bridge_version: int | None = None
    bridge_entrypoint: str | None = None
    allowance_entrypoint: str | None = None
    paraclear_balance: str | None = None
    free_collateral: str | None = None
    l2_wallet_balance: str | None = None
    estimated_max_fee_units: int | None = None
    estimated_max_fee: str | None = None
    resource_bounds: dict[str, dict[str, int]] | None = None
    tx_hash: str | None = None
    finality_status: str | None = None
    execution_status: str | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)
    reminders: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation": self.operation,
            "environment": self.env,
            "account": self.account,
            "account_kind": self.account_kind,
            "owner_type": self.owner_type,
            "amount": self.amount,
            "token_units": self.token_units,
            "paraclear_units": self.paraclear_units,
            "usdc_l2_address": self.usdc_l2_address,
            "paraclear_address": self.paraclear_address,
            "submitted": self.submitted,
            "blocked": self.blocked,
            "recipient_l1": self.recipient_l1,
            "recipient_l2": self.recipient_l2,
            "bridge_address": self.bridge_address,
            "bridge_version": self.bridge_version,
            "bridge_entrypoint": self.bridge_entrypoint,
            "allowance_entrypoint": self.allowance_entrypoint,
            "paraclear_balance": self.paraclear_balance,
            "free_collateral": self.free_collateral,
            "l2_wallet_balance": self.l2_wallet_balance,
            "estimated_max_fee_units": self.estimated_max_fee_units,
            "estimated_max_fee": self.estimated_max_fee,
            "resource_bounds": self.resource_bounds,
            "tx_hash": self.tx_hash,
            "finality_status": self.finality_status,
            "execution_status": self.execution_status,
            "warnings": list(self.warnings),
            "reminders": list(self.reminders),
        }


async def _async_sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


def format_token_units(units: int, decimals: int) -> str:
    """Format an integer token amount at *decimals* without trailing zeros."""
    if decimals <= 0:
        return str(units)
    scale = Decimal(10) ** decimals
    text = format(Decimal(units) / scale, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _format_decimal(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def parse_usdc_amount(
    raw: str, *, token_decimals: int = 6, paraclear_decimals: int = 8
) -> UsdcAmount:
    """Parse and strictly validate a positive human USDC amount."""
    if not isinstance(raw, str) or not raw.strip():
        raise FundError("amount must be a positive decimal number")
    cleaned = raw.strip()
    try:
        dec = Decimal(cleaned)
    except InvalidOperation as exc:
        raise FundError(f"invalid USDC amount {raw!r}") from exc
    if not dec.is_finite():
        raise FundError(f"invalid USDC amount {raw!r}; must be finite")
    if dec <= 0:
        raise FundError(f"invalid USDC amount {raw!r}; must be greater than zero")

    token_scale = Decimal(10) ** token_decimals
    scaled_token = dec * token_scale
    if scaled_token != scaled_token.to_integral_value():
        raise FundError(
            f"invalid USDC amount {raw!r}; at most {token_decimals} decimal places allowed"
        )

    paraclear_scale = Decimal(10) ** paraclear_decimals
    scaled_paraclear = dec * paraclear_scale
    if scaled_paraclear != scaled_paraclear.to_integral_value():
        raise FundError(
            f"invalid USDC amount {raw!r}; exceeds Paraclear precision ({paraclear_decimals} decimals)"
        )

    return UsdcAmount(
        amount=_format_decimal(dec),
        decimal_value=dec,
        token_decimals=token_decimals,
        paraclear_decimals=paraclear_decimals,
        token_units=int(scaled_token),
        paraclear_units=int(scaled_paraclear),
    )


def resolve_usdc_token(config: Any, *, require_bridge: bool = False) -> Any:
    """Find the USDC entry in ``config.bridged_tokens`` by symbol, never index."""
    bridged = getattr(config, "bridged_tokens", None) or []
    match = next(
        (token for token in bridged if getattr(token, "symbol", None) == "USDC"),
        None,
    )
    if match is None:
        raise FundError("USDC entry is missing from /system/config bridged_tokens")
    decimals = getattr(match, "decimals", None)
    if not isinstance(decimals, int) or decimals < 0:
        raise FundError("USDC bridged token entry has invalid decimals")
    if not getattr(match, "l2_token_address", None):
        raise FundError("USDC bridged token entry is missing l2_token_address")
    if require_bridge:
        if not getattr(match, "l2_bridge_address", None):
            raise FundError("USDC bridged token entry is missing l2_bridge_address")
        if not getattr(match, "l1_token_address", None):
            raise FundError("USDC bridged token entry is missing l1_token_address")
    return match


def validate_l1_recipient(raw: str) -> str:
    """Validate an explicit non-zero 20-byte Ethereum recipient address."""
    if not isinstance(raw, str):
        raise FundError("--l1-address must be a 20-byte 0x hex Ethereum address")
    candidate = raw.strip()
    if not _ETH_ADDRESS_RE.match(candidate):
        raise FundError(
            f"invalid --l1-address {raw!r}; expected a 20-byte 0x hex Ethereum address"
        )
    if int(candidate, 16) == 0:
        raise FundError("--l1-address must not be the zero address")
    return candidate


def validate_l2_recipient(raw: str, *, sender_l2_address: str) -> str:
    """Validate an explicit non-zero Starknet L2 recipient and reject self-transfer."""
    if not isinstance(raw, str):
        raise FundError("--to must be a 0x hex Starknet L2 address")
    candidate = raw.strip()
    if not _HEX_RE.match(candidate) or len(candidate) > 66:
        raise FundError(f"invalid --to address {raw!r}; expected a 0x hex L2 address")
    value = int(candidate, 16)
    if value <= 0 or value >= STARK_FIELD_PRIME:
        raise FundError(
            f"invalid --to address {raw!r}; must be a non-zero Starknet field element"
        )
    sender_value = int(sender_l2_address.strip(), 16)
    if value == sender_value:
        raise FundError("self-transfer is not allowed (--to matches sender L2 account)")
    return hex(value)


def _unwrap_single(value: Any) -> Any:
    if isinstance(value, (list, tuple)) and len(value) == 1:
        return value[0]
    return value


def _unwrap_int(value: Any) -> int:
    inner = _unwrap_single(value)
    if isinstance(inner, bool):
        return int(inner)
    if isinstance(inner, int):
        return inner
    if isinstance(inner, Mapping) and "low" in inner and "high" in inner:
        return int(inner["low"]) + (int(inner["high"]) << 128)
    if hasattr(inner, "low") and hasattr(inner, "high"):
        return int(inner.low) + (int(inner.high) << 128)
    if hasattr(inner, "version"):
        return int(inner.version)
    if hasattr(inner, "balance"):
        return int(inner.balance)
    if hasattr(inner, "signer"):
        return int(inner.signer)
    if hasattr(inner, "guardian"):
        return int(inner.guardian)
    if hasattr(inner, "guardianBackup"):
        return int(inner.guardianBackup)
    if isinstance(inner, Mapping) and len(inner) == 1:
        sole = next(iter(inner.values()))
        if isinstance(sole, int):
            return sole
    if isinstance(inner, (list, tuple)) and len(inner) >= 1:
        return int(inner[0])
    raise FundError(f"unexpected contract integer response: {value!r}")


def _unwrap_version(value: Any) -> tuple[int, int, int] | None:
    inner = _unwrap_single(value)
    if isinstance(inner, Mapping) and all(
        k in inner for k in ("major", "minor", "patch")
    ):
        return int(inner["major"]), int(inner["minor"]), int(inner["patch"])
    if hasattr(inner, "major") and hasattr(inner, "minor") and hasattr(inner, "patch"):
        return int(inner.major), int(inner.minor), int(inner.patch)
    if isinstance(inner, (list, tuple)) and len(inner) >= 3:
        return int(inner[0]), int(inner[1]), int(inner[2])
    return None


def _unwrap_owner_type(value: Any) -> str:
    inner = _unwrap_single(value)
    if hasattr(inner, "variant"):
        return str(inner.variant)
    if isinstance(inner, str):
        return inner
    if isinstance(inner, Mapping) and len(inner) == 1:
        return str(next(iter(inner.keys())))
    raise FundError(f"unexpected get_owner_type response: {value!r}")


def _rpc_headers(
    starknet_account: StarknetAccount, chain_id: int, json_payload: str
) -> dict[str, str]:
    timestamp = int(time.time())
    account_address = hex(starknet_account.address)
    message = build_fullnode_message(
        chain_id,
        account_address,
        json_payload,
        timestamp,
        FULLNODE_SIGNATURE_VERSION,
    )
    signature = starknet_account.sign_message(message)
    return {
        "Content-Type": "application/json",
        "PARADEX-STARKNET-ACCOUNT": account_address,
        "PARADEX-STARKNET-SIGNATURE": f'["{signature[0]}","{signature[1]}"]',
        "PARADEX-STARKNET-SIGNATURE-TIMESTAMP": str(timestamp),
        "PARADEX-STARKNET-SIGNATURE-VERSION": FULLNODE_SIGNATURE_VERSION,
    }


def _build_starknet_account(
    config: Any, credential: Credential, *, timeout: float
) -> StarknetAccount:
    node_url = getattr(config, "starknet_fullnode_rpc_url", None)
    if not node_url:
        raise FundError("system config is missing starknet_fullnode_rpc_url")
    chain_name = getattr(config, "starknet_chain_id", None)
    if not chain_name:
        raise FundError("system config is missing starknet_chain_id")

    chain_id = int_from_bytes(str(chain_name).encode())
    client = FullNodeClient(node_url=node_url)
    # starknet_py checks res["result"] before checking JSON-RPC errors inside
    # _warn_if_incompatible_rpc_version; skip that extra probe so RPC errors
    # always flow through handle_rpc_error cleanly.
    client._client._is_spec_version_verified = True

    key_pair = KeyPair.from_private_key(int(credential.l2_private_key, 16))
    starknet_account = StarknetAccount(
        client=client,
        address=int(credential.l2_address, 16),
        key_pair=key_pair,
        chain=CustomStarknetChainId(chain_id),  # type: ignore[arg-type]
    )

    async def _signed_make_request(
        self: Any,
        session: aiohttp.ClientSession,
        address: str,
        http_method: Any,
        params: dict[str, Any] | None,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        json_payload = json.dumps(payload)
        headers = _rpc_headers(starknet_account, chain_id, json_payload)
        req_timeout = aiohttp.ClientTimeout(total=timeout)
        try:
            async with session.request(
                method=http_method.value,
                url=address,
                params=params,
                data=json_payload,
                headers=headers,
                timeout=req_timeout,
            ) as response:
                await self.handle_request_error(response)
                try:
                    data = await response.json(content_type=None)
                except Exception as exc:  # noqa: BLE001 - wrap non-JSON RPC bodies
                    raise FundError(
                        f"Starknet RPC returned a non-JSON response (HTTP {response.status})"
                    ) from exc
        except (TimeoutError, asyncio.TimeoutError) as exc:
            raise FundError(
                f"Starknet RPC request timed out after {timeout:g}s"
            ) from exc
        except aiohttp.ClientError as exc:
            raise FundError(f"Starknet RPC connection error: {exc}") from exc
        if not isinstance(data, dict):
            raise FundError("Starknet RPC returned a non-object JSON response")
        return data

    client._client._make_request = types.MethodType(
        _signed_make_request, client._client
    )
    return starknet_account


async def load_contract(
    starknet_account: StarknetAccount,
    address: int,
    *,
    use_proxy_checks: bool = True,
) -> Contract:
    """Load a Starknet contract ABI, falling back once when proxy checks are unsupported."""
    proxy_config: bool | Any = get_proxy_config() if use_proxy_checks else False
    try:
        return await Contract.from_address(
            address=address, provider=starknet_account, proxy_config=proxy_config
        )
    except ProxyResolutionError:
        if not use_proxy_checks:
            raise FundError(f"unable to resolve contract ABI at {hex(address)}")
        try:
            return await Contract.from_address(
                address=address, provider=starknet_account, proxy_config=False
            )
        except Exception as exc:  # noqa: BLE001 - convert RPC/ABI failures loudly
            raise _wrap_rpc_error(exc, f"load contract {hex(address)}") from exc
    except ClientError as exc:
        if use_proxy_checks and "method not allowed" in (exc.message or "").lower():
            try:
                return await Contract.from_address(
                    address=address, provider=starknet_account, proxy_config=False
                )
            except Exception as retry_exc:  # noqa: BLE001
                raise _wrap_rpc_error(
                    retry_exc, f"load contract {hex(address)}"
                ) from retry_exc
        raise _wrap_rpc_error(exc, f"load contract {hex(address)}") from exc
    except FundError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _wrap_rpc_error(exc, f"load contract {hex(address)}") from exc


def _wrap_rpc_error(exc: Exception, action: str) -> FundError:
    if isinstance(exc, FundError):
        return exc
    if isinstance(exc, ClientError):
        return FundError(f"Starknet RPC error during {action}: {exc.message}")
    return FundError(f"failed to {action}: {exc}")


async def _detect_account_kind(contract: Contract) -> AccountKind:
    funcs = contract.functions
    if "get_version" in funcs:
        try:
            version = _unwrap_version(await funcs["get_version"].call())
        except Exception as exc:  # noqa: BLE001
            raise _wrap_rpc_error(exc, "read account get_version") from exc
        if version is not None:
            major, minor, _ = version
            if (major, minor) >= (0, 5):
                return AccountKind.CAIRO1_MULTIOWNER
            if (major, minor) >= (0, 4):
                return AccountKind.CAIRO1
            return AccountKind.CAIRO0

    if "change_guardians" in funcs or "get_owners_info" in funcs:
        return AccountKind.CAIRO1_MULTIOWNER
    if "get_owner" in funcs or "change_guardian" in funcs:
        return AccountKind.CAIRO1
    if "getSigner" in funcs and "getGuardian" in funcs:
        return AccountKind.CAIRO0
    raise FundError(
        f"unable to detect Starknet account contract ABI at {hex(contract.address)}; "
        "proxy or unsupported contract"
    )


async def inspect_account_contract(
    contract: Contract, *, expected_public_key: int | None = None
) -> AccountInspection:
    """Detect Cairo 0/1 account family and reject guardians or non-Starknet signers."""
    kind = await _detect_account_kind(contract)
    funcs = contract.functions
    owner_type = "Starknet"

    if kind in (AccountKind.CAIRO1, AccountKind.CAIRO1_MULTIOWNER):
        if "get_owner_type" in funcs:
            try:
                owner_type = _unwrap_owner_type(await funcs["get_owner_type"].call())
            except Exception as exc:  # noqa: BLE001
                raise _wrap_rpc_error(exc, "read account get_owner_type") from exc
            if owner_type != "Starknet":
                raise FundError(
                    f"unsupported account owner signer type {owner_type!r}; "
                    "EVM EIP-191 and non-Starknet accounts are not supported"
                )

        if kind is AccountKind.CAIRO1_MULTIOWNER:
            guardian_guids: tuple[int, ...] = ()
            if "get_guardians_guids" in funcs:
                raw_guids = _unwrap_single(await funcs["get_guardians_guids"].call())
                guardian_guids = tuple(int(g) for g in (raw_guids or []))
                if guardian_guids:
                    raise FundError(
                        "account has an active guardian multisig; offline multisig "
                        "flows are not supported"
                    )
            guardian = _unwrap_int(await funcs["get_guardian"].call())
            if guardian != 0:
                raise FundError(
                    "account has an active guardian multisig; offline multisig "
                    "flows are not supported"
                )
            guardian_backup = 0
        else:
            guardian = _unwrap_int(await funcs["get_guardian"].call())
            guardian_backup = (
                _unwrap_int(await funcs["get_guardian_backup"].call())
                if "get_guardian_backup" in funcs
                else 0
            )
            guardian_guids = ()
            if guardian != 0 or guardian_backup != 0:
                raise FundError(
                    "account has an active guardian multisig; offline multisig "
                    "flows are not supported"
                )

        try:
            owner_pubkey = _unwrap_int(await funcs["get_owner"].call())
        except ClientError as exc:
            raise FundError(
                f"unsupported or unreadable Cairo 1 account owner (possible EVM EIP-191 account): {exc.message}"
            ) from exc
    else:
        owner_pubkey = _unwrap_int(await funcs["getSigner"].call())
        guardian = _unwrap_int(await funcs["getGuardian"].call())
        guardian_backup = (
            _unwrap_int(await funcs["getGuardianBackup"].call())
            if "getGuardianBackup" in funcs
            else 0
        )
        guardian_guids = ()
        if guardian != 0 or guardian_backup != 0:
            raise FundError(
                "account has an active guardian multisig; offline multisig "
                "flows are not supported"
            )

    if (
        expected_public_key is not None
        and owner_pubkey != 0
        and owner_pubkey != expected_public_key
    ):
        raise FundError(
            "stored main L2 private key does not match the on-chain account owner"
        )

    return AccountInspection(
        kind=kind,
        owner_pubkey=owner_pubkey,
        owner_type=owner_type,
        guardian=guardian,
        guardian_backup=guardian_backup,
        guardian_guids=guardian_guids,
    )


def _extract_free_collateral(summary: Any) -> Decimal:
    raw = (
        summary.get("free_collateral")
        if isinstance(summary, Mapping)
        else getattr(summary, "free_collateral", None)
    )
    if raw is None or raw == "":
        raise FundError("account summary is missing free_collateral")
    try:
        value = Decimal(str(raw))
    except InvalidOperation as exc:
        raise FundError(f"invalid free_collateral from API: {raw!r}") from exc
    if not value.is_finite():
        raise FundError(f"invalid free_collateral from API: {raw!r}")
    return value


def _resource_bounds_summary(
    resource_bounds: Any,
) -> tuple[int, str, dict[str, dict[str, int]]]:
    l1_gas = resource_bounds.l1_gas
    l1_data_gas = resource_bounds.l1_data_gas
    l2_gas = resource_bounds.l2_gas
    summary = {
        "l1_gas": {
            "max_amount": int(l1_gas.max_amount),
            "max_price_per_unit": int(l1_gas.max_price_per_unit),
        },
        "l1_data_gas": {
            "max_amount": int(l1_data_gas.max_amount),
            "max_price_per_unit": int(l1_data_gas.max_price_per_unit),
        },
        "l2_gas": {
            "max_amount": int(l2_gas.max_amount),
            "max_price_per_unit": int(l2_gas.max_price_per_unit),
        },
    }
    max_fee_units = (
        summary["l1_gas"]["max_amount"] * summary["l1_gas"]["max_price_per_unit"]
        + summary["l1_data_gas"]["max_amount"]
        * summary["l1_data_gas"]["max_price_per_unit"]
        + summary["l2_gas"]["max_amount"] * summary["l2_gas"]["max_price_per_unit"]
    )
    return max_fee_units, format_token_units(max_fee_units, 18), summary


def _exec_status_name(status: Any) -> str:
    exec_status = getattr(status, "execution_status", None)
    if exec_status is None:
        return ""
    if isinstance(exec_status, TransactionExecutionStatus):
        return exec_status.value
    return str(getattr(exec_status, "value", exec_status)).split(".")[-1]


def _finality_status_name(status: Any) -> str:
    finality = getattr(status, "finality_status", None)
    if finality is None:
        return ""
    return str(getattr(finality, "value", finality)).split(".")[-1]


async def _wait_for_tx(
    starknet_account: StarknetAccount,
    tx_hash: int,
    *,
    attempts: int = DEFAULT_POLL_ATTEMPTS,
    interval: float = DEFAULT_POLL_INTERVAL,
) -> tuple[str, str]:
    """Poll Starknet tx status until SUCCEEDED/REVERTED, retrying transient -32603 lag."""
    for _ in range(attempts):
        try:
            status = await starknet_account.client.get_transaction_status(tx_hash)
        except ClientError as exc:
            msg = (exc.message or "").lower()
            # Right after submission the node may not have indexed the tx yet:
            # "Internal error" (-32603) or "Transaction hash not found" (29).
            if (
                exc.code in _TRANSIENT_STATUS_CODES
                or "internal error" in msg
                or "transaction hash not found" in msg
            ):
                await _async_sleep(interval)
                continue
            raise _wrap_rpc_error(
                exc, f"poll status for transaction {hex(tx_hash)}"
            ) from exc
        exec_name = _exec_status_name(status)
        finality_name = _finality_status_name(status)
        if exec_name == "SUCCEEDED":
            return finality_name, exec_name
        if exec_name == "REVERTED":
            reason = getattr(status, "failure_reason", None) or "unknown reason"
            raise FundError(f"L2 transaction {hex(tx_hash)} reverted: {reason}")
        await _async_sleep(interval)
    raise FundError(
        f"timed out waiting for terminal execution status of L2 transaction {hex(tx_hash)}"
    )


async def _read_l2_wallet_usdc_balance_async(
    *,
    config: Any,
    credential: Credential,
    timeout: float = 15.0,
) -> tuple[int, str]:
    """Read raw L2 ERC-20 USDC balance held outside Paraclear."""
    usdc_token = resolve_usdc_token(config, require_bridge=False)
    token_decimals = int(usdc_token.decimals)
    usdc_int = int(str(usdc_token.l2_token_address), 16)
    starknet_account = _build_starknet_account(config, credential, timeout=timeout)
    try:
        usdc_contract = await load_contract(
            starknet_account, usdc_int, use_proxy_checks=True
        )
        balance_fn = (
            "balance_of" if "balance_of" in usdc_contract.functions else "balanceOf"
        )
        units = _unwrap_int(
            await usdc_contract.functions[balance_fn].call(
                account=starknet_account.address
            )
        )
    except Exception as exc:  # noqa: BLE001
        raise _wrap_rpc_error(exc, "read L2 wallet USDC balance") from exc
    return units, format_token_units(units, token_decimals)


def read_l2_wallet_usdc_balance(
    *,
    config: Any,
    credential: Credential,
    timeout: float = 15.0,
) -> tuple[int, str]:
    """Read raw L2 ERC-20 USDC balance held outside Paraclear synchronously."""
    return asyncio.run(
        _read_l2_wallet_usdc_balance_async(
            config=config, credential=credential, timeout=timeout
        )
    )


async def _execute_async(
    *,
    operation: str,
    env: str,
    config: Any,
    credential: Credential,
    amount_raw: str | None,
    sweep_all: bool,
    submit: bool,
    timeout: float,
    l1_recipient: str | None,
    l2_recipient: str | None,
    stored_l1_address: str | None,
    free_collateral: Decimal | None,
    poll_attempts: int,
    poll_interval: float,
) -> FundMoveResult:
    usdc_token = resolve_usdc_token(config, require_bridge=(operation == "withdraw"))
    paraclear_decimals = int(config.paraclear_decimals)
    token_decimals = int(usdc_token.decimals)
    if sweep_all:
        if operation != "paraclear-deposit":
            raise FundError(
                f"--all is only supported for paraclear-deposit, not {operation!r}"
            )
        if amount_raw is not None:
            raise FundError("pass either --amount or --all, not both")
        parsed_amount: UsdcAmount | None = None
    else:
        parsed_amount = parse_usdc_amount(
            amount_raw or "",
            token_decimals=token_decimals,
            paraclear_decimals=paraclear_decimals,
        )

    warnings: list[str] = []
    validated_l1: str | None = None
    validated_l2: str | None = None
    if operation == "withdraw":
        validated_l1 = validate_l1_recipient(l1_recipient or "")
        if stored_l1_address and stored_l1_address.lower() != validated_l1.lower():
            warnings.append(
                f"--l1-address {validated_l1} differs from stored {env} l1_address ({stored_l1_address})"
            )
    elif operation == "transfer":
        validated_l2 = validate_l2_recipient(
            l2_recipient or "", sender_l2_address=credential.l2_address
        )

    paraclear_address_hex = str(config.paraclear_address)
    usdc_address_hex = str(usdc_token.l2_token_address)
    paraclear_int = int(paraclear_address_hex, 16)
    usdc_int = int(usdc_address_hex, 16)
    bridge_address_hex = (
        str(usdc_token.l2_bridge_address) if operation == "withdraw" else None
    )

    starknet_account = _build_starknet_account(config, credential, timeout=timeout)
    account_contract = await load_contract(
        starknet_account, starknet_account.address, use_proxy_checks=True
    )
    inspection = await inspect_account_contract(
        account_contract,
        expected_public_key=starknet_account.signer.public_key,
    )
    paraclear_contract = await load_contract(
        starknet_account, paraclear_int, use_proxy_checks=False
    )

    paraclear_balance_units = _unwrap_int(
        await paraclear_contract.functions["get_token_asset_balance"].call(
            account=starknet_account.address,
            token_address=usdc_int,
        )
    )
    paraclear_balance_str = format_token_units(
        paraclear_balance_units, paraclear_decimals
    )

    bridge_version: int | None = None
    bridge_entrypoint: str | None = None
    allowance_entrypoint: str | None = None
    wallet_balance_str: str | None = None
    free_collateral_str = (
        _format_decimal(free_collateral) if free_collateral is not None else None
    )

    shortfalls: list[str] = []
    calls: list[Any] = []

    if operation in ("withdraw", "transfer"):
        assert parsed_amount is not None
        if parsed_amount.paraclear_units > paraclear_balance_units:
            shortfall = format_token_units(
                parsed_amount.paraclear_units - paraclear_balance_units,
                paraclear_decimals,
            )
            shortfalls.append(
                f"insufficient Paraclear USDC balance (have {paraclear_balance_str}, "
                f"need {parsed_amount.amount}, shortfall {shortfall})"
            )
        if free_collateral is None:
            raise FundError("account summary is missing free_collateral")
        if parsed_amount.decimal_value > free_collateral:
            shortfall_fc = _format_decimal(
                parsed_amount.decimal_value - free_collateral
            )
            shortfalls.append(
                f"insufficient free collateral (have {free_collateral_str}, "
                f"need {parsed_amount.amount}, shortfall {shortfall_fc})"
            )

        if operation == "withdraw":
            if validated_l1 is None or bridge_address_hex is None:
                raise FundError(
                    "withdraw requires --l1-address and USDC l2_bridge_address"
                )
            bridge_contract = await load_contract(
                starknet_account,
                int(bridge_address_hex, 16),
                use_proxy_checks=True,
            )
            bridge_version = _unwrap_int(
                await bridge_contract.functions["get_version"].call()
            )
            bridge_entrypoint = (
                "initiate_token_withdraw"
                if bridge_version >= 2
                else "initiate_withdraw"
            )
            if not shortfalls:
                calls.append(
                    paraclear_contract.functions["withdraw"].prepare_invoke_v3(
                        token_address=usdc_int,
                        amount=parsed_amount.paraclear_units,
                    )
                )
                l1_recipient_int = int(validated_l1, 16)
                if bridge_version >= 2:
                    calls.append(
                        bridge_contract.functions[
                            "initiate_token_withdraw"
                        ].prepare_invoke_v3(
                            l1_token={"address": int(usdc_token.l1_token_address, 16)},
                            l1_recipient={"address": l1_recipient_int},
                            amount=parsed_amount.token_units,
                        )
                    )
                else:
                    fn = bridge_contract.functions["initiate_withdraw"]
                    recipient_arg: Any = l1_recipient_int
                    inputs = getattr(fn, "inputs", None) or ()
                    if isinstance(inputs, Mapping):
                        rec_type = inputs.get("l1_recipient")
                        if "EthAddress" in str(rec_type):
                            recipient_arg = {"address": l1_recipient_int}
                    else:
                        for inp in inputs:
                            name = (
                                inp.get("name")
                                if isinstance(inp, Mapping)
                                else getattr(inp, "name", None)
                            )
                            typ = (
                                inp.get("type")
                                if isinstance(inp, Mapping)
                                else getattr(inp, "type", None)
                            )
                            if name == "l1_recipient" and "EthAddress" in str(typ):
                                recipient_arg = {"address": l1_recipient_int}
                                break
                    calls.append(
                        fn.prepare_invoke_v3(
                            l1_recipient=recipient_arg,
                            amount=parsed_amount.token_units,
                        )
                    )
        else:
            if validated_l2 is None:
                raise FundError("transfer requires --to")
            if not shortfalls:
                calls.append(
                    paraclear_contract.functions["transfer"].prepare_invoke_v3(
                        recipient=int(validated_l2, 16),
                        token_address=usdc_int,
                        amount=parsed_amount.paraclear_units,
                    )
                )
    elif operation == "paraclear-deposit":
        usdc_contract = await load_contract(
            starknet_account, usdc_int, use_proxy_checks=True
        )
        balance_fn = (
            "balance_of" if "balance_of" in usdc_contract.functions else "balanceOf"
        )
        allowance_entrypoint = (
            "increase_allowance"
            if "increase_allowance" in usdc_contract.functions
            else "increaseAllowance"
        )
        wallet_balance_units = _unwrap_int(
            await usdc_contract.functions[balance_fn].call(
                account=starknet_account.address
            )
        )
        wallet_balance_str = format_token_units(wallet_balance_units, token_decimals)
        if sweep_all:
            if wallet_balance_units <= 0:
                return FundMoveResult(
                    operation=operation,
                    env=env,
                    account=credential.l2_address,
                    account_kind=inspection.kind.value,
                    owner_type=inspection.owner_type,
                    amount="0",
                    token_units=0,
                    paraclear_units=0,
                    usdc_l2_address=usdc_address_hex,
                    paraclear_address=paraclear_address_hex,
                    submitted=False,
                    blocked=NO_WALLET_USDC_TO_SWEEP,
                    allowance_entrypoint=allowance_entrypoint,
                    paraclear_balance=paraclear_balance_str,
                    free_collateral=free_collateral_str,
                    l2_wallet_balance="0",
                    warnings=tuple(warnings),
                )
            parsed_amount = parse_usdc_amount(
                wallet_balance_str,
                token_decimals=token_decimals,
                paraclear_decimals=paraclear_decimals,
            )
        assert parsed_amount is not None
        if parsed_amount.token_units > wallet_balance_units:
            shortfall = format_token_units(
                parsed_amount.token_units - wallet_balance_units, token_decimals
            )
            shortfalls.append(
                f"insufficient L2 wallet USDC balance (have {wallet_balance_str}, "
                f"need {parsed_amount.amount}, shortfall {shortfall})"
            )
        if not shortfalls:
            calls.extend(
                [
                    usdc_contract.functions[allowance_entrypoint].prepare_invoke_v3(
                        paraclear_int,
                        parsed_amount.token_units,
                    ),
                    paraclear_contract.functions["deposit"].prepare_invoke_v3(
                        usdc_int,
                        parsed_amount.paraclear_units,
                    ),
                ]
            )
    else:
        raise FundError(f"unsupported fund operation {operation!r}")

    assert parsed_amount is not None
    if shortfalls:
        blocked = "; ".join(shortfalls)
        return FundMoveResult(
            operation=operation,
            env=env,
            account=credential.l2_address,
            account_kind=inspection.kind.value,
            owner_type=inspection.owner_type,
            amount=parsed_amount.amount,
            token_units=parsed_amount.token_units,
            paraclear_units=parsed_amount.paraclear_units,
            usdc_l2_address=usdc_address_hex,
            paraclear_address=paraclear_address_hex,
            submitted=False,
            blocked=blocked,
            recipient_l1=validated_l1,
            recipient_l2=validated_l2,
            bridge_address=bridge_address_hex,
            bridge_version=bridge_version,
            bridge_entrypoint=bridge_entrypoint,
            allowance_entrypoint=allowance_entrypoint,
            paraclear_balance=paraclear_balance_str,
            free_collateral=free_collateral_str,
            l2_wallet_balance=wallet_balance_str,
            warnings=tuple(warnings),
        )

    try:
        prepared_invoke = await starknet_account.prepare_invoke(
            calls=calls, auto_estimate=True
        )
    except Exception as exc:  # noqa: BLE001
        raise _wrap_rpc_error(exc, f"estimate fee for {operation}") from exc

    max_fee_units, max_fee_str, rb_summary = _resource_bounds_summary(
        prepared_invoke.resource_bounds
    )

    if not submit:
        return FundMoveResult(
            operation=operation,
            env=env,
            account=credential.l2_address,
            account_kind=inspection.kind.value,
            owner_type=inspection.owner_type,
            amount=parsed_amount.amount,
            token_units=parsed_amount.token_units,
            paraclear_units=parsed_amount.paraclear_units,
            usdc_l2_address=usdc_address_hex,
            paraclear_address=paraclear_address_hex,
            submitted=False,
            blocked=None,
            recipient_l1=validated_l1,
            recipient_l2=validated_l2,
            bridge_address=bridge_address_hex,
            bridge_version=bridge_version,
            bridge_entrypoint=bridge_entrypoint,
            allowance_entrypoint=allowance_entrypoint,
            paraclear_balance=paraclear_balance_str,
            free_collateral=free_collateral_str,
            l2_wallet_balance=wallet_balance_str,
            estimated_max_fee_units=max_fee_units,
            estimated_max_fee=max_fee_str,
            resource_bounds=rb_summary,
            warnings=tuple(warnings),
        )

    try:
        signature = starknet_account.signer.sign_transaction(prepared_invoke)
        sent = await starknet_account.send_transaction(prepared_invoke, signature)
    except Exception as exc:  # noqa: BLE001
        raise _wrap_rpc_error(exc, f"submit {operation} transaction") from exc

    tx_hash_int = int(sent.transaction_hash)
    tx_hash_hex = hex(tx_hash_int)
    finality_name, exec_name = await _wait_for_tx(
        starknet_account,
        tx_hash_int,
        attempts=poll_attempts,
        interval=poll_interval,
    )

    reminders = [CLEAR_SIGNER_REMINDER_TEMPLATE.format(env=env)]
    if operation == "withdraw":
        reminders.append(STAGE2_CLAIM_REMINDER)

    return FundMoveResult(
        operation=operation,
        env=env,
        account=credential.l2_address,
        account_kind=inspection.kind.value,
        owner_type=inspection.owner_type,
        amount=parsed_amount.amount,
        token_units=parsed_amount.token_units,
        paraclear_units=parsed_amount.paraclear_units,
        usdc_l2_address=usdc_address_hex,
        paraclear_address=paraclear_address_hex,
        submitted=True,
        blocked=None,
        recipient_l1=validated_l1,
        recipient_l2=validated_l2,
        bridge_address=bridge_address_hex,
        bridge_version=bridge_version,
        bridge_entrypoint=bridge_entrypoint,
        allowance_entrypoint=allowance_entrypoint,
        paraclear_balance=paraclear_balance_str,
        free_collateral=free_collateral_str,
        l2_wallet_balance=wallet_balance_str,
        estimated_max_fee_units=max_fee_units,
        estimated_max_fee=max_fee_str,
        resource_bounds=rb_summary,
        tx_hash=tx_hash_hex,
        finality_status=finality_name,
        execution_status=exec_name,
        warnings=tuple(warnings),
        reminders=tuple(reminders),
    )


def execute_fund_move(
    *,
    operation: str,
    env: str,
    config: Any,
    credential: Credential,
    amount_raw: str | None = None,
    sweep_all: bool = False,
    submit: bool,
    timeout: float = 30.0,
    l1_recipient: str | None = None,
    l2_recipient: str | None = None,
    stored_l1_address: str | None = None,
    free_collateral: Decimal | None = None,
    poll_attempts: int = DEFAULT_POLL_ATTEMPTS,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
) -> FundMoveResult:
    """Run a guarded L2 fund-move plan or submit synchronously."""
    return asyncio.run(
        _execute_async(
            operation=operation,
            env=env,
            config=config,
            credential=credential,
            amount_raw=amount_raw,
            sweep_all=sweep_all,
            submit=submit,
            timeout=timeout,
            l1_recipient=l1_recipient,
            l2_recipient=l2_recipient,
            stored_l1_address=stored_l1_address,
            free_collateral=free_collateral,
            poll_attempts=poll_attempts,
            poll_interval=poll_interval,
        )
    )


__all__ = [
    "CLEAR_SIGNER_REMINDER_TEMPLATE",
    "DEFAULT_POLL_ATTEMPTS",
    "DEFAULT_POLL_INTERVAL",
    "NO_WALLET_USDC_TO_SWEEP",
    "STAGE2_CLAIM_REMINDER",
    "AccountInspection",
    "AccountKind",
    "FundError",
    "FundMoveResult",
    "UsdcAmount",
    "execute_fund_move",
    "format_token_units",
    "inspect_account_contract",
    "load_contract",
    "parse_usdc_amount",
    "read_l2_wallet_usdc_balance",
    "resolve_usdc_token",
    "validate_l1_recipient",
    "validate_l2_recipient",
]
