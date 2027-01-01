"""Stage 1 structured intent classification and deterministic normalization."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent

IntentCategory = Literal[
    "market_read",
    "account_read",
    "order_or_position",
    "l1_deposit",
    "l2_withdraw",
    "l2_recovery_sweep",
    "clarify",
    "unsupported",
]

OrderAction = Literal[
    "open",
    "add",
    "reduce",
    "close",
    "modify",
    "cancel",
    "cancel_all",
]

_RECOVERY_KEYWORDS = (
    "stranded",
    "sweep",
    "paraclear-deposit",
    "l2 wallet",
    "outside paraclear",
    "recovery",
    "recover",
    "stuck available",
)

_UNSUPPORTED_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\bmarket\s+order\b|\bat\s+market\b", re.IGNORECASE),
        "Market orders are unsupported; Paradex CLI supports limit orders only (POST_ONLY, GTC, IOC).",
    ),
    (
        re.compile(
            r"\bstop[\s-]?loss\b|\bstop\s+order\b|\btake[\s-]?profit\b|\btp/sl\b",
            re.IGNORECASE,
        ),
        "Stop and TP/SL orders are unsupported in v1.",
    ),
    (
        re.compile(
            r"\b(l1|ethereum)\s+private\s+key\b|\bseed\s+phrase\b", re.IGNORECASE
        ),
        "This agent never accepts Ethereum L1 private keys; L1 deposits use the key-free local signing page.",
    ),
    (
        re.compile(
            r"\bstage[\s-]?2\b.*\bclaim\b|\bclaim\b.*\bl1\b.*\bwithdraw", re.IGNORECASE
        ),
        "Stage-2 Ethereum L1 withdrawal claiming is unsupported (tracked in issue #84); complete claims in app.paradex.trade.",
    ),
    (
        re.compile(
            r"\bautonomous\b.*\bloop\b|\btrading\s+bot\b|\bevery\s+minute\b",
            re.IGNORECASE,
        ),
        "Autonomous background trading loops are out of scope.",
    ),
)

_INSTRUCTION_WORDS = ("post_only", "post-only", "post only", "ioc", "gtc")

_IMPLIED_MARKET_REASON_HINTS = (
    "no limit price",
    "without a limit price",
    "omitted limit price",
    "missing limit price",
    "implies a market",
    "implied market",
    "market entry",
)

CLASSIFIER_INSTRUCTIONS = """
Classify the user's Paradex request into a single IntentEnvelope.
Rules:
- Normal deposit prompts ("deposit 100 USDC", "bridge USDC from L1") MUST use category "l1_deposit".
- Use "l2_recovery_sweep" ONLY when the user explicitly asks to sweep/recover stranded L2 wallet USDC into Paraclear.
- An open, add, reduce, or close request that omits a limit price is NOT a market order: classify it as "order_or_position" with price=null and instruction=null so the next stage can fetch live BBO and ask the user for a limit price.
- Do NOT invent a limit price or set price="mark" unless the user explicitly specified a price or the word "mark".
- Do NOT invent an instruction (GTC/POST_ONLY/IOC) unless the user explicitly specified one.
- Reject explicit market-order requests ("market order", "at market"), stop/TP/SL orders, L1 private keys, Stage-2 L1 claims, and background loops as "unsupported".
- Use "clarify" when a request is genuinely ambiguous (for example, missing market symbol).
""".strip()


class IntentEnvelope(BaseModel):
    """Typed output of Stage 1 classification."""

    category: IntentCategory
    summary: str = Field(
        description="Short plain-language summary of the user request."
    )
    market: str | None = None
    order_action: OrderAction | None = None
    side: Literal["buy", "sell"] | None = None
    size: str | None = None
    notional_usd: str | None = None
    reduce_pct: str | None = None
    price: str | None = None
    instruction: Literal["GTC", "POST_ONLY", "IOC"] | None = None
    order_id: str | None = None
    client_id: str | None = None
    reduce_only: bool = False
    margin_mode: Literal["auto", "cross", "portfolio"] | None = None
    amount: str | None = None
    asset: Literal["auto", "usdc", "eth"] | None = None
    l1_address: str | None = None
    sweep_all: bool = False
    question: str | None = None
    reason: str | None = None


def normalize_and_validate_intent(
    intent: IntentEnvelope, prompt: str
) -> IntentEnvelope:
    """Apply deterministic safety guards on top of the LLM-classified intent."""
    lowered = (prompt or "").lower()

    for pattern, reason in _UNSUPPORTED_PATTERNS:
        if pattern.search(prompt or ""):
            return intent.model_copy(
                update={"category": "unsupported", "reason": reason}
            )

    updated = intent
    if (
        updated.category == "unsupported"
        and updated.order_action in ("open", "add", "reduce", "close")
        and updated.market
        and not updated.price
    ):
        hint_text = f"{updated.reason or ''} {updated.summary or ''}".lower()
        if any(hint in hint_text for hint in _IMPLIED_MARKET_REASON_HINTS):
            updated = updated.model_copy(
                update={"category": "order_or_position", "reason": None}
            )

    # Footgun prevention (D5): never route generic deposit prompts to paraclear-deposit.
    if updated.category == "l2_recovery_sweep" and not any(
        keyword in lowered for keyword in _RECOVERY_KEYWORDS
    ):
        updated = updated.model_copy(update={"category": "l1_deposit"})

    # Omitted-price honesty (D6): never accept hallucinated mark price or GTC default.
    if updated.category == "order_or_position" and updated.order_action in (
        "open",
        "add",
        "reduce",
        "close",
    ):
        updates: dict[str, Any] = {}
        if (
            updated.price
            and updated.price.strip().lower() == "mark"
            and "mark" not in lowered
        ):
            updates["price"] = None
        if updated.instruction and not any(
            word in lowered for word in _INSTRUCTION_WORDS
        ):
            updates["instruction"] = None
        if updates:
            updated = updated.model_copy(update=updates)

    return updated


def build_classifier_agent(model: Any) -> Agent[None, IntentEnvelope]:
    """Build the Stage 1 PydanticAI structured-output classifier agent."""
    return Agent(
        model,
        output_type=IntentEnvelope,
        instructions=CLASSIFIER_INSTRUCTIONS,
    )


__all__ = [
    "CLASSIFIER_INSTRUCTIONS",
    "IntentCategory",
    "IntentEnvelope",
    "OrderAction",
    "build_classifier_agent",
    "normalize_and_validate_intent",
]
