"""Plan and verify an Ethereum-to-Paradex bridge deposit without a key.

The planner reads L1 state over JSON-RPC and emits exactly the transactions a
wallet must sign: an optional ERC-20 ``approve`` and the bridge ``deposit``.
It never signs and never asks for an Ethereum private key; handing the emitted
transactions to MetaMask (or the Paradex UI) is the intended path.

The verifier reads the L2 side through the Paradex API and reports whether the
credit has landed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from paradex_cli.l1 import (
    FeeData,
    encode_allowance,
    encode_approve,
    encode_balance_of,
    encode_deposit,
    encode_deposit_with_message,
    encode_token_deposit,
    normalise_address,
)

DEFAULT_MSG_FEE_ETH: str = "0.0002"
# The bridge charges DEPOSIT_FEE_GAS * gas price for the L1->L2 message, floored
# at MIN_FEE on mainnet. The Paradex UI sends exactly that; our fixed default was
# ~9x larger.
DEPOSIT_FEE_GAS: int = 20_000
MIN_MSG_FEE_WEI: int = 10**12
DEFAULT_MIN_ETH_RESERVE_ETH: str = "0.01"
MAX_L1_MSG_FEE_WEI: int = 10**18  # StarknetMessaging.MAX_L1_MSG_FEE

# Conservative limits used only when the deposit cannot be simulated yet,
# which is the normal case while the approve is still pending.
APPROVE_GAS_FALLBACK: int = 100_000
ERC20_DEPOSIT_GAS_FALLBACK: int = 300_000

NATIVE_ETH_TOKEN = "0x0000000000000000000000000000000000455448"

_L2_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{1,64}$")


class DepositError(ValueError):
    """Raised when a deposit cannot be planned safely."""


@dataclass(frozen=True)
class BridgeToken:
    """One entry from Paradex's ``system/config`` bridged-token list."""

    symbol: str
    decimals: int
    bridge: str
    token: str

    @property
    def native(self) -> bool:
        return self.token.lower() == NATIVE_ETH_TOKEN


@dataclass(frozen=True)
class DepositCall:
    """One way to call the bridge, to be tried in preference order."""

    data: str
    value_wei: int


def default_msg_fee_wei(gas_price_wei: int) -> int:
    """The fee the bridge expects: DEPOSIT_FEE_GAS at the current gas price."""
    return max(DEPOSIT_FEE_GAS * gas_price_wei, MIN_MSG_FEE_WEI)


def deposit_calls(
    token: BridgeToken,
    amount_units: int,
    l2_recipient: str,
    msg_fee_wei: int,
    *,
    paraclear: str | None = None,
) -> tuple[DepositCall, ...]:
    """Deposit encodings to try, most likely first.

    Paradex is a clearing appchain, so a deposit must be addressed to the
    Paraclear contract with the account carried in ``message`` — that is what
    the bridge's ``depositWithMessage`` path does and what the Paradex UI calls.
    Addressing the account directly (``deposit``) leaves the deposit queued.
    This applies to native ETH too, which the bridge takes as its placeholder
    token address.

    An ERC-20 deposit pays the message fee as ``msg.value``; the native bridge
    takes the amount out of ``msg.value`` and treats the remainder as the fee.
    """
    value = amount_units + msg_fee_wei if token.native else msg_fee_wei
    calls: list[DepositCall] = []
    if paraclear:
        calls.append(
            DepositCall(
                encode_deposit_with_message(
                    token.token, amount_units, paraclear, [int(l2_recipient, 16)]
                ),
                value,
            )
        )
    calls.append(
        DepositCall(
            encode_token_deposit(token.token, amount_units, l2_recipient), value
        )
    )
    calls.append(DepositCall(encode_deposit(amount_units, l2_recipient), value))
    return tuple(calls)


@dataclass(frozen=True)
class Step:
    """One unsigned Ethereum transaction in the plan."""

    label: str
    function: str
    to: str
    data: str
    value_wei: int
    gas: int
    max_fee_per_gas: int
    priority_fee_wei: int = 0
    eip1559: bool = False

    @property
    def max_cost_wei(self) -> int:
        return self.gas * self.max_fee_per_gas + self.value_wei


