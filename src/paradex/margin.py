"""Pure margin, post-fill netting, fee, and BBO distance helpers for order previews.

Nothing here does network I/O. The CLI fetches account state, active v2 market
specs and summaries, and optional portfolio-margin config, then hands them to
these helpers.

No silent fallback: unavailable or unsupported margin/fee states return explicit
status values (``unavailable`` or ``unsupported``) with ``None`` numeric payloads
instead of falling back across methodologies or substituting ``0.0`` or default
fee rates.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from paradex_py.api.markets_v2 import expand_markets_v2
from paradex_py.margin import (
    OPTION_FEE_CAP,
    MarginInputs,
    compute,
    market_specs_by_symbol,
)
from paradex_py.margin.adapters import ACTIVE_MARGIN_ORDER_STATUSES

from paradex.credentials import DEFAULT_AUTH_MODE, normalise_auth_mode

__all__ = [
    "MARGIN_MODES",
    "active_margin_symbols",
    "chunk_symbols",
    "evaluate_fee_and_slippage",
    "evaluate_margin",
    "expand_v2_markets_and_summaries",
    "filter_orders_without_id",
    "first_account_info",
    "net_post_fill_positions",
    "parse_margin_mode",
]

MARGIN_MODES: tuple[str, ...] = ("auto", "cross", "portfolio")
_MODE_TO_METHODOLOGY: dict[str, str] = {
    "cross": "cross_margin",
    "portfolio": "portfolio_margin",
}
_MONEY_QUANT = Decimal("0.0001")
_BPS_QUANT = Decimal("0.01")
_ZERO = Decimal("0")
_TWO = Decimal("2")
_TEN_THOUSAND = Decimal("10000")
_OPTION_KINDS = frozenset({"OPTION", "PERP_OPTION"})
_ACCOUNT_FEE_FIELD_BY_KIND: dict[str, tuple[str, str]] = {
    "SPOT": ("spot_maker_rate", "spot_taker_rate"),
    "OPTION": ("dated_option_maker_rate", "dated_option_taker_rate"),
    "PERP_OPTION": ("perp_option_maker_rate", "perp_option_taker_rate"),
}


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        return value
    try:
        parsed = Decimal(str(value))
    except InvalidOperation, TypeError, ValueError:
        return None
    return parsed if parsed.is_finite() else None


def _fmt_money(value: Decimal) -> str:
    return str(value.quantize(_MONEY_QUANT, rounding=ROUND_HALF_UP))


def _fmt_plain(value: Decimal) -> str:
    if value == _ZERO:
        return "0"
    normalised = value.normalize()
    text = format(normalised, "f")
    return text if text != "-0" else "0"


def _rows(payload: Any) -> list[dict[str, Any]]:
    if payload is None:
        return []
    if isinstance(payload, Sequence) and not isinstance(
        payload, (str, bytes, bytearray)
    ):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, Mapping):
        results = payload.get("results")
        if isinstance(results, Sequence) and not isinstance(
            results, (str, bytes, bytearray)
        ):
            return [item for item in results if isinstance(item, dict)]
    return []


def _base_asset(symbol: str) -> str | None:
    if "-" not in symbol:
        return None
    base = symbol.split("-", 1)[0].strip().upper()
    return base or None


def _signed_side_delta(side: str, size: Decimal) -> Decimal:
    norm = side.strip().upper()
    if norm in ("BUY", "LONG"):
        return size
    if norm in ("SELL", "SHORT"):
        return -size
    raise ValueError(f"invalid side {side!r}")


def parse_margin_mode(value: str | None) -> str:
    """Normalise and validate ``--margin-mode``."""
    raw = (value or "auto").strip().lower()
    if raw not in MARGIN_MODES:
        raise ValueError(
            f"unknown margin mode {value!r}; expected one of {', '.join(MARGIN_MODES)}"
        )
    return raw


def first_account_info(payload: Any) -> dict[str, Any] | None:
    """Unwrap ``GET /v1/account/info`` whether returned as ``results[0]`` or a dict."""
    if not isinstance(payload, Mapping):
        return None
    results = payload.get("results")
    if isinstance(results, Sequence) and not isinstance(
        results, (str, bytes, bytearray)
    ):
        if results and isinstance(results[0], Mapping):
            return dict(results[0])
        return None
    return dict(payload)


def _active_positions(positions_resp: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in _rows(positions_resp):
        if row.get("status") not in (None, "OPEN"):
            continue
        market = str(row.get("market") or "").strip()
        size = _to_decimal(row.get("size"))
        if not market or size is None or size <= _ZERO:
            continue
        out.append(row)
    return out


def _active_orders(orders_resp: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in _rows(orders_resp):
        if row.get("status") not in ACTIVE_MARGIN_ORDER_STATUSES:
            continue
        market = str(row.get("market") or "").strip()
        size_key = (
            "remaining_size"
            if row.get("remaining_size") not in (None, "")
            else "size"
        )
        size = _to_decimal(row.get(size_key))
        if not market or size is None or size <= _ZERO:
            continue
        out.append(row)
    return out


def active_margin_symbols(
    *,
    target_market: str,
    positions_resp: Any = None,
    orders_resp: Any = None,
    balances_resp: Any = None,
    include_underlying_perp: bool = False,
) -> list[str]:
    """Collect the unique market symbols required to simulate margin for an order."""
    symbols: list[str] = []
    seen: set[str] = set()

    def add(symbol: str | None) -> None:
        cleaned = (symbol or "").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            symbols.append(cleaned)

    add(target_market)
    for pos in _active_positions(positions_resp):
        add(str(pos.get("market") or ""))
    for order in _active_orders(orders_resp):
        add(str(order.get("market") or ""))
    for bal in _rows(balances_resp):
        token = str(bal.get("token") or "").strip().upper()
        size = _to_decimal(bal.get("size"))
        if token and token != "USDC" and size is not None and size != _ZERO:
            add(f"{token}-USD-PERP")

    if include_underlying_perp:
        for sym in list(symbols):
            base = _base_asset(sym)
            if base:
                add(f"{base}-USD-PERP")

    return symbols


def chunk_symbols(symbols: Sequence[str], chunk_size: int = 100) -> list[str]:
    """Join unique symbols into comma-separated chunks (v2 API caps at 100 symbols)."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    ordered: list[str] = []
    seen: set[str] = set()
    for sym in symbols:
        cleaned = sym.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)
    return [
        ",".join(ordered[idx : idx + chunk_size])
        for idx in range(0, len(ordered), chunk_size)
    ]


