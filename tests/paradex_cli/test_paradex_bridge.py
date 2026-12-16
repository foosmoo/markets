import pytest

from paradex_cli import bridge, deposit
from paradex_cli.bridge import (
    DEFAULT_PROBE_AMOUNT_ETH,
    SELECTOR_IDENTIFY,
    SELECTOR_MAX_TOTAL_BALANCE,
    SELECTOR_MAX_TOTAL_BALANCE_TOKEN,
    TOPIC_LOG_DEPOSIT,
    bridge_health,
    health_to_dict,
)
from paradex_cli.deposit import BridgeToken, default_msg_fee_wei, parse_eth
from paradex_cli.l1 import FeeData, RpcError

SENDER = "0x1111111111111111111111111111111111111111"
USDC_TOKEN = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
USDC_BRIDGE = "0xE3cbE3A636AB6A754e9e41B12b09d09Ce9E53Db3"
ETH_BRIDGE = "0x45B79622C095ab834b9C8dC71013ed13B39F1B8D"
NATIVE = "0x0000000000000000000000000000000000455448"

USDC = BridgeToken(symbol="USDC", decimals=6, bridge=USDC_BRIDGE, token=USDC_TOKEN)
ETH = BridgeToken(symbol="ETH", decimals=18, bridge=ETH_BRIDGE, token=NATIVE)


def encode_string(text):
    raw = text.encode()
    padding = b"\x00" * ((32 - len(raw) % 32) % 32)
    return (
        "0x"
        + (32).to_bytes(32, "big").hex()
        + len(raw).to_bytes(32, "big").hex()
        + (raw + padding).hex()
    )


class FakeRpc:
    def __init__(
        self,
        *,
        code="0x6000",
        cap=10**30,
        bridge_token_balance=5_000_000_000,
        sender_token_balance=1_000_000_000,
        allowance=1_000_000_000,
        sender_eth=10**18,
        bridge_eth=10 * 10**18,
        gas_fails=False,
        logs=0,
        logs_fail=False,
        head=1000,
        identity="StarkWare_StarknetTokenBridge_2.0_5",
        gas_price_wei=20 * 10**9,
        fee_fails=False,
    ):
        self.code = code
        self.cap = cap
        self.bridge_token_balance = bridge_token_balance
        self.sender_token_balance = sender_token_balance
        self.allowance = allowance
        self.sender_eth = sender_eth
        self.bridge_eth = bridge_eth
        self.gas_fails = gas_fails
        self.logs = logs
        self.logs_fail = logs_fail
        self.head = head
        self.identity = identity
        self.gas_price_wei = gas_price_wei
        self.fee_fails = fee_fails
        self.fee_calls = 0
        self.simulated = []

    def fee_data(self):
        self.fee_calls += 1
        if self.fee_fails:
            raise RpcError("fee data unavailable")
        return FeeData(
            base_fee_wei=self.gas_price_wei // 2,
            priority_fee_wei=10**9,
            max_fee_per_gas=self.gas_price_wei * 2,
            gas_price_wei=self.gas_price_wei,
        )

    def get_code(self, address):
        return self.code

    def block_number(self):
        return self.head

    def get_balance(self, address):
        return (
            self.bridge_eth
            if int(address, 16) == int(ETH_BRIDGE, 16)
            else self.sender_eth
        )

    def call_uint(self, to, data):
        assert to.lower() == USDC_TOKEN.lower()
        if data.startswith("0x70a08231"):  # balanceOf(address)
            owner = int(data[10:74], 16)
            if owner == int(USDC_BRIDGE, 16):
                return self.bridge_token_balance
            assert owner == int(SENDER, 16)
            return self.sender_token_balance
        if data.startswith("0xdd62ed3e"):  # allowance(address,address)
            return self.allowance
        raise AssertionError(data)

    def call_contract(self, address, selector):
        if selector.startswith(SELECTOR_MAX_TOTAL_BALANCE_TOKEN):
            if self.cap is None:
                raise RuntimeError("execution reverted")
            return hex(self.cap)
        if selector == SELECTOR_MAX_TOTAL_BALANCE:
            if self.cap is None:
                raise RuntimeError("execution reverted")
            return hex(self.cap)
        if selector == SELECTOR_IDENTIFY:
            return encode_string(self.identity)
        raise AssertionError(selector)

    def estimate_gas(self, *, sender, to, data, value=0):
        self.simulated.append((to, data, value))
        if self.gas_fails:
            raise RuntimeError("execution reverted")
        return 100_000

    def call(self, method, params):
        assert method == "eth_getLogs"
        if self.logs_fail:
            raise RuntimeError("logs unavailable")
        assert params[0]["topics"] == [TOPIC_LOG_DEPOSIT]
        return [{} for _ in range(self.logs)]