@dataclass(frozen=True)
class Plan:
    l1_address: str
    l2_address: str
    asset: str
    amount: str
    amount_units: int
    decimals: int
    steps: tuple[Step, ...]
    warnings: tuple[str, ...]
    blocked: str | None
    observations: dict[str, Any] = field(default_factory=dict)
    gas_total_wei: int = 0
    msg_fee_wei: int = 0
    eth_price_usd: float | None = None
    amount_usd: float | None = None
    overhead_wei: int = 0

    @property
    def max_cost_wei(self) -> int:
        return sum(step.max_cost_wei for step in self.steps)

    @property
    def overhead_usd(self) -> float | None:
        if self.eth_price_usd is None:
            return None
        return self.overhead_wei / 10**18 * self.eth_price_usd

    @property
    def overhead_pct(self) -> float | None:
        overhead = self.overhead_usd
        if overhead is None or not self.amount_usd:
            return None
        return overhead / self.amount_usd * 100


def _field(entry: Any, name: str) -> Any:
    if isinstance(entry, dict):
        return entry.get(name)
    return getattr(entry, name, None)


def bridge_tokens(config: Any) -> dict[str, BridgeToken]:
    """Return the bridged tokens from a ``SystemConfig`` keyed by symbol."""
    entries = getattr(config, "bridged_tokens", None) or []
    tokens: dict[str, BridgeToken] = {}
    for entry in entries:
        symbol = _field(entry, "symbol") or _field(entry, "name")
        bridge = _field(entry, "l1_bridge_address")
        token = _field(entry, "l1_token_address")
        decimals = _field(entry, "decimals")
        if not symbol or not bridge or not token or decimals is None:
            continue
        tokens[str(symbol).upper()] = BridgeToken(
            symbol=str(symbol).upper(),
            decimals=int(decimals),
            bridge=str(bridge),
            token=str(token),
        )
    return tokens


def parse_amount(text: str, decimals: int) -> int:
    """Convert a human-readable amount into base units, rejecting extra precision."""
    try:
        value = Decimal(str(text).strip())
    except (InvalidOperation, ValueError) as exc:
        raise DepositError(f"invalid amount {text!r}") from exc
    if value <= 0:
        raise DepositError(f"amount must be positive, got {text!r}")

    scaled = value * (10**decimals)
    if scaled != scaled.to_integral_value():
        raise DepositError(f"amount {text!r} has more than {decimals} decimal places")
    return int(scaled)


def parse_eth(text: str) -> int:
    return parse_amount(text, 18)


def format_units(units: int, decimals: int) -> str:
    """Render base units as a human-readable decimal string."""
    scale = 10**decimals
    whole, fraction = divmod(units, scale)
    if not fraction:
        return f"{whole:,}"
    digits = str(fraction).rjust(decimals, "0").rstrip("0")
    return f"{whole:,}.{digits}"


def format_eth(wei: int) -> str:
    return format_units(wei, 18)


def _normalise_l2(address: str) -> str:
    text = address.strip()
    if not _L2_ADDRESS_RE.match(text):
        raise DepositError(f"{address!r} is not a 0x-prefixed Starknet address")
    return text.lower()


def _require_contract(rpc: Any, address: str, label: str) -> None:
    if rpc.get_code(address) in ("0x", "0x0"):
        raise DepositError(
            f"no contract code at {address} ({label}); refusing to build a plan"
        )


def _gas(
    rpc: Any,
    sender: str,
    to: str,
    data: str,
    value: int,
    fees: FeeData,
    label: str,
    *,
    fallback: int | None = None,
    warnings: list[str] | None = None,
    hint: str | None = None,
) -> Step:
    try:
        gas = rpc.estimate_gas(sender=sender, to=to, data=data, value=value)
    except Exception as exc:  # noqa: BLE001 - RPC errors already carry context
        if fallback is None:
            message = f"cannot estimate gas for {label}: {exc}"
            if hint:
                message = f"{message}. {hint}"
            raise DepositError(message) from exc
        gas = fallback
        if warnings is not None:
            warnings.append(
                f"gas for {label} could not be simulated; using {gas:,} as a conservative "
                "limit (re-run after the approve is mined to confirm)"
            )
    return Step(
        label=label,
        function=label.split()[0],
        to=to,
        data=data,
        value_wei=value,
        gas=gas,
        max_fee_per_gas=fees.max_fee_per_gas,
        priority_fee_wei=fees.priority_fee_wei,
        eip1559=fees.is_eip1559,
    )


