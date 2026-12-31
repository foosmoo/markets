"""Offline tests for guarded L2 fund moves (withdraw, transfer, paraclear-deposit)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from starknet_py.hash.selector import get_selector_from_name

from paradex import cli
from paradex import credentials as creds
from paradex.credentials import Credential
from tests.paradex.fakes import (
    ACCOUNT_RAW,
    L1_ADDRESS,
    RAW_CONFIG,
    THROWAWAY_L2_ADDRESS,
    THROWAWAY_L2_KEY,
    FakeServer,
    FakeStarknetRpc,
    UnavailableKeyring,
)

ROOT = Path(__file__).resolve().parents[2]
OTHER_L2 = "0x0222222222222222222222222222222222222222222222222222222222222222"
OTHER_L1 = "0x1111111111111111111111111111111111111111"


def _store_main(
    tmp_path: Path,
    *,
    env: str = "testnet",
    l2_address: str = THROWAWAY_L2_ADDRESS,
    l2_private_key: str = THROWAWAY_L2_KEY,
    l1_address: str | None = L1_ADDRESS,
) -> Path:
    path = tmp_path / "credentials.json"
    creds.save_credential(
        path,
        env,
        Credential(
            l2_address=l2_address,
            l2_private_key=l2_private_key,
            l1_address=l1_address,
        ),
    )
    return path


def _config_with_server(
    server: FakeServer, *, eth_first: bool = False, drop_usdc: bool = False
) -> dict:
    cfg = copy.deepcopy(RAW_CONFIG)
    cfg["starknet_fullnode_rpc_url"] = f"{server.url}/rpc"
    cfg["starknet_fullnode_rpc_base_url"] = server.url
    usdc = cfg["bridged_tokens"][0]
    eth = {
        "name": "Ether",
        "symbol": "ETH",
        "decimals": 18,
        "l1_token_address": "0x0000000000000000000000000000000000000000",
        "l1_bridge_address": "0x1212121212121212121212121212121212121212",
        "l2_token_address": "0x0343434343434343434343434343434343434343434343434343434343434343",
        "l2_bridge_address": "0x0565656565656565656565656565656565656565656565656565656565656565",
    }
    if drop_usdc:
        cfg["bridged_tokens"] = [eth]
    elif eth_first:
        cfg["bridged_tokens"] = [eth, usdc]
    return cfg


def _patch_rest_to_server(monkeypatch: pytest.MonkeyPatch, server: FakeServer) -> None:
    """Point paradex_py API base URL at the loopback FakeServer for in-process CLI runs."""
    from paradex_py.api.api_client import ParadexApiClient

    original = ParadexApiClient.__init__

    def patched(self, env, *args, **kwargs):
        kwargs.setdefault("api_base_url", server.url.rstrip("/") + "/v1")
        return original(self, env, *args, **kwargs)

    monkeypatch.setattr(ParadexApiClient, "__init__", patched)


def _fast_poll(monkeypatch: pytest.MonkeyPatch) -> None:
    from paradex import funds

    async def _no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(funds, "_async_sleep", _no_sleep)


def _call_selectors(rpc: FakeStarknetRpc) -> list[int]:
    return [selector for _, selector, _ in rpc.contract_calls]


def test_fund_submit_commands_enforce_mainnet_write_guard(
    tmp_path, monkeypatch, capsys
):
    """guard-1: submit commands refuse mainnet without --allow-mainnet before keyring or network."""
    path = _store_main(tmp_path, env="mainnet")
    monkeypatch.setattr(creds, "keyring", UnavailableKeyring())

    for args in (
        ("withdraw", "submit", "--l1-address", L1_ADDRESS, "--amount", "10"),
        ("transfer", "submit", "--to", OTHER_L2, "--amount", "10"),
        ("paraclear-deposit", "submit", "--amount", "10"),
    ):
        rc = cli.main(["--env", "mainnet", "--credentials", str(path), *args])
        assert rc == 1
        err = capsys.readouterr().err
        assert "--allow-mainnet" in err

    # Mainnet plan commands do not require --allow-mainnet (they fail on keyring, not guard).
    for args in (
        ("withdraw", "plan", "--l1-address", L1_ADDRESS, "--amount", "10"),
        ("transfer", "plan", "--to", OTHER_L2, "--amount", "10"),
        ("paraclear-deposit", "plan", "--amount", "10"),
    ):
        rc = cli.main(["--env", "mainnet", "--credentials", str(path), *args])
        assert rc == 1
        err = capsys.readouterr().err
        assert "--allow-mainnet" not in err
        assert "keyring" in err.lower()


def test_fund_commands_reject_subkey_only_or_scrubbed_main_signer(
    tmp_path, monkeypatch, fake_keyring, capsys
):
    """cred-1: all 6 commands reject scrubbed main signer, key_type none, and subkey-resolved main key."""
    path = _store_main(tmp_path)
    creds.save_subkey_credential(
        path,
        "testnet",
        public_key="0xabc1",
        private_key="0x777",
        activate=True,
        scrub_main=True,
    )

    commands = (
        ("withdraw", "plan", "--l1-address", L1_ADDRESS, "--amount", "5"),
        ("withdraw", "submit", "--l1-address", L1_ADDRESS, "--amount", "5"),
        ("transfer", "plan", "--to", OTHER_L2, "--amount", "5"),
        ("transfer", "submit", "--to", OTHER_L2, "--amount", "5"),
        ("paraclear-deposit", "plan", "--amount", "5"),
        ("paraclear-deposit", "submit", "--amount", "5"),
    )

    # State (a): active subkey with main signer scrubbed.
    for args in commands:
        rc = cli.main(["--env", "testnet", "--credentials", str(path), *args])
        assert rc == 1
        err = capsys.readouterr().err
        assert "main" in err.lower()
        assert "auth set" in err
        assert "0x777" not in err

    # State (b): key_type none after auth clear signer --force.
    path_none = tmp_path / "none_creds.json"
    creds.save_credential(
        path_none, "testnet", Credential(THROWAWAY_L2_ADDRESS, THROWAWAY_L2_KEY)
    )
    creds.clear_main_signer(path_none, "testnet", force=True)
    for args in commands:
        rc = cli.main(["--env", "testnet", "--credentials", str(path_none), *args])
        assert rc == 1
        err = capsys.readouterr().err
        assert "main" in err.lower()
        assert "auth set" in err
        assert THROWAWAY_L2_KEY not in err

    # State (c): stored main key resolves via /onboarding as a subkey (different address).
    path_sub = _store_main(tmp_path / "sub_res")
    overrides = {("GET", "onboarding"): (200, {"address": OTHER_L2, "exists": True})}
    with FakeServer(overrides=overrides) as server:
        _patch_rest_to_server(monkeypatch, server)
        for args in commands:
            rc = cli.main(["--env", "testnet", "--credentials", str(path_sub), *args])
            assert rc == 1
            err = capsys.readouterr().err
            assert "subkey" in err.lower()
            assert "auth set" in err
            assert THROWAWAY_L2_KEY not in err
        assert server.starknet_rpc.calls == []


def test_auth_set_same_account_preserves_active_subkey_for_clear_signer(
    sdk, run, fake_keyring, capsys
):
    """cred-2: re-importing main signer for the same account preserves active subkey."""
    # Create and activate subkey, scrubbing the main signer by default.
    assert run("--json", "auth", "subkey", "create", "--name", "trader") == 0
    created = json.loads(capsys.readouterr().out)
    sub_pub = created["public_key"]

    main_account = f"testnet:{hex(int(THROWAWAY_L2_ADDRESS, 16))}"
    assert fake_keyring.get_password("markets.paradex", main_account) is None
    assert creds.load_credential(sdk.credentials, "testnet").is_subkey is True

    # Re-import main signer for the same l2_address with --check.
    assert (
        run(
            "--json",
            "auth",
            "set",
            "--address",
            THROWAWAY_L2_ADDRESS,
            "--private-key",
            THROWAWAY_L2_KEY,
            "--check",
        )
        == 0
    )
    set_out = json.loads(capsys.readouterr().out)
    assert set_out["key_type"] == "main"
    assert set_out["verified"] is True
    assert (
        fake_keyring.get_password("markets.paradex", main_account) == THROWAWAY_L2_KEY
    )

    # Daily trading stays on the active subkey while main signer is loaded for fund moves.
    active = creds.load_credential(sdk.credentials, "testnet")
    assert active.is_subkey is True
    assert active.subkey_public_key == sub_pub
    main = creds.load_main_credential(sdk.credentials, "testnet")
    assert main.is_subkey is False
    assert main.l2_private_key == THROWAWAY_L2_KEY

    # auth clear signer succeeds directly without calling auth subkey use.
    assert run("--json", "auth", "clear", "signer") == 0
    cleared = json.loads(capsys.readouterr().out)
    assert cleared["cleared"] is True
    assert fake_keyring.get_password("markets.paradex", main_account) is None
    assert (
        creds.load_credential(sdk.credentials, "testnet").subkey_public_key == sub_pub
    )

    # Changing to a different l2_address drops the previous account's active subkey.
    assert (
        run(
            "--json",
            "auth",
            "set",
            "--address",
            OTHER_L2,
            "--private-key",
            "0x9999",
        )
        == 0
    )
    capsys.readouterr()
    assert creds.load_credential(sdk.credentials, "testnet").is_subkey is False

    # --force replaces the document and drops any active subkey metadata.
    creds.save_subkey_credential(
        sdk.credentials,
        "testnet",
        public_key="0xbeef",
        private_key="0x555",
        activate=True,
    )
    assert (
        run(
            "--json",
            "auth",
            "set",
            "--address",
            OTHER_L2,
            "--private-key",
            "0x8888",
            "--force",
        )
        == 0
    )
    capsys.readouterr()
    assert creds.load_credential(sdk.credentials, "testnet").is_subkey is False


def test_usdc_resolution_ignores_bridged_tokens_order_and_validates_precision(
    tmp_path, monkeypatch, capsys
):
    """token-1: resolves USDC by symbol, scales 6/8 decimals exactly, rejects invalid amounts."""
    from paradex import funds

    eth_first_cfg = SimpleNamespace(
        paraclear_decimals=8,
        bridged_tokens=[
            SimpleNamespace(
                symbol="ETH",
                decimals=18,
                l2_token_address="0x1",
                l2_bridge_address="0x2",
                l1_token_address="0x3",
            ),
            SimpleNamespace(
                symbol="USDC",
                decimals=6,
                l2_token_address="0x4",
                l2_bridge_address="0x5",
                l1_token_address="0x6",
            ),
        ],
    )
    usdc = funds.resolve_usdc_token(eth_first_cfg)
    assert usdc.symbol == "USDC"
    assert usdc.l2_token_address == "0x4"

    parsed = funds.parse_usdc_amount(
        "12.345678", token_decimals=6, paraclear_decimals=8
    )
    assert parsed.token_units == 12_345_678
    assert parsed.paraclear_units == 1_234_567_800
    assert parsed.amount == "12.345678"

    for bad in ("0", "-5", "NaN", "Infinity", "-Infinity", "abc", "", "1.1234567"):
        with pytest.raises(funds.FundError):
            funds.parse_usdc_amount(bad, token_decimals=6, paraclear_decimals=8)

    # CLI rejects bad amounts before hitting Starknet RPC, and uses USDC even when ETH is index 0.
    path = _store_main(tmp_path)
    rpc = FakeStarknetRpc()
    with FakeServer(starknet_rpc=rpc) as server:
        _patch_rest_to_server(monkeypatch, server)
        server.overrides[("GET", "system/config")] = (
            200,
            _config_with_server(server, eth_first=True),
        )
        for bad in ("0", "-1", "NaN", "1.1234567"):
            rc = cli.main(
                [
                    "--env",
                    "testnet",
                    "--credentials",
                    str(path),
                    "transfer",
                    "plan",
                    "--to",
                    OTHER_L2,
                    "--amount",
                    bad,
                ]
            )
            assert rc == 1
            capsys.readouterr()
        assert rpc.calls == []

        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "transfer",
                "plan",
                "--to",
                OTHER_L2,
                "--amount",
                "12.345678",
            ]
        )
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["token_units"] == 12_345_678
        assert payload["paraclear_units"] == 1_234_567_800
        assert (
            payload["usdc_l2_address"]
            == RAW_CONFIG["bridged_tokens"][0]["l2_token_address"]
        )


@pytest.mark.parametrize("family", ["cairo0", "cairo1", "cairo1_multiowner"])
def test_account_detection_supports_cairo0_and_cairo1_and_rejects_guardian_or_evm(
    tmp_path, monkeypatch, capsys, family
):
    """acct-1: supports Cairo 0, Cairo 1 v0.4.0, and v0.5.0; rejects guardians and EIP-191."""
    path = _store_main(tmp_path)
    rpc = FakeStarknetRpc(
        account_family=family,
        account_use_proxy=(family == "cairo0"),
        proxy_method_not_allowed=(family != "cairo0"),
    )
    with FakeServer(starknet_rpc=rpc) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "transfer",
                "plan",
                "--to",
                OTHER_L2,
                "--amount",
                "5",
            ]
        )
        assert rc == 0, capsys.readouterr().err
        payload = json.loads(capsys.readouterr().out)
        assert payload["account_kind"] == family

    # Reject non-zero guardian on Cairo 0/1.
    rpc_guard = FakeStarknetRpc(account_family=family, guardian=0x123)
    with FakeServer(starknet_rpc=rpc_guard) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "transfer",
                "plan",
                "--to",
                OTHER_L2,
                "--amount",
                "5",
            ]
        )
        assert rc == 1
        assert "guardian" in capsys.readouterr().err.lower()

    # Reject guardian_backup on single-owner accounts and guardian_guids on v0.5.0.
    if family == "cairo1_multiowner":
        rpc_extra = FakeStarknetRpc(account_family=family, guardian_guids=[0x99])
    else:
        rpc_extra = FakeStarknetRpc(account_family=family, guardian_backup=0x456)
    with FakeServer(starknet_rpc=rpc_extra) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "transfer",
                "plan",
                "--to",
                OTHER_L2,
                "--amount",
                "5",
            ]
        )
        assert rc == 1
        assert "guardian" in capsys.readouterr().err.lower()

    # Reject EVM EIP-191 owner type on Cairo 1 contracts.
    if family != "cairo0":
        rpc_evm = FakeStarknetRpc(account_family=family, owner_type_variant=3)
        with FakeServer(starknet_rpc=rpc_evm) as server:
            _patch_rest_to_server(monkeypatch, server)
            rc = cli.main(
                [
                    "--env",
                    "testnet",
                    "--credentials",
                    str(path),
                    "transfer",
                    "plan",
                    "--to",
                    OTHER_L2,
                    "--amount",
                    "5",
                ]
            )
            assert rc == 1
            err = capsys.readouterr().err.lower()
            assert "eip191" in err or "evm" in err


def test_withdraw_plan_builds_v1_and_v2_bridge_calls_and_warns_on_l1_mismatch(
    tmp_path, monkeypatch, capsys
):
    """plan-1: withdraw plan validates --l1-address, warns on mismatch, and handles bridge v1/v2."""
    path = _store_main(tmp_path, l1_address=L1_ADDRESS)

    # Missing explicit --l1-address fails argparse.
    parser = cli.build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["withdraw", "plan", "--amount", "10"])

    # Malformed and zero L1 addresses fail cleanly.
    for bad_l1 in ("0x1234", "not-an-address", "0x" + "0" * 40):
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "withdraw",
                "plan",
                "--l1-address",
                bad_l1,
                "--amount",
                "10",
            ]
        )
        assert rc == 1
        capsys.readouterr()

    # Bridge v2 builds initiate_token_withdraw and warns on L1 mismatch.
    rpc_v2 = FakeStarknetRpc(bridge_version=2)
    with FakeServer(starknet_rpc=rpc_v2) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "withdraw",
                "plan",
                "--l1-address",
                OTHER_L1,
                "--amount",
                "10.5",
            ]
        )
        assert rc == 0, capsys.readouterr().err
        payload = json.loads(capsys.readouterr().out)
        assert payload["bridge_version"] == 2
        assert payload["bridge_entrypoint"] == "initiate_token_withdraw"
        assert payload["submitted"] is False
        assert payload["blocked"] is None
        assert any(
            "mismatch" in w.lower() or "differs" in w.lower()
            for w in payload["warnings"]
        )
        assert len(rpc_v2.estimate_fee_requests) == 1
        assert rpc_v2.invoke_requests == []
        calldata_v2 = [
            int(x, 16)
            for x in rpc_v2.estimate_fee_requests[0]["request"][0]["calldata"]
        ]
        assert get_selector_from_name("withdraw") in calldata_v2
        assert get_selector_from_name("initiate_token_withdraw") in calldata_v2
        assert get_selector_from_name("initiate_withdraw") not in calldata_v2

    # Bridge v1 builds initiate_withdraw and human output renders cleanly.
    rpc_v1 = FakeStarknetRpc(bridge_version=1)
    with FakeServer(starknet_rpc=rpc_v1) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "withdraw",
                "plan",
                "--l1-address",
                L1_ADDRESS,
                "--amount",
                "10",
            ]
        )
        assert rc == 0, capsys.readouterr().err
        human = capsys.readouterr().out
        assert "initiate_withdraw" in human
        assert "plan only" in human
        calldata_v1 = [
            int(x, 16)
            for x in rpc_v1.estimate_fee_requests[0]["request"][0]["calldata"]
        ]
        assert get_selector_from_name("initiate_withdraw") in calldata_v1


def test_transfer_plan_and_paraclear_deposit_plan_validate_and_estimate(
    tmp_path, monkeypatch, capsys
):
    """plan-2: transfer validates --to; paraclear-deposit supports Cairo 1 and Cairo 0 ERC-20."""
    path = _store_main(tmp_path)

    # Self-transfer, zero, and malformed L2 addresses are rejected before RPC calls.
    for bad_to in (
        THROWAWAY_L2_ADDRESS,
        THROWAWAY_L2_ADDRESS.upper().replace("0X", "0x"),
        "0x0",
        "not-hex",
    ):
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "transfer",
                "plan",
                "--to",
                bad_to,
                "--amount",
                "5",
            ]
        )
        assert rc == 1
        capsys.readouterr()

    rpc = FakeStarknetRpc(usdc_cairo0=False)
    with FakeServer(starknet_rpc=rpc) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "transfer",
                "plan",
                "--to",
                OTHER_L2,
                "--amount",
                "25",
            ]
        )
        assert rc == 0, capsys.readouterr().err
        t_out = json.loads(capsys.readouterr().out)
        assert t_out["operation"] == "transfer"
        assert t_out["submitted"] is False
        t_calldata = [
            int(x, 16) for x in rpc.estimate_fee_requests[-1]["request"][0]["calldata"]
        ]
        assert get_selector_from_name("transfer") in t_calldata

        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "paraclear-deposit",
                "plan",
                "--amount",
                "15",
            ]
        )
        assert rc == 0, capsys.readouterr().err
        d_out = json.loads(capsys.readouterr().out)
        assert d_out["operation"] == "paraclear-deposit"
        assert d_out["allowance_entrypoint"] == "increase_allowance"
        d_calldata = [
            int(x, 16) for x in rpc.estimate_fee_requests[-1]["request"][0]["calldata"]
        ]
        assert get_selector_from_name("increase_allowance") in d_calldata
        assert get_selector_from_name("deposit") in d_calldata
        assert rpc.invoke_requests == []

    # Cairo 0 ERC-20 uses balanceOf + increaseAllowance.
    rpc_c0 = FakeStarknetRpc(usdc_cairo0=True)
    with FakeServer(starknet_rpc=rpc_c0) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "paraclear-deposit",
                "plan",
                "--amount",
                "15",
            ]
        )
        assert rc == 0, capsys.readouterr().err
        d0_out = json.loads(capsys.readouterr().out)
        assert d0_out["allowance_entrypoint"] == "increaseAllowance"
        assert get_selector_from_name("balanceOf") in _call_selectors(rpc_c0)
        d0_calldata = [
            int(x, 16)
            for x in rpc_c0.estimate_fee_requests[-1]["request"][0]["calldata"]
        ]
        assert get_selector_from_name("increaseAllowance") in d0_calldata


def test_fund_commands_block_on_insufficient_balance_or_free_collateral(
    tmp_path, monkeypatch, capsys
):
    """plan-3: shortfalls block plan and submit without preparing or sending an invoke tx."""
    path = _store_main(tmp_path)

    # Paraclear balance lower than amount (withdraw & transfer).
    rpc_low_pc = FakeStarknetRpc(paraclear_balance=5 * 10**8)
    with FakeServer(starknet_rpc=rpc_low_pc) as server:
        _patch_rest_to_server(monkeypatch, server)
        for cmd in (
            ("withdraw", "plan", "--l1-address", L1_ADDRESS, "--amount", "10"),
            ("withdraw", "submit", "--l1-address", L1_ADDRESS, "--amount", "10"),
            ("transfer", "plan", "--to", OTHER_L2, "--amount", "10"),
            ("transfer", "submit", "--to", OTHER_L2, "--amount", "10"),
        ):
            rc = cli.main(["--env", "testnet", "--credentials", str(path), *cmd])
            assert rc == 1
            out = capsys.readouterr()
            assert (
                "shortfall" in (out.out + out.err).lower()
                or "insufficient" in (out.out + out.err).lower()
            )
        assert rpc_low_pc.estimate_fee_requests == []
        assert rpc_low_pc.invoke_requests == []

    # Paraclear balance sufficient, but API free_collateral too low.
    low_fc = dict(ACCOUNT_RAW)
    low_fc["free_collateral"] = "2.5"
    rpc_low_fc = FakeStarknetRpc(paraclear_balance=100 * 10**8)
    with FakeServer(
        overrides={("GET", "account"): (200, low_fc)}, starknet_rpc=rpc_low_fc
    ) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "withdraw",
                "plan",
                "--l1-address",
                L1_ADDRESS,
                "--amount",
                "10",
            ]
        )
        assert rc == 1
        assert "free collateral" in capsys.readouterr().out.lower()
        assert rpc_low_fc.estimate_fee_requests == []

    # L2 wallet ERC-20 USDC balance too low for paraclear-deposit.
    rpc_low_erc20 = FakeStarknetRpc(wallet_usdc_balance=3 * 10**6)
    with FakeServer(starknet_rpc=rpc_low_erc20) as server:
        _patch_rest_to_server(monkeypatch, server)
        for verb in ("plan", "submit"):
            rc = cli.main(
                [
                    "--env",
                    "testnet",
                    "--credentials",
                    str(path),
                    "paraclear-deposit",
                    verb,
                    "--amount",
                    "10",
                ]
            )
            assert rc == 1
            out = capsys.readouterr()
            assert "insufficient" in (out.out + out.err).lower()
        assert rpc_low_erc20.estimate_fee_requests == []
        assert rpc_low_erc20.invoke_requests == []


def test_fund_submit_signs_polls_tx_status_and_handles_revert(
    tmp_path, monkeypatch, capsys
):
    """submit-1: signs InvokeV3, retries -32603 lag, prints reminders on SUCCEEDED, fails on REVERTED."""
    _fast_poll(monkeypatch)
    path = _store_main(tmp_path)

    # Withdraw submit retries transient -32603 and RECEIVED, prints both reminders.
    rpc_w = FakeStarknetRpc(
        tx_hash="0x777111",
        status_queue=[
            {"error": {"code": -32603, "message": "Internal error"}},
            {"result": {"finality_status": "RECEIVED"}},
            {
                "result": {
                    "finality_status": "ACCEPTED_ON_L2",
                    "execution_status": "SUCCEEDED",
                }
            },
        ],
    )
    with FakeServer(starknet_rpc=rpc_w) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "withdraw",
                "submit",
                "--l1-address",
                L1_ADDRESS,
                "--amount",
                "5",
            ]
        )
        assert rc == 0, capsys.readouterr().err
        out = capsys.readouterr().out
        assert "0x777111" in out
        assert "auth clear signer" in out
        assert "app.paradex.trade" in out
        assert len(rpc_w.invoke_requests) == 1
        assert rpc_w.invoke_requests[0]["invoke_transaction"]["signature"]
        # Confirm authenticated Paradex fullnode headers were sent.
        sample_headers = rpc_w.calls[-1]["headers"]
        assert "paradex-starknet-account" in sample_headers
        assert "paradex-starknet-signature" in sample_headers

    # Transfer submit succeeds with clear-signer reminder and no Stage-2 claim reminder.
    rpc_t = FakeStarknetRpc(tx_hash="0x888222")
    with FakeServer(starknet_rpc=rpc_t) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "transfer",
                "submit",
                "--to",
                OTHER_L2,
                "--amount",
                "5",
            ]
        )
        assert rc == 0, capsys.readouterr().err
        data = json.loads(capsys.readouterr().out)
        assert data["tx_hash"] == "0x888222"
        assert data["execution_status"] == "SUCCEEDED"
        assert "auth clear signer" in data["reminders"][0]
        assert not any("app.paradex.trade" in r for r in data["reminders"])

    # paraclear-deposit submit handles REVERTED surfacing failure_reason.
    rpc_rev = FakeStarknetRpc(
        tx_hash="0x999333",
        status_queue=[
            {
                "result": {
                    "finality_status": "ACCEPTED_ON_L2",
                    "execution_status": "REVERTED",
                    "failure_reason": "argent/multicall-failed",
                }
            }
        ],
    )
    with FakeServer(starknet_rpc=rpc_rev) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "paraclear-deposit",
                "submit",
                "--amount",
                "5",
            ]
        )
        assert rc == 1
        err = capsys.readouterr().err
        assert "0x999333" in err
        assert "argent/multicall-failed" in err


def test_fund_submit_retries_tx_not_found_status_lag(tmp_path, monkeypatch, capsys):
    """submit-1: code 29 'Transaction hash not found' right after submit is node lag, not failure."""
    _fast_poll(monkeypatch)
    path = _store_main(tmp_path)
    rpc = FakeStarknetRpc(
        tx_hash="0x555444",
        status_queue=[
            {"error": {"code": 29, "message": "Transaction hash not found"}},
            {"error": {"code": 29, "message": "Transaction hash not found"}},
            {
                "result": {
                    "finality_status": "ACCEPTED_ON_L2",
                    "execution_status": "SUCCEEDED",
                }
            },
        ],
    )
    with FakeServer(starknet_rpc=rpc) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "transfer",
                "submit",
                "--to",
                OTHER_L2,
                "--amount",
                "5",
            ]
        )
        assert rc == 0, capsys.readouterr().err
        data = json.loads(capsys.readouterr().out)
        assert data["tx_hash"] == "0x555444"
        assert data["execution_status"] == "SUCCEEDED"
        assert len(rpc.invoke_requests) == 1


def test_fund_commands_degraded_rpc_abi_config_and_keyring_failures(
    tmp_path, monkeypatch, capsys
):
    """deg-1: RPC, ABI, config, non-JSON, and keyring failures all exit 1 loudly."""
    path = _store_main(tmp_path)

    # (a) Starknet RPC JSON-RPC error / HTTP 500.
    rpc_err = FakeStarknetRpc(
        overrides={"starknet_getClassAt": {"code": -32000, "message": "node down"}}
    )
    with FakeServer(starknet_rpc=rpc_err) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "transfer",
                "plan",
                "--to",
                OTHER_L2,
                "--amount",
                "5",
            ]
        )
        assert rc == 1
        assert "node down" in capsys.readouterr().err

    rpc_http_500 = FakeStarknetRpc(
        overrides={"starknet_getClassAt": (500, b"<html>500</html>")}
    )
    with FakeServer(starknet_rpc=rpc_http_500) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "transfer",
                "plan",
                "--to",
                OTHER_L2,
                "--amount",
                "5",
            ]
        )
        assert rc == 1
        capsys.readouterr()

    # (b) Proxy-ABI "method not allowed" fallback fails loudly when direct ABI is unsupported.
    rpc_bad_abi = FakeStarknetRpc(
        account_family="unsupported", proxy_method_not_allowed=True
    )
    with FakeServer(starknet_rpc=rpc_bad_abi) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "transfer",
                "plan",
                "--to",
                OTHER_L2,
                "--amount",
                "5",
            ]
        )
        assert rc == 1
        assert "account" in capsys.readouterr().err.lower()

    # (c) Missing USDC in bridged_tokens.
    with FakeServer() as server:
        _patch_rest_to_server(monkeypatch, server)
        server.overrides[("GET", "system/config")] = (
            200,
            _config_with_server(server, drop_usdc=True),
        )
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "transfer",
                "plan",
                "--to",
                OTHER_L2,
                "--amount",
                "5",
            ]
        )
        assert rc == 1
        assert "USDC" in capsys.readouterr().err

    # (d) Non-JSON REST response and non-JSON Starknet RPC 200 response.
    with FakeServer(
        overrides={("GET", "account"): (200, b"<html>bad</html>")}
    ) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "transfer",
                "plan",
                "--to",
                OTHER_L2,
                "--amount",
                "5",
            ]
        )
        assert rc == 1
        assert "non-JSON" in capsys.readouterr().err

    rpc_non_json = FakeStarknetRpc(
        overrides={"starknet_call": (200, b"<html>not json</html>")}
    )
    with FakeServer(starknet_rpc=rpc_non_json) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "transfer",
                "plan",
                "--to",
                OTHER_L2,
                "--amount",
                "5",
            ]
        )
        assert rc == 1
        capsys.readouterr()

    # (e) Unavailable OS keyring.
    monkeypatch.setattr(creds, "keyring", UnavailableKeyring())
    rc = cli.main(
        [
            "--env",
            "testnet",
            "--credentials",
            str(path),
            "transfer",
            "plan",
            "--to",
            OTHER_L2,
            "--amount",
            "5",
        ]
    )
    assert rc == 1
    assert "keyring" in capsys.readouterr().err.lower()


def test_docs_contract():
    """cli-1: updated docs follow quasi-STE (zero em-dashes) and cover fund-move workflow."""
    paths = (
        ROOT / "docs" / "specs" / "paradex" / "l2-fund-moves.md",
        ROOT / "src" / "paradex" / "README.md",
        ROOT / "docs" / "paradex" / "key-management.md",
        ROOT / "docs" / "paradex" / "upstream-comparison.md",
        ROOT / "docs" / "runbooks" / "paradex-e2e.md",
    )
    for path in paths:
        assert "\u2014" not in path.read_text(encoding="utf-8"), f"em-dash in {path}"

    readme = (ROOT / "src" / "paradex" / "README.md").read_text(encoding="utf-8")
    key_mgmt = (ROOT / "docs" / "paradex" / "key-management.md").read_text(
        encoding="utf-8"
    )
    comparison = (ROOT / "docs" / "paradex" / "upstream-comparison.md").read_text(
        encoding="utf-8"
    )
    runbook = (ROOT / "docs" / "runbooks" / "paradex-e2e.md").read_text(
        encoding="utf-8"
    )

    for cmd in (
        "withdraw plan",
        "withdraw submit",
        "transfer plan",
        "transfer submit",
        "paraclear-deposit plan",
        "paraclear-deposit submit",
    ):
        assert cmd in readme
    assert "twelve guarded write commands" in readme
    assert "auth set" in key_mgmt and "auth clear signer" in key_mgmt
    assert "paraclear-deposit" in comparison
    assert "withdraw-plan" in runbook
    assert "transfer-plan" in runbook
    assert "paraclear-deposit-plan" in runbook
    assert "--all" in readme
    assert "--all" in runbook
    assert "paraclear-deposit" in runbook
    assert (
        "recovering a stuck AVAILABLE deposit requires operator intervention"
        not in readme
    )
    assert "Recovering a stuck deposit requires operator help" not in runbook
    spec_sweep = ROOT / "docs" / "specs" / "paradex" / "paraclear-sweep-and-status.md"
    assert "\u2014" not in spec_sweep.read_text(encoding="utf-8")


def test_fund_helpers_and_edge_cases(monkeypatch):
    """Cover token/address/unwrap/free-collateral/poll-timeout edge paths."""
    from decimal import Decimal

    from paradex import funds

    assert funds.format_token_units(42, 0) == "42"
    assert funds.format_token_units(0, 6) == "0"

    with pytest.raises(funds.FundError, match="positive decimal"):
        funds.parse_usdc_amount("   ")

    # Missing fields on USDC bridged token entry.
    for bad_token in (
        SimpleNamespace(symbol="USDC", decimals=-1, l2_token_address="0x1"),
        SimpleNamespace(symbol="USDC", decimals=6, l2_token_address=""),
        SimpleNamespace(
            symbol="USDC",
            decimals=6,
            l2_token_address="0x1",
            l2_bridge_address="",
            l1_token_address="0x2",
        ),
        SimpleNamespace(
            symbol="USDC",
            decimals=6,
            l2_token_address="0x1",
            l2_bridge_address="0x2",
            l1_token_address="",
        ),
    ):
        with pytest.raises(funds.FundError):
            funds.resolve_usdc_token(
                SimpleNamespace(bridged_tokens=[bad_token]), require_bridge=True
            )

    with pytest.raises(funds.FundError):
        funds.validate_l1_recipient(123)  # type: ignore[arg-type]
    with pytest.raises(funds.FundError):
        funds.validate_l2_recipient(123, sender_l2_address=THROWAWAY_L2_ADDRESS)  # type: ignore[arg-type]
    with pytest.raises(funds.FundError):
        funds.validate_l2_recipient(
            hex(funds.STARK_FIELD_PRIME), sender_l2_address=THROWAWAY_L2_ADDRESS
        )

    assert funds._unwrap_int(True) == 1
    assert funds._unwrap_int(SimpleNamespace(low=5, high=1)) == 5 + (1 << 128)
    assert funds._unwrap_int(SimpleNamespace(version=2)) == 2
    assert funds._unwrap_int({"val": 7}) == 7
    assert funds._unwrap_int([9, 10]) == 9
    with pytest.raises(funds.FundError, match="unexpected contract integer"):
        funds._unwrap_int(object())

    assert funds._unwrap_version(SimpleNamespace(major=0, minor=4, patch=1)) == (
        0,
        4,
        1,
    )
    assert funds._unwrap_version((0, 5, 0)) == (0, 5, 0)
    assert funds._unwrap_version("bad") is None

    assert funds._unwrap_owner_type("Starknet") == "Starknet"
    assert funds._unwrap_owner_type({"Eip191": None}) == "Eip191"
    with pytest.raises(funds.FundError, match="unexpected get_owner_type"):
        funds._unwrap_owner_type(123)

    assert funds._extract_free_collateral({"free_collateral": "12.5"}) == Decimal(
        "12.5"
    )
    for bad_summary in ({}, {"free_collateral": "nope"}, {"free_collateral": "NaN"}):
        with pytest.raises(funds.FundError):
            funds._extract_free_collateral(bad_summary)

    # _wait_for_tx timeout path after repeated RECEIVED status.
    _fast_poll(monkeypatch)

    class _PendingClient:
        async def get_transaction_status(self, _tx_hash):
            return SimpleNamespace(
                finality_status="RECEIVED", execution_status=None, failure_reason=None
            )

    import asyncio

    with pytest.raises(funds.FundError, match="timed out"):
        asyncio.run(
            funds._wait_for_tx(
                SimpleNamespace(client=_PendingClient()),  # type: ignore[arg-type]
                0x1234,
                attempts=2,
                interval=0.0,
            )
        )

    # Mismatched on-chain owner fails loudly.
    class _Fn:
        def __init__(self, val):
            self._val = val

        async def call(self):
            return self._val

    contract_wrong_owner = SimpleNamespace(
        address=0x1,
        functions={
            "get_version": _Fn(({"major": 0, "minor": 4, "patch": 0},)),
            "get_owner_type": _Fn((SimpleNamespace(variant="Starknet"),)),
            "get_guardian": _Fn((0,)),
            "get_guardian_backup": _Fn((0,)),
            "get_owner": _Fn((0x999,)),
        },
    )
    with pytest.raises(funds.FundError, match="does not match"):
        asyncio.run(
            funds.inspect_account_contract(
                contract_wrong_owner,  # type: ignore[arg-type]
                expected_public_key=0x111,
            )
        )


def test_paraclear_deposit_all_enforces_mainnet_guard_and_exclusivity(
    tmp_path, monkeypatch, capsys
):
    """guard-1 / sweep-1: --all enforces mainnet guard and mutual exclusivity with --amount."""
    path = _store_main(tmp_path, env="mainnet")
    monkeypatch.setattr(creds, "keyring", UnavailableKeyring())

    rc = cli.main(
        [
            "--env",
            "mainnet",
            "--credentials",
            str(path),
            "paraclear-deposit",
            "submit",
            "--all",
        ]
    )
    assert rc == 1
    assert "--allow-mainnet" in capsys.readouterr().err

    rc_plan = cli.main(
        [
            "--env",
            "mainnet",
            "--credentials",
            str(path),
            "paraclear-deposit",
            "plan",
            "--all",
        ]
    )
    assert rc_plan == 1
    err_plan = capsys.readouterr().err
    assert "--allow-mainnet" not in err_plan
    assert "keyring" in err_plan.lower()

    parser = cli.build_parser()
    for verb in ("plan", "submit"):
        with pytest.raises(SystemExit):
            parser.parse_args(["paraclear-deposit", verb])
        with pytest.raises(SystemExit):
            parser.parse_args(["paraclear-deposit", verb, "--amount", "10", "--all"])


def test_paraclear_deposit_all_plans_and_submits_exact_wallet_balance(
    tmp_path, monkeypatch, capsys
):
    """sweep-1: --all resolves exact 6-decimal wallet balance for Cairo 1 and Cairo 0 USDC."""
    path = _store_main(tmp_path)
    _fast_poll(monkeypatch)

    rpc = FakeStarknetRpc(wallet_usdc_balance=10_123_456)
    with FakeServer(starknet_rpc=rpc) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "paraclear-deposit",
                "plan",
                "--all",
            ]
        )
        assert rc == 0, capsys.readouterr().err
        plan = json.loads(capsys.readouterr().out)
        assert plan["operation"] == "paraclear-deposit"
        assert plan["amount"] == "10.123456"
        assert plan["token_units"] == 10_123_456
        assert plan["paraclear_units"] == 1_012_345_600
        assert plan["l2_wallet_balance"] == "10.123456"
        assert plan["allowance_entrypoint"] == "increase_allowance"
        assert plan["blocked"] is None
        assert plan["submitted"] is False
        assert len(rpc.estimate_fee_requests) == 1
        assert rpc.invoke_requests == []

        rc_human = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "paraclear-deposit",
                "plan",
                "--all",
            ]
        )
        assert rc_human == 0
        out_human = capsys.readouterr().out
        assert "10.123456 USDC" in out_human
        assert "plan only: nothing was signed or submitted." in out_human

        rc_sub = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "paraclear-deposit",
                "submit",
                "--all",
            ]
        )
        assert rc_sub == 0, capsys.readouterr().err
        submitted = json.loads(capsys.readouterr().out)
        assert submitted["submitted"] is True
        assert submitted["tx_hash"] == "0xabc123"
        assert submitted["amount"] == "10.123456"
        assert len(rpc.invoke_requests) == 1
        calldata = [
            int(x, 16) for x in rpc.invoke_requests[0]["invoke_transaction"]["calldata"]
        ]
        assert get_selector_from_name("increase_allowance") in calldata
        assert get_selector_from_name("deposit") in calldata
        assert 10_123_456 in calldata
        assert 1_012_345_600 in calldata

    rpc_c0 = FakeStarknetRpc(wallet_usdc_balance=2_500_000, usdc_cairo0=True)
    with FakeServer(starknet_rpc=rpc_c0) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc_c0 = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "paraclear-deposit",
                "plan",
                "--all",
            ]
        )
        assert rc_c0 == 0, capsys.readouterr().err
        plan_c0 = json.loads(capsys.readouterr().out)
        assert plan_c0["allowance_entrypoint"] == "increaseAllowance"
        assert plan_c0["amount"] == "2.5"
        assert plan_c0["token_units"] == 2_500_000
        assert plan_c0["paraclear_units"] == 250_000_000


def test_paraclear_deposit_all_blocks_when_wallet_balance_is_zero(
    tmp_path, monkeypatch, capsys
):
    """sweep-2: --all blocks cleanly without fee estimation or submit when balance is 0."""
    path = _store_main(tmp_path)
    expected_msg = "no L2 wallet USDC balance to sweep (have 0 USDC)"

    for verb in ("plan", "submit"):
        rpc = FakeStarknetRpc(wallet_usdc_balance=0)
        with FakeServer(starknet_rpc=rpc) as server:
            _patch_rest_to_server(monkeypatch, server)
            rc = cli.main(
                [
                    "--env",
                    "testnet",
                    "--credentials",
                    str(path),
                    "--json",
                    "paraclear-deposit",
                    verb,
                    "--all",
                ]
            )
            assert rc == 1
            payload = json.loads(capsys.readouterr().out)
            assert payload["blocked"] == expected_msg
            assert payload["amount"] == "0"
            assert payload["token_units"] == 0
            assert payload["paraclear_units"] == 0
            assert payload["l2_wallet_balance"] == "0"
            assert payload["submitted"] is False
            assert rpc.estimate_fee_requests == []
            assert rpc.invoke_requests == []

            rc_human = cli.main(
                [
                    "--env",
                    "testnet",
                    "--credentials",
                    str(path),
                    "paraclear-deposit",
                    verb,
                    "--all",
                ]
            )
            assert rc_human == 1
            assert f"BLOCKED  {expected_msg}" in capsys.readouterr().out


def test_deposit_status_surfaces_stranded_l2_wallet_usdc_and_hint(
    tmp_path, monkeypatch, capsys
):
    """status-1: deposit status probes L2 wallet USDC on AVAILABLE deposits without false hints."""
    path = _store_main(tmp_path, l1_address=None)
    available_row = {
        "id": "t1",
        "created_at": 1_700_000_000_000,
        "kind": "DEPOSIT",
        "direction": "IN",
        "token": "USDC",
        "amount": "10",
        "status": "AVAILABLE",
        "bridge": "STARKGATE",
        "external_txn_hash": "",
    }
    completed_row = {**available_row, "id": "t2", "status": "COMPLETED"}

    rpc_stranded = FakeStarknetRpc(wallet_usdc_balance=10_000_000)
    with FakeServer(
        overrides={("GET", "transfers"): (200, {"results": [available_row]})},
        starknet_rpc=rpc_stranded,
    ) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            ["--env", "testnet", "--credentials", str(path), "deposit", "status"]
        )
        assert rc == 0, capsys.readouterr().err
        out = capsys.readouterr().out
        assert "l2 wallet usdc" in out
        assert "10 USDC (outside Paraclear)" in out
        assert "paraclear-deposit plan --all" in out

        rc_json = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "deposit",
                "status",
            ]
        )
        assert rc_json == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["l2_wallet_usdc"] == {
            "status": "ok",
            "balance": "10",
            "units": 10_000_000,
        }

    rpc_zero = FakeStarknetRpc(wallet_usdc_balance=0)
    with FakeServer(
        overrides={("GET", "transfers"): (200, {"results": [available_row]})},
        starknet_rpc=rpc_zero,
    ) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            ["--env", "testnet", "--credentials", str(path), "deposit", "status"]
        )
        assert rc == 0
        out = capsys.readouterr().out
        assert "l2 wallet usdc" in out
        assert "0 USDC" in out
        assert "paraclear-deposit plan --all" not in out

        rc_json = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "deposit",
                "status",
            ]
        )
        assert rc_json == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["l2_wallet_usdc"] == {
            "status": "ok",
            "balance": "0",
            "units": 0,
        }

    rpc_completed = FakeStarknetRpc(wallet_usdc_balance=10_000_000)
    with FakeServer(
        overrides={("GET", "transfers"): (200, {"results": [completed_row]})},
        starknet_rpc=rpc_completed,
    ) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc_json = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "deposit",
                "status",
            ]
        )
        assert rc_json == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["l2_wallet_usdc"] is None
        assert rpc_completed.calls == []


def test_deposit_status_reports_degraded_l2_wallet_probe_without_zeroing(
    tmp_path, monkeypatch, capsys
):
    """deg-1: failed L2 wallet USDC probe reports unavailable without substituting 0."""
    path = _store_main(tmp_path, l1_address=None)
    available_row = {
        "id": "t1",
        "created_at": 1_700_000_000_000,
        "kind": "DEPOSIT",
        "direction": "IN",
        "token": "USDC",
        "amount": "10",
        "status": "AVAILABLE",
        "bridge": "STARKGATE",
        "external_txn_hash": "",
    }
    rpc_broken = FakeStarknetRpc(
        overrides={"starknet_call": {"code": -32000, "message": "fullnode unavailable"}}
    )
    with FakeServer(
        overrides={("GET", "transfers"): (200, {"results": [available_row]})},
        starknet_rpc=rpc_broken,
    ) as server:
        _patch_rest_to_server(monkeypatch, server)
        rc = cli.main(
            ["--env", "testnet", "--credentials", str(path), "deposit", "status"]
        )
        assert rc == 0
        out = capsys.readouterr().out
        assert "l2 note" in out
        assert "L2 wallet USDC balance unavailable:" in out
        assert "DEPOSIT" in out

        rc_json = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(path),
                "--json",
                "deposit",
                "status",
            ]
        )
        assert rc_json == 0
        payload = json.loads(capsys.readouterr().out)
        probe = payload["l2_wallet_usdc"]
        assert probe["status"] == "unavailable"
        assert probe["balance"] is None
        assert probe["units"] is None
        assert probe["error"]
