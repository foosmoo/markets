"""Tests for Stage 3 deterministic confirmation gate and deferred approvals."""

from __future__ import annotations

import pytest
from pydantic_ai import DeferredToolRequests, ToolDenied
from pydantic_ai.messages import ToolCallPart

from agents.paradex import gate as gate_mod
from agents.paradex import tools as tools_mod


def _fake_requests(tool_name: str, args: dict) -> DeferredToolRequests:
    return DeferredToolRequests(
        approvals=[ToolCallPart(tool_name=tool_name, args=args, tool_call_id="call-1")],
        validated_args={"call-1": args},
    )


def test_all_write_tools_require_deferred_approval() -> None:
    """gate-1: every mutating tool declares requires_approval=True."""
    agent = tools_mod.build_actor_agent(
        "test", include_recovery_sweep=True, plan_only=False
    )
    toolset = agent._function_toolset.tools
    for tool_name in gate_mod.WRITE_TOOL_ACTIONS:
        assert tool_name in toolset, f"missing write tool {tool_name}"
        assert toolset[tool_name].requires_approval is True, tool_name


def test_gate_blocks_plan_only_mainnet_missing_receipt_and_param_tamper() -> None:
    """gate-1: deterministic checks block unsafe writes before prompting or executing."""
    params = {
        "market": "BTC-USD-PERP",
        "side": "buy",
        "size": "0.01",
        "price": "43000",
        "instruction": "POST_ONLY",
        "reduce_only": False,
        "client_id": "cid-1",
    }

    # --plan-only blocks all writes.
    g_plan = gate_mod.TurnGateState(env="testnet", plan_only=True, allow_mainnet=False)
    g_plan.record(gate_mod.make_receipt("limit_order", "testnet", params, {}))
    with pytest.raises(gate_mod.GateError, match="plan-only"):
        g_plan.verify("limit_order", params)

    # mainnet without --allow-mainnet blocks before execution.
    g_main = gate_mod.TurnGateState(env="mainnet", plan_only=False, allow_mainnet=False)
    g_main.record(gate_mod.make_receipt("limit_order", "mainnet", params, {}))
    with pytest.raises(gate_mod.GateError, match="--allow-mainnet"):
        g_main.verify("limit_order", params)

    # Missing PlanReceipt blocks.
    g_empty = gate_mod.TurnGateState(
        env="testnet", plan_only=False, allow_mainnet=False
    )
    with pytest.raises(gate_mod.GateError, match="PlanReceipt"):
        g_empty.verify("limit_order", params)

    # Blocked PlanReceipt blocks.
    g_blocked = gate_mod.TurnGateState(
        env="testnet", plan_only=False, allow_mainnet=False
    )
    g_blocked.record(
        gate_mod.make_receipt(
            "limit_order", "testnet", params, {}, blocked="insufficient collateral"
        )
    )
    with pytest.raises(gate_mod.GateError, match="insufficient collateral"):
        g_blocked.verify("limit_order", params)

    # Tampered parameter fails verification.
    g_tamper = gate_mod.TurnGateState(
        env="testnet", plan_only=False, allow_mainnet=False
    )
    g_tamper.record(gate_mod.make_receipt("limit_order", "testnet", params, {}))
    tampered = {**params, "size": "999"}
    with pytest.raises(gate_mod.GateError, match="mismatch"):
        g_tamper.verify("limit_order", tampered)


def test_resolve_deferred_approvals_tty_yes_no_and_non_tty() -> None:
    """gate-1: ToolDenied on decline or non-TTY; True only on explicit y with receipt."""
    params = {
        "market": "BTC-USD-PERP",
        "side": "buy",
        "size": "0.01",
        "price": "43000",
        "instruction": "POST_ONLY",
        "reduce_only": False,
        "client_id": "cid-1",
    }
    receipt = gate_mod.make_receipt(
        "limit_order", "testnet", params, {"notional": "430"}
    )

    gate = gate_mod.TurnGateState(env="testnet", plan_only=False, allow_mainnet=False)
    gate.record(receipt)
    req = _fake_requests("execute_limit_order", params)

    denied_nontty = gate_mod.resolve_deferred_approvals(req, gate, is_tty=False)
    assert isinstance(denied_nontty.approvals["call-1"], ToolDenied)

    denied_no = gate_mod.resolve_deferred_approvals(
        req, gate, is_tty=True, prompt_fn=lambda _m: "n"
    )
    assert isinstance(denied_no.approvals["call-1"], ToolDenied)

    approved = gate_mod.resolve_deferred_approvals(
        req, gate, is_tty=True, prompt_fn=lambda _m: "y"
    )
    assert approved.approvals["call-1"] is True


def test_gate_extra_keys_reset_warnings_and_unknown_tool() -> None:
    """gate-1: extra keys, warnings, unknown write tools, and args_as_dict fallback work."""
    params = {"market": "BTC-USD-PERP"}
    receipt = gate_mod.make_receipt(
        "cancel_all_orders",
        "testnet",
        params,
        {"count": 1},
        warnings=("cancels resting orders",),
    )
    gate = gate_mod.TurnGateState(env="testnet", plan_only=False, allow_mainnet=False)
    gate.record(receipt)

    with pytest.raises(gate_mod.GateError, match="unexpected parameter mismatch"):
        gate.verify("cancel_all_orders", {**params, "extra": "surprise"})

    seen_prompts: list[str] = []
    # validated_args omitted -> falls back to call.args_as_dict().
    fallback_req = DeferredToolRequests(
        approvals=[
            ToolCallPart(
                tool_name="execute_cancel_all_orders",
                args=params,
                tool_call_id="call-fb",
            ),
            ToolCallPart(
                tool_name="execute_unknown_tool",
                args={},
                tool_call_id="call-unk",
            ),
        ],
        validated_args={},
    )
    res = gate_mod.resolve_deferred_approvals(
        fallback_req,
        gate,
        is_tty=True,
        prompt_fn=lambda msg: seen_prompts.append(msg) or "y",
    )
    assert res.approvals["call-fb"] is True
    assert "warning: cancels resting orders" in seen_prompts[0]
    assert isinstance(res.approvals["call-unk"], ToolDenied)

    gate.reset()
    assert gate.receipts == []
    assert gate.executed == []
    denied_no_receipt = gate_mod.resolve_deferred_approvals(
        DeferredToolRequests(
            approvals=[
                ToolCallPart(
                    tool_name="execute_cancel_all_orders",
                    args=params,
                    tool_call_id="call-miss",
                )
            ],
            validated_args={"call-miss": params},
        ),
        gate,
        is_tty=True,
        prompt_fn=lambda _m: "y",
    )
    assert isinstance(denied_no_receipt.approvals["call-miss"], ToolDenied)
