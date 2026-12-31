"""The make targets are executable logic, so run them, don't just read them.

`make -n` prints the command a target would run without touching the network or
the CLI. The Paradex targets are owned by the package in
``src/paradex/Makefile``; the root Makefile aggregates them. These
assertions keep that cheatsheet honest.
"""

from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
PROJECT = HERE / "src" / "paradex"


def make_echo(target: str, *, project: Path = PROJECT, **variables: str) -> str:
    command = ["make", "-C", str(project), "-n", target]
    command.extend(f"{name}={value}" for name, value in variables.items())
    result = subprocess.run(
        command, cwd=HERE, capture_output=True, text=True, check=True
    )
    return result.stdout + result.stderr


def make_default(project: Path = PROJECT) -> str:
    """`make` with no target prints the default one."""
    result = subprocess.run(
        ["make", "-C", str(project), "-n"],
        cwd=HERE,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout + result.stderr


def test_make_order_plan_echoes_the_command():
    """The project Makefile echoes the CLI invocation with its arguments."""
    printed = make_echo("order-plan", MARKET="BTC-USD-PERP", SIDE="buy", SIZE="0.01")

    assert "order plan" in printed
    assert "--market BTC-USD-PERP" in printed
    assert "--side buy" in printed
    assert "--size 0.01" in printed

    notional_printed = make_echo(
        "order-plan", MARKET="BTC-USD-PERP", SIDE="buy", NOTIONAL="250", PRICE="mark"
    )
    assert "--notional 250" in notional_printed
    assert "--size" not in notional_printed

    margin_plan = make_echo(
        "order-plan",
        MARKET="BTC-USD-PERP",
        SIDE="buy",
        SIZE="0.01",
        MARGIN_MODE="portfolio",
    )
    assert "--margin-mode portfolio" in margin_plan

    margin_modify = make_echo(
        "order-modify",
        ORDER_ID="ord-1",
        PRICE="49000",
        DRY_RUN="1",
        MARGIN_MODE="cross",
    )
    assert "--dry-run" in margin_modify
    assert "--margin-mode cross" in margin_modify


def test_make_order_place_passes_allow_mainnet():
    with_flag = make_echo(
        "order-place", MARKET="BTC-USD-PERP", SIDE="buy", SIZE="0.01", ALLOW_MAINNET="1"
    )
    without = make_echo("order-place", MARKET="BTC-USD-PERP", SIDE="buy", SIZE="0.01")

    assert "--allow-mainnet" in with_flag
    assert "--allow-mainnet" not in without


def test_make_order_wrappers_all_exist():
    printed = make_echo("help-commands")

    for target in (
        "order-plan",
        "order-place",
        "order-show",
        "order-cancel",
        "order-cancel-all",
        "order-modify",
    ):
        assert target in printed


def test_make_subkey_wrappers_echo_commands_and_guard_flags():
    printed = make_echo("help-commands")
    for target in (
        "subkeys",
        "subkey-show",
        "subkey-create",
        "subkey-rename",
        "subkey-cidrs",
        "subkey-revoke",
        "subkey-use",
    ):
        assert target in printed

    assert "auth subkey list --with-revoked" in make_echo("subkeys", WITH_REVOKED="1")
    assert "auth keys" in make_echo("auth-keys")
    assert "auth keys --kind jwt --with-revoked" in make_echo(
        "auth-keys", KIND="jwt", WITH_REVOKED="1"
    )
    assert "auth-keys" in printed

    with_guard = make_echo(
        "subkey-create",
        NAME="testnet-cli",
        CIDR="203.0.113.0/24",
        NO_USE="1",
        PRESERVE_SIGNER="1",
        ALLOW_MAINNET="1",
    )
    assert (
        'auth subkey create --name "testnet-cli" --cidr 203.0.113.0/24 --no-use --preserve-signer --allow-mainnet'
        in with_guard
    )
    assert "--scrub-main" not in with_guard
    without_guard = make_echo("subkey-create", NAME="testnet-cli")
    assert "--allow-mainnet" not in without_guard
    assert "--use" not in without_guard
    assert "--scrub-main" not in without_guard

    assert "auth subkey cidrs 0xabc --clear" in make_echo(
        "subkey-cidrs", PUBKEY="0xabc", CLEAR="1"
    )
    assert "auth subkey use --main" in make_echo("subkey-use", MAIN="1")
    assert "auth subkey use --public-key 0xabc" in make_echo(
        "subkey-use", PUBKEY="0xabc"
    )
    assert "deposit check --asset eth" in make_echo("deposit-check", ASSET="eth")


def test_make_funding_data_wrapper():
    """fd-4: funding-data Make target echoes the CLI invocation and flags."""
    printed = make_echo("funding-data", MARKET="BTC-USD-PERP", DAYS="3", LIMIT="25")
    assert "funding-data BTC-USD-PERP" in printed
    assert "--days 3" in printed
    assert "--limit 25" in printed
    assert "funding-data" in make_echo("help-commands")


def test_make_trades_wrapper():
    """tr-4: trades Make target echoes the CLI invocation and flags."""
    printed = make_echo("trades", MARKET="BTC-USD-PERP", DAYS="2", LIMIT="25")
    assert "trades BTC-USD-PERP" in printed
    assert "--days 2" in printed
    assert "--limit 25" in printed
    assert "trades" in make_echo("help-commands")


def test_make_fund_move_wrappers():
    """cli-1: all 6 L2 fund-move Make targets exist and pass flags cleanly."""
    help_text = make_echo("help-commands")
    for target in (
        "withdraw-plan",
        "withdraw-submit",
        "transfer-plan",
        "transfer-submit",
        "paraclear-deposit-plan",
        "paraclear-deposit-submit",
    ):
        assert target in help_text

    l1 = "0x0f2598f9ba9a44a5782ca23b6b15a2535c9cb218"
    l2 = "0x0222222222222222222222222222222222222222222222222222222222222222"

    w_plan = make_echo("withdraw-plan", L1=l1, AMOUNT="5")
    assert f"withdraw plan --l1-address {l1} --amount 5" in w_plan
    assert "--allow-mainnet" not in w_plan

    w_sub_no = make_echo("withdraw-submit", L1=l1, AMOUNT="5")
    assert f"withdraw submit --l1-address {l1} --amount 5" in w_sub_no
    assert "--allow-mainnet" not in w_sub_no

    w_sub_yes = make_echo("withdraw-submit", L1=l1, AMOUNT="5", ALLOW_MAINNET="1")
    assert "--allow-mainnet" in w_sub_yes

    t_plan = make_echo("transfer-plan", TO=l2, AMOUNT="10")
    assert f"transfer plan --to {l2} --amount 10" in t_plan

    t_sub = make_echo("transfer-submit", TO=l2, AMOUNT="10", ALLOW_MAINNET="1")
    assert f"transfer submit --to {l2} --amount 10 --allow-mainnet" in t_sub

    d_plan = make_echo("paraclear-deposit-plan", AMOUNT="25")
    assert "paraclear-deposit plan --amount 25" in d_plan

    d_sub = make_echo("paraclear-deposit-submit", AMOUNT="25", ALLOW_MAINNET="1")
    assert "paraclear-deposit submit --amount 25 --allow-mainnet" in d_sub

    d_plan_all = make_echo("paraclear-deposit-plan", ALL="1")
    assert "paraclear-deposit plan --all" in d_plan_all
    assert "--amount" not in d_plan_all

    d_sub_all = make_echo("paraclear-deposit-submit", ALL="1", ALLOW_MAINNET="1")
    assert "paraclear-deposit submit --all --allow-mainnet" in d_sub_all
    assert "--amount" not in d_sub_all

    for target in ("paraclear-deposit-plan", "paraclear-deposit-submit"):
        missing = subprocess.run(
            ["make", "-C", str(PROJECT), "-n", target],
            cwd=HERE,
            capture_output=True,
            text=True,
        )
        assert missing.returncode != 0
        both = subprocess.run(
            ["make", "-C", str(PROJECT), "-n", target, "AMOUNT=10", "ALL=1"],
            cwd=HERE,
            capture_output=True,
            text=True,
        )
        assert both.returncode != 0


def test_root_aggregates_the_project_targets():
    """The root Makefile delegates rather than including the project file."""
    printed = make_echo("test", project=HERE)

    assert "for project in paradex " in printed
    assert "make -C src/$project test" in printed

    run_paradex = make_echo("run-paradex", project=HERE)
    assert "src/paradex run" in run_paradex

    old_run = subprocess.run(
        ["make", "-C", str(HERE), "-n", "run"],
        cwd=HERE,
        capture_output=True,
        text=True,
    )
    assert old_run.returncode != 0
    assert "No rule to make target" in old_run.stderr


def test_default_target_is_help():
    """No arguments should show the map, not run the suite."""
    printed = make_default()

    assert "Paradex package targets" in printed
    assert "Build and engineering" in printed
    assert "test" in printed and "order-plan" in printed


def test_paradex_runbook_make_commands_dry_run_cleanly():
    """runbook-1: every make wrapper documented in paradex-e2e.md must work."""
    runbook = (HERE / "docs" / "runbooks" / "paradex-e2e.md").read_text(
        encoding="utf-8"
    )
    commands: list[list[str]] = []
    in_bash = False
    for raw in runbook.splitlines():
        stripped = raw.strip()
        if stripped.startswith("```bash"):
            in_bash = True
            continue
        if in_bash and stripped.startswith("```"):
            in_bash = False
            continue
        if in_bash and stripped.startswith("make -C src/paradex"):
            tokens = shlex.split(stripped, comments=True)
            if tokens:
                commands.append(tokens)

    assert len(commands) >= 10
    for tokens in commands:
        result = subprocess.run(
            ["make", "-n", *tokens[1:]],
            cwd=HERE,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, (
            f"runbook command {' '.join(tokens)!r} failed: {result.stderr}"
        )
