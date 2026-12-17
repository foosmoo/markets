"""Tests for stateless interactive (token_usage=interactive) vs pro auth and routing."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

import httpx
import pytest

from paradex_cli import cli
from paradex_cli import credentials as creds
from paradex_cli.credentials import Credential
from tests.paradex_cli.fakes import THROWAWAY_L2_ADDRESS, THROWAWAY_L2_KEY


def test_stateless_auth_mode_precedence_and_strict_errors(
    tmp_path, monkeypatch, capsys
):
    """mode-1..2: interactive default, precedence, untouched credentials.json, strict errors."""
    path = tmp_path / "credentials.json"
    monkeypatch.delenv("PARADEX_AUTH_MODE", raising=False)

    assert cli.resolve_auth_mode() == "interactive"
    assert not path.exists()

    # Saved credentials.json keeps its exact minimal v3 shape with no auth_mode on disk.
    creds.save_credential(path, "testnet", Credential("0x1", "0x2"))
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["environments"]["testnet"] == {"l2_address": "0x1"}
    assert creds.load_credential(path, "testnet").auth_mode == "interactive"

    # Precedence: CLI flag > PARADEX_AUTH_MODE > "interactive".
    monkeypatch.setenv("PARADEX_AUTH_MODE", "pro")
    assert cli.resolve_auth_mode() == "pro"
    assert cli.resolve_auth_mode(interactive=True) == "interactive"
    assert cli.resolve_auth_mode(pro=True) == "pro"
    monkeypatch.delenv("PARADEX_AUTH_MODE")

    # Conflicting flags fail cleanly whether on same parser or split across subcommand.
    with pytest.raises(SystemExit):
        cli.main(["--interactive", "--pro", "system"])
    capsys.readouterr()

    assert cli.main(["--interactive", "system", "--pro"]) == 1
    assert "not both" in capsys.readouterr().err

    # Invalid PARADEX_AUTH_MODE exits non-zero before touching credentials or network.
    monkeypatch.setenv("PARADEX_AUTH_MODE", "bogus")
    assert cli.main(["--env", "testnet", "--credentials", str(path), "system"]) == 1
    assert "auth mode" in capsys.readouterr().err.lower()


def test_interactive_vs_pro_auth_handshake_for_main_and_subkey(
    sdk, run, monkeypatch, capsys
):
    """auth-1..2: main & subkey handshakes send token_usage=interactive unless pro is active."""
    monkeypatch.delenv("PARADEX_AUTH_MODE", raising=False)

    assert run("--json", "auth", "status", "--check") == 0
    status_int = json.loads(capsys.readouterr().out)
    assert status_int["token_usage"] == "interactive"

    handshakes = [r for r in sdk.paradex.requests if r.path.startswith("auth/")]
    assert handshakes and handshakes[-1].params == {"token_usage": "interactive"}

    assert run("auth", "status", "--check") == 0
    human_int = capsys.readouterr().out
    assert "token_usage:    interactive" in human_int
    assert "token_usage interactive" in human_int

    # Explicit --pro clears token_usage on /auth and reports pro.
    assert run("--pro", "--json", "auth", "status", "--check") == 0
    status_pro = json.loads(capsys.readouterr().out)
    assert status_pro["token_usage"] == "pro"
    handshakes = [r for r in sdk.paradex.requests if r.path.startswith("auth/")]
    assert handshakes[-1].params == {}

    # PARADEX_AUTH_MODE=pro also switches to pro without touching credentials.json.
    monkeypatch.setenv("PARADEX_AUTH_MODE", "pro")
    assert run("--json", "auth", "status", "--check") == 0
    assert json.loads(capsys.readouterr().out)["token_usage"] == "pro"
    monkeypatch.delenv("PARADEX_AUTH_MODE")

    # Active subkey also uses token_usage=interactive via ParadexSubkey.
    creds.save_subkey_credential(
        sdk.credentials,
        "testnet",
        public_key="0xabc",
        private_key=THROWAWAY_L2_KEY,
        activate=True,
        l2_address=THROWAWAY_L2_ADDRESS,
    )
    assert run("account") == 0
    capsys.readouterr()
    handshakes = [r for r in sdk.paradex.requests if r.path.startswith("auth/")]
    assert handshakes[-1].params == {"token_usage": "interactive"}


def test_interactive_vs_pro_bbo_orderbook_and_order_previews(
    sdk, run, monkeypatch, capsys
):
    """bbo-1 & auth-2: interactive hits /interactive quotes; --pro hits standard quotes."""
    monkeypatch.delenv("PARADEX_AUTH_MODE", raising=False)
    sdk.paradex.routes[("GET", "bbo/BTC-USD-PERP/interactive")] = {
        "market": "BTC-USD-PERP",
        "bid": "48262.5",
        "bid_size": "0.5",
        "ask": "48747.6",
        "ask_size": "0.25",
    }
    sdk.paradex.routes[("GET", "bbo/BTC-USD-PERP")] = {
        "market": "BTC-USD-PERP",
        "bid": "1000",
        "bid_size": "0.01",
        "ask": "60487.9",
        "ask_size": "0.01",
    }
    sdk.paradex.routes[("GET", "orderbook/BTC-USD-PERP/interactive")] = {
        "market": "BTC-USD-PERP",
        "bids": [["48262.5", "0.5"]],
        "asks": [["48747.6", "0.25"]],
    }
    sdk.paradex.routes[("GET", "orderbook/BTC-USD-PERP")] = {
        "market": "BTC-USD-PERP",
        "bids": [["1000", "0.01"]],
        "asks": [["60487.9", "0.01"]],
    }

    assert run("bbo", "BTC-USD-PERP") == 0
    assert "48,262.5000" in capsys.readouterr().out
    assert "bbo/BTC-USD-PERP/interactive" in sdk.paradex.paths()

    # --pro accepted after the subcommand as well as globally.
    assert run("bbo", "BTC-USD-PERP", "--pro") == 0
    assert "60,487.9000" in capsys.readouterr().out
    assert "bbo/BTC-USD-PERP" in sdk.paradex.paths()

    assert run("orderbook", "BTC-USD-PERP", "--depth", "5") == 0
    assert "48,747.6000" in capsys.readouterr().out
    assert run("orderbook", "BTC-USD-PERP", "--depth", "5", "--pro") == 0
    assert "60,487.9000" in capsys.readouterr().out

    # Order plan, place, and modify preview interactive BBO + token_usage=interactive.
    assert (
        run(
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "48200",
        )
        == 0
    )
    plan_human = capsys.readouterr().out
    assert "48262.5 / 48747.6" in plan_human
    assert "token usage    interactive" in plan_human

    assert (
        run(
            "--json",
            "order",
            "place",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "48200",
            "--pro",
        )
        == 0
    )
    place_pro = json.loads(capsys.readouterr().out)
    assert place_pro["token_usage"] == "pro"
    assert place_pro["bbo"]["ask"] == "60487.9"

    assert (
        run(
            "--json",
            "order",
            "modify",
            "ord-open",
            "--price",
            "48250",
            "--dry-run",
        )
        == 0
    )
    mod_int = json.loads(capsys.readouterr().out)
    assert mod_int["token_usage"] == "interactive"
    assert mod_int["bbo"]["ask"] == "48747.6"


def test_interactive_degraded_paths_never_silently_fall_back_to_pro(
    sdk, run, monkeypatch, capsys
):
    """deg-1: failed /interactive reads never substitute standard Pro quotes."""
    monkeypatch.delenv("PARADEX_AUTH_MODE", raising=False)
    sdk.paradex.overrides[("GET", "orderbook/BTC-USD-PERP/interactive")] = (
        httpx.Response(
            503, json={"error": "DOWN", "message": "book down", "data": None}
        )
    )
    assert run("orderbook", "BTC-USD-PERP") == 1
    out = capsys.readouterr()
    assert "48,000" not in out.out
    assert "error" in out.err.lower()

    sdk.paradex.overrides[("GET", "bbo/BTC-USD-PERP/interactive")] = httpx.ReadTimeout(
        "interactive bbo timed out"
    )
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
        )
        == 0
    )
    planned = json.loads(capsys.readouterr().out)
    assert planned["bbo_status"] == "unavailable"
    assert planned["bbo"] is None
    assert "timed out" in planned["bbo_error"]


def test_interactive_docs_and_makefile_contract():
    """doc-1: Makefile PRO=1 / INTERACTIVE=1 dry-runs and docs satisfy contract."""
    root = Path(__file__).resolve().parents[2]
    project = root / "src" / "paradex_cli"

    def make_dry(target: str, **vars_map: str) -> str:
        cmd = ["make", "-C", str(project), "-n", target]
        cmd.extend(f"{k}={v}" for k, v in vars_map.items())
        res = subprocess.run(cmd, cwd=root, capture_output=True, text=True, check=True)
        return res.stdout + res.stderr

    assert "--pro bbo BTC-USD-PERP" in make_dry("bbo", MARKET="BTC-USD-PERP", PRO="1")
    assert "--interactive order plan" in make_dry(
        "order-plan",
        MARKET="BTC-USD-PERP",
        SIDE="buy",
        NOTIONAL="100",
        PRICE="mark",
        INTERACTIVE="1",
    )

    paradex_readme = (root / "src" / "paradex_cli" / "README.md").read_text(
        encoding="utf-8"
    )
    runbook = (root / "docs" / "runbooks" / "paradex-e2e.md").read_text(
        encoding="utf-8"
    )
    spec = (
        root / "docs" / "specs" / "paradex_cli" / "paradex-cli-interactive-auth.md"
    ).read_text(encoding="utf-8")

    assert "\u2014" not in paradex_readme
    assert "\u2014" not in runbook
    assert "\u2014" not in spec
    for token in ("--interactive", "--pro", "PARADEX_AUTH_MODE", "token_usage"):
        assert token in paradex_readme, token