def _deposit_step(
    rpc: Any,
    sender: str,
    token: BridgeToken,
    amount_units: int,
    l2_recipient: str,
    msg_fee_wei: int,
    fees: FeeData,
    *,
    label: str,
    paraclear: str | None = None,
    fallback_gas: int | None = None,
    warnings: list[str] | None = None,
    hint: str | None = None,
) -> Step:
    """Build the deposit step, preferring whichever encoding the bridge accepts."""
    candidates = deposit_calls(
        token, amount_units, l2_recipient, msg_fee_wei, paraclear=paraclear
    )

    last_error: Exception | None = None
    for call in candidates:
        try:
            gas = rpc.estimate_gas(
                sender=sender,
                to=token.bridge,
                data=call.data,
                value=call.value_wei,
            )
        except Exception as exc:  # noqa: BLE001 - try the next encoding
            last_error = exc
            continue
        return Step(
            label=label,
            function="deposit",
            to=token.bridge,
            data=call.data,
            value_wei=call.value_wei,
            gas=gas,
            max_fee_per_gas=fees.max_fee_per_gas,
            priority_fee_wei=fees.priority_fee_wei,
            eip1559=fees.is_eip1559,
        )

    if fallback_gas is not None:
        # Typically a pending approve, which makes transferFrom revert. Keep the
        # preferred encoding and a conservative limit; re-running confirms it.
        call = candidates[0]
        if warnings is not None:
            warnings.append(
                f"gas for {label} could not be simulated; using {fallback_gas:,} as a "
                "conservative limit (re-run after the approve is mined to confirm)"
            )
        return Step(
            label=label,
            function="deposit",
            to=token.bridge,
            data=call.data,
            value_wei=call.value_wei,
            gas=fallback_gas,
            max_fee_per_gas=fees.max_fee_per_gas,
            priority_fee_wei=fees.priority_fee_wei,
            eip1559=fees.is_eip1559,
        )

    message = f"cannot estimate gas for {label}: no supported deposit encoding was accepted ({last_error})"
    if hint:
        message = f"{message}. {hint}"
    raise DepositError(message)