def test_eth_bridge_reports_open_when_the_probe_succeeds():
    health = bridge_health(
        FakeRpc(), ETH, amount=DEFAULT_PROBE_AMOUNT_ETH, sender=SENDER
    )

    assert health.simulation == "ok"
    assert health.verdict == "open"
    assert health.usable is True
    assert health.cap_display == "1,000,000,000,000.0000 ETH"
    assert health.notes == (
        "no deposit events in the last 5,000 blocks (may just be quiet)",
    )


def test_erc20_bridge_is_blocked_when_the_probe_reverts_with_an_allowance():
    rpc = FakeRpc(gas_fails=True, allowance=100_000_000, logs=3)

    health = bridge_health(rpc, USDC, amount="10", sender=SENDER)

    assert health.simulation == "rejected"
    assert health.verdict == "blocked"
    assert health.usable is False
    assert health.deposit_events == 3
    assert not any("allowance" in note for note in health.notes)


def test_missing_allowance_is_reported_as_untested_not_blocked():
    rpc = FakeRpc(allowance=0)

    health = bridge_health(rpc, USDC, amount="10", sender=SENDER)

    assert health.simulation == "needs-allowance"
    assert health.verdict == "not tested"
    assert not rpc.simulated  # no point simulating without an allowance
    assert any("needs an allowance" in note for note in health.notes)


def test_over_cap_blocks_even_without_a_simulation():
    rpc = FakeRpc(cap=1_000_000, bridge_token_balance=5_000_000)

    health = bridge_health(rpc, USDC, amount="10", sender=SENDER)

    assert health.over_cap is True
    assert health.verdict == "blocked"
    assert any("maximum total balance" in note for note in health.notes)


def test_unreadable_cap_is_noted_but_not_fatal_on_its_own():
    rpc = FakeRpc(cap=None)

    health = bridge_health(rpc, ETH, amount=DEFAULT_PROBE_AMOUNT_ETH, sender=SENDER)
    assert health.cap_raw is None

    assert health.cap_raw is None
    assert health.cap_display is None
    assert health.over_cap is None
    assert health.verdict == "open"
    assert any("could not be read" in note for note in health.notes)


def test_a_poor_wallet_is_not_reported_as_a_bridge_failure():
    rpc = FakeRpc(sender_eth=1)

    health = bridge_health(rpc, ETH, amount=DEFAULT_PROBE_AMOUNT_ETH, sender=SENDER)

    assert health.simulation == "insufficient-funds"
    assert health.verdict == "not tested"
    assert not rpc.simulated
    assert any("enough ETH" in note for note in health.notes)


def test_token_shortfall_is_reported_separately():
    rpc = FakeRpc(sender_token_balance=1)

    health = bridge_health(rpc, USDC, amount="10", sender=SENDER)

    assert health.simulation == "insufficient-balance"
    assert health.verdict == "not tested"


def test_simulations_are_skipped_without_a_sender():
    rpc = FakeRpc()

    health = bridge_health(rpc, USDC, amount="10", sender=None)

    assert health.simulation == "skipped"
    assert health.verdict == "not tested"
    assert not rpc.simulated
    assert rpc.fee_calls == 0