def expand_v2_markets_and_summaries(
    market_bodies: Sequence[Mapping[str, Any]],
    summary_bodies: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Expand ``/v2/markets`` configs and merge ``/v2/markets/summary`` underlyings."""
    markets: list[dict[str, Any]] = []
    seen_markets: set[str] = set()
    for body in market_bodies:
        if not isinstance(body, Mapping):
            continue
        for market in expand_markets_v2(body):
            sym = str(market.get("symbol") or "").strip()
            if sym and sym not in seen_markets:
                seen_markets.add(sym)
                markets.append(market)

    underlyings: dict[str, Mapping[str, Any]] = {}
    for body in summary_bodies:
        if not isinstance(body, Mapping):
            continue
        raw_ul = body.get("underlyings") or []
        if isinstance(raw_ul, Sequence) and not isinstance(
            raw_ul, (str, bytes, bytearray)
        ):
            for entry in raw_ul:
                if isinstance(entry, Mapping):
                    base = str(entry.get("base_asset") or "").strip().upper()
                    if base:
                        underlyings[base] = entry

    summaries: list[dict[str, Any]] = []
    seen_summaries: set[str] = set()
    for body in summary_bodies:
        if not isinstance(body, Mapping):
            continue
        for raw_row in _rows(body):
            sym = str(raw_row.get("symbol") or "").strip()
            if not sym or sym in seen_summaries:
                continue
            row = dict(raw_row)
            base = _base_asset(sym)
            ul = underlyings.get(base) if base else None
            if ul is not None:
                if row.get("underlying_price") in (None, "") and ul.get(
                    "underlying_price"
                ) not in (None, ""):
                    row["underlying_price"] = ul["underlying_price"]
                if row.get("interest_rate") in (None, "") and ul.get(
                    "risk_free_rate"
                ) not in (None, ""):
                    row["interest_rate"] = ul["risk_free_rate"]
            if row.get("interest_rate") in (None, "") and row.get(
                "risk_free_rate"
            ) not in (None, ""):
                row["interest_rate"] = row["risk_free_rate"]
            seen_summaries.add(sym)
            summaries.append(row)

    return markets, summaries


def filter_orders_without_id(
    orders_resp: Any, drop_order_id: str | None
) -> dict[str, Any]:
    """Return an orders payload with *drop_order_id* removed."""
    target = (drop_order_id or "").strip()
    rows = _rows(orders_resp)
    if not target:
        return {"results": rows}
    return {"results": [row for row in rows if str(row.get("id") or "") != target]}


def net_post_fill_positions(
    positions_resp: Any,
    *,
    market: str,
    side: str,
    size: Decimal,
    reduce_only: bool = False,
) -> tuple[list[dict[str, Any]], str | None]:
    """Net a simulated limit fill into open positions so reductions do not double-count."""
    fill_delta = _signed_side_delta(side, abs(size))
    netted: list[dict[str, Any]] = []
    target_signed = _ZERO

    for pos in _active_positions(positions_resp):
        pos_market = str(pos["market"])
        if pos_market == market:
            pos_size = _to_decimal(pos.get("size")) or _ZERO
            target_signed += _signed_side_delta(str(pos.get("side") or ""), pos_size)
        else:
            netted.append(
                {
                    "market": pos_market,
                    "side": str(pos.get("side") or ""),
                    "size": str(pos.get("size")),
                    "status": "OPEN",
                }
            )

    warning: str | None = None
    if reduce_only:
        has_opposing = (target_signed > _ZERO and fill_delta < _ZERO) or (
            target_signed < _ZERO and fill_delta > _ZERO
        )
        if not has_opposing:
            warning = (
                f"warning: reduce-only {side.upper()} {size} on {market} has no opposing "
                "open position to reduce."
            )
            new_signed = target_signed
        else:
            raw_new = target_signed + fill_delta
            if (target_signed > _ZERO and raw_new < _ZERO) or (
                target_signed < _ZERO and raw_new > _ZERO
            ):
                new_signed = _ZERO
            else:
                new_signed = raw_new
    else:
        new_signed = target_signed + fill_delta

    if new_signed > _ZERO:
        netted.append(
            {
                "market": market,
                "side": "LONG",
                "size": str(new_signed),
                "status": "OPEN",
            }
        )
    elif new_signed < _ZERO:
        netted.append(
            {
                "market": market,
                "side": "SHORT",
                "size": str(abs(new_signed)),
                "status": "OPEN",
            }
        )

    return netted, warning


def _margin_result(
    *,
    status: str,
    methodology: str | None,
    error: str | None = None,
    margin: dict[str, str] | None = None,
    reduce_only_warning: str | None = None,
    margin_warning: str | None = None,
) -> dict[str, Any]:
    return {
        "margin_status": status,
        "margin_methodology": methodology,
        "margin_error": error,
        "margin": margin,
        "reduce_only_warning": reduce_only_warning,
        "margin_warning": margin_warning,
    }


def _resolve_methodology(
    margin_mode: str,
    account_margin: Mapping[str, Any] | None,
    account_margin_error: str | None,
) -> tuple[str | None, str | None, str | None]:
    """Return ``(methodology, status_override, error)`` without silent fallback."""
    mode = parse_margin_mode(margin_mode)
    if mode in _MODE_TO_METHODOLOGY:
        return _MODE_TO_METHODOLOGY[mode], None, None
    if account_margin_error is not None or not isinstance(account_margin, Mapping):
        return (
            None,
            "unavailable",
            f"account/margin unavailable: {account_margin_error or 'missing response'}",
        )
    raw = str(account_margin.get("margin_methodology") or "").strip().lower()
    if raw in ("cross_margin", "portfolio_margin"):
        return raw, None, None
    if not raw:
        return None, "unavailable", "account/margin missing margin_methodology"
    return (
        None,
        "unsupported",
        f"unsupported account margin_methodology {raw!r}",
    )


def _check_isolated_unsupported(
    *,
    active_markets: set[str],
    account_info: Mapping[str, Any] | None,
    account_margin: Mapping[str, Any] | None,
) -> str | None:
    if isinstance(account_info, Mapping):
        iso_market = str(account_info.get("isolated_market") or "").strip()
        if iso_market:
            return f"isolated-margin accounts are not supported ({iso_market})"
    if isinstance(account_margin, Mapping):
        configs = account_margin.get("configs") or []
        if isinstance(configs, Sequence) and not isinstance(
            configs, (str, bytes, bytearray)
        ):
            for entry in configs:
                if not isinstance(entry, Mapping):
                    continue
                market = str(entry.get("market") or "").strip()
                margin_type = str(entry.get("margin_type") or "").strip().upper()
                if market in active_markets and margin_type == "ISOLATED":
                    return (
                        f"isolated margin on active market {market} is not supported"
                    )
    return None


def _active_market_set(
    target_market: str, positions_resp: Any, orders_resp: Any
) -> set[str]:
    active = {target_market}
    for pos in _active_positions(positions_resp):
        active.add(str(pos["market"]))
    for order in _active_orders(orders_resp):
        active.add(str(order["market"]))
    return active


def evaluate_margin(
    *,
    target_market: str,
    side: str,
    size: Decimal,
    reduce_only: bool,
    account_value: str | Decimal | None,
    free_collateral: str | Decimal | None,
    positions_resp: Any,
    orders_resp: Any,
    balances_resp: Any,
    markets: list[dict[str, Any]],
    summaries: list[dict[str, Any]],
    account_info: Mapping[str, Any] | None = None,
    account_margin: Mapping[str, Any] | None = None,
    pm_config_resp: Any = None,
    margin_mode: str = "auto",
    drop_order_id: str | None = None,
    fetch_errors: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Compute before/after IMR, MMR, portfolio delta, and post-fill free collateral."""
    errors = dict(fetch_errors or {})
    methodology, err_status, err_msg = _resolve_methodology(
        margin_mode, account_margin, errors.get("account_margin")
    )
    if err_status is not None or methodology is None:
        return _margin_result(
            status=err_status or "unavailable",
            methodology=methodology,
            error=err_msg,
        )

    for key in ("positions", "orders", "balance", "markets", "markets_summary"):
        if key in errors:
            return _margin_result(
                status="unavailable",
                methodology=methodology,
                error=f"{key} unavailable: {errors[key]}",
            )

    specs = market_specs_by_symbol(markets)
    active_markets = _active_market_set(target_market, positions_resp, orders_resp)

    for sym in sorted(active_markets):
        spec = specs.get(sym)
        if spec is None:
            return _margin_result(
                status="unavailable",
                methodology=methodology,
                error=f"missing market spec for {sym}",
            )
        asset_kind = str(spec.get("asset_kind") or "").strip().upper()
        if asset_kind == "SPOT":
            return _margin_result(
                status="unsupported",
                methodology=methodology,
                error=f"asset_kind SPOT is not supported by paradex_py.margin ({sym})",
            )

    isolated_reason = _check_isolated_unsupported(
        active_markets=active_markets,
        account_info=account_info,
        account_margin=account_margin,
    )
    if isolated_reason is not None:
        return _margin_result(
            status="unsupported",
            methodology=methodology,
            error=isolated_reason,
        )

    underlyings = sorted(
        {base for sym in active_markets if (base := _base_asset(sym)) is not None}
    )
    if methodology == "portfolio_margin":
        if len(underlyings) > 1:
            return _margin_result(
                status="unsupported",
                methodology=methodology,
                error=(
                    "multi-underlying portfolio margin is not supported by "
                    f"paradex_py.margin ({', '.join(underlyings)})"
                ),
            )
        if "pm_config" in errors or pm_config_resp is None:
            detail = errors.get("pm_config") or "missing response"
            return _margin_result(
                status="unavailable",
                methodology=methodology,
                error=f"portfolio margin config unavailable: {detail}",
            )

    active_underlying = underlyings[0] if underlyings else _base_asset(target_market)
    needed_symbols = set(
        active_margin_symbols(
            target_market=target_market,
            positions_resp=positions_resp,
            orders_resp=orders_resp,
            balances_resp=balances_resp,
            include_underlying_perp=(methodology == "portfolio_margin"),
        )
    )
    scoped_summaries = [
        row for row in summaries if str(row.get("symbol") or "").strip() in needed_symbols
    ]
    scoped_markets = [
        row for row in markets if str(row.get("symbol") or "").strip() in needed_symbols
    ]
    account_val_dec = _to_decimal(account_value)
    if account_val_dec is None:
        return _margin_result(
            status="unavailable",
            methodology=methodology,
            error="account_value missing from account summary",
        )

    after_positions, reduce_only_warning = net_post_fill_positions(
        positions_resp,
        market=target_market,
        side=side,
        size=size,
        reduce_only=reduce_only,
    )
    after_orders = filter_orders_without_id(orders_resp, drop_order_id)

    try:
        before_inputs = MarginInputs.from_api_responses(
            positions_resp=positions_resp,
            orders_resp=orders_resp,
            balances_resp=balances_resp,
            markets_summary_resp={"results": scoped_summaries},
            markets_resp={"results": scoped_markets},
            pm_config_resp=pm_config_resp
            if methodology == "portfolio_margin"
            else None,
            account_info_resp=account_info,
            underlying=active_underlying,
            require_pm_config=(methodology == "portfolio_margin"),
        )
        after_inputs = MarginInputs.from_api_responses(
            positions_resp={"results": after_positions},
            orders_resp=after_orders,
            balances_resp=balances_resp,
            markets_summary_resp={"results": scoped_summaries},
            markets_resp={"results": scoped_markets},
            pm_config_resp=pm_config_resp
            if methodology == "portfolio_margin"
            else None,
            account_info_resp=account_info,
            underlying=active_underlying,
            require_pm_config=(methodology == "portfolio_margin"),
        )
        before_res = compute(
            **before_inputs.compute_kwargs(), margin_methodology=methodology
        )
        after_res = compute(
            **after_inputs.compute_kwargs(), margin_methodology=methodology
        )
    except (KeyError, TypeError, ValueError) as exc:
        return _margin_result(
            status="unavailable",
            methodology=methodology,
            error=str(exc) or exc.__class__.__name__,
            reduce_only_warning=reduce_only_warning,
        )

    imr_before = Decimal(str(before_res["IMR"])).quantize(
        _MONEY_QUANT, rounding=ROUND_HALF_UP
    )
    imr_after = Decimal(str(after_res["IMR"])).quantize(
        _MONEY_QUANT, rounding=ROUND_HALF_UP
    )
    imr_delta = imr_after - imr_before

    mmr_before = Decimal(str(before_res["MMR"])).quantize(
        _MONEY_QUANT, rounding=ROUND_HALF_UP
    )
    mmr_after = Decimal(str(after_res["MMR"])).quantize(
        _MONEY_QUANT, rounding=ROUND_HALF_UP
    )
    mmr_delta = mmr_after - mmr_before

    delta_before = Decimal(str(before_res["portfolio_delta"])).quantize(
        _MONEY_QUANT, rounding=ROUND_HALF_UP
    )
    delta_after = Decimal(str(after_res["portfolio_delta"])).quantize(
        _MONEY_QUANT, rounding=ROUND_HALF_UP
    )

    acct_val_q = account_val_dec.quantize(_MONEY_QUANT, rounding=ROUND_HALF_UP)
    free_after = acct_val_q - imr_after
    free_before_dec = _to_decimal(free_collateral)
    free_before_str = (
        _fmt_money(free_before_dec)
        if free_before_dec is not None
        else _fmt_money(acct_val_q - imr_before)
    )

    margin_warning: str | None = None
    if free_after < _ZERO:
        margin_warning = (
            f"warning: estimated post-trade free collateral is negative ({_fmt_money(free_after)}); "
            "the order may be rejected or leave the account liquidatable."
        )

    return _margin_result(
        status="ok",
        methodology=methodology,
        margin={
            "imr_before": _fmt_money(imr_before),
            "imr_after": _fmt_money(imr_after),
            "imr_delta": _fmt_money(imr_delta),
            "mmr_before": _fmt_money(mmr_before),
            "mmr_after": _fmt_money(mmr_after),
            "mmr_delta": _fmt_money(mmr_delta),
            "account_value": _fmt_money(acct_val_q),
            "free_collateral_before": free_before_str,
            "free_collateral_after": _fmt_money(free_after),
            "portfolio_delta_before": _fmt_money(delta_before),
            "portfolio_delta_after": _fmt_money(delta_after),
        },
        reduce_only_warning=reduce_only_warning,
        margin_warning=margin_warning,
    )


def _fee_entry(
    market_spec: Mapping[str, Any] | None,
    category: str,
    role: str,
) -> Mapping[str, Any] | None:
    if not isinstance(market_spec, Mapping):
        return None
    fee_cfg = market_spec.get("fee_config")
    if not isinstance(fee_cfg, Mapping):
        return None
    cat = fee_cfg.get(category)
    if not isinstance(cat, Mapping):
        return None
    entry = cat.get(f"{role}_fee")
    return entry if isinstance(entry, Mapping) else None


def _resolve_fee_rate(
    *,
    auth_mode: str,
    asset_kind: str,
    role: str,
    market_spec: Mapping[str, Any] | None,
    account_info: Mapping[str, Any] | None,
    account_info_error: str | None,
) -> tuple[Decimal | None, str | None, Decimal | None, Decimal | None, str | None]:
    """Return ``(rate, source, fee_cap, fee_floor, error)`` without any silent default."""
    mode = normalise_auth_mode(auth_mode)
    if mode == "interactive":
        entry = _fee_entry(market_spec, "interactive_fee", role)
        if entry is None:
            return (
                None,
                None,
                None,
                None,
                f"interactive_fee.{role}_fee missing from market fee_config",
            )
        rate = _to_decimal(entry.get("fee"))
        if rate is None:
            return (
                None,
                None,
                None,
                None,
                f"interactive_fee.{role}_fee.fee missing from market fee_config",
            )
        return (
            rate,
            "interactive_fee",
            _to_decimal(entry.get("fee_cap")),
            _to_decimal(entry.get("fee_floor")),
            None,
        )

    if account_info_error is not None:
        return (
            None,
            None,
            None,
            None,
            f"account/info unavailable: {account_info_error}",
        )

    api_entry = _fee_entry(market_spec, "api_fee", role)
    fee_cap = _to_decimal(api_entry.get("fee_cap")) if api_entry is not None else None
    fee_floor = (
        _to_decimal(api_entry.get("fee_floor")) if api_entry is not None else None
    )

    fees_map = account_info.get("fees") if isinstance(account_info, Mapping) else None
    if isinstance(fees_map, Mapping):
        role_idx = 0 if role == "maker" else 1
        field = _ACCOUNT_FEE_FIELD_BY_KIND.get(
            asset_kind, ("maker_rate", "taker_rate")
        )[role_idx]
        rate = _to_decimal(fees_map.get(field))
        if rate is not None:
            return rate, "account_info", fee_cap, fee_floor, None

    if api_entry is not None:
        rate = _to_decimal(api_entry.get("fee"))
        if rate is not None:
            return rate, "api_fee", fee_cap, fee_floor, None

    return (
        None,
        None,
        None,
        None,
        f"no published {role} fee rate found in account/info or market fee_config",
    )


def evaluate_fee_and_slippage(
    *,
    side: str,
    size: Decimal,
    price: Decimal,
    instruction: str,
    bbo_ctx: Mapping[str, Any],
    market_spec: Mapping[str, Any] | None,
    summary_row: Mapping[str, Any] | None = None,
    account_info: Mapping[str, Any] | None = None,
    auth_mode: str = DEFAULT_AUTH_MODE,
    account_info_error: str | None = None,
) -> dict[str, Any]:
    """Estimate limit fee (mode-aware, option cap/floor) and signed distance from mid."""
    norm_side = side.strip().lower()
    norm_inst = instruction.strip().upper()
    bbo_status = str(bbo_ctx.get("bbo_status") or "unavailable")
    bbo = bbo_ctx.get("bbo") if isinstance(bbo_ctx.get("bbo"), Mapping) else {}
    bid = _to_decimal(bbo.get("bid")) if bbo else None
    ask = _to_decimal(bbo.get("ask")) if bbo else None

    crosses_bbo: bool | None = None
    limit_vs_mid_bps: str | None = None
    if bbo_status == "ok" and bid is not None and ask is not None:
        crosses_bbo = (price >= ask) if norm_side == "buy" else (price <= bid)
        mid = (bid + ask) / _TWO
        if mid > _ZERO:
            diff = (price - mid) if norm_side == "buy" else (mid - price)
            bps = ((diff / mid) * _TEN_THOUSAND).quantize(
                _BPS_QUANT, rounding=ROUND_HALF_UP
            )
            limit_vs_mid_bps = str(bps)

    if norm_inst == "POST_ONLY":
        fee_role = "maker"
    elif norm_inst == "IOC":
        fee_role = "taker"
    else:
        opposing = ask if norm_side == "buy" else bid
        if opposing is None:
            return {
                "fee_status": "unavailable",
                "fee_error": "opposing BBO quote unavailable to classify GTC maker/taker fee",
                "estimates": None,
            }
        crosses_opposing = (
            (price >= opposing) if norm_side == "buy" else (price <= opposing)
        )
        fee_role = "taker" if crosses_opposing else "maker"

    asset_kind = (
        str(market_spec.get("asset_kind") or "PERP").strip().upper()
        if isinstance(market_spec, Mapping)
        else "PERP"
    )
    rate, source, fee_cap, fee_floor, fee_err = _resolve_fee_rate(
        auth_mode=auth_mode,
        asset_kind=asset_kind,
        role=fee_role,
        market_spec=market_spec,
        account_info=account_info,
        account_info_error=account_info_error,
    )
    if fee_err is not None or rate is None or source is None:
        return {
            "fee_status": "unavailable",
            "fee_error": fee_err or "fee rate unavailable",
            "estimates": None,
        }

    ref_price = price
    if fee_role == "taker":
        if norm_side == "buy" and ask is not None:
            ref_price = min(price, ask)
        elif norm_side == "sell" and bid is not None:
            ref_price = max(price, bid)

    fee_capped = False
    if asset_kind in _OPTION_KINDS:
        underlying_price = (
            _to_decimal(summary_row.get("underlying_price"))
            if isinstance(summary_row, Mapping)
            else None
        )
        if underlying_price is None:
            return {
                "fee_status": "unavailable",
                "fee_error": "underlying_price unavailable for option fee estimate",
                "estimates": None,
            }
        per_unit = rate * underlying_price
        eff_cap = (
            fee_cap
            if fee_cap is not None
            else (Decimal(str(OPTION_FEE_CAP)) if rate > _ZERO else None)
        )
        if eff_cap is not None:
            cap_val = eff_cap * ref_price
            if per_unit > cap_val:
                per_unit = cap_val
                fee_capped = True
        if fee_floor is not None:
            floor_val = fee_floor * ref_price
            if per_unit < floor_val:
                per_unit = floor_val
                fee_capped = True
        est_fee = per_unit * size
    else:
        est_fee = size * ref_price * rate

    return {
        "fee_status": "ok",
        "fee_error": None,
        "estimates": {
            "fee_role": fee_role,
            "fee_source": source,
            "fee_rate": _fmt_plain(rate),
            "reference_price": _fmt_plain(ref_price),
            "estimated_fee_usdc": _fmt_money(est_fee),
            "fee_capped": fee_capped,
            "crosses_bbo": crosses_bbo,
            "limit_vs_mid_bps": limit_vs_mid_bps,
        },
    }
