"""Order building and validation for the Paradex CLI.

Nothing here does I/O. The CLI fetches the market metadata, the mark and the
account's collateral and hands them in; :func:`prepare` validates the request and
returns the SDK order plus a preview. Both ``order plan`` and ``order place`` go
through that one function, so a preview cannot disagree with what is submitted.

Limit only: every testnet option has an empty book, so a market order would have
nothing to hit. Sizes are in the market's own size units, or floored from a USD
``--notional`` target on linear ``PERP`` and ``SPOT`` markets.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from paradex_py.common.order import Order, OrderSide, OrderType

__all__ = [
    "LINEAR_ASSET_KINDS",
    "MarketSpec",
    "Order",
    "OrderRequest",
    "OrderSide",
    "OrderType",
    "PreparedOrder",
    "VALID_INSTRUCTIONS",
    "build_order",
    "evaluate_bbo",
    "find_market",
    "merge_modify_fields",
    "parse_instruction",
    "parse_side",
    "prepare",
    "preview",
    "resolve_client_id",
    "resolve_order_type",
    "size_from_notional",
    "snap_to_tick",
    "validate_price",
    "validate_size",
]

PRICE_MARK = "mark"
VALID_INSTRUCTIONS: tuple[str, ...] = ("GTC", "POST_ONLY", "IOC")
LINEAR_ASSET_KINDS: tuple[str, ...] = ("PERP", "SPOT")

_SIDES: dict[str, OrderSide] = {"buy": OrderSide.Buy, "sell": OrderSide.Sell}


def _decimal(value: Any, field: str) -> Decimal:
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except InvalidOperation, TypeError, ValueError:
        raise ValueError(f"{field} is not a number: {value!r}") from None


def _optional_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return _decimal(value, "market metadata")


def parse_side(value: str) -> str:
    """Normalise and validate an order side."""
    name = (value or "").strip().lower()
    if name not in _SIDES:
        raise ValueError(f"side must be buy or sell, got {value!r}")
    return name


def parse_instruction(value: str | None) -> str:
    """Normalise and validate a limit time-in-force instruction."""
    raw = (value or "").strip()
    if not raw:
        return "GTC"
    normalised = raw.upper().replace("-", "_")
    if normalised not in VALID_INSTRUCTIONS:
        raise ValueError(
            f"unknown instruction {value!r}; expected one of {', '.join(VALID_INSTRUCTIONS)}"
        )
    return normalised


def resolve_order_type(value: str | None) -> str:
    """Only limit orders are supported; anything else says why."""
    name = (value or "limit").strip().lower()
    if name == "limit":
        return name
    if name == "market":
        raise ValueError(
            "only limit orders are supported: every testnet option has an empty book, so a "
            "market order would have nothing to hit. Pass --price to rest a limit order."
        )
    raise ValueError(f"unknown order type {value!r}; only limit is supported")


def resolve_client_id(value: str | None) -> str:
    """A caller-supplied id for a safe retry, or a fresh one when absent."""
    if value is not None and value.strip():
        return value.strip()
    return uuid.uuid4().hex


@dataclass(frozen=True)
class MarketSpec:
    """The slice of a market's metadata that order validation needs."""

    symbol: str
    size_increment: Decimal | None = None
    price_tick: Decimal | None = None
    min_notional: Decimal | None = None
    max_order_size: Decimal | None = None
    asset_kind: str = "PERP"


def find_market(results: list[dict], symbol: str) -> MarketSpec:
    """Pick *symbol* out of a ``/markets`` response."""
    for raw in results or []:
        if raw.get("symbol") == symbol:
            return MarketSpec(
                symbol=symbol,
                size_increment=_optional_decimal(raw.get("order_size_increment")),
                price_tick=_optional_decimal(raw.get("price_tick_size")),
                min_notional=_optional_decimal(raw.get("min_notional")),
                max_order_size=_optional_decimal(raw.get("max_order_size")),
                asset_kind=str(raw.get("asset_kind") or "PERP").strip().upper(),
            )
    raise ValueError(f"no market {symbol!r} on this environment")


