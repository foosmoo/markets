from types import SimpleNamespace

import pytest

from paradex_cli.deposit import (
    DepositError,
    bridge_tokens,
    build_plan,
    format_eth,
    format_units,
    parse_amount,
    parse_eth,
    plan_to_dict,
)
from paradex_cli.l1 import FeeData, GWEI

L1 = "0x1111111111111111111111111111111111111111"
L2 = "0x" + "ab" * 31 + "c"  # synthetic Starknet address, same width as a felt

USDC = SimpleNamespace(
    symbol="USDC",
    decimals=6,
    l1_bridge_address="0xE3cbE3A636AB6A754e9e41B12b09d09Ce9E53Db3",
    l1_token_address="0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",
    l2_token_address="0x7348",
)
ETH = SimpleNamespace(
    symbol="ETH",
    decimals=18,
    l1_bridge_address="0x45B79622C095ab834b9C8dC71013ed13B39F1B8D",
    l1_token_address="0x0000000000000000000000000000000000455448",
    l2_token_address="0x753b",
)
CONFIG = SimpleNamespace(l1_chain_id="1", bridged_tokens=[USDC, ETH])

BASE_FEE = 10 * GWEI
PRIORITY = 1 * GWEI
MAX_FEE = 2 * BASE_FEE + PRIORITY
MSG_FEE = parse_eth("0.0002")


class FakeRpc:
    def __init__(
        self,
        *,
        chain=1,
        eth_balance=10 * 10**18,
        usdc_balance=0,
        allowance=0,
        gas=100_000,
        code="0x6000",
    ):
        self.chain = chain
        self.eth_balance = eth_balance
        self.usdc_balance = usdc_balance
        self.allowance = allowance
        self.gas = gas
        self.code = code
        self.estimates = []

    def chain_id(self):
        return self.chain

    def get_balance(self, address):
        return self.eth_balance

    def get_code(self, address):
        return self.code

    def call_uint(self, to, data):
        if data.startswith("0x70a08231"):
            return self.usdc_balance
        if data.startswith("0xdd62ed3e"):
            return self.allowance
        raise AssertionError(data)

    def estimate_gas(self, *, sender, to, data, value=0):
        self.estimates.append((to, data, value))
        return self.gas

    def fee_data(self):
        return FeeData(BASE_FEE, PRIORITY, MAX_FEE, BASE_FEE + PRIORITY)


def plan(rpc, **overrides):
    kwargs = dict(
        l1_address=L1,
        l2_address=L2,
        amount="100",
        asset="auto",
        msg_fee_wei=MSG_FEE,
        min_eth_reserve_wei=parse_eth("0.01"),
    )
    kwargs.update(overrides)
    return build_plan(rpc, CONFIG, **kwargs)


def test_bridge_tokens_reads_dataclasses_and_dicts():
    tokens = bridge_tokens(
        SimpleNamespace(
            bridged_tokens=[
                {
                    "symbol": "USDC",
                    "decimals": 6,
                    "l1_bridge_address": "0x1",
                    "l1_token_address": "0x2",
                },
                USDC,
                {"name": "BROKEN"},
            ]
        )
    )

    assert set(tokens) == {"USDC"}
    assert tokens["USDC"].decimals == 6
    assert tokens["USDC"].bridge == USDC.l1_bridge_address
    assert tokens["USDC"].native is False


def test_parse_amount_rejects_extra_precision_and_non_positive_values():
    assert parse_amount("12.5", 6) == 12_500_000
    assert parse_eth("0.25") == 250_000_000_000_000_000

    with pytest.raises(DepositError, match="decimal places"):
        parse_amount("1.0000001", 6)
    with pytest.raises(DepositError, match="positive"):
        parse_amount("0", 6)
    with pytest.raises(DepositError, match="invalid amount"):
        parse_amount("abc", 6)


def test_format_units_trims_trailing_zeroes():
    assert format_units(12_500_000, 6) == "12.5"
    assert format_units(1_000_000, 6) == "1"
    assert format_units(1, 6) == "0.000001"
    assert format_eth(250_000_000_000_000_000) == "0.25"


