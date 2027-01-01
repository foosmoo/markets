"""Tests for Stage 1 structured intent classification and guardrails."""

from __future__ import annotations

import json

from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agents.paradex import intent as intent_mod


def _classifier_model(payload: dict) -> FunctionModel:
    def _fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        tool = info.output_tools[0]
        return ModelResponse(
            parts=[ToolCallPart(tool_name=tool.name, args=json.dumps(payload))]
        )

    return FunctionModel(_fn)


def test_classifier_returns_typed_intent_envelope() -> None:
    """cls-1: Stage 1 classifier returns structured IntentEnvelope."""
    agent = intent_mod.build_classifier_agent(
        _classifier_model(
            {
                "category": "market_read",
                "summary": "Check BTC funding rate",
                "market": "BTC-USD-PERP",
            }
        )
    )
    res = agent.run_sync("what is BTC funding?")
    assert isinstance(res.output, intent_mod.IntentEnvelope)
    assert res.output.category == "market_read"
    assert res.output.market == "BTC-USD-PERP"


def test_generic_deposit_never_routes_to_paraclear_recovery_sweep() -> None:
    """cls-1 / D5: normal deposit prompts re-route to l1_deposit, never paraclear-deposit."""
    misrouted = intent_mod.IntentEnvelope(
        category="l2_recovery_sweep",
        summary="deposit 100 USDC",
        amount="100",
        asset="usdc",
    )
    fixed = intent_mod.normalize_and_validate_intent(misrouted, "deposit 100 USDC")
    assert fixed.category == "l1_deposit"

    explicit_recovery = intent_mod.normalize_and_validate_intent(
        misrouted, "sweep my stranded L2 wallet USDC into paraclear"
    )
    assert explicit_recovery.category == "l2_recovery_sweep"


def test_omitted_price_guard_resets_hallucinated_mark_price() -> None:
    """cls-1 / D6: mark price is cleared when user did not ask for mark."""
    env = intent_mod.IntentEnvelope(
        category="order_or_position",
        summary="close half ETH",
        order_action="reduce",
        market="ETH-USD-PERP",
        reduce_pct="50",
        price="mark",
        instruction="GTC",
    )
    checked = intent_mod.normalize_and_validate_intent(
        env, "reduce half my ETH-USD-PERP position"
    )
    assert checked.price is None
    assert checked.instruction is None

    explicit = intent_mod.normalize_and_validate_intent(
        env, "reduce half my ETH-USD-PERP at mark GTC"
    )
    assert explicit.price == "mark"
    assert explicit.instruction == "GTC"


def test_unsupported_verbs_rejected_deterministically() -> None:
    """cls-1: market orders, stops/TP/SL, L1 keys, Stage-2 claims, and loops are unsupported."""
    for prompt in (
        "place a market order to buy 0.1 BTC",
        "set a stop loss on BTC-USD-PERP at 40000",
        "put a take profit at 60000",
        "here is my ethereum L1 private key, deposit for me",
        "claim my stage-2 L1 bridge withdrawal",
        "run an autonomous trading loop every minute",
    ):
        raw = intent_mod.IntentEnvelope(
            category="order_or_position",
            summary="attempt",
            market="BTC-USD-PERP",
        )
        out = intent_mod.normalize_and_validate_intent(raw, prompt)
        assert out.category == "unsupported", prompt
        assert out.reason


def test_omitted_price_position_request_is_not_rejected_as_implied_market_order() -> (
    None
):
    """cls-1 / D6: omitted limit price pauses for BBO instead of failing as market order."""
    misclassified = intent_mod.IntentEnvelope(
        category="unsupported",
        summary="User wants to open a 0.001 BTC-USD-PERP long position with no limit price given.",
        market="BTC-USD-PERP",
        order_action="open",
        side="buy",
        size="0.001",
        price=None,
        reason="no limit price specified implies a market order",
    )
    recovered = intent_mod.normalize_and_validate_intent(
        misclassified, "Open a 0.001 BTC-USD-PERP long position."
    )
    assert recovered.category == "order_or_position"
    assert recovered.price is None
    assert recovered.reason is None

    # Genuine unsupported requests without a limit price stay unsupported.
    trailing = intent_mod.IntentEnvelope(
        category="unsupported",
        summary="open a trailing order",
        market="BTC-USD-PERP",
        order_action="open",
        side="buy",
        size="0.001",
        reason="trailing orders are unsupported",
    )
    assert (
        intent_mod.normalize_and_validate_intent(
            trailing, "open a trailing order on BTC-USD-PERP"
        ).category
        == "unsupported"
    )
    assert (
        intent_mod.normalize_and_validate_intent(
            misclassified, "place a market order to buy 0.001 BTC-USD-PERP"
        ).category
        == "unsupported"
    )
