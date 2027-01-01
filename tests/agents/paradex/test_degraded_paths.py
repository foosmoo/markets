"""Tests for degraded LLM, keyring, and Paradex service failure paths."""

from __future__ import annotations

from pathlib import Path

from pydantic_ai.models.function import FunctionModel

from agents.paradex import cli
from agents.paradex import config as cfg
from agents.paradex import gate as gate_mod
from agents.paradex import session
from agents.paradex import tools as tools_mod
from tests.paradex.fakes import UnavailableKeyring


def test_llm_errors_exit_nonzero_and_redact_api_key(tmp_path: Path) -> None:
    """deg-1: LLM 401/429/timeout failures surface loudly without silent model fallback."""
    secret = "sk-or-secret-value-4444"

    def _fail_401(_messages, _info):
        raise RuntimeError(f"401 Unauthorized for {secret}")

    deps = tools_mod.AgentDeps(
        env="testnet",
        credentials_path=tmp_path / "credentials.json",
        auth_mode="interactive",
        timeout=5.0,
        gate=gate_mod.TurnGateState(env="testnet", plan_only=True, allow_mainnet=False),
        secrets=(secret,),
    )
    res = session.run_turn(
        "what is BTC funding?",
        model=FunctionModel(_fail_401),
        deps=deps,
    )
    assert res.exit_code == 1
    assert res.status == "error"
    assert secret not in res.message
    assert "[REDACTED]" in res.message


def test_cli_unavailable_keyring_exits_nonzero(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """deg-1: unavailable OS keyring fails loudly in CLI without plaintext fallback."""
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    monkeypatch.setattr(cfg, "keyring", UnavailableKeyring())
    cfg_path = tmp_path / "config.toml"
    cfg.save_config(
        cfg_path, cfg.AgentConfig(provider="openrouter", model="openai/gpt-4o-mini")
    )
    rc = cli.main(["--config", str(cfg_path), "ask", "what is BTC funding?"])
    assert rc == 1
    err = capsys.readouterr().err.lower()
    assert "keyring" in err


def test_actor_execution_error_and_bbo_failure_are_loud_and_redacted(
    tmp_path: Path,
) -> None:
    """deg-1: actor exceptions and BBO failures during omitted-price pause fail loudly."""
    import json

    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import AgentInfo

    secret = "sk-or-exec-secret-8888"

    def _omitted_price(_messages, info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name=info.output_tools[0].name,
                    args=json.dumps(
                        {
                            "category": "order_or_position",
                            "summary": "open BTC long",
                            "order_action": "open",
                            "market": "BTC-USD-PERP",
                            "side": "buy",
                            "size": "0.01",
                        }
                    ),
                )
            ]
        )

    def _boom_client(_env: str, _timeout: float):
        raise RuntimeError(f"paradex down {secret}")

    deps = tools_mod.AgentDeps(
        env="testnet",
        credentials_path=tmp_path / "credentials.json",
        auth_mode="interactive",
        timeout=5.0,
        gate=gate_mod.TurnGateState(env="testnet", plan_only=True, allow_mainnet=False),
        secrets=(secret,),
        make_public_client=_boom_client,
    )
    bbo_err = session.run_turn(
        "open 0.01 BTC-USD-PERP long",
        model=FunctionModel(_omitted_price),
        deps=deps,
    )
    assert bbo_err.exit_code == 1
    assert bbo_err.status == "error"
    assert secret not in bbo_err.message
    assert "[REDACTED]" in bbo_err.message

    def _market_read_then_boom(_messages, info: AgentInfo) -> ModelResponse:
        if info.output_tools:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name=info.output_tools[0].name,
                        args=json.dumps({"category": "market_read", "summary": "bbo"}),
                    )
                ]
            )
        raise RuntimeError(f"actor failed {secret}")

    actor_err = session.run_turn(
        "show bbo",
        model=FunctionModel(_market_read_then_boom),
        deps=deps,
    )
    assert actor_err.exit_code == 1
    assert actor_err.status == "error"
    assert secret not in actor_err.message
    assert "[REDACTED]" in actor_err.message