def test_usdc_plan_skips_approve_when_allowance_covers_the_amount():
    rpc = FakeRpc(usdc_balance=1_000_000_000, allowance=1_000_000_000)

    result = plan(rpc)

    assert result.blocked is None
    assert len(result.steps) == 1
    step = result.steps[0]
    assert step.function == "deposit"
    assert step.to == USDC.l1_bridge_address
    assert step.value_wei == MSG_FEE
    assert step.data.startswith("0x0efe6a8b")
    assert result.asset == "usdc"


def test_usdc_plan_adds_an_approve_when_allowance_is_short():
    rpc = FakeRpc(usdc_balance=1_000_000_000, allowance=0)

    result = plan(rpc)

    assert [step.function for step in result.steps] == ["approve", "deposit"]
    assert result.steps[0].to == USDC.l1_token_address
    assert result.steps[0].value_wei == 0
    assert result.steps[0].data.startswith("0x095ea7b3")
    assert result.steps[1].to == USDC.l1_bridge_address


def test_auto_blocks_and_explains_the_swap_when_usdc_is_short():
    rpc = FakeRpc(usdc_balance=10_000_000, allowance=0)

    result = plan(rpc)

    assert result.steps == ()
    assert result.blocked is not None
    assert "Swap at least 90 USDC" in result.blocked
    assert "--asset eth" in result.blocked


def test_explicit_usdc_shortfall_blocks_without_swap_advice():
    rpc = FakeRpc(usdc_balance=10_000_000)

    result = plan(rpc, asset="usdc")

    assert result.steps == ()
    assert "10 USDC" in result.blocked


def test_eth_plan_targets_the_eth_bridge_and_includes_the_amount_in_value():
    rpc = FakeRpc(eth_balance=10 * 10**18)

    result = plan(rpc, asset="eth", amount="0.5")

    assert result.blocked is None
    assert result.asset == "eth"
    assert result.decimals == 18
    step = result.steps[0]
    assert step.to == ETH.l1_bridge_address
    assert step.value_wei == parse_eth("0.5") + MSG_FEE


def test_insufficient_eth_for_gas_blocks_the_plan():
    rpc = FakeRpc(usdc_balance=1_000_000_000, allowance=1_000_000_000, eth_balance=1)

    result = plan(rpc)

    assert result.steps == ()
    assert "insufficient ETH" in result.blocked


def test_low_eth_headroom_produces_a_warning():
    rpc = FakeRpc(
        usdc_balance=1_000_000_000,
        allowance=1_000_000_000,
        eth_balance=5_000_000_000_000_000,  # 0.005 ETH
    )

    result = plan(rpc)

    assert result.blocked is None
    assert result.steps
    assert any("low ETH headroom" in warning for warning in result.warnings)


def test_chain_mismatch_is_fatal():
    rpc = FakeRpc(chain=11155111, usdc_balance=1_000_000_000)

    with pytest.raises(DepositError, match="chain 11155111"):
        plan(rpc)


def test_missing_contract_code_is_fatal():
    rpc = FakeRpc(usdc_balance=1_000_000_000, code="0x")

    with pytest.raises(DepositError, match="no contract code"):
        plan(rpc)


def test_bad_l2_address_is_rejected():
    rpc = FakeRpc(usdc_balance=1_000_000_000)

    with pytest.raises(DepositError, match="Starknet address"):
        plan(rpc, l2_address="0xnothex")


def test_plan_to_dict_exposes_wallet_ready_transactions():
    rpc = FakeRpc(usdc_balance=1_000_000_000, allowance=0)
    data = plan_to_dict(plan(rpc))

    assert data["l2_address"] == L2
    assert data["asset"] == "usdc"
    assert [step["function"] for step in data["steps"]] == ["approve", "deposit"]
    assert data["steps"][1]["value"] == hex(MSG_FEE)
    assert data["steps"][1]["to"] == USDC.l1_bridge_address
    assert data["max_cost_eth"] == "0.0044"
    assert data["steps"][1]["gas"] == 100_000