def build_plan(
    rpc: Any,
    config: Any,
    *,
    l1_address: str,
    l2_address: str,
    amount: str,
    asset: str = "auto",
    msg_fee_wei: int | None = None,
    min_eth_reserve_wei: int = parse_eth(DEFAULT_MIN_ETH_RESERVE_ETH),
    paraclear_address: str | None = None,
    approve_amount: str | None = None,
    eth_price_usd: float | None = None,
    max_fee_pct: float | None = 2.0,
    min_deposit_usd: float | None = 5.0,
) -> Plan:
    """Build an unsigned deposit plan, or explain why one cannot be built.

    ``asset`` is ``auto`` (USDC when the wallet has enough), ``usdc``, or
    ``eth``. With ``auto`` and too little USDC the plan is *blocked* rather
    than silently switching to the ETH bridge, because USDC is what Paradex
    uses for margin.
    """
    asset = asset.lower()
    if asset not in ("auto", "usdc", "eth"):
        raise DepositError(f"unknown asset {asset!r}; expected auto, usdc or eth")
    if msg_fee_wei is not None and (
        msg_fee_wei < 0 or msg_fee_wei > MAX_L1_MSG_FEE_WEI
    ):
        raise DepositError("message fee must be between 0 and 1 ETH")

    l1 = normalise_address(l1_address)
    l2 = _normalise_l2(l2_address)

    expected_chain = int(str(getattr(config, "l1_chain_id", "1")))
    actual_chain = rpc.chain_id()
    if actual_chain != expected_chain:
        raise DepositError(
            f"RPC is on chain {actual_chain} but Paradex uses chain {expected_chain}; "
            "point --rpc-url at the right network"
        )

    tokens = bridge_tokens(config)
    if "USDC" not in tokens:
        raise DepositError("system config has no USDC bridge entry")
    usdc = tokens["USDC"]
    eth = tokens.get("ETH")

    _require_contract(rpc, usdc.token, "USDC token")
    _require_contract(rpc, usdc.bridge, "USDC bridge")
    if eth is not None:
        _require_contract(rpc, eth.bridge, "ETH bridge")

    eth_balance = rpc.get_balance(l1)
    usdc_balance = rpc.call_uint(usdc.token, encode_balance_of(l1))
    fees = rpc.fee_data()
    if msg_fee_wei is None:
        msg_fee_wei = default_msg_fee_wei(fees.gas_price_wei)
    paraclear = paraclear_address or getattr(config, "paraclear_address", None)

    warnings: list[str] = []
    blocked: str | None = None

    requested_usdc = parse_amount(amount, usdc.decimals)
    requested_eth = parse_amount(amount, 18)

    if asset == "usdc":
        path = "usdc" if usdc_balance >= requested_usdc else None
        if path is None:
            blocked = (
                f"wallet holds {format_units(usdc_balance, usdc.decimals)} USDC but "
                f"{format_units(requested_usdc, usdc.decimals)} was requested"
            )
    elif asset == "eth":
        if eth is None:
            raise DepositError("system config has no ETH bridge entry")
        path = "eth" if eth_balance >= requested_eth else None
        if path is None:
            blocked = (
                f"wallet holds {format_eth(eth_balance)} ETH but "
                f"{format_eth(requested_eth)} was requested (plus gas and the message fee)"
            )
    else:
        if usdc_balance >= requested_usdc:
            path = "usdc"
        else:
            path = None
            shortfall = requested_usdc - usdc_balance
            blocked = (
                f"wallet holds {format_units(usdc_balance, usdc.decimals)} USDC, short of "
                f"{format_units(requested_usdc, usdc.decimals)} by "
                f"{format_units(shortfall, usdc.decimals)}. Swap at least "
                f"{format_units(shortfall, usdc.decimals)} USDC on Ethereum, then re-run. "
                "This tool never performs the swap. Pass --asset eth to bridge ETH instead."
            )

    if blocked is not None:
        blocked_units = requested_eth if asset == "eth" else requested_usdc
        blocked_decimals = 18 if asset == "eth" else usdc.decimals
        return Plan(
            l1_address=l1,
            l2_address=l2,
            asset=asset,
            amount=amount,
            amount_units=blocked_units,
            decimals=blocked_decimals,
            steps=(),
            warnings=tuple(warnings),
            blocked=blocked,
            observations={
                "eth_balance_wei": eth_balance,
                "usdc_balance_units": usdc_balance,
                "base_fee_wei": fees.base_fee_wei,
                "max_fee_per_gas_wei": fees.max_fee_per_gas,
            },
        )

    steps: list[Step] = []
    needs_approve = False
    target_units: int | None = None
    if path == "usdc":
        amount_units, decimals = requested_usdc, usdc.decimals
        allowance = rpc.call_uint(usdc.token, encode_allowance(l1, usdc.bridge))
        # Approve a standing allowance when asked, so repeated deposits during a
        # trial do not each pay for an approve.
        target_units = amount_units
        if approve_amount is not None:
            target_units = parse_amount(approve_amount, usdc.decimals)
            if target_units < amount_units:
                raise DepositError(
                    f"allowance {approve_amount} is less than the deposit {amount}"
                )
        needs_approve = allowance < target_units
        if needs_approve:
            steps.append(
                _gas(
                    rpc,
                    l1,
                    usdc.token,
                    encode_approve(usdc.bridge, target_units),
                    0,
                    fees,
                    "approve USDC",
                    fallback=APPROVE_GAS_FALLBACK,
                    warnings=warnings,
                )
            )
        steps.append(
            _deposit_step(
                rpc,
                l1,
                usdc,
                amount_units,
                l2,
                msg_fee_wei,
                fees,
                label="deposit USDC",
                paraclear=paraclear,
                # Simulation is impossible while the approve is pending.
                fallback_gas=ERC20_DEPOSIT_GAS_FALLBACK if needs_approve else None,
                warnings=warnings,
                hint=(
                    "the bridge rejected a simulated deposit even though the allowance and "
                    "balance are sufficient, so it is likely disabled or at its deposit cap; "
                    "check the Paradex UI before retrying"
                ),
            )
        )
    else:
        amount_units, decimals = requested_eth, 18
        steps.append(
            _deposit_step(
                rpc,
                l1,
                eth,  # type: ignore[arg-type]
                amount_units,
                l2,
                msg_fee_wei,
                fees,
                label="deposit ETH",
                paraclear=paraclear,
                hint=(
                    "the ETH bridge rejected a simulated deposit; it may be disabled "
                    "or at its deposit cap"
                ),
            )
        )

    total_cost = sum(step.max_cost_wei for step in steps)
    gas_total = sum(step.gas * step.max_fee_per_gas for step in steps)
    headroom = eth_balance - total_cost
    if headroom < 0:
        blocked = (
            f"insufficient ETH: this plan can cost up to {format_eth(total_cost)}, "
            f"but the wallet holds {format_eth(eth_balance)}"
        )
        steps = []
    elif headroom < min_eth_reserve_wei:
        warnings.append(
            f"low ETH headroom after this plan: {format_eth(headroom)} left "
            f"(warning threshold {format_eth(min_eth_reserve_wei)})"
        )

    if msg_fee_wei == 0:
        warnings.append("message fee is zero; the L2 relay may reject the deposit")

    if not steps:
        gas_total = 0

    overhead_wei = gas_total + msg_fee_wei
    amount_usd: float | None = None
    if path == "usdc":
        amount_usd = amount_units / 10**usdc.decimals
    elif eth_price_usd is not None:
        amount_usd = amount_units / 10**18 * eth_price_usd

    if eth_price_usd is None:
        warnings.append("could not read the ETH price; overhead checks were skipped")
    else:
        overhead_usd = overhead_wei / 10**18 * eth_price_usd
        if (
            min_deposit_usd is not None
            and amount_usd is not None
            and amount_usd < min_deposit_usd
        ):
            pct = overhead_usd / amount_usd * 100 if amount_usd else 0.0
            warnings.append(
                f"deposit is about ${amount_usd:,.2f}; the ${overhead_usd:,.2f} gas and message "
                f"fee is {pct:.1f}% of it (floor ${min_deposit_usd:,.2f})"
            )
        elif max_fee_pct is not None and amount_usd:
            pct = overhead_usd / amount_usd * 100
            if pct > max_fee_pct:
                warnings.append(
                    f"gas and message fee are {pct:.1f}% of the deposit (${overhead_usd:,.2f}), "
                    f"above the {max_fee_pct:g}% threshold"
                )

    return Plan(
        l1_address=l1,
        l2_address=l2,
        asset=path or asset,
        amount=amount,
        amount_units=amount_units,
        decimals=decimals,
        steps=tuple(steps),
        warnings=tuple(warnings),
        blocked=blocked,
        gas_total_wei=gas_total,
        msg_fee_wei=msg_fee_wei,
        eth_price_usd=eth_price_usd,
        amount_usd=amount_usd,
        overhead_wei=overhead_wei,
        observations={
            "eth_balance_wei": eth_balance,
            "usdc_balance_units": usdc_balance,
            "usdc_allowance_units": rpc.call_uint(
                usdc.token, encode_allowance(l1, usdc.bridge)
            ),
            "usdc_approve_units": target_units if needs_approve else None,
            "base_fee_wei": fees.base_fee_wei,
            "max_fee_per_gas_wei": fees.max_fee_per_gas,
            "gas_price_wei": fees.gas_price_wei,
            "chain_id": actual_chain,
        },
    )