def validate_size(spec: MarketSpec, size: Any) -> Decimal:
    value = _decimal(size, "size")
    if value <= 0:
        raise ValueError("size must be positive")
    if spec.size_increment and value % spec.size_increment != 0:
        raise ValueError(
            f"size {value} is not a multiple of {spec.symbol}'s order size increment {spec.size_increment}"
        )
    # Price-independent, so this one is safe to check locally. The minimum
    # notional is not: it is defined against the mark (or spot), not the limit
    # price, and guessing would reject valid resting orders.
    if spec.max_order_size is not None and value > spec.max_order_size:
        raise ValueError(
            f"size {value} exceeds {spec.symbol}'s maximum order size {spec.max_order_size}"
        )
    return value


def snap_to_tick(value: Decimal, tick: Decimal | None) -> Decimal:
    """Round *value* to the nearest valid price tick (a mark rarely lands on one)."""
    if not tick:
        return value
    return (value / tick).to_integral_value(rounding=ROUND_HALF_UP) * tick


def validate_price(spec: MarketSpec, price: Any) -> Decimal:
    value = _decimal(price, "price")
    if value <= 0:
        raise ValueError("price must be positive")
    if spec.price_tick and value % spec.price_tick != 0:
        raise ValueError(
            f"price {value} is not a multiple of {spec.symbol}'s price tick {spec.price_tick}"
        )
    return value


def size_from_notional(
    spec: MarketSpec, notional: Any, price: Decimal
) -> tuple[Decimal, Decimal]:
    """Convert a USD *notional* budget to a floored valid contract size at *price*."""
    kind = (spec.asset_kind or "PERP").strip().upper()
    if kind not in LINEAR_ASSET_KINDS:
        raise ValueError(
            f"--notional is only supported on PERP and SPOT markets "
            f"({spec.symbol} is {kind}); pass --size in contracts"
        )
    target = _decimal(notional, "notional")
    if target <= 0:
        raise ValueError("notional must be positive")
    raw_size = target / price
    if spec.size_increment:
        steps = (raw_size / spec.size_increment).to_integral_value(rounding=ROUND_DOWN)
        snapped = steps * spec.size_increment
        if snapped <= 0:
            min_usd = spec.size_increment * price
            raise ValueError(
                f"notional {target} is below 1 order size increment "
                f"({spec.size_increment}) at price {price} (minimum {min_usd} USD)"
            )
    else:
        snapped = raw_size
    return validate_size(spec, snapped), target


