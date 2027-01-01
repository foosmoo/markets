"""Opt-in live E2E tests for paradex-agent against OpenRouter + Paradex testnet."""

from __future__ import annotations

from dataclasses import replace
import os
import uuid
from decimal import Decimal

import pytest

from agents.paradex import config as cfg
from agents.paradex import gate as gate_mod
from agents.paradex import session
from agents.paradex import tools as tools_mod
from paradex import cli as paradex_cli
from paradex import credentials as creds
from paradex.formatting import Context

pytestmark = pytest.mark.e2e


def _require_e2e_env() -> tuple[cfg.AgentConfig, str]:
    if os.environ.get("MARKETS_E2E") != "1":
        pytest.skip("set MARKETS_E2E=1 to run live OpenRouter + Paradex testnet tests")

    agent_cfg = cfg.load_config(cfg.default_config_path())
    model_override = os.environ.get("PARADEX_AGENT_MODEL", "").strip()
    if model_override:
        agent_cfg = replace(agent_cfg, model=model_override).validate()
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        try:
            api_key = cfg.load_api_key(agent_cfg.provider, required=True)
        except cfg.AgentConfigError:
            pytest.skip(
                "store an OpenRouter API key with `paradex-agent auth set` "
                "or set OPENROUTER_API_KEY for live E2E"
            )
    if not creds.default_credentials_path().exists():
        pytest.skip("Paradex testnet credentials are not configured")
    return agent_cfg, api_key


def test_e2e_read_funding_and_bbo_on_testnet() -> None:
    """e2e-1: live OpenRouter + Paradex testnet funding and BBO read query."""
    agent_cfg, api_key = _require_e2e_env()
    model = cfg.build_pydantic_model(agent_cfg, api_key=api_key)
    deps = tools_mod.AgentDeps(
        env="testnet",
        credentials_path=creds.default_credentials_path(),
        auth_mode="interactive",
        timeout=20.0,
        gate=gate_mod.TurnGateState(env="testnet", plan_only=True, allow_mainnet=False),
        secrets=(api_key,),
    )
    res = session.run_turn(
        "Show the current BBO and latest funding rate for BTC-USD-PERP.",
        model=model,
        deps=deps,
    )
    assert res.exit_code == 0, res.message
    assert res.status == "ok"
    assert "BTC" in res.message


def test_e2e_omitted_price_bbo_pause_and_plan_only_preview() -> None:
    """e2e-1: omitted price pauses with live BBO; explicit price plans without submitting."""
    agent_cfg, api_key = _require_e2e_env()
    model = cfg.build_pydantic_model(agent_cfg, api_key=api_key)

    pause_deps = tools_mod.AgentDeps(
        env="testnet",
        credentials_path=creds.default_credentials_path(),
        auth_mode="interactive",
        timeout=20.0,
        gate=gate_mod.TurnGateState(env="testnet", plan_only=True, allow_mainnet=False),
        is_tty=False,
        secrets=(api_key,),
    )
    paused = session.run_turn(
        "Open a 0.001 BTC-USD-PERP long position.",
        model=model,
        deps=pause_deps,
    )
    assert paused.exit_code == 0, paused.message
    assert paused.status == "needs_price_selection"

    cred = creds.load_credential(creds.default_credentials_path(), "testnet")
    client = paradex_cli.make_authenticated_client("testnet", cred, 20.0)
    bbo = client.api_client.fetch_bbo("BTC-USD-PERP/interactive")
    bid = Decimal(str(bbo.get("bid") or "40000"))
    plan_price = str(int((bid * Decimal("0.9")) // 1))

    plan_deps = tools_mod.AgentDeps(
        env="testnet",
        credentials_path=creds.default_credentials_path(),
        auth_mode="interactive",
        timeout=20.0,
        gate=gate_mod.TurnGateState(env="testnet", plan_only=True, allow_mainnet=False),
        is_tty=False,
        secrets=(api_key,),
    )
    planned = session.run_turn(
        f"Plan a POST_ONLY buy limit order for 0.001 BTC-USD-PERP at {plan_price}.",
        model=model,
        deps=plan_deps,
    )
    assert planned.exit_code == 0, planned.message
    assert any(r.action == "limit_order" for r in plan_deps.gate.receipts)


def test_e2e_confirmed_resting_order_place_and_cancel_on_testnet() -> None:
    """e2e-1: confirmed POST_ONLY resting buy order placed and cancelled cleanly."""
    agent_cfg, api_key = _require_e2e_env()
    model = cfg.build_pydantic_model(agent_cfg, api_key=api_key)
    client_id = f"agent-e2e-{uuid.uuid4().hex[:8]}"
    placed_order_id: str | None = None

    cred = creds.load_credential(creds.default_credentials_path(), "testnet")
    client = paradex_cli.make_authenticated_client("testnet", cred, 20.0)
    bbo = client.api_client.fetch_bbo("BTC-USD-PERP/interactive")
    bid = Decimal(str(bbo.get("bid") or "40000"))
    resting_price = str(int((bid * Decimal("0.9")) // 1))

    try:
        deps = tools_mod.AgentDeps(
            env="testnet",
            credentials_path=creds.default_credentials_path(),
            auth_mode="interactive",
            timeout=20.0,
            gate=gate_mod.TurnGateState(
                env="testnet", plan_only=False, allow_mainnet=False
            ),
            is_tty=True,
            prompt_fn=lambda _msg: "y",
            secrets=(api_key,),
        )
        res = session.run_turn(
            f"Place a POST_ONLY buy limit order for 0.001 BTC-USD-PERP at {resting_price} with client_id {client_id}.",
            model=model,
            deps=deps,
        )
        assert res.exit_code == 0, res.message
        assert res.executed, res.message
        placed_order_id = str(res.data.get("order_id") or "")
    finally:
        ctx = Context(
            env="testnet",
            credentials_path=creds.default_credentials_path(),
            timeout=20.0,
        )
        if placed_order_id:
            try:
                client.api_client.cancel_order(placed_order_id)
            except Exception:
                pass
        else:
            try:
                client.api_client.cancel_order_by_client_id(client_id)
            except Exception:
                pass
        open_orders = (
            client.api_client.fetch_orders({"market": "BTC-USD-PERP"}).get("results")
            or []
        )
        remaining = [
            o
            for o in open_orders
            if o.get("client_id") == client_id
            or (placed_order_id and str(o.get("id") or "") == placed_order_id)
        ]
        assert not remaining, f"E2E order left open on testnet: {remaining}"
        _ = ctx
