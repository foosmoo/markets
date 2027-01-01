"""Tests for Stage 2 read/plan tools, Option 2 BBO prompt, positions, and fund flows."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from agents.paradex import gate as gate_mod
from agents.paradex import tools as tools_mod
from paradex import credentials as creds
from paradex.credentials import Credential
from tests.paradex.fakes import (
    L1_ADDRESS,
    THROWAWAY_L2_ADDRESS,
    THROWAWAY_L2_KEY,
    FakeServer,
    FakeStarknetRpc,
)


def _store_main(tmp_path: Path, *, env: str = "testnet") -> Path:
    path = tmp_path / "credentials.json"
    creds.save_credential(
        path,
        env,
        Credential(
            l2_address=THROWAWAY_L2_ADDRESS,
            l2_private_key=THROWAWAY_L2_KEY,
            l1_address=L1_ADDRESS,
        ),
    )
    return path


def _make_deps(
    tmp_path: Path,
    server: FakeServer,
    *,
    env: str = "testnet",
    plan_only: bool = False,
    allow_mainnet: bool = False,
    is_tty: bool = False,
    prompt_fn=None,
    include_recovery_sweep: bool = False,
) -> tools_mod.AgentDeps:

    creds_path = _store_main(tmp_path, env=env)
    api_url = server.url.rstrip("/") + "/v1"

    def make_public(target_env: str, timeout: float):
        from paradex_py.api.api_client import ParadexApiClient

        return SimpleNamespace(
            api_client=ParadexApiClient(env="testnet", api_base_url=api_url)
        )

    def make_auth(target_env: str, cred: Credential, timeout: float):
        from paradex.client import make_authenticated_client as _real_make_auth
        from paradex_py.api.api_client import ParadexApiClient

        orig = ParadexApiClient.__init__

        def _patched(self, *args, **kwargs):
            kwargs.setdefault("api_base_url", api_url)
            return orig(self, *args, **kwargs)

        ParadexApiClient.__init__ = _patched  # type: ignore[method-assign]
        try:
            return _real_make_auth(target_env, cred, timeout)
        finally:
            ParadexApiClient.__init__ = orig  # type: ignore[method-assign]

    gate = gate_mod.TurnGateState(
        env=env, plan_only=plan_only, allow_mainnet=allow_mainnet
    )
    return tools_mod.AgentDeps(
        env=env,
        credentials_path=creds_path,
        auth_mode="interactive",
        timeout=5.0,
        gate=gate,
        is_tty=is_tty,
        prompt_fn=prompt_fn,
        l1_address=L1_ADDRESS,
        include_recovery_sweep=include_recovery_sweep,
        make_public_client=make_public,
        make_authenticated_client=make_auth,
    )


def test_bbo_price_prompt_and_plan_only_pause(tmp_path: Path) -> None:
    """bbo-1: omitted limit price fetches live BBO + mark and never assumes mark/GTC."""
    with FakeServer(
        overrides={
            (
                "GET",
                "positions",
            ): (
                200,
                {
                    "results": [
                        {
                            "market": "BTC-USD-PERP",
                            "side": "LONG",
                            "size": "0.02",
                            "status": "OPEN",
                        }
                    ]
                },
            )
        }
    ) as server:
        deps = _make_deps(tmp_path, server, plan_only=True, is_tty=False)
        quote = tools_mod.quote_for_price_selection(
            deps, market="BTC-USD-PERP", order_action="reduce"
        )
        assert quote["status"] == "needs_price_selection"
        assert quote["market"] == "BTC-USD-PERP"
        assert quote["bid"] is not None
        assert quote["ask"] is not None
        assert quote["mark_price"] is not None
        assert quote["position"]["size"] == "0.02"
        assert deps.gate.receipts == []

        # Interactive TTY prompt feeds user's chosen price and instruction into planning.
        answers = iter(["43000", "POST_ONLY"])
        interactive_deps = _make_deps(
            tmp_path,
            server,
            plan_only=False,
            is_tty=True,
            prompt_fn=lambda _msg: next(answers),
        )
        planned = tools_mod.plan_position_or_order(
            interactive_deps,
            action="reduce",
            market="BTC-USD-PERP",
            reduce_pct="50",
            price=None,
            instruction=None,
        )
        assert planned["status"] == "planned"
        assert planned["preview"]["side"].lower() == "sell"
        assert planned["preview"]["size"] == "0.01"
        assert planned["preview"]["price"] == "43000"
        assert planned["preview"]["instruction"] == "POST_ONLY"
        assert planned["preview"]["reduce_only"] is True
        assert len(interactive_deps.gate.receipts) == 1


def test_position_translation_and_order_plans(tmp_path: Path) -> None:
    """pos-1: open/add (size & notional), reduce %, close, and modify mint PlanReceipts."""
    overrides = {
        ("GET", "positions"): (
            200,
            {
                "results": [
                    {
                        "market": "BTC-USD-PERP",
                        "side": "LONG",
                        "size": "0.015",
                        "status": "OPEN",
                    }
                ]
            },
        ),
        ("GET", "orders/ord-open-1"): (
            200,
            {
                "id": "ord-open-1",
                "market": "BTC-USD-PERP",
                "side": "BUY",
                "type": "LIMIT",
                "size": "0.01",
                "remaining_size": "0.01",
                "price": "43000",
                "instruction": "POST_ONLY",
                "status": "OPEN",
                "flags": [],
            },
        ),
    }
    with FakeServer(overrides=overrides) as server:
        deps = _make_deps(tmp_path, server)

        opened = tools_mod.plan_position_or_order(
            deps,
            action="open",
            market="BTC-USD-PERP",
            side="buy",
            notional_usd="500",
            price="43000",
            instruction="POST_ONLY",
        )
        assert opened["status"] == "planned"
        assert opened["preview"]["margin_status"] in (
            "ok",
            "unsupported",
            "unavailable",
        )
        assert opened["preview"]["fee_status"] in ("ok", "unavailable")

        reduced = tools_mod.plan_position_or_order(
            deps,
            action="reduce",
            market="BTC-USD-PERP",
            reduce_pct="50",
            price="44000",
            instruction="GTC",
        )
        # 50% of 0.015 = 0.0075 -> floored to order_size_increment (0.001) = 0.007
        assert reduced["preview"]["size"] == "0.007"
        assert reduced["preview"]["side"].lower() == "sell"
        assert reduced["preview"]["reduce_only"] is True

        closed = tools_mod.plan_position_or_order(
            deps,
            action="close",
            market="BTC-USD-PERP",
            price="44000",
            instruction="IOC",
        )
        assert closed["preview"]["size"] == "0.015"
        assert closed["preview"]["side"].lower() == "sell"
        assert closed["preview"]["reduce_only"] is True

        modified = tools_mod.plan_modify_order(
            deps, order_id="ord-open-1", price="43500"
        )
        assert modified["status"] == "planned"
        assert modified["receipt_action"] == "modify_order"

    # Flat account blocks reduce/close cleanly without minting an executable receipt.
    with FakeServer(overrides={("GET", "positions"): (200, {"results": []})}) as server:
        deps_flat = _make_deps(tmp_path, server)
        flat_close = tools_mod.plan_position_or_order(
            deps_flat,
            action="close",
            market="BTC-USD-PERP",
            price="44000",
            instruction="GTC",
        )
        assert flat_close["status"] == "blocked"
        assert "no open position" in flat_close["blocked"].lower()


def test_deposit_withdraw_and_recovery_tools(tmp_path: Path) -> None:
    """fund-1: L1 deposit check/plan is key-free; L2 withdraw/sweep require main signer."""
    rpc = FakeStarknetRpc(wallet_usdc_balance=10_000_000)
    with FakeServer(starknet_rpc=rpc) as server:
        deps = _make_deps(tmp_path, server, include_recovery_sweep=True)

        w_plan = tools_mod.plan_l2_withdraw(deps, amount="5", l1_address=L1_ADDRESS)
        assert w_plan["status"] == "planned"
        assert w_plan["receipt_action"] == "l2_withdraw"

        s_plan = tools_mod.plan_l2_paraclear_sweep(deps, sweep_all=True)
        assert s_plan["status"] == "planned"
        assert s_plan["receipt_action"] == "l2_paraclear_sweep"
        assert s_plan["preview"]["amount"] == "10"

        # Scrubbed main signer fails up front with paradex auth set guidance.
        subkey_deps = _make_deps(tmp_path, server, include_recovery_sweep=True)
        creds.save_subkey_credential(
            subkey_deps.credentials_path,
            "testnet",
            l2_address=THROWAWAY_L2_ADDRESS,
            public_key="0x1234",
            private_key=THROWAWAY_L2_KEY,
            activate=True,
            scrub_main=True,
        )
        with pytest.raises(creds.CredentialError, match="auth set"):
            tools_mod.plan_l2_withdraw(subkey_deps, amount="5", l1_address=L1_ADDRESS)
        with pytest.raises(creds.CredentialError, match="auth set"):
            tools_mod.plan_l2_paraclear_sweep(subkey_deps, sweep_all=True)

        # paraclear-deposit tool is excluded from actor agent unless recovery sweep is opted in.
        normal_agent = tools_mod.build_actor_agent(
            "test", include_recovery_sweep=False, plan_only=False
        )
        recovery_agent = tools_mod.build_actor_agent(
            "test", include_recovery_sweep=True, plan_only=False
        )
        normal_names = set(normal_agent._function_toolset.tools.keys())
        recovery_names = set(recovery_agent._function_toolset.tools.keys())
        assert "plan_l2_paraclear_sweep" not in normal_names
        assert "execute_l2_paraclear_sweep" not in normal_names
        assert "plan_l2_paraclear_sweep" in recovery_names
        assert "execute_l2_paraclear_sweep" in recovery_names


def test_actor_agent_end_to_end_deferred_approval_and_execution(tmp_path: Path) -> None:
    """gate-1 / pos-1: full run_turn executes plan -> DeferredToolRequests -> approved submit."""
    import json

    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
    from pydantic_ai.models.function import AgentInfo, FunctionModel

    from agents.paradex import session

    with FakeServer() as server:
        step = {"n": 0}

        def _model_fn(messages, info: AgentInfo) -> ModelResponse:
            step["n"] += 1
            if info.output_tools and step["n"] == 1:
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name=info.output_tools[0].name,
                            args=json.dumps(
                                {
                                    "category": "order_or_position",
                                    "summary": "buy 0.001 BTC at 43000 POST_ONLY",
                                    "order_action": "open",
                                    "market": "BTC-USD-PERP",
                                    "side": "buy",
                                    "size": "0.001",
                                    "price": "43000",
                                    "instruction": "POST_ONLY",
                                }
                            ),
                        )
                    ]
                )
            if step["n"] == 2:
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name="tool_plan_position_or_order",
                            args=json.dumps(
                                {
                                    "action": "open",
                                    "market": "BTC-USD-PERP",
                                    "side": "buy",
                                    "size": "0.001",
                                    "price": "43000",
                                    "instruction": "POST_ONLY",
                                    "client_id": "agent-cid-1",
                                }
                            ),
                        )
                    ]
                )
            if step["n"] == 3:
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name="execute_limit_order",
                            args=json.dumps(
                                {
                                    "market": "BTC-USD-PERP",
                                    "side": "buy",
                                    "size": "0.001",
                                    "price": "43000",
                                    "instruction": "POST_ONLY",
                                    "reduce_only": False,
                                    "client_id": "agent-cid-1",
                                }
                            ),
                        )
                    ]
                )
            return ModelResponse(parts=[TextPart("Order submitted: ord-1")])

        deps = _make_deps(
            tmp_path,
            server,
            plan_only=False,
            is_tty=True,
            prompt_fn=lambda _msg: "y",
        )
        res = session.run_turn(
            "buy 0.001 BTC-USD-PERP at 43000 POST_ONLY",
            model=FunctionModel(_model_fn),
            deps=deps,
        )
        assert res.exit_code == 0, res.message
        assert res.status == "ok"
        assert res.executed[0]["action"] == "limit_order"
        assert res.data["order_id"] == "ord-1"
        assert "confirmation gate" in tools_mod.ACTOR_INSTRUCTIONS


def test_l1_deposit_plan_and_session_clarify_and_bbo_pause(tmp_path: Path) -> None:
    """fund-1 / bbo-1: L1 deposit uses key-free check/plan; session pauses on omitted price."""
    import json

    import httpx
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import AgentInfo, FunctionModel

    from agents.paradex import session
    from paradex.l1 import EthRpc
    from tests.paradex.fakes import FakeL1

    with FakeServer() as server:
        deps = _make_deps(tmp_path, server, plan_only=True, is_tty=False)
        fake_l1 = FakeL1()
        deps.eth_rpc_factory = lambda url, timeout: EthRpc(
            url=url,
            timeout=timeout,
            http_client=httpx.Client(transport=fake_l1.transport),
        )
        dep = tools_mod.check_and_plan_l1_deposit(
            deps, amount="100", asset="usdc", l1_address=L1_ADDRESS
        )
        assert dep["receipt_action"] == "l1_deposit_page"
        assert dep["preview"]["asset"] == "usdc"
        assert "bridge_checks" in dep["preview"]

        def _omitted_price_model(_messages, info: AgentInfo) -> ModelResponse:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name=info.output_tools[0].name,
                        args=json.dumps(
                            {
                                "category": "order_or_position",
                                "summary": "open 0.001 BTC long",
                                "order_action": "open",
                                "market": "BTC-USD-PERP",
                                "side": "buy",
                                "size": "0.001",
                            }
                        ),
                    )
                ]
            )

        paused = session.run_turn(
            "open 0.001 BTC-USD-PERP long",
            model=FunctionModel(_omitted_price_model),
            deps=deps,
        )
        assert paused.exit_code == 0
        assert paused.status == "needs_price_selection"
        assert paused.data["bid"] is not None

        def _clarify_model(_messages, info: AgentInfo) -> ModelResponse:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name=info.output_tools[0].name,
                        args=json.dumps(
                            {
                                "category": "clarify",
                                "summary": "ambiguous",
                                "question": "Which market?",
                            }
                        ),
                    )
                ]
            )

        clar = session.run_turn(
            "buy some", model=FunctionModel(_clarify_model), deps=deps
        )
        assert clar.exit_code == 0
        assert clar.status == "clarify"
        assert clar.message == "Which market?"


def test_actor_read_tools_and_remaining_write_tools(tmp_path: Path) -> None:
    """pos-1 / fund-1 / gate-1: all spec read tools and remaining write tools execute."""
    import json
    from datetime import datetime, timezone

    import httpx
    from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
    from pydantic_ai.models.function import AgentInfo, FunctionModel

    from paradex.l1 import EthRpc
    from tests.paradex.fakes import FakeL1

    future_ms = int(datetime.now(timezone.utc).timestamp() * 1000) + 14 * 86_400_000
    option_symbol = "BTC-USD-50000-C"
    option_market = {
        "symbol": option_symbol,
        "asset_kind": "OPTION",
        "base_currency": "BTC",
        "quote_currency": "USD",
        "option_type": "CALL",
        "strike_price": "50000",
        "expiry_at": future_ms,
        "price_tick_size": "1",
        "order_size_increment": "0.01",
        "min_notional": "10",
    }
    option_summary = {
        "symbol": option_symbol,
        "mark_price": "1250",
        "bid": "1200",
        "ask": "1300",
        "greeks": {"delta": "0.45", "iv": "0.52"},
    }
    overrides = {
        ("GET", "markets"): (200, {"results": [option_market]}),
        ("GET", "markets/summary"): (200, {"results": [option_summary]}),
        ("GET", "funding/data"): (
            200,
            {"results": [{"market": "BTC-USD-PERP", "funding_rate": "0.0001"}]},
        ),
        ("GET", "fills"): (
            200,
            {"results": [{"id": "fill-1", "market": "BTC-USD-PERP", "size": "0.01"}]},
        ),
        ("GET", "funding/payments"): (
            200,
            {"results": [{"market": "BTC-USD-PERP", "payment": "0.12"}]},
        ),
        ("GET", "transfers"): (
            200,
            {
                "results": [
                    {
                        "kind": "DEPOSIT",
                        "status": "AVAILABLE",
                        "amount": "10",
                        "token": "USDC",
                    }
                ]
            },
        ),
    }

    rpc = FakeStarknetRpc(wallet_usdc_balance=10_000_000)
    with FakeServer(overrides=overrides, starknet_rpc=rpc) as server:
        agent = tools_mod.build_actor_agent(
            "test", include_recovery_sweep=True, plan_only=False
        )
        tool_names = set(agent._function_toolset.tools.keys())
        for required in (
            "get_markets",
            "get_summary",
            "get_bbo",
            "get_orderbook",
            "get_funding_data",
            "list_options",
            "get_option",
            "get_account_state",
            "get_fills",
            "get_account_funding",
            "get_deposit_status",
            "plan_cancel_order",
            "plan_cancel_all_orders",
            "execute_cancel_order",
            "execute_cancel_all_orders",
            "execute_modify_order",
            "launch_l1_deposit_page",
            "execute_l2_withdraw",
            "execute_l2_paraclear_sweep",
        ):
            assert required in tool_names, f"missing tool {required}"

        deps = _make_deps(
            tmp_path,
            server,
            plan_only=False,
            is_tty=True,
            include_recovery_sweep=True,
            prompt_fn=lambda _m: "y",
        )
        fake_l1 = FakeL1()
        deps.eth_rpc_factory = lambda url, timeout: EthRpc(
            url=url,
            timeout=timeout,
            http_client=httpx.Client(transport=fake_l1.transport),
        )
        served_html: list[str] = []
        deps.serve_page_fn = lambda html, **_kw: (
            served_html.append(html) or {"submitted": True}
        )

        # Invoke each read tool via FunctionModel so RunContext wiring is exercised.
        read_calls = [
            ("get_markets", {"kind": "OPTION", "base": "BTC"}),
            ("get_summary", {"market": option_symbol}),
            ("get_bbo", {"market": "BTC-USD-PERP"}),
            ("get_orderbook", {"market": "BTC-USD-PERP", "depth": 5}),
            ("get_funding_data", {"market": "BTC-USD-PERP", "limit": 5}),
            (
                "list_options",
                {"underlying": "BTC", "option_type": "C", "strike": "50000"},
            ),
            ("get_option", {"symbol": option_symbol}),
            ("get_account_state", {}),
            ("get_fills", {"market": "BTC-USD-PERP", "limit": 5}),
            ("get_account_funding", {"market": "BTC-USD-PERP", "limit": 5}),
            ("get_deposit_status", {"limit": 5}),
        ]
        idx = {"n": 0}
        returned_payloads: dict[str, dict] = {}

        def _read_model(messages, _info: AgentInfo) -> ModelResponse:
            for msg in messages:
                for part in getattr(msg, "parts", ()):
                    if getattr(part, "part_kind", None) == "tool-return":
                        returned_payloads[part.tool_name] = part.content
            if idx["n"] < len(read_calls):
                name, args = read_calls[idx["n"]]
                idx["n"] += 1
                return ModelResponse(
                    parts=[ToolCallPart(tool_name=name, args=json.dumps(args))]
                )
            return ModelResponse(parts=[TextPart("done")])

        agent_model = FunctionModel(_read_model)
        result = agent.run_sync("run reads", model=agent_model, deps=deps)
        assert result.output == "done"
        assert returned_payloads["get_markets"]["total"] == 1
        assert returned_payloads["get_summary"]["total"] == 1
        assert returned_payloads["get_bbo"]["bid"] == "43000"
        assert returned_payloads["get_orderbook"]["bids"]
        assert (
            returned_payloads["get_funding_data"]["results"][0]["funding_rate"]
            == "0.0001"
        )
        assert (
            returned_payloads["list_options"]["results"][0]["symbol"] == option_symbol
        )
        assert returned_payloads["get_option"]["summary"]["greeks"]["delta"] == "0.45"
        assert returned_payloads["get_account_state"]["balances"]
        assert returned_payloads["get_fills"]["results"][0]["id"] == "fill-1"
        assert (
            returned_payloads["get_account_funding"]["results"][0]["payment"] == "0.12"
        )
        assert returned_payloads["get_deposit_status"]["l2_wallet_usdc"] is not None

        # Exercise remaining write tools directly via gate-verified run_sync.
        from agents.paradex import gate as gate_mod

        def _run_approved_calls(calls: list[tuple[str, dict]]) -> None:
            step = {"i": 0}

            def _writer(_msgs, _info: AgentInfo) -> ModelResponse:
                if step["i"] < len(calls):
                    t_name, t_args = calls[step["i"]]
                    step["i"] += 1
                    return ModelResponse(
                        parts=[ToolCallPart(tool_name=t_name, args=json.dumps(t_args))]
                    )
                return ModelResponse(parts=[TextPart("ok")])

            res = agent.run_sync("writes", model=FunctionModel(_writer), deps=deps)
            while isinstance(res.output, gate_mod.DeferredToolRequests):
                approvals = gate_mod.resolve_deferred_approvals(
                    res.output, deps.gate, prompt_fn=deps.prompt_fn, is_tty=True
                )
                res = agent.run_sync(
                    None,
                    model=FunctionModel(_writer),
                    deps=deps,
                    message_history=res.all_messages(),
                    deferred_tool_results=approvals,
                )
            assert res.output == "ok"

        # Seed receipts through plan tools / helpers, then execute writes.
        from tests.paradex.fakes import FakeParadex, make_authed_l2

        # Invoke plan_cancel_order and plan_cancel_all_orders via the actor agent too.
        plan_step = {"i": 0}
        plan_calls = [
            ("plan_cancel_order", {"order_id": "ord-1"}),
            ("plan_cancel_all_orders", {"market": "BTC-USD-PERP"}),
        ]

        def _plan_model(_msgs, _info: AgentInfo) -> ModelResponse:
            if plan_step["i"] < len(plan_calls):
                t_name, t_args = plan_calls[plan_step["i"]]
                plan_step["i"] += 1
                return ModelResponse(
                    parts=[ToolCallPart(tool_name=t_name, args=json.dumps(t_args))]
                )
            return ModelResponse(parts=[TextPart("planned")])

        plan_res = agent.run_sync(
            "plan cancels", model=FunctionModel(_plan_model), deps=deps
        )
        assert plan_res.output == "planned"

        tools_mod.check_and_plan_l1_deposit(
            deps, amount="100", asset="usdc", l1_address=L1_ADDRESS
        )
        tools_mod.plan_l2_withdraw(deps, amount="5", l1_address=L1_ADDRESS)
        tools_mod.plan_l2_paraclear_sweep(deps, sweep_all=True)

        # Execute L1 deposit page, L2 withdraw, and recovery sweep against FakeServer.
        _run_approved_calls(
            [
                (
                    "launch_l1_deposit_page",
                    {"amount": "100", "asset": "usdc", "l1_address": L1_ADDRESS},
                ),
                ("execute_l2_withdraw", {"amount": "5", "l1_address": L1_ADDRESS}),
                ("execute_l2_paraclear_sweep", {"amount": None, "sweep_all": True}),
            ]
        )
        assert served_html

        # Execute cancel/cancel_all/modify via FakeParadex MockTransport (supports PUT/DELETE).
        fake_rest = FakeParadex(routes={("DELETE", "orders"): {}})
        orig_make_auth = deps.make_authenticated_client
        deps.make_authenticated_client = lambda target_env, cred, _timeout: (
            make_authed_l2(fake_rest, target_env, cred)
        )
        try:
            _run_approved_calls(
                [
                    ("execute_cancel_order", {"order_id": "ord-1", "client_id": None}),
                    ("execute_cancel_all_orders", {"market": "BTC-USD-PERP"}),
                ]
            )
            deps.gate.record(
                gate_mod.make_receipt(
                    "cancel_order",
                    "testnet",
                    {"order_id": None, "client_id": "cid-cancel"},
                    {},
                )
            )
            _run_approved_calls(
                [
                    (
                        "execute_cancel_order",
                        {"order_id": None, "client_id": "cid-cancel"},
                    )
                ]
            )
        finally:
            deps.make_authenticated_client = orig_make_auth

        # Modify order plan + execute uses FakeParadex (supports PUT /orders/<id>).
        mod_deps = _make_deps(
            tmp_path,
            server,
            plan_only=False,
            is_tty=True,
            prompt_fn=lambda _m: "y",
        )
        mod_deps.make_authenticated_client = lambda target_env, cred, _timeout: (
            make_authed_l2(fake_rest, target_env, cred)
        )
        mod_plan = tools_mod.plan_modify_order(
            mod_deps, order_id="ord-open-1", price="43500"
        )
        assert mod_plan["status"] == "planned"
        mod_params = mod_plan["params"]
        step_m = {"i": 0}

        def _mod_writer(_msgs, _info: AgentInfo) -> ModelResponse:
            if step_m["i"] == 0:
                step_m["i"] += 1
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name="execute_modify_order",
                            args=json.dumps(mod_params),
                        )
                    ]
                )
            return ModelResponse(parts=[TextPart("modified")])

        res_m = agent.run_sync("mod", model=FunctionModel(_mod_writer), deps=mod_deps)
        while isinstance(res_m.output, gate_mod.DeferredToolRequests):
            approvals = gate_mod.resolve_deferred_approvals(
                res_m.output,
                mod_deps.gate,
                prompt_fn=mod_deps.prompt_fn,
                is_tty=True,
            )
            res_m = agent.run_sync(
                None,
                model=FunctionModel(_mod_writer),
                deps=mod_deps,
                message_history=res_m.all_messages(),
                deferred_tool_results=approvals,
            )
        assert res_m.output == "modified"
        assert mod_deps.gate.executed[-1]["action"] == "modify_order"
