"""Probe the Paradex L1 bridges for deposit readiness.

A deposit needs the bridge to *accept* a call, not merely to exist: the USDC
bridge can hold tens of millions and still reject every deposit when it sits at
its configured cap. This module reads what the chain will tell us about each
bridge and simulates a deposit when the caller's allowance allows it, so a dead
rail is obvious before anyone signs an approval.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from paradex_cli.deposit import (
    BridgeToken,
    default_msg_fee_wei,
    deposit_calls,
)
from paradex_cli.l1 import encode_allowance, encode_balance_of

# keccak selectors, computed once so this module needs no hashing dependency.
SELECTOR_MAX_TOTAL_BALANCE = (
    "0x195340751674d780ae5d73ce3af60d7db520303c961a43c646d8567b5a9a1d00"
)
# getMaxTotalBalance(address token): the per-token cap on the 2.0 multi-token bridge
SELECTOR_MAX_TOTAL_BALANCE_TOKEN = "0x4baf43da"
SELECTOR_IDENTIFY = "0xeeb7286636ba1b43ba4e0a58723e3027bb78b28952160fff951e7d2e7cfaeed7"
TOPIC_LOG_DEPOSIT = "0x5b5dbc6c64043a15d3fe6943a6e443a826b78755edc257b2ec890c022225dbcf"

DEFAULT_PROBE_AMOUNT_USDC = "10"
DEFAULT_PROBE_AMOUNT_ETH = "0.001"
DEFAULT_SCAN_BLOCKS = 5000
_LOG_CHUNK = 2000
GAS_BUFFER_WEI = 500_000_000_000_000  # 0.0005 ETH, headroom for gas on the probe
# Bridges configured with uint256::MAX effectively have no deposit cap.
_UNLIMITED_CAP_THRESHOLD = 2**255

# Both bridges' isValidL2Address accepts 0x1; the probe only cares that the
# call itself is accepted, so the recipient does not matter.
PROBE_L2_RECIPIENT = "0x1"


@dataclass(frozen=True)
class BridgeHealth:
    """One bridge's readiness, as far as the chain will reveal."""

    symbol: str
    address: str
    has_code: bool
    identity: str | None
    amount: str
    held_raw: int
    held_display: str
    cap_raw: int | None
    cap_display: str | None
    over_cap: bool | None
    simulation: str  # ok | rejected | needs-allowance | skipped
    deposit_events: int | None
    scanned_blocks: int
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def usable(self) -> bool:
        return self.has_code and self.simulation == "ok"

    @property
    def verdict(self) -> str:
        if not self.has_code:
            return "no contract"
        if self.simulation == "rejected" or self.over_cap is True:
            return "blocked"
        if self.simulation == "ok":
            return "open"
        return "not tested"


def _decode_string(returned: str | None) -> str | None:
    """Decode an ABI-encoded dynamic string, tolerating odd prefixes."""
    if not returned or returned in ("0x", "0x0"):
        return None
    raw = bytes.fromhex(returned[2:])
    if len(raw) < 64:
        return None
    offset = int.from_bytes(raw[:32], "big")
    if offset + 32 > len(raw):
        return None
    length = int.from_bytes(raw[offset : offset + 32], "big")
    body = raw[offset + 32 : offset + 32 + length]
    if len(body) != length:
        return None
    return body.decode("utf-8", "replace").strip("\x00").strip()


def _cap(rpc: Any, address: str, token_address: str | None = None) -> int | None:
    """Read the deposit cap: per-token on the 2.0 bridge, global on the ETH one."""
    selectors = []
    if token_address is not None:
        selectors.append(
            SELECTOR_MAX_TOTAL_BALANCE_TOKEN
            + int(token_address, 16).to_bytes(32, "big").hex()
        )
    selectors.append(SELECTOR_MAX_TOTAL_BALANCE)
    for selector in selectors:
        try:
            value = rpc.call_contract(address, selector)
        except Exception:  # noqa: BLE001 - try the next getter
            continue
        if value and value != "0x":
            return int(value, 16)
    return None


def _identity(rpc: Any, address: str) -> str | None:
    try:
        return _decode_string(rpc.call_contract(address, SELECTOR_IDENTIFY))
    except Exception:  # noqa: BLE001
        return None


def _deposit_events(rpc: Any, address: str, head: int, blocks: int) -> int | None:
    """Count LogDeposit events in the recent window, or None when unavailable."""
    total = 0
    start = max(0, head - blocks)
    while start <= head:
        end = min(start + _LOG_CHUNK - 1, head)
        try:
            logs = rpc.call(
                "eth_getLogs",
                [
                    {
                        "address": address,
                        "fromBlock": hex(start),
                        "toBlock": hex(end),
                        "topics": [TOPIC_LOG_DEPOSIT],
                    }
                ],
            )
        except Exception:  # noqa: BLE001 - some endpoints refuse log queries
            return None
        if not isinstance(logs, list):
            return None
        total += len(logs)
        start = end + 1
    return total


