"""Stage 2 read/plan tools and Stage 3 guarded write tools wrapping src/paradex/."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic_ai import Agent, DeferredToolRequests, RunContext

from agents.paradex.gate import GateError, TurnGateState, make_receipt
from paradex.bridge import bridge_health
from paradex.client import (
    DEFAULT_TIMEOUT,
    jsonable,
    key_kind,
    make_authenticated_client,
    make_public_client,
    market_book_target,
)
from paradex.cmd_deposit import L1_RPC_BY_ENV, _probe_l2_wallet_usdc
from paradex.cmd_orders import _fetch_margin_and_fee_context, _prepare_request_with_api
from paradex.credentials import (
    DEFAULT_AUTH_MODE,
    Credential,
    load_credential,
    load_l1_address,
    load_main_credential,
)
from paradex.deposit import bridge_tokens, build_plan, plan_to_dict
from paradex.formatting import Context, _api
from paradex.funds import (
    FundError,
    execute_fund_move,
    read_l2_wallet_usdc_balance,
    validate_l1_recipient,
)
from paradex.l1 import DEFAULT_RPC_URL, EthRpc
from paradex.options import (
    build_rows,
    filter_rows,
    find_symbol,
    parse_expiry,
    parse_strike_range,
    parse_types,
    sort_rows,
)
from paradex.orders import (
    VALID_INSTRUCTIONS,
    OrderRequest,
    find_market,
    merge_modify_fields,
    parse_instruction,
    parse_side,
    preview as order_preview,
    resolve_client_id,
)
from paradex.page import render_page, serve_page

ACTOR_INSTRUCTIONS = """
You are paradex-agent, a careful trading and operations assistant for Paradex.
- Always call a read or plan tool before proposing any state-changing action.
- Never assume a limit price or time-in-force instruction when the user omitted one; call tool_quote_for_price_selection instead.
- Never call execute_* or launch_* tools unless the corresponding plan tool succeeded with status "planned" in this turn.
- When the user asked to perform a state-changing action (not merely to plan or preview) and the plan tool returned status "planned" with the matching execute_* or launch_* tool available, call that execute_* or launch_* tool in this same turn using the exact planned params from the receipt. Do not stop to ask for confirmation in text: calling execute_* or launch_* does not execute immediately; it triggers the host's deterministic [y/N] confirmation gate, and PlanReceipts expire at the end of the turn.
- Keep answers concise, factual, and grounded strictly in tool outputs.
""".strip()


@dataclass
class AgentDeps:
    """Runtime dependencies and injectable test seams for paradex-agent tools."""

    env: str
    credentials_path: Path
    auth_mode: str = DEFAULT_AUTH_MODE
    timeout: float = DEFAULT_TIMEOUT
    gate: TurnGateState = field(
        default_factory=lambda: TurnGateState(env="testnet", plan_only=True)
    )
    is_tty: bool = False
    prompt_fn: Callable[[str], str] | None = None
    l1_address: str | None = None
    rpc_url: str | None = None
    include_recovery_sweep: bool = False
    secrets: tuple[str, ...] = ()
    make_public_client: Callable[[str, float], Any] = make_public_client
    make_authenticated_client: Callable[[str, Credential, float], Any] = (
        make_authenticated_client
    )
    load_credential: Callable[[Path, str], Credential] = load_credential
    load_main_credential: Callable[..., Credential] = load_main_credential
    load_l1_address: Callable[[Path, str], str | None] = load_l1_address
    eth_rpc_factory: Callable[[str, float], Any] = EthRpc
    serve_page_fn: Callable[..., dict[str, Any] | None] = serve_page
    read_l2_wallet_usdc_fn: Callable[..., tuple[int, str]] = read_l2_wallet_usdc_balance
    execute_fund_move_fn: Callable[..., Any] = execute_fund_move


def _ctx(deps: AgentDeps) -> Context:
    return Context(
        env=deps.env,
        credentials_path=deps.credentials_path,
        timeout=deps.timeout,
        auth_mode=deps.auth_mode,
    )


def _rpc_url(deps: AgentDeps) -> str:
    return deps.rpc_url or L1_RPC_BY_ENV.get(deps.env, DEFAULT_RPC_URL)


def _public_api(deps: AgentDeps) -> Any:
    return _api(deps.make_public_client(deps.env, deps.timeout))


def _auth_client_and_api(deps: AgentDeps) -> tuple[Credential, Any, Any]:
    cred = deps.load_credential(deps.credentials_path, deps.env)
    client = deps.make_authenticated_client(deps.env, cred, deps.timeout)
    return cred, client, _api(client)


def _require_main_signer(deps: AgentDeps, purpose: str) -> Credential:
    return deps.load_main_credential(deps.credentials_path, deps.env, purpose=purpose)


def _find_open_position(api: Any, market: str) -> dict[str, Any] | None:
    target = market.upper()
    results = api.fetch_positions().get("results") or []
    for row in results:
        if (
            str(row.get("market", "")).upper() == target
            and str(row.get("status", "")).upper() == "OPEN"
        ):
            return dict(row)
    return None


def _floor_to_increment(value: Decimal, increment: Decimal) -> Decimal:
    if increment <= 0:
        return value
    steps = (value / increment).to_integral_value(rounding=ROUND_DOWN)
    return steps * increment


def _fmt_dec(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _parse_decimal(raw: str, label: str) -> Decimal:
    try:
        dec = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid {label}: {raw!r}") from exc
    if not dec.is_finite() or dec <= 0:
        raise ValueError(f"{label} must be a positive finite number, got {raw!r}")
    return dec


def _bbo_and_mark(api: Any, market: str, auth_mode: str) -> dict[str, Any]:
    bbo: dict[str, Any] = {}
    try:
        raw_bbo = api.fetch_bbo(market_book_target(market, auth_mode))
        if isinstance(raw_bbo, dict):
            bbo = raw_bbo
    except Exception:  # noqa: BLE001 - preserve unavailable status without guessing
        bbo = {}

    mark_price: str | None = None
    try:
        summary = api.fetch_markets_summary({"market": market})
        rows = summary.get("results") or []
        if rows and rows[0].get("mark_price") not in (None, ""):
            mark_price = str(rows[0]["mark_price"])
    except Exception:  # noqa: BLE001
        mark_price = None

    bid = str(bbo["bid"]) if bbo.get("bid") not in (None, "") else None
    ask = str(bbo["ask"]) if bbo.get("ask") not in (None, "") else None
    spread: str | None = None
    if bid is not None and ask is not None:
        try:
            spread = _fmt_dec(Decimal(ask) - Decimal(bid))
        except InvalidOperation:
            spread = None
    return {
        "bid": bid,
        "bid_size": str(bbo["bid_size"])
        if bbo.get("bid_size") not in (None, "")
        else None,
        "ask": ask,
        "ask_size": str(bbo["ask_size"])
        if bbo.get("ask_size") not in (None, "")
        else None,
        "mark_price": mark_price,
        "spread": spread,
    }


def quote_for_price_selection(
    deps: AgentDeps,
    *,
    market: str,
    side: str | None = None,
    order_action: str | None = None,
) -> dict[str, Any]:
    """Fetch live BBO, mark price, and open position when a limit price was omitted."""
    sym = market.strip().upper()
    position: dict[str, Any] | None = None
    try:
        _, _, api = _auth_client_and_api(deps)
        if order_action in ("reduce", "close"):
            position = _find_open_position(api, sym)
    except Exception:  # noqa: BLE001 - public quote still works without auth
        api = _public_api(deps)

    quote = _bbo_and_mark(api, sym, deps.auth_mode)
    return {
        "status": "needs_price_selection",
        "market": sym,
        "side": side,
        "order_action": order_action,
        "bid": quote["bid"],
        "bid_size": quote["bid_size"],
        "ask": quote["ask"],
        "ask_size": quote["ask_size"],
        "mark_price": quote["mark_price"],
        "spread": quote["spread"],
        "position": position,
        "suggested_instructions": list(VALID_INSTRUCTIONS),
        "message": (
            f"Limit price omitted for {sym}. Live BBO: bid {quote['bid'] or '-'} / "
            f"ask {quote['ask'] or '-'}, mark {quote['mark_price'] or '-'}. "
            "Specify a limit price and instruction (POST_ONLY, GTC, or IOC)."
        ),
    }


def _prompt_for_price_and_instruction(
    deps: AgentDeps, quote: dict[str, Any]
) -> tuple[str, str]:
    assert deps.prompt_fn is not None
    raw_price = (
        deps.prompt_fn(f"{quote['message']}\nChoose limit price (number or 'mark'): ")
        or ""
    ).strip()
    if not raw_price:
        raise ValueError("limit price selection is required")
    raw_instr = (
        deps.prompt_fn("Choose instruction (POST_ONLY, GTC, IOC): ") or ""
    ).strip()
    return raw_price, parse_instruction(raw_instr or "POST_ONLY")


def plan_position_or_order(
    deps: AgentDeps,
    *,
    action: str,
    market: str,
    side: str | None = None,
    size: str | None = None,
    notional_usd: str | None = None,
    reduce_pct: str | None = None,
    price: str | None = None,
    instruction: str | None = None,
    client_id: str | None = None,
    reduce_only: bool = False,
    margin_mode: str = "auto",
) -> dict[str, Any]:
    """Translate open/add/reduce/close into a validated limit-order preview + receipt."""
    sym = market.strip().upper()
    norm_action = action.strip().lower()
    if norm_action not in ("open", "add", "reduce", "close"):
        raise ValueError(f"unsupported order action {action!r}")

    if not price:
        quote = quote_for_price_selection(
            deps, market=sym, side=side, order_action=norm_action
        )
        if not deps.is_tty or deps.prompt_fn is None or deps.gate.plan_only:
            return quote
        price, chosen_instr = _prompt_for_price_and_instruction(deps, quote)
        instruction = instruction or chosen_instr

    norm_instr = parse_instruction(instruction or "GTC")
    cred, client, api = _auth_client_and_api(deps)

    effective_side = side
    effective_size = size
    effective_notional = notional_usd
    effective_reduce_only = bool(reduce_only)

    if norm_action in ("reduce", "close"):
        pos = _find_open_position(api, sym)
        if pos is None:
            return {
                "status": "blocked",
                "blocked": f"no open position found for {sym}",
                "market": sym,
            }
        pos_side = str(pos.get("side", "")).upper()
        effective_side = "sell" if pos_side == "LONG" else "buy"
        effective_reduce_only = True
        pos_size = _parse_decimal(str(pos.get("size", "0")), "position size")
        market_rows = api.fetch_markets({"market": sym}).get("results") or []
        spec = find_market(market_rows, sym)
        inc = spec.size_increment or Decimal("0")
        if norm_action == "close":
            effective_size = _fmt_dec(pos_size)
            effective_notional = None
        elif reduce_pct is not None:
            pct = _parse_decimal(reduce_pct, "reduce_pct")
            if pct > Decimal("100"):
                raise ValueError("reduce_pct must be between 0 and 100")
            raw_target = pos_size * (pct / Decimal("100"))
            floored = _floor_to_increment(raw_target, inc)
            if floored <= 0:
                return {
                    "status": "blocked",
                    "blocked": f"rounded reduce size for {sym} is 0 (increment {inc})",
                    "market": sym,
                }
            effective_size = _fmt_dec(floored)
            effective_notional = None
    else:
        if not effective_side:
            raise ValueError(f"{norm_action} requires side ('buy' or 'sell')")
        effective_side = parse_side(effective_side)

    req = OrderRequest(
        market=sym,
        side=effective_side,
        size=effective_size,
        notional=effective_notional,
        price=price,
        instruction=norm_instr,
        client_id=resolve_client_id(client_id),
        reduce_only=effective_reduce_only,
    )
    prepared, free_collateral, kind, bbo_ctx, account_summary = (
        _prepare_request_with_api(api, client, cred, req)
    )
    preview = order_preview(prepared, free_collateral=free_collateral)
    preview.update(bbo_ctx)
    preview.update(
        _fetch_margin_and_fee_context(
            api,
            prepared,
            account_summary=account_summary,
            bbo_ctx=bbo_ctx,
            auth_mode=cred.auth_mode,
            margin_mode=margin_mode,
        )
    )
    preview["key_kind"] = kind
    preview["token_usage"] = cred.auth_mode

    canonical = {
        "market": preview["market"],
        "side": str(preview["side"]).lower(),
        "size": preview["size"],
        "price": preview["price"],
        "instruction": preview["instruction"],
        "reduce_only": preview["reduce_only"],
        "client_id": preview["client_id"],
    }
    receipt = deps.gate.record(
        make_receipt("limit_order", deps.env, canonical, preview)
    )
    return {
        "status": "planned",
        "receipt_id": receipt.receipt_id,
        "receipt_action": receipt.action,
        "params": receipt.params,
        "preview": preview,
    }


def plan_modify_order(
    deps: AgentDeps,
    *,
    order_id: str,
    price: str | None = None,
    size: str | None = None,
    notional_usd: str | None = None,
    instruction: str | None = None,
    margin_mode: str = "auto",
) -> dict[str, Any]:
    """Preview an atomic order modification with dry-run margin/fee calculation."""
    cred, client, api = _auth_client_and_api(deps)
    existing_raw = api.fetch_order(order_id)
    existing = (
        existing_raw if isinstance(existing_raw, dict) else jsonable(existing_raw)
    )

    if price is None and size is None and notional_usd is None:
        return quote_for_price_selection(
            deps,
            market=str(existing.get("market", "")),
            side=str(existing.get("side", "")).lower() or None,
            order_action="modify",
        )

    req = merge_modify_fields(
        existing,
        order_id=order_id,
        size=size,
        notional=notional_usd,
        price=price,
        instruction=instruction,
    )
    prepared, free_collateral, kind, bbo_ctx, account_summary = (
        _prepare_request_with_api(api, client, cred, req)
    )
    preview = order_preview(prepared, free_collateral=free_collateral)
    preview.update(bbo_ctx)
    preview.update(
        _fetch_margin_and_fee_context(
            api,
            prepared,
            account_summary=account_summary,
            bbo_ctx=bbo_ctx,
            auth_mode=cred.auth_mode,
            margin_mode=margin_mode,
            drop_order_id=order_id,
        )
    )
    preview["order_id"] = order_id
    preview["key_kind"] = kind

    canonical = {
        "order_id": order_id,
        "price": preview["price"],
        "size": preview["size"],
        "instruction": preview["instruction"],
    }
    receipt = deps.gate.record(
        make_receipt("modify_order", deps.env, canonical, preview)
    )
    return {
        "status": "planned",
        "receipt_id": receipt.receipt_id,
        "receipt_action": receipt.action,
        "params": receipt.params,
        "preview": preview,
    }


def check_and_plan_l1_deposit(
    deps: AgentDeps,
    *,
    amount: str,
    asset: str = "auto",
    l1_address: str | None = None,
) -> dict[str, Any]:
    """Key-free L1 bridge health probe and unsigned Paraclear deposit plan."""
    wallet = (
        l1_address
        or deps.l1_address
        or deps.load_l1_address(deps.credentials_path, deps.env)
    )
    if not wallet:
        return {
            "status": "blocked",
            "blocked": "L1 wallet address is required for deposit planning",
        }
    cred = deps.load_credential(deps.credentials_path, deps.env)
    config = _public_api(deps).fetch_system_config()
    tokens = bridge_tokens(config)
    rpc_url = _rpc_url(deps)
    with deps.eth_rpc_factory(rpc_url, deps.timeout) as rpc:
        head = rpc.block_number()
        checks = [
            bridge_health(
                rpc,
                tok,
                amount=amount if sym == "USDC" else "0.001",
                sender=wallet,
                blocks=1000,
                head=head,
                paraclear=getattr(config, "paraclear_address", None),
            )
            for sym, tok in tokens.items()
        ]
        plan = build_plan(
            rpc,
            config,
            l1_address=wallet,
            l2_address=cred.l2_address,
            amount=amount,
            asset=asset,
        )
    data = plan_to_dict(plan)
    data["bridge_checks"] = [
        {"symbol": c.symbol, "verdict": c.verdict, "usable": c.usable} for c in checks
    ]
    canonical = {
        "amount": plan.amount,
        "asset": plan.asset,
        "l1_address": wallet,
    }
    receipt = deps.gate.record(
        make_receipt(
            "l1_deposit_page",
            deps.env,
            canonical,
            data,
            blocked=plan.blocked,
            warnings=tuple(plan.warnings),
        )
    )
    return {
        "status": "blocked" if plan.blocked else "planned",
        "blocked": plan.blocked,
        "receipt_id": receipt.receipt_id,
        "receipt_action": receipt.action,
        "params": receipt.params,
        "preview": data,
    }


def plan_l2_withdraw(
    deps: AgentDeps, *, amount: str, l1_address: str
) -> dict[str, Any]:
    """Preflight a Stage-1 L2-to-L1 USDC withdrawal; requires the main L2 signer."""
    validated_l1 = validate_l1_recipient(l1_address)
    main_cred = _require_main_signer(deps, purpose="outbound L2 fund moves")
    client = deps.make_authenticated_client(deps.env, main_cred, deps.timeout)
    api = _api(client)
    if key_kind(client, main_cred) == "subkey":
        raise FundError(
            f"stored key for {deps.env!r} resolved as a subkey; outbound L2 withdrawals "
            f"require the main L2 signer via `paradex --env {deps.env} auth set --address {main_cred.l2_address}`"
        )
    config = getattr(client, "config", None) or api.fetch_system_config()
    summary = api.fetch_account_summary()
    raw_fc = (
        summary.get("free_collateral")
        if isinstance(summary, dict)
        else getattr(summary, "free_collateral", None)
    )
    fc = Decimal(str(raw_fc)) if raw_fc not in (None, "") else None
    result = deps.execute_fund_move_fn(
        operation="withdraw",
        env=deps.env,
        config=config,
        credential=main_cred,
        amount_raw=amount,
        submit=False,
        timeout=deps.timeout,
        l1_recipient=validated_l1,
        stored_l1_address=deps.load_l1_address(deps.credentials_path, deps.env),
        free_collateral=fc,
    )
    data = result.to_dict()
    canonical = {"amount": result.amount, "l1_address": validated_l1}
    receipt = deps.gate.record(
        make_receipt(
            "l2_withdraw",
            deps.env,
            canonical,
            data,
            blocked=result.blocked,
            warnings=result.warnings,
        )
    )
    return {
        "status": "blocked" if result.blocked else "planned",
        "blocked": result.blocked,
        "receipt_id": receipt.receipt_id,
        "receipt_action": receipt.action,
        "params": receipt.params,
        "preview": data,
    }


def plan_l2_paraclear_sweep(
    deps: AgentDeps, *, amount: str | None = None, sweep_all: bool = False
) -> dict[str, Any]:
    """Recovery-only preflight for sweeping stranded L2 wallet USDC into Paraclear."""
    if bool(amount) == bool(sweep_all):
        raise ValueError("pass either amount or sweep_all=True, not both")
    main_cred = _require_main_signer(deps, purpose="outbound L2 fund moves")
    client = deps.make_authenticated_client(deps.env, main_cred, deps.timeout)
    api = _api(client)
    if key_kind(client, main_cred) == "subkey":
        raise FundError(
            f"stored key for {deps.env!r} resolved as a subkey; recovery sweeps "
            f"require the main L2 signer via `paradex --env {deps.env} auth set --address {main_cred.l2_address}`"
        )
    config = getattr(client, "config", None) or api.fetch_system_config()
    result = deps.execute_fund_move_fn(
        operation="paraclear-deposit",
        env=deps.env,
        config=config,
        credential=main_cred,
        amount_raw=amount,
        sweep_all=sweep_all,
        submit=False,
        timeout=deps.timeout,
    )
    data = result.to_dict()
    canonical = {
        "amount": result.amount if not sweep_all else None,
        "sweep_all": sweep_all,
    }
    receipt = deps.gate.record(
        make_receipt(
            "l2_paraclear_sweep",
            deps.env,
            canonical,
            data,
            blocked=result.blocked,
            warnings=result.warnings,
        )
    )
    return {
        "status": "blocked" if result.blocked else "planned",
        "blocked": result.blocked,
        "receipt_id": receipt.receipt_id,
        "receipt_action": receipt.action,
        "params": receipt.params,
        "preview": data,
    }


def _execute_verified(
    deps: AgentDeps,
    action: str,
    params: dict[str, Any],
    fn: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    receipt = deps.gate.verify(action, params)
    result = fn()
    deps.gate.executed.append(
        {"receipt_id": receipt.receipt_id, "action": action, "result": result}
    )
    return result


def build_actor_agent(
    model: Any,
    *,
    include_recovery_sweep: bool = False,
    plan_only: bool = False,
) -> Agent[AgentDeps, str | DeferredToolRequests]:
    """Construct the Stage 2/3 PydanticAI agent with gated write tools."""
    agent: Agent[AgentDeps, str | DeferredToolRequests] = Agent(
        model,
        deps_type=AgentDeps,
        output_type=[str, DeferredToolRequests],
        instructions=ACTOR_INSTRUCTIONS,
    )

    @agent.tool
    def get_markets(
        ctx: RunContext[AgentDeps],
        market: str | None = None,
        kind: str | None = None,
        base: str | None = None,
    ) -> dict[str, Any]:
        """List Paradex markets and contract rules."""
        api = _public_api(ctx.deps)
        params = {"market": market} if market else None
        rows = api.fetch_markets(params).get("results") or []
        if kind:
            rows = [
                r for r in rows if str(r.get("asset_kind", "")).upper() == kind.upper()
            ]
        if base:
            rows = [
                r
                for r in rows
                if str(r.get("base_currency", "")).upper() == base.upper()
            ]
        return {"results": rows[:50], "total": len(rows)}

    @agent.tool
    def get_summary(ctx: RunContext[AgentDeps], market: str = "ALL") -> dict[str, Any]:
        """Fetch mark price, bid/ask, open interest, volume, and funding summary."""
        api = _public_api(ctx.deps)
        rows = api.fetch_markets_summary({"market": market}).get("results") or []
        return {"results": rows[:50], "total": len(rows)}

    @agent.tool
    def get_bbo(ctx: RunContext[AgentDeps], market: str) -> dict[str, Any]:
        """Fetch live best bid and offer for a market."""
        api = _public_api(ctx.deps)
        return _bbo_and_mark(api, market.upper(), ctx.deps.auth_mode)

    @agent.tool
    def get_orderbook(
        ctx: RunContext[AgentDeps], market: str, depth: int = 10
    ) -> dict[str, Any]:
        """Fetch L2 orderbook bids and asks for a market."""
        api = _public_api(ctx.deps)
        return api.fetch_orderbook(
            market_book_target(market.upper(), ctx.deps.auth_mode),
            {"depth": depth},
        )

    @agent.tool
    def get_funding_data(
        ctx: RunContext[AgentDeps], market: str, limit: int = 10
    ) -> dict[str, Any]:
        """Fetch public historical funding rates for a perpetual market."""
        api = _public_api(ctx.deps)
        rows = (
            api.fetch_funding_data({"market": market.upper(), "page_size": limit}).get(
                "results"
            )
            or []
        )
        return {"market": market.upper(), "results": rows[:limit]}

    @agent.tool
    def list_options(
        ctx: RunContext[AgentDeps],
        underlying: str | None = None,
        option_type: str | None = None,
        expiry: str | None = None,
        min_dte: int | None = None,
        max_dte: int | None = None,
        strike: str | None = None,
        sort: str = "expiry",
        limit: int = 25,
    ) -> dict[str, Any]:
        """Discover and filter listed Paradex option markets."""
        api = _public_api(ctx.deps)
        markets = api.fetch_markets(None).get("results") or []
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        rows = build_rows(markets, now_ms=now_ms)
        types = parse_types(option_type)
        strike_low, strike_high = parse_strike_range(strike)
        expiry_date = parse_expiry(expiry) if expiry else None
        selected = filter_rows(
            rows,
            underlying=underlying,
            types=types,
            expiry=expiry_date,
            min_dte=min_dte,
            max_dte=max_dte,
            strike_low=strike_low,
            strike_high=strike_high,
        )
        selected = sort_rows(selected, sort)
        total = len(selected)
        shown = selected[:limit]
        return {
            "results": [
                row.__dict__ | {"expiry_date": row.expiry_date.isoformat()}
                for row in shown
            ],
            "total": total,
        }

    @agent.tool
    def get_option(ctx: RunContext[AgentDeps], symbol: str) -> dict[str, Any]:
        """Fetch market metadata, quote, implied volatility, and greeks for one option."""
        api = _public_api(ctx.deps)
        markets = api.fetch_markets(None).get("results") or []
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        row = find_symbol(build_rows(markets, now_ms=now_ms), symbol)
        if row is None:
            raise ValueError(f"no option market {symbol!r} on {ctx.deps.env}")
        market_dict = (
            api.fetch_markets({"market": row.symbol}).get("results") or [{}]
        )[0]
        summary_dict = (
            api.fetch_markets_summary({"market": row.symbol}).get("results") or [{}]
        )[0]
        return {
            "option": row.__dict__ | {"expiry_date": row.expiry_date.isoformat()},
            "market": market_dict,
            "summary": summary_dict,
        }

    @agent.tool
    def get_account_state(ctx: RunContext[AgentDeps]) -> dict[str, Any]:
        """Fetch account summary, balances, open positions, and open orders."""
        _, _, api = _auth_client_and_api(ctx.deps)
        return {
            "account": jsonable(api.fetch_account_summary()),
            "balances": api.fetch_balances().get("results") or [],
            "positions": api.fetch_positions().get("results") or [],
            "orders": api.fetch_orders(None).get("results") or [],
        }

    @agent.tool
    def get_fills(
        ctx: RunContext[AgentDeps],
        market: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Fetch recent account trade fills."""
        _, _, api = _auth_client_and_api(ctx.deps)
        params: dict[str, Any] = {"page_size": limit}
        if market:
            params["market"] = market.upper()
        rows = api.fetch_fills(params).get("results") or []
        return {"results": rows[:limit]}

    @agent.tool
    def get_account_funding(
        ctx: RunContext[AgentDeps],
        market: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Fetch recent account funding payments."""
        _, _, api = _auth_client_and_api(ctx.deps)
        params: dict[str, Any] = {"page_size": limit}
        if market:
            params["market"] = market.upper()
        rows = api.fetch_funding_payments(params).get("results") or []
        return {"results": rows[:limit]}

    @agent.tool
    def get_deposit_status(
        ctx: RunContext[AgentDeps], limit: int = 10
    ) -> dict[str, Any]:
        """Fetch deposit transfers and L2 wallet USDC status on AVAILABLE deposits."""
        cred, client, api = _auth_client_and_api(ctx.deps)
        transfers = api.fetch_transfers({"page_size": limit}).get("results") or []
        has_avail = any(
            str(t.get("kind", "")).upper() == "DEPOSIT"
            and str(t.get("status", "")).upper() == "AVAILABLE"
            for t in transfers
        )
        l2_probe = None
        if has_avail:
            _, l2_probe = _probe_l2_wallet_usdc(_ctx(ctx.deps), client, cred)
        return {
            "account": jsonable(api.fetch_account_summary()),
            "balances": api.fetch_balances().get("results") or [],
            "transfers": transfers,
            "l2_wallet_usdc": l2_probe,
        }

    @agent.tool
    def tool_quote_for_price_selection(
        ctx: RunContext[AgentDeps],
        market: str,
        side: str | None = None,
        order_action: str | None = None,
    ) -> dict[str, Any]:
        """Fetch live BBO and mark price when the user omitted a limit price."""
        return quote_for_price_selection(
            ctx.deps, market=market, side=side, order_action=order_action
        )

    @agent.tool
    def tool_plan_position_or_order(
        ctx: RunContext[AgentDeps],
        action: Literal["open", "add", "reduce", "close"],
        market: str,
        side: Literal["buy", "sell"] | None = None,
        size: str | None = None,
        notional_usd: str | None = None,
        reduce_pct: str | None = None,
        price: str | None = None,
        instruction: Literal["GTC", "POST_ONLY", "IOC"] | None = None,
        client_id: str | None = None,
        reduce_only: bool = False,
        margin_mode: str = "auto",
    ) -> dict[str, Any]:
        """Plan a limit order (open, add, reduce, close) and mint a PlanReceipt.

        Pass instruction strictly as GTC, POST_ONLY, or IOC.
        """
        return plan_position_or_order(
            ctx.deps,
            action=action,
            market=market,
            side=side,
            size=size,
            notional_usd=notional_usd,
            reduce_pct=reduce_pct,
            price=price,
            instruction=instruction,
            client_id=client_id,
            reduce_only=reduce_only,
            margin_mode=margin_mode,
        )

    @agent.tool
    def tool_plan_modify_order(
        ctx: RunContext[AgentDeps],
        order_id: str,
        price: str | None = None,
        size: str | None = None,
        notional_usd: str | None = None,
        instruction: Literal["GTC", "POST_ONLY", "IOC"] | None = None,
        margin_mode: str = "auto",
    ) -> dict[str, Any]:
        """Dry-run an atomic order modification and mint a PlanReceipt."""
        return plan_modify_order(
            ctx.deps,
            order_id=order_id,
            price=price,
            size=size,
            notional_usd=notional_usd,
            instruction=instruction,
            margin_mode=margin_mode,
        )

    @agent.tool
    def plan_cancel_order(
        ctx: RunContext[AgentDeps],
        order_id: str | None = None,
        client_id: str | None = None,
    ) -> dict[str, Any]:
        """Plan cancelling a single open order and mint a PlanReceipt."""
        if bool(order_id) == bool(client_id):
            raise ValueError("pass either order_id or client_id, not both")
        params = {"order_id": order_id, "client_id": client_id}
        receipt = ctx.deps.gate.record(
            make_receipt("cancel_order", ctx.deps.env, params, params)
        )
        return {
            "status": "planned",
            "receipt_id": receipt.receipt_id,
            "receipt_action": receipt.action,
            "params": receipt.params,
        }

    @agent.tool
    def plan_cancel_all_orders(
        ctx: RunContext[AgentDeps], market: str | None = None
    ) -> dict[str, Any]:
        """Plan cancelling all open orders (optionally for one market)."""
        params = {"market": market.upper() if market else None}
        receipt = ctx.deps.gate.record(
            make_receipt("cancel_all_orders", ctx.deps.env, params, params)
        )
        return {
            "status": "planned",
            "receipt_id": receipt.receipt_id,
            "receipt_action": receipt.action,
            "params": receipt.params,
        }

    @agent.tool
    def tool_check_and_plan_l1_deposit(
        ctx: RunContext[AgentDeps],
        amount: str,
        asset: str = "auto",
        l1_address: str | None = None,
    ) -> dict[str, Any]:
        """Check L1 bridges and plan a key-free L1-to-L2 Paraclear deposit."""
        return check_and_plan_l1_deposit(
            ctx.deps, amount=amount, asset=asset, l1_address=l1_address
        )

    @agent.tool
    def tool_plan_l2_withdraw(
        ctx: RunContext[AgentDeps], amount: str, l1_address: str
    ) -> dict[str, Any]:
        """Preflight a Stage-1 L2-to-L1 USDC withdrawal (requires main L2 signer)."""
        return plan_l2_withdraw(ctx.deps, amount=amount, l1_address=l1_address)

    if include_recovery_sweep:

        @agent.tool(name="plan_l2_paraclear_sweep")
        def tool_plan_l2_paraclear_sweep(
            ctx: RunContext[AgentDeps],
            amount: str | None = None,
            sweep_all: bool = False,
        ) -> dict[str, Any]:
            """Recovery-only preflight to sweep stranded L2 wallet USDC into Paraclear."""
            return plan_l2_paraclear_sweep(ctx.deps, amount=amount, sweep_all=sweep_all)

    if not plan_only:

        @agent.tool(requires_approval=True)
        def execute_limit_order(
            ctx: RunContext[AgentDeps],
            market: str,
            side: Literal["buy", "sell"],
            size: str,
            price: str,
            instruction: Literal["GTC", "POST_ONLY", "IOC"],
            reduce_only: bool,
            client_id: str,
        ) -> dict[str, Any]:
            """Submit a planned limit order after human approval and receipt verification."""
            params = {
                "market": market,
                "side": side.lower(),
                "size": size,
                "price": price,
                "instruction": instruction,
                "reduce_only": reduce_only,
                "client_id": client_id,
            }

            def _do() -> dict[str, Any]:
                cred, client, api = _auth_client_and_api(ctx.deps)
                req = OrderRequest(
                    market=market,
                    side=side,
                    size=size,
                    price=price,
                    instruction=instruction,
                    client_id=client_id,
                    reduce_only=reduce_only,
                )
                prepared, *_ = _prepare_request_with_api(api, client, cred, req)
                raw = api.submit_order(prepared.order)
                data = raw if isinstance(raw, dict) else jsonable(raw)
                return {
                    "status": "submitted",
                    "order_id": data.get("id"),
                    "result": data,
                }

            return _execute_verified(ctx.deps, "limit_order", params, _do)

        @agent.tool(requires_approval=True)
        def execute_modify_order(
            ctx: RunContext[AgentDeps],
            order_id: str,
            price: str,
            size: str,
            instruction: Literal["GTC", "POST_ONLY", "IOC"],
        ) -> dict[str, Any]:
            """Submit a planned atomic order modification after human approval."""
            params = {
                "order_id": order_id,
                "price": price,
                "size": size,
                "instruction": instruction,
            }

            def _do() -> dict[str, Any]:
                cred, client, api = _auth_client_and_api(ctx.deps)
                existing_raw = api.fetch_order(order_id)
                existing = (
                    existing_raw
                    if isinstance(existing_raw, dict)
                    else jsonable(existing_raw)
                )
                req = merge_modify_fields(
                    existing,
                    order_id=order_id,
                    price=price,
                    size=size,
                    instruction=instruction,
                )
                prepared, *_ = _prepare_request_with_api(api, client, cred, req)
                raw = api.modify_order(order_id, prepared.order)
                data = raw if isinstance(raw, dict) else jsonable(raw)
                return {"status": "modified", "order_id": order_id, "result": data}

            return _execute_verified(ctx.deps, "modify_order", params, _do)

        @agent.tool(requires_approval=True)
        def execute_cancel_order(
            ctx: RunContext[AgentDeps],
            order_id: str | None = None,
            client_id: str | None = None,
        ) -> dict[str, Any]:
            """Cancel one open order after human approval."""
            params = {"order_id": order_id, "client_id": client_id}

            def _do() -> dict[str, Any]:
                _, _, api = _auth_client_and_api(ctx.deps)
                if client_id:
                    api.cancel_order_by_client_id(client_id)
                    return {"status": "cancelled", "client_id": client_id}
                if not order_id:
                    raise GateError("order_id or client_id is required")
                api.cancel_order(order_id)
                return {"status": "cancelled", "order_id": order_id}

            return _execute_verified(ctx.deps, "cancel_order", params, _do)

        @agent.tool(requires_approval=True)
        def execute_cancel_all_orders(
            ctx: RunContext[AgentDeps], market: str | None = None
        ) -> dict[str, Any]:
            """Cancel all open orders (optionally for one market) after human approval."""
            params = {"market": market.upper() if market else None}

            def _do() -> dict[str, Any]:
                _, _, api = _auth_client_and_api(ctx.deps)
                api.cancel_all_orders(
                    {"market": params["market"]} if params["market"] else None
                )
                return {"status": "cancelled", "market": params["market"]}

            return _execute_verified(ctx.deps, "cancel_all_orders", params, _do)

        @agent.tool(requires_approval=True)
        def launch_l1_deposit_page(
            ctx: RunContext[AgentDeps],
            amount: str,
            asset: str,
            l1_address: str,
        ) -> dict[str, Any]:
            """Serve the local key-free L1 deposit signing page after human approval."""
            params = {"amount": amount, "asset": asset, "l1_address": l1_address}

            def _do() -> dict[str, Any]:
                receipt = ctx.deps.gate.verify("l1_deposit_page", params)
                html = render_page(receipt.preview, env=ctx.deps.env)
                res = ctx.deps.serve_page_fn(
                    html, port=0, open_browser=True, timeout=300.0, label=ctx.deps.env
                )
                return {"status": "completed" if res else "cancelled", "result": res}

            return _execute_verified(ctx.deps, "l1_deposit_page", params, _do)

        @agent.tool(requires_approval=True)
        def execute_l2_withdraw(
            ctx: RunContext[AgentDeps], amount: str, l1_address: str
        ) -> dict[str, Any]:
            """Submit a planned Stage-1 L2-to-L1 USDC withdrawal after human approval."""
            params = {"amount": amount, "l1_address": l1_address}

            def _do() -> dict[str, Any]:
                main_cred = _require_main_signer(
                    ctx.deps, purpose="outbound L2 fund moves"
                )
                client = ctx.deps.make_authenticated_client(
                    ctx.deps.env, main_cred, ctx.deps.timeout
                )
                api = _api(client)
                config = getattr(client, "config", None) or api.fetch_system_config()
                summary = api.fetch_account_summary()
                raw_fc = (
                    summary.get("free_collateral")
                    if isinstance(summary, dict)
                    else getattr(summary, "free_collateral", None)
                )
                fc = Decimal(str(raw_fc)) if raw_fc not in (None, "") else None
                res = ctx.deps.execute_fund_move_fn(
                    operation="withdraw",
                    env=ctx.deps.env,
                    config=config,
                    credential=main_cred,
                    amount_raw=amount,
                    submit=True,
                    timeout=ctx.deps.timeout,
                    l1_recipient=l1_address,
                    free_collateral=fc,
                )
                return res.to_dict()

            return _execute_verified(ctx.deps, "l2_withdraw", params, _do)

        if include_recovery_sweep:

            @agent.tool(requires_approval=True, name="execute_l2_paraclear_sweep")
            def execute_l2_paraclear_sweep(
                ctx: RunContext[AgentDeps],
                amount: str | None = None,
                sweep_all: bool = False,
            ) -> dict[str, Any]:
                """Submit a recovery-only L2 wallet USDC sweep into Paraclear after approval."""
                params = {
                    "amount": amount if not sweep_all else None,
                    "sweep_all": sweep_all,
                }

                def _do() -> dict[str, Any]:
                    main_cred = _require_main_signer(
                        ctx.deps, purpose="outbound L2 fund moves"
                    )
                    client = ctx.deps.make_authenticated_client(
                        ctx.deps.env, main_cred, ctx.deps.timeout
                    )
                    api = _api(client)
                    config = (
                        getattr(client, "config", None) or api.fetch_system_config()
                    )
                    res = ctx.deps.execute_fund_move_fn(
                        operation="paraclear-deposit",
                        env=ctx.deps.env,
                        config=config,
                        credential=main_cred,
                        amount_raw=amount,
                        sweep_all=sweep_all,
                        submit=True,
                        timeout=ctx.deps.timeout,
                    )
                    return res.to_dict()

                return _execute_verified(ctx.deps, "l2_paraclear_sweep", params, _do)

    return agent


__all__ = [
    "ACTOR_INSTRUCTIONS",
    "AgentDeps",
    "build_actor_agent",
    "check_and_plan_l1_deposit",
    "plan_l2_paraclear_sweep",
    "plan_l2_withdraw",
    "plan_modify_order",
    "plan_position_or_order",
    "quote_for_price_selection",
]