class RevertingDepositRpc(FakeRpc):
    """Simulates the revert a pending approve causes on the deposit simulation."""

    def estimate_gas(self, *, sender, to, data, value=0):
        if data.startswith(("0x0efe6a8b", "0xe2bbb158")):
            raise RuntimeError("execution reverted")
        return super().estimate_gas(sender=sender, to=to, data=data, value=value)


def test_pending_approve_falls_back_to_a_conservative_gas_limit():
    rpc = RevertingDepositRpc(usdc_balance=1_000_000_000, allowance=0)

    result = plan(rpc)

    assert [step.function for step in result.steps] == ["approve", "deposit"]
    assert result.steps[0].gas == 100_000
    assert result.steps[1].gas == 300_000
    assert any("could not be simulated" in warning for warning in result.warnings)


def test_failed_simulation_without_a_pending_approve_is_fatal():
    rpc = RevertingDepositRpc(usdc_balance=1_000_000_000, allowance=1_000_000_000)

    with pytest.raises(
        DepositError, match="cannot estimate gas for deposit USDC"
    ) as excinfo:
        plan(rpc)
    assert "deposit cap" in str(excinfo.value)


def test_eth_plan_requires_an_eth_bridge_in_config():
    rpc = FakeRpc(eth_balance=10 * 10**18)
    config = SimpleNamespace(l1_chain_id="1", bridged_tokens=[USDC])

    with pytest.raises(DepositError, match="no ETH bridge"):
        build_plan(
            rpc,
            config,
            l1_address=L1,
            l2_address=L2,
            amount="0.5",
            asset="eth",
            msg_fee_wei=MSG_FEE,
            min_eth_reserve_wei=parse_eth("0.01"),
        )


def test_falls_back_to_the_legacy_encoding_when_the_multitoken_one_rejects():
    class LegacyOnlyRpc(FakeRpc):
        def estimate_gas(self, *, sender, to, data, value=0):
            if data.startswith("0x0efe6a8b"):
                raise RuntimeError("execution reverted")
            return super().estimate_gas(sender=sender, to=to, data=data, value=value)

    rpc = LegacyOnlyRpc(usdc_balance=1_000_000_000, allowance=1_000_000_000)

    result = plan(rpc)

    assert result.steps[0].data.startswith("0xe2bbb158")
    assert result.steps[0].gas == 100_000


def test_deposit_calls_include_both_encodings_and_the_right_value():
    from paradex_cli.deposit import BridgeToken, deposit_calls

    usdc_token = BridgeToken("USDC", 6, USDC.l1_bridge_address, USDC.l1_token_address)
    eth_token = BridgeToken("ETH", 18, ETH.l1_bridge_address, ETH.l1_token_address)

    erc20 = deposit_calls(usdc_token, 10_000_000, L2, MSG_FEE)
    assert [call.data[:10] for call in erc20] == ["0x0efe6a8b", "0xe2bbb158"]
    assert all(call.value_wei == MSG_FEE for call in erc20)

    native = deposit_calls(eth_token, 10**15, L2, MSG_FEE)
    assert all(call.value_wei == 10**15 + MSG_FEE for call in native)


# --- Paradex routing: the account must travel as a message to Paraclear -------

PARACLEAR = "0x3ca9388f8d4e04adecbd7b06b9b24a33030a593522248a7bddd87afc0b61a0c"
PARACLEAR_CONFIG = SimpleNamespace(
    l1_chain_id="1", bridged_tokens=[USDC, ETH], paraclear_address=PARACLEAR
)
# Captured from the Paradex UI's own 1 USDC deposit, which credited on L2.
REAL_L2 = "0x4079f5f22802f154b27a3e93c9d6f50b40f8ec9b1b0e9d2c6d65cf5f2745e02"
UI_CALLDATA_1_USDC = (
    "0x"
    "be58b18e000000000000000000000000a0b86991c6218b36c1d19d4a2e9eb0ce"
    "3606eb4800000000000000000000000000000000000000000000000000000000"
    "000f424003ca9388f8d4e04adecbd7b06b9b24a33030a593522248a7bddd87af"
    "c0b61a0c00000000000000000000000000000000000000000000000000000000"
    "0000008000000000000000000000000000000000000000000000000000000000"
    "0000000104079f5f22802f154b27a3e93c9d6f50b40f8ec9b1b0e9d2c6d65cf5"
    "f2745e02"
)