def _simulate(
    rpc: Any,
    token: BridgeToken,
    *,
    sender: str | None,
    amount_units: int,
    allowance_units: int | None,
    token_balance_units: int | None,
    eth_balance_wei: int,
    paraclear: str | None = None,
    msg_fee_wei: int | None = None,
) -> str:
    """Try a deposit, but only report on the bridge; affordability is not its fault."""
    if sender is None:
        return "skipped"

    fee = (
        default_msg_fee_wei(rpc.fee_data().gas_price_wei)
        if msg_fee_wei is None
        else msg_fee_wei
    )
    if token.native:
        if eth_balance_wei < amount_units + fee + GAS_BUFFER_WEI:
            return "insufficient-funds"
    else:
        if eth_balance_wei < fee + GAS_BUFFER_WEI:
            return "insufficient-funds"
        if token_balance_units is not None and token_balance_units < amount_units:
            return "insufficient-balance"
        if (allowance_units or 0) < amount_units:
            return "needs-allowance"

    for call in deposit_calls(
        token, amount_units, PROBE_L2_RECIPIENT, fee, paraclear=paraclear
    ):
        try:
            rpc.estimate_gas(
                sender=sender, to=token.bridge, data=call.data, value=call.value_wei
            )
            return "ok"
        except Exception:  # noqa: BLE001 - try the next encoding, then give up
            continue
    return "rejected"


def bridge_health(
    rpc: Any,
    token: BridgeToken,
    *,
    amount: str,
    sender: str | None = None,
    blocks: int = DEFAULT_SCAN_BLOCKS,
    head: int | None = None,
    paraclear: str | None = None,
    msg_fee_wei: int | None = None,
) -> BridgeHealth:
    """Probe one bridge: identity, cap, balance, recent deposits, simulation."""
    address = token.bridge
    has_code = rpc.get_code(address) not in ("0x", "0x0")

    decimals = 18 if token.native else token.decimals
    amount_units = _units(amount, decimals)

    eth_balance_wei = rpc.get_balance(sender) if sender else 0
    token_balance_units: int | None = None
    allowance_units: int | None = None
    if token.native:
        held_raw = rpc.get_balance(address)
    else:
        held_raw = rpc.call_uint(token.token, encode_balance_of(address))
        if sender:
            token_balance_units = rpc.call_uint(token.token, encode_balance_of(sender))
            allowance_units = rpc.call_uint(
                token.token, encode_allowance(sender, address)
            )

    cap_raw = _cap(rpc, address, None if token.native else token.token)
    over_cap = None if cap_raw is None else held_raw >= cap_raw
    simulation = _simulate(
        rpc,
        token,
        sender=sender,
        amount_units=amount_units,
        allowance_units=allowance_units,
        token_balance_units=token_balance_units,
        eth_balance_wei=eth_balance_wei,
        paraclear=paraclear,
        msg_fee_wei=msg_fee_wei,
    )

    top = head if head is not None else rpc.block_number()
    events = _deposit_events(rpc, address, top, blocks)

    notes: list[str] = []
    if cap_raw is None:
        notes.append("maxTotalBalance() could not be read from this bridge")
    if over_cap:
        notes.append(
            "the bridge holds at least its maximum total balance, so deposits are disabled"
        )
    if events == 0:
        notes.append(
            f"no deposit events in the last {blocks:,} blocks (may just be quiet)"
        )
    if simulation == "needs-allowance":
        notes.append(
            "a simulated deposit needs an allowance first, so the bridge was not tested"
        )
    if simulation == "insufficient-balance":
        notes.append("the wallet does not hold enough of the token to run the probe")
    if simulation == "insufficient-funds":
        notes.append(
            "the wallet does not hold enough ETH for the probe amount, fee and gas"
        )

    return BridgeHealth(
        symbol=token.symbol,
        address=address,
        has_code=has_code,
        identity=_identity(rpc, address),
        amount=amount,
        held_raw=held_raw,
        held_display=(
            f"{held_raw / 10**18:,.6f} ETH"
            if token.native
            else f"{held_raw / 10**decimals:,.6f} {token.symbol}"
        ),
        cap_raw=cap_raw,
        cap_display=(
            None
            if cap_raw is None
            else (
                "unlimited"
                if cap_raw >= _UNLIMITED_CAP_THRESHOLD
                else (
                    f"{cap_raw / 10**18:,.4f} ETH"
                    if token.native
                    else f"{cap_raw / 10**decimals:,.2f} {token.symbol}"
                )
            )
        ),
        over_cap=over_cap,
        simulation=simulation,
        deposit_events=events,
        scanned_blocks=blocks,
        notes=tuple(notes),
    )


def _units(amount: str, decimals: int) -> int:
    from decimal import Decimal, InvalidOperation

    try:
        value = Decimal(str(amount).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid amount {amount!r}") from exc
    scaled = value * (10**decimals)
    if scaled != scaled.to_integral_value():
        raise ValueError(f"amount {amount!r} has more than {decimals} decimal places")
    return int(scaled)


def health_to_dict(health: BridgeHealth) -> dict[str, Any]:
    return {
        "symbol": health.symbol,
        "address": health.address,
        "has_code": health.has_code,
        "identity": health.identity,
        "amount": health.amount,
        "held": health.held_display,
        "cap": health.cap_display,
        "over_cap": health.over_cap,
        "simulation": health.simulation,
        "deposit_events": health.deposit_events,
        "scanned_blocks": health.scanned_blocks,
        "verdict": health.verdict,
        "usable": health.usable,
        "notes": list(health.notes),
    }


__all__ = [
    "DEFAULT_PROBE_AMOUNT_ETH",
    "DEFAULT_PROBE_AMOUNT_USDC",
    "DEFAULT_SCAN_BLOCKS",
    "BridgeHealth",
    "bridge_health",
    "health_to_dict",
]
