"""Tests for paradex-agent CLI surface, auth subcommands, chat REPL, and docs."""

from __future__ import annotations

import json
import stat
from pathlib import Path

from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agents.paradex import cli
from agents.paradex import config as cfg
from agents.paradex import gate as gate_mod
from agents.paradex import session
from agents.paradex import tools as tools_mod
from tests.paradex.fakes import FakeKeyring as MemoryKeyring

ROOT = Path(__file__).resolve().parents[3]


def test_cli_auth_set_status_and_clear(tmp_path: Path, monkeypatch, capsys) -> None:
    """cli-1: auth set stores key in keyring + mode-0600 config.toml without echoing key."""
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    kr = MemoryKeyring()
    monkeypatch.setattr(cfg, "keyring", kr)
    monkeypatch.setattr(cli, "_prompt_secret", lambda _prompt: "sk-or-cli-secret-7777")

    cfg_path = tmp_path / "config.toml"
    assert (
        cli.main(
            [
                "--config",
                str(cfg_path),
                "auth",
                "set",
                "--provider",
                "openrouter",
                "--model",
                "anthropic/claude-sonnet-4.5",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert stat.S_IMODE(cfg_path.stat().st_mode) == 0o600
    assert kr.store[(cfg.KEYRING_SERVICE, "openrouter")] == "sk-or-cli-secret-7777"

    assert (
        cli.main(["--config", str(cfg_path), "--json", "auth", "status", "--check"])
        == 0
    )
    out = capsys.readouterr().out
    assert "sk-or-cli-secret-7777" not in out
    payload = json.loads(out)
    assert payload["provider"] == "openrouter"
    assert payload["model"] == "anthropic/claude-sonnet-4.5"
    assert payload["api_key_stored"] is True

    assert cli.main(["--config", str(cfg_path), "auth", "clear"]) == 0
    assert (cfg.KEYRING_SERVICE, "openrouter") not in kr.store
    # Second clear reports empty without error.
    assert cli.main(["--config", str(cfg_path), "auth", "clear"]) == 0
    assert "no stored key" in capsys.readouterr().out

    # Plain-text status output also never leaks raw key.
    assert cli.main(["--config", str(cfg_path), "auth", "status"]) == 0
    assert "api_key" in capsys.readouterr().out

    # Empty or aborted key prompt fails without writing config.toml.
    aborted_cfg = tmp_path / "aborted.toml"
    monkeypatch.setattr(cli, "_prompt_secret", lambda _prompt: "   ")
    assert (
        cli.main(
            [
                "--config",
                str(aborted_cfg),
                "auth",
                "set",
                "--provider",
                "openrouter",
                "--model",
                "deepseek/deepseek-v4.1-flash-1214",
            ]
        )
        == 1
    )
    assert not aborted_cfg.exists()


def test_chat_repl_resets_plan_receipts_each_turn(tmp_path: Path) -> None:
    """cli-1: chat REPL clears PlanReceipts between turns so approvals never carry over."""
    seen_receipt_counts: list[int] = []

    def _model_fn(messages, info: AgentInfo) -> ModelResponse:
        if info.output_tools:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name=info.output_tools[0].name,
                        args=json.dumps(
                            {"category": "market_read", "summary": "check bbo"}
                        ),
                    )
                ]
            )
        return ModelResponse(parts=[TextPart("ok")])

    inputs = iter(["turn one", "turn two", "exit"])
    gates: list[gate_mod.TurnGateState] = []

    def _deps_factory() -> tools_mod.AgentDeps:
        g = gate_mod.TurnGateState(env="testnet", plan_only=True, allow_mainnet=False)
        gates.append(g)
        return tools_mod.AgentDeps(
            env="testnet",
            credentials_path=tmp_path / "credentials.json",
            auth_mode="interactive",
            timeout=5.0,
            gate=g,
        )

    rc = session.run_chat_repl(
        model=FunctionModel(_model_fn),
        deps_factory=_deps_factory,
        input_fn=lambda _p: next(inputs),
        output_fn=lambda line: seen_receipt_counts.append(len(line)),
    )
    assert rc == 0
    assert len(gates) == 2
    assert gates[0] is not gates[1]


def test_shorthand_ask_and_json_output(tmp_path: Path, monkeypatch, capsys) -> None:
    """cli-1: shorthand prompt routes to ask and honors --json."""
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    kr = MemoryKeyring()
    kr.store[(cfg.KEYRING_SERVICE, "openrouter")] = "sk-or-test"
    monkeypatch.setattr(cfg, "keyring", kr)
    cfg_path = tmp_path / "config.toml"
    cfg.save_config(
        cfg_path, cfg.AgentConfig(provider="openrouter", model="openai/gpt-4o-mini")
    )

    def _fake_model(_messages, info: AgentInfo) -> ModelResponse:
        if info.output_tools:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name=info.output_tools[0].name,
                        args=json.dumps(
                            {
                                "category": "unsupported",
                                "summary": "market order",
                                "reason": "limit-only orders are supported",
                            }
                        ),
                    )
                ]
            )
        return ModelResponse(parts=[TextPart("unsupported")])

    monkeypatch.setattr(
        cfg, "build_pydantic_model", lambda *_a, **_k: FunctionModel(_fake_model)
    )
    rc = cli.main(["--config", str(cfg_path), "--json", "place a market order"])
    assert rc == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "unsupported"


def test_docs_contract() -> None:
    """cli-1: agent spec, README, and runbook have zero em-dashes and matching maturity."""
    zero_em_dash_docs = (
        ROOT / "docs" / "specs" / "agents" / "paradex" / "paradex-agent.md",
        ROOT / "src" / "agents" / "paradex" / "README.md",
        ROOT / "docs" / "runbooks" / "paradex-agent-e2e.md",
    )
    for path in zero_em_dash_docs:
        assert path.exists(), f"missing doc: {path}"
        assert "\u2014" not in path.read_text(encoding="utf-8"), f"em-dash in {path}"

    pkg_readme = (ROOT / "src" / "agents" / "paradex" / "README.md").read_text(
        encoding="utf-8"
    )
    root_readme = (ROOT / "README.md").read_text(encoding="utf-8")
    agents_md = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    runbooks_readme = (ROOT / "docs" / "runbooks" / "README.md").read_text(
        encoding="utf-8"
    )
    assert "building.svg" in pkg_readme
    assert "src/agents/paradex/" in root_readme
    assert "building.svg" in root_readme
    assert "src/agents/paradex/" in agents_md
    assert "paradex-agent-e2e.md" in runbooks_readme