def test_usdc_plan_reproduces_the_paradex_ui_calldata():
    rpc = FakeRpc(usdc_balance=1_000_000_000, allowance=1_000_000_000)

    result = build_plan(
        rpc,
        PARACLEAR_CONFIG,
        l1_address=L1,
        l2_address=REAL_L2,
        amount="1",
        asset="auto",
        msg_fee_wei=MSG_FEE,
        min_eth_reserve_wei=parse_eth("0.01"),
    )

    assert result.steps[0].data == UI_CALLDATA_1_USDC


def test_deposit_calls_prefer_with_message_when_paraclear_is_known():
    from paradex_cli.deposit import BridgeToken, deposit_calls

    token = BridgeToken("USDC", 6, USDC.l1_bridge_address, USDC.l1_token_address)

    without = deposit_calls(token, 1_000_000, L2, MSG_FEE)
    assert without[0].data.startswith("0x0efe6a8b")

    with_paraclear = deposit_calls(
        token, 1_000_000, REAL_L2, MSG_FEE, paraclear=PARACLEAR
    )
    assert with_paraclear[0].data == UI_CALLDATA_1_USDC
    assert with_paraclear[1].data.startswith("0x0efe6a8b")


def test_default_msg_fee_tracks_gas_price_with_a_floor():
    from paradex_cli.deposit import MIN_MSG_FEE_WEI, default_msg_fee_wei

    assert default_msg_fee_wei(1_160_011_480) == 20_000 * 1_160_011_480
    assert default_msg_fee_wei(1) == MIN_MSG_FEE_WEI


def test_native_eth_is_routed_through_paraclear_by_placeholder():
    from paradex_cli.deposit import BridgeToken, deposit_calls

    token = BridgeToken("ETH", 18, ETH.l1_bridge_address, ETH.l1_token_address)

    calls = deposit_calls(token, 10**15, L2, MSG_FEE, paraclear=PARACLEAR)

    assert calls[0].data.startswith("0xbe58b18e")  # depositWithMessage, first
    assert (
        ETH.l1_token_address.lower()[2:] in calls[0].data.lower()
    )  # placeholder token
    assert all(call.value_wei == 10**15 + MSG_FEE for call in calls)


def _approve_amount(step):
    return int(step.data[-64:], 16)


def test_allowance_sets_a_standing_approval():
    rpc = FakeRpc(usdc_balance=1_000_000_000, allowance=0)

    result = build_plan(
        rpc,
        CONFIG,
        l1_address=L1,
        l2_address=L2,
        amount="1.1",
        asset="auto",
        msg_fee_wei=MSG_FEE,
        min_eth_reserve_wei=parse_eth("0.01"),
        approve_amount="15",
    )

    assert [step.function for step in result.steps] == ["approve", "deposit"]
    assert _approve_amount(result.steps[0]) == 15_000_000
    assert result.observations["usdc_approve_units"] == 15_000_000


def test_allowance_below_the_deposit_is_rejected():
    rpc = FakeRpc(usdc_balance=1_000_000_000, allowance=0)

    with pytest.raises(DepositError, match="less than the deposit"):
        build_plan(
            rpc,
            CONFIG,
            l1_address=L1,
            l2_address=L2,
            amount="10",
            asset="auto",
            msg_fee_wei=MSG_FEE,
            min_eth_reserve_wei=parse_eth("0.01"),
            approve_amount="5",
        )


def test_no_approve_when_the_allowance_already_covers_the_target():
    rpc = FakeRpc(usdc_balance=1_000_000_000, allowance=15_000_000)

    result = build_plan(
        rpc,
        CONFIG,
        l1_address=L1,
        l2_address=L2,
        amount="1.1",
        asset="auto",
        msg_fee_wei=MSG_FEE,
        min_eth_reserve_wei=parse_eth("0.01"),
        approve_amount="15",
    )

    assert [step.function for step in result.steps] == ["deposit"]
    assert result.observations["usdc_approve_units"] is None