def test_missing_code_is_reported():
    health = bridge_health(FakeRpc(code="0x"), ETH, amount="0.001", sender=SENDER)

    assert health.has_code is False
    assert health.verdict == "no contract"
    assert health.usable is False


def test_unavailable_logs_do_not_break_the_probe():
    health = bridge_health(FakeRpc(logs_fail=True), ETH, amount="0.001", sender=SENDER)

    assert health.deposit_events is None
    assert not any("deposit events" in note for note in health.notes)


def test_health_to_dict_is_json_friendly():
    data = health_to_dict(bridge_health(FakeRpc(), ETH, amount="0.001", sender=SENDER))

    assert data["symbol"] == "ETH"
    assert data["verdict"] == "open"
    assert data["usable"] is True
    assert data["notes"] == [
        "no deposit events in the last 5,000 blocks (may just be quiet)"
    ]


def test_identity_decoder_tolerates_junk():
    assert bridge._decode_string(None) is None
    assert bridge._decode_string("0x") is None
    assert bridge._decode_string("0x00") is None
    assert bridge._decode_string(encode_string("hello")) == "hello"


def test_probe_amount_units_respect_decimals():
    health = bridge_health(FakeRpc(), USDC, amount="12.5", sender=None)
    assert health.amount == "12.5"

    rpc = FakeRpc()
    health = bridge_health(rpc, ETH, amount="0.001", sender=SENDER)
    assert rpc.simulated[0][2] == parse_eth("0.001") + default_msg_fee_wei(
        rpc.gas_price_wei
    )


def test_per_token_cap_is_read_from_the_multitoken_bridge():
    rpc = FakeRpc(cap=50_000_000_000, bridge_token_balance=20_000_000_000)

    health = bridge_health(rpc, USDC, amount="10", sender=None)

    assert health.cap_raw == 50_000_000_000
    assert health.over_cap is False


def test_uint256_max_cap_formats_as_unlimited():
    """ISS-4: uint256::MAX caps display as 'unlimited' instead of 100+ digits."""
    max_uint256 = 2**256 - 1
    eth_health = bridge_health(
        FakeRpc(cap=max_uint256), ETH, amount="0.001", sender=None
    )
    usdc_health = bridge_health(
        FakeRpc(cap=max_uint256), USDC, amount="10", sender=None
    )

    assert eth_health.cap_display == "unlimited"
    assert usdc_health.cap_display == "unlimited"


def test_probe_uses_dynamic_message_fee_from_gas_price():
    rpc = FakeRpc(gas_price_wei=10**9)

    bridge_health(rpc, ETH, amount="0.001", sender=SENDER)

    assert rpc.fee_calls == 1
    assert rpc.simulated[0][2] == parse_eth("0.001") + default_msg_fee_wei(10**9)

    rpc2 = FakeRpc(gas_price_wei=10**9)
    bridge_health(rpc2, ETH, amount="0.001", sender=SENDER, msg_fee_wei=123_456)

    assert rpc2.fee_calls == 0
    assert rpc2.simulated[0][2] == parse_eth("0.001") + 123_456


def test_low_eth_wallet_passes_affordability_at_low_gas_price():
    dynamic_fee = default_msg_fee_wei(10**9)
    wallet_eth = parse_eth("0.001") + dynamic_fee + bridge.GAS_BUFFER_WEI

    health = bridge_health(
        FakeRpc(sender_eth=wallet_eth, gas_price_wei=10**9),
        ETH,
        amount="0.001",
        sender=SENDER,
    )

    assert health.simulation == "ok"
    assert health.verdict == "open"


def test_bridge_health_propagates_fee_data_rpc_error():
    rpc = FakeRpc(fee_fails=True)

    with pytest.raises(RpcError, match="fee data unavailable"):
        bridge_health(rpc, ETH, amount="0.001", sender=SENDER)


def test_unused_fixed_msg_fee_constant_is_removed():
    assert not hasattr(deposit, "DEFAULT_MSG_FEE_ETH")
    assert not hasattr(bridge, "DEFAULT_MSG_FEE_ETH")
