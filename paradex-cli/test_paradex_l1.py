import httpx
import pytest

import paradex_l1 as l1
from paradex_l1 import EthRpc, FeeData, RpcError

L1 = "0x0000000000000000000000000000000000000001"


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        return None

    def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


class FakeHttp:
    def __init__(self, body):
        self.body = body
        self.payloads = []

    def post(self, url, json):
        self.payloads.append(json)
        return FakeResponse(self.body)


class FailingHttp(FakeHttp):
    def post(self, url, json):
        raise httpx.ConnectError("no route to host", request=httpx.Request("POST", url))


def test_addresses_are_validated_and_lowercased():
    assert l1.normalise_address("0xABCDEFabcdefABCDEFabcdefABCDEFabcdefABCD") == (
        "0xabcdefabcdefabcdefabcdefabcdefabcdefabcd"
    )
    for bad in ("0x1234", "abcdefabcdefabcdefabcdefabcdefabcdefabcd", "0x" + "g" * 40):
        with pytest.raises(RpcError):
            l1.normalise_address(bad)


def test_pad_uint_rejects_out_of_range_values():
    assert l1.pad_uint(0) == "0" * 64
    assert l1.pad_uint(1) == "0" * 63 + "1"
    with pytest.raises(RpcError):
        l1.pad_uint(-1)
    with pytest.raises(RpcError):
        l1.pad_uint(1 << 256)


def test_calldata_encoding_uses_the_right_selectors_and_word_count():
    balance = l1.encode_balance_of(L1)
    assert balance.startswith("0x70a08231")
    assert len(balance) == 10 + 64

    allowance = l1.encode_allowance(L1, L1)
    assert allowance.startswith("0xdd62ed3e")
    assert len(allowance) == 10 + 128

    approve = l1.encode_approve(L1, 500)
    assert approve.startswith("0x095ea7b3")
    assert approve.endswith(("0" * 61 + "1f4"))

    deposit = l1.encode_deposit(500, "0xabc")
    assert deposit.startswith("0xe2bbb158")
    assert len(deposit) == 10 + 128
    assert deposit.endswith("0" * 61 + "abc")

    assert l1.encode_deposit(500, 0xABC) == deposit


def test_rpc_call_returns_the_result_and_sends_the_method():
    http = FakeHttp({"jsonrpc": "2.0", "id": 1, "result": "0x1"})
    rpc = EthRpc("http://rpc.invalid", http_client=http)

    assert rpc.chain_id() == 1
    assert http.payloads[-1]["method"] == "eth_chainId"
    assert rpc.call("eth_blockNumber") == "0x1"


def test_rpc_errors_are_wrapped_with_the_method_name():
    http = FakeHttp({"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "boom"}})
    rpc = EthRpc("http://rpc.invalid", http_client=http)

    with pytest.raises(RpcError, match="eth_call rejected"):
        rpc.call("eth_call")


def test_rpc_reports_non_json_and_transport_failures():
    rpc = EthRpc("http://rpc.invalid", http_client=FakeHttp(ValueError("not json")))
    with pytest.raises(RpcError, match="non-JSON"):
        rpc.call("eth_chainId")

    rpc = EthRpc("http://rpc.invalid", http_client=FailingHttp({}))
    with pytest.raises(RpcError, match="failed against"):
        rpc.call("eth_chainId")


def test_call_uint_treats_empty_results_as_zero():
    http = FakeHttp({"jsonrpc": "2.0", "id": 1, "result": "0x"})
    rpc = EthRpc("http://rpc.invalid", http_client=http)
    assert rpc.call_uint(L1, l1.encode_decimals()) == 0


def test_fee_data_adds_headroom_over_the_base_fee():
    class FeeHttp(FakeHttp):
        def post(self, url, json):
            self.payloads.append(json)
            if json["method"] == "eth_getBlockByNumber":
                block = {"baseFeePerGas": hex(10 * l1.GWEI)}
                return FakeResponse({"jsonrpc": "2.0", "id": json["id"], "result": block})
            if json["method"] == "eth_gasPrice":
                return FakeResponse({"jsonrpc": "2.0", "id": json["id"], "result": hex(12 * l1.GWEI)})
            if json["method"] == "eth_maxPriorityFeePerGas":
                return FakeResponse({"jsonrpc": "2.0", "id": json["id"], "result": hex(l1.GWEI)})
            raise AssertionError(json["method"])

    fees = EthRpc("http://rpc.invalid", http_client=FeeHttp({})).fee_data()

    assert fees.base_fee_wei == 10 * l1.GWEI
    assert fees.priority_fee_wei == l1.GWEI  # the node's suggestion, above the floor
    assert fees.max_fee_per_gas == 21 * l1.GWEI
    assert fees.is_eip1559 is True
    assert fees.max_cost_wei(100_000) == 100_000 * 21 * l1.GWEI


def test_fee_data_falls_back_to_legacy_pricing():
    class LegacyHttp(FakeHttp):
        def post(self, url, json):
            if json["method"] == "eth_getBlockByNumber":
                return FakeResponse({"jsonrpc": "2.0", "id": json["id"], "result": {}})
            if json["method"] == "eth_gasPrice":
                return FakeResponse({"jsonrpc": "2.0", "id": json["id"], "result": hex(7 * l1.GWEI)})
            raise AssertionError(json["method"])

    fees = EthRpc("http://rpc.invalid", http_client=LegacyHttp({})).fee_data()

    assert fees == FeeData(0, 7 * l1.GWEI, 7 * l1.GWEI, 7 * l1.GWEI)

def test_negligible_node_tip_is_lifted_to_the_floor():
    class TinyTipHttp(FakeHttp):
        def post(self, url, json):
            if json["method"] == "eth_getBlockByNumber":
                base = {"baseFeePerGas": hex(10 * l1.GWEI)}
                return FakeResponse({"jsonrpc": "2.0", "id": json["id"], "result": base})
            if json["method"] == "eth_gasPrice":
                return FakeResponse({"jsonrpc": "2.0", "id": json["id"], "result": hex(11 * l1.GWEI)})
            if json["method"] == "eth_maxPriorityFeePerGas":
                return FakeResponse({"jsonrpc": "2.0", "id": json["id"], "result": hex(12_716)})
            raise AssertionError(json["method"])

    fees = EthRpc("http://rpc.invalid", http_client=TinyTipHttp({})).fee_data()

    assert fees.priority_fee_wei == l1.MIN_PRIORITY_FEE_WEI
    assert fees.max_fee_per_gas == 20 * l1.GWEI + l1.MIN_PRIORITY_FEE_WEI