def _positive_quote(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        parsed = _decimal(value, "bbo")
    except ValueError:
        return None
    return parsed if parsed > 0 else None


def _quote_size(value: Any, quote: Decimal | None) -> str | None:
    if quote is None or value in (None, ""):
        return None
    try:
        parsed = _decimal(value, "bbo_size")
    except ValueError:
        return None
    return str(parsed) if parsed > 0 else None


def evaluate_bbo(
    raw_bbo: dict[str, Any] | None,
    *,
    side: str,
    price: Decimal,
    instruction: str = "GTC",
    error: str | None = None,
) -> dict[str, Any]:
    """Summarize BBO spread context and detect advisory POST_ONLY crossings."""
    norm_side = parse_side(side)
    norm_inst = parse_instruction(instruction)
    if error is not None or raw_bbo is None:
        return {
            "bbo_status": "unavailable",
            "bbo": None,
            "bbo_error": str(error or "bbo unavailable"),
            "post_only_crosses": False,
            "bbo_warning": None,
        }

    bid = _positive_quote(raw_bbo.get("bid"))
    ask = _positive_quote(raw_bbo.get("ask"))

    crosses = False
    warning: str | None = None
    if norm_inst == "POST_ONLY":
        if norm_side == "buy" and ask is not None and price >= ask:
            crosses = True
            warning = (
                f"warning: POST_ONLY buy price {price} crosses or touches best ask {ask}; "
                "Paradex may cancel or reject the order."
            )
        elif norm_side == "sell" and bid is not None and price <= bid:
            crosses = True
            warning = (
                f"warning: POST_ONLY sell price {price} crosses or touches best bid {bid}; "
                "Paradex may cancel or reject the order."
            )

    if bid is not None and ask is not None:
        spread = ask - bid
        mid = (ask + bid) / Decimal("2")
        spread_bps = (
            str(
                ((spread / mid) * Decimal("10000")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            )
            if mid > 0
            else None
        )
        bbo_payload = {
            "bid": str(bid),
            "bid_size": _quote_size(raw_bbo.get("bid_size"), bid),
            "ask": str(ask),
            "ask_size": _quote_size(raw_bbo.get("ask_size"), ask),
            "spread": str(spread),
            "spread_bps": spread_bps,
        }
        status = "ok"
    else:
        bbo_payload = {
            "bid": str(bid) if bid is not None else None,
            "bid_size": _quote_size(raw_bbo.get("bid_size"), bid),
            "ask": str(ask) if ask is not None else None,
            "ask_size": _quote_size(raw_bbo.get("ask_size"), ask),
            "spread": None,
            "spread_bps": None,
        }
        status = "empty"

    return {
        "bbo_status": status,
        "bbo": bbo_payload,
        "bbo_error": None,
        "post_only_crosses": crosses,
        "bbo_warning": warning,
    }


@dataclass(frozen=True)
class OrderRequest:
    """A raw order request, straight from the CLI arguments."""

    market: str
    side: str
    size: str | None = None
    price: str | None = None
    type: str = "limit"
    client_id: str | None = None
    reduce_only: bool = False
    instruction: str = "GTC"
    order_id: str | None = None
    notional: str | None = None


@dataclass(frozen=True)
class PreparedOrder:
    order: Order
    spec: MarketSpec
    price: Decimal
    price_source: str  # "given" | "mark"
    notional: Decimal
    client_id: str
    size_source: str = "given"  # "given" | "notional"
    requested_notional: Decimal | None = None


def build_order(
    *,
    market: str,
    side: str,
    size: Decimal,
    price: Decimal,
    client_id: str = "",
    reduce_only: bool = False,
    instruction: str = "GTC",
    order_id: str | None = None,
) -> Order:
    """Build the SDK order. Size and price are already validated Decimals."""
    return Order(
        market=market,
        order_type=OrderType.Limit,
        order_side=_SIDES[parse_side(side)],
        size=size,
        limit_price=price,
        client_id=client_id,
        instruction=parse_instruction(instruction),
        reduce_only=reduce_only,
        order_id=order_id,
    )


def merge_modify_fields(
    existing: dict[str, Any],
    *,
    order_id: str,
    market: str | None = None,
    side: str | None = None,
    size: str | None = None,
    notional: str | None = None,
    price: str | None = None,
    instruction: str | None = None,
    type_name: str = "limit",
    client_id: str | None = None,
    reduce_only: bool | None = None,
) -> OrderRequest:
    """Merge partial modify arguments onto a fetched open order."""
    if size is not None and notional is not None:
        raise ValueError("pass either --size or --notional, not both")
    if size is None and price is None and notional is None:
        raise ValueError(
            "order modify requires at least --price or --size (or --notional) to update"
        )
    resolve_order_type(type_name)
    existing_type = str(existing.get("type") or "LIMIT").strip()
    resolve_order_type(existing_type)

    existing_market = str(existing.get("market") or "").strip()
    if not existing_market:
        raise ValueError(f"open order {order_id!r} has no market field")
    if market is not None and market.strip().upper() != existing_market.upper():
        raise ValueError(
            f"order {order_id} is on {existing_market}, not {market.strip()}; "
            "cancel and place a new order to change market"
        )

    existing_side = parse_side(str(existing.get("side") or ""))
    if side is not None and parse_side(side) != existing_side:
        raise ValueError(
            f"order {order_id} side is {existing_side}, not {parse_side(side)}; "
            "cancel and place a new order to change side"
        )

    if notional is not None:
        resolved_size: str | None = None
        resolved_notional: str | None = notional
    else:
        resolved_size = size if size is not None else str(existing.get("size") or "")
        resolved_notional = None
    resolved_price = price if price is not None else str(existing.get("price") or "")
    resolved_instruction = (
        parse_instruction(instruction)
        if instruction is not None
        else parse_instruction(str(existing.get("instruction") or "GTC"))
    )
    existing_flags = {str(flag).upper() for flag in (existing.get("flags") or [])}
    resolved_reduce_only = (
        ("REDUCE_ONLY" in existing_flags) if reduce_only is None else bool(reduce_only)
    )

    resolved_client_id = (
        client_id
        if client_id is not None
        else (str(existing.get("client_id") or "").strip() or None)
    )

    return OrderRequest(
        market=existing_market,
        side=existing_side,
        size=resolved_size,
        price=resolved_price,
        type="limit",
        client_id=resolved_client_id,
        reduce_only=resolved_reduce_only,
        instruction=resolved_instruction,
        order_id=order_id,
        notional=resolved_notional,
    )


def prepare(
    request: OrderRequest, *, spec: MarketSpec, mark: Decimal | None = None
) -> PreparedOrder:
    """Validate *request* against *spec* and build the order plus its preview data."""
    resolve_order_type(request.type)
    instruction = parse_instruction(request.instruction)

    raw_size = (request.size or "").strip() if request.size is not None else ""
    raw_notional = (
        (request.notional or "").strip() if request.notional is not None else ""
    )
    if bool(raw_size) == bool(raw_notional):
        raise ValueError("pass either --size or --notional, not both")

    size: Decimal | None = None
    size_source = "given"
    requested_notional: Decimal | None = None
    if raw_size:
        size = validate_size(spec, raw_size)

    raw_price = (request.price or "").strip()
    if not raw_price:
        raise ValueError(
            "a limit order needs --price (a number, or 'mark'); no default price is invented"
        )
    if raw_price.lower() == PRICE_MARK:
        if mark is None:
            raise ValueError(
                "--price mark was given but no mark is available for this market"
            )
        # A mark rarely sits on the tick, so round it rather than reject it.
        price, source = (
            validate_price(spec, snap_to_tick(_decimal(mark, "mark"), spec.price_tick)),
            "mark",
        )
    else:
        price, source = validate_price(spec, raw_price), "given"

    if size is None:
        size, requested_notional = size_from_notional(spec, raw_notional, price)
        size_source = "notional"

    client_id = resolve_client_id(request.client_id)
    order = build_order(
        market=spec.symbol,
        side=request.side,
        size=size,
        price=price,
        client_id=client_id,
        reduce_only=request.reduce_only,
        instruction=instruction,
        order_id=request.order_id,
    )
    return PreparedOrder(
        order=order,
        spec=spec,
        price=price,
        price_source=source,
        notional=size * price,
        client_id=client_id,
        size_source=size_source,
        requested_notional=requested_notional,
    )


def preview(prepared: PreparedOrder, *, free_collateral: str | None = None) -> dict:
    """The plan/place preview: what would be sent, and the numbers behind it."""
    order = prepared.order
    return {
        "market": prepared.spec.symbol,
        "side": order.order_side.value,
        "type": order.order_type.name.upper(),
        "instruction": order.instruction,
        "size": str(order.size),
        "size_source": prepared.size_source,
        "price": str(prepared.price),
        "price_source": prepared.price_source,
        "notional": str(prepared.notional),
        "requested_notional": None
        if prepared.requested_notional is None
        else str(prepared.requested_notional),
        "client_id": prepared.client_id,
        "reduce_only": order.reduce_only,
        "free_collateral": free_collateral,
        "size_increment": None
        if prepared.spec.size_increment is None
        else str(prepared.spec.size_increment),
        "price_tick": None
        if prepared.spec.price_tick is None
        else str(prepared.spec.price_tick),
    }