def plan_to_dict(plan: Plan) -> dict[str, Any]:
    """Serialise a plan, including transaction fields ready to hand to a wallet."""
    return {
        "l1_address": plan.l1_address,
        "l2_address": plan.l2_address,
        "asset": plan.asset,
        "amount": plan.amount,
        "amount_units": plan.amount_units,
        "decimals": plan.decimals,
        "blocked": plan.blocked,
        "warnings": list(plan.warnings),
        "max_cost_wei": plan.max_cost_wei,
        "max_cost_eth": format_eth(plan.max_cost_wei),
        "gas_total_wei": plan.gas_total_wei,
        "msg_fee_wei": plan.msg_fee_wei,
        "overhead_wei": plan.overhead_wei,
        "overhead_eth": format_eth(plan.overhead_wei),
        "overhead_usd": plan.overhead_usd,
        "overhead_pct": plan.overhead_pct,
        "eth_price_usd": plan.eth_price_usd,
        "amount_usd": plan.amount_usd,
        "observations": plan.observations,
        "steps": [
            {
                "label": step.label,
                "function": step.function,
                "to": step.to,
                "data": step.data,
                "value_wei": step.value_wei,
                "value": hex(step.value_wei),
                "gas": step.gas,
                "max_fee_per_gas": step.max_fee_per_gas,
                "max_priority_fee_per_gas": step.priority_fee_wei,
                "eip1559": step.eip1559,
                "max_cost_wei": step.max_cost_wei,
            }
            for step in plan.steps
        ],
    }


__all__ = [
    "BridgeToken",
    "DEFAULT_MIN_ETH_RESERVE_ETH",
    "DEFAULT_MSG_FEE_ETH",
    "DepositError",
    "Plan",
    "Step",
    "bridge_tokens",
    "build_plan",
    "format_eth",
    "format_units",
    "parse_amount",
    "parse_eth",
    "plan_to_dict",
]
