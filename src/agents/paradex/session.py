"""Three-stage session runner and multi-turn chat REPL for paradex-agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic_ai import DeferredToolRequests

from agents.paradex.config import redact_secrets
from agents.paradex.gate import resolve_deferred_approvals
from agents.paradex.intent import (
    IntentEnvelope,
    build_classifier_agent,
    normalize_and_validate_intent,
)
from agents.paradex.tools import (
    AgentDeps,
    build_actor_agent,
    quote_for_price_selection,
)


@dataclass
class AgentTurnResult:
    """Structured outcome of a single agent turn."""

    status: str
    message: str
    intent: IntentEnvelope | None = None
    data: dict[str, Any] = field(default_factory=dict)
    exit_code: int = 0
    executed: list[dict[str, Any]] = field(default_factory=list)
    receipts: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "message": self.message,
            "intent": self.intent.model_dump() if self.intent else None,
            "data": self.data,
            "exit_code": self.exit_code,
            "executed": self.executed,
            "receipts": self.receipts,
        }


def _receipts_snapshot(deps: AgentDeps) -> list[dict[str, Any]]:
    return [
        {
            "receipt_id": r.receipt_id,
            "action": r.action,
            "env": r.env,
            "params": r.params,
            "blocked": r.blocked,
            "warnings": list(r.warnings),
        }
        for r in deps.gate.receipts
    ]


def run_turn(
    prompt: str,
    *,
    model: Any,
    deps: AgentDeps,
    message_history: list[Any] | None = None,
    classifier_agent: Any | None = None,
    actor_agent: Any | None = None,
) -> AgentTurnResult:
    """Execute Stage 1 classify, Stage 2 read/plan, and Stage 3 gated execute."""
    try:
        classifier = classifier_agent or build_classifier_agent(model)
        classified = classifier.run_sync(prompt, message_history=message_history)
        intent = normalize_and_validate_intent(classified.output, prompt)
    except Exception as exc:  # noqa: BLE001 - surface LLM/schema failures loudly
        msg = redact_secrets(f"classification failed: {exc}", deps.secrets)
        return AgentTurnResult(status="error", message=msg, exit_code=1)

    if intent.category == "unsupported":
        reason = intent.reason or f"unsupported request: {intent.summary}"
        return AgentTurnResult(
            status="unsupported",
            message=reason,
            intent=intent,
            exit_code=1,
        )

    if intent.category == "clarify":
        question = intent.question or f"Please clarify: {intent.summary}"
        return AgentTurnResult(
            status="clarify",
            message=question,
            intent=intent,
            exit_code=0,
        )

    # Option 2 (D6): non-interactive omitted-price trade requests pause with live BBO.
    if (
        intent.category == "order_or_position"
        and intent.order_action in ("open", "add", "reduce", "close")
        and intent.market
        and not intent.price
        and (not deps.is_tty or deps.prompt_fn is None or deps.gate.plan_only)
    ):
        try:
            quote = quote_for_price_selection(
                deps,
                market=intent.market,
                side=intent.side,
                order_action=intent.order_action,
            )
        except Exception as exc:  # noqa: BLE001
            msg = redact_secrets(f"failed to fetch BBO quote: {exc}", deps.secrets)
            return AgentTurnResult(
                status="error", message=msg, intent=intent, exit_code=1
            )
        return AgentTurnResult(
            status="needs_price_selection",
            message=quote["message"],
            intent=intent,
            data=quote,
            exit_code=0,
        )

    include_recovery = bool(
        deps.include_recovery_sweep or intent.category == "l2_recovery_sweep"
    )
    actor = actor_agent or build_actor_agent(
        model,
        include_recovery_sweep=include_recovery,
        plan_only=deps.gate.plan_only,
    )

    try:
        result = actor.run_sync(prompt, deps=deps, message_history=message_history)
        while isinstance(result.output, DeferredToolRequests):
            approvals = resolve_deferred_approvals(
                result.output,
                deps.gate,
                prompt_fn=deps.prompt_fn,
                is_tty=deps.is_tty,
            )
            result = actor.run_sync(
                None,
                deps=deps,
                message_history=result.all_messages(),
                deferred_tool_results=approvals,
            )
        text = redact_secrets(str(result.output), deps.secrets)
    except Exception as exc:  # noqa: BLE001 - surface LLM/tool failures loudly
        msg = redact_secrets(f"agent execution failed: {exc}", deps.secrets)
        return AgentTurnResult(
            status="error",
            message=msg,
            intent=intent,
            exit_code=1,
            executed=list(deps.gate.executed),
            receipts=_receipts_snapshot(deps),
        )

    last_data: dict[str, Any] = {}
    if deps.gate.executed:
        last_exec = deps.gate.executed[-1].get("result")
        if isinstance(last_exec, dict):
            last_data = last_exec
    elif deps.gate.receipts:
        last_data = deps.gate.receipts[-1].preview

    return AgentTurnResult(
        status="ok",
        message=text,
        intent=intent,
        data=last_data,
        exit_code=0,
        executed=list(deps.gate.executed),
        receipts=_receipts_snapshot(deps),
    )


def run_chat_repl(
    *,
    model: Any,
    deps_factory: Callable[[], AgentDeps],
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
) -> int:
    """Interactive multi-turn REPL with a fresh TurnGateState on every turn."""
    while True:
        try:
            raw = input_fn("paradex-agent> ")
        except EOFError, KeyboardInterrupt:
            return 0
        prompt = raw.strip()
        if not prompt:
            continue
        if prompt.lower() in ("exit", "quit", ":q"):
            return 0
        deps = deps_factory()
        res = run_turn(prompt, model=model, deps=deps)
        output_fn(res.message)


__all__ = [
    "AgentTurnResult",
    "run_chat_repl",
    "run_turn",
]
