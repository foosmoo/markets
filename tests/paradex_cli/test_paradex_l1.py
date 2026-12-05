import httpx
import pytest

from paradex_cli import l1
from paradex_cli.l1 import EthRpc, FeeData, RpcError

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


class ClosableFakeHttp(FakeHttp):
    def __init__(self, body):
        super().__init__(body)
        self.closed = False

    def close(self):
        self.closed = True


# Sentinel: the fake returns a JSON-RPC error body for this method.
RPC_ERROR = object()


class RoutedHttp(FakeHttp):
    """Return a canned result per JSON-RPC method."""

    def __init__(self, results):
        super().__init__(None)
        self.results = results

    def post(self, url, json):
        self.payloads.append(json)
        value = self.results[json["method"]]
        if value is RPC_ERROR:
            return FakeResponse(
                {
                    "jsonrpc": "2.0",
                    "id": json["id"],
                    "error": {"code": -32000, "message": "no"},
                }
            )
        return FakeResponse({"jsonrpc": "2.0", "id": json["id"], "result": value})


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
    http = FakeHttp(
        {"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "boom"}}
    )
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
                return FakeResponse(
                    {"jsonrpc": "2.0", "id": json["id"], "result": block}
                )
            if json["method"] == "eth_gasPrice":
                return FakeResponse(
                    {"jsonrpc": "2.0", "id": json["id"], "result": hex(12 * l1.GWEI)}
                )
            if json["method"] == "eth_maxPriorityFeePerGas":
                return FakeResponse(
                    {"jsonrpc": "2.0", "id": json["id"], "result": hex(l1.GWEI)}
                )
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
                return FakeResponse(
                    {"jsonrpc": "2.0", "id": json["id"], "result": hex(7 * l1.GWEI)}
                )
            raise AssertionError(json["method"])

    fees = EthRpc("http://rpc.invalid", http_client=LegacyHttp({})).fee_data()

    assert fees == FeeData(0, 7 * l1.GWEI, 7 * l1.GWEI, 7 * l1.GWEI)


def test_negligible_node_tip_is_lifted_to_the_floor():
    class TinyTipHttp(FakeHttp):
        def post(self, url, json):
            if json["method"] == "eth_getBlockByNumber":
                base = {"baseFeePerGas": hex(10 * l1.GWEI)}
                return FakeResponse(
                    {"jsonrpc": "2.0", "id": json["id"], "result": base}
                )
            if json["method"] == "eth_gasPrice":
                return FakeResponse(
                    {"jsonrpc": "2.0", "id": json["id"], "result": hex(11 * l1.GWEI)}
                )
            if json["method"] == "eth_maxPriorityFeePerGas":
                return FakeResponse(
                    {"jsonrpc": "2.0", "id": json["id"], "result": hex(12_716)}
                )
            raise AssertionError(json["method"])

    fees = EthRpc("http://rpc.invalid", http_client=TinyTipHttp({})).fee_data()

    assert fees.priority_fee_wei == l1.MIN_PRIORITY_FEE_WEI
    assert fees.max_fee_per_gas == 20 * l1.GWEI + l1.MIN_PRIORITY_FEE_WEI


def test_eth_rpc_context_manager_closes_only_owned_clients():
    injected = ClosableFakeHttp({"jsonrpc": "2.0", "id": 1, "result": "0x1"})
    rpc = EthRpc("http://rpc.invalid", http_client=injected)

    with rpc as entered:
        assert entered is rpc
    assert injected.closed is False  # the caller owns an injected client

    owned = EthRpc("http://rpc.invalid")
    client = owned._client
    assert client.is_closed is False
    with owned:
        pass
    assert client.is_closed is True


def test_rpc_call_rejects_a_non_dict_payload():
    rpc = EthRpc("http://rpc.invalid", http_client=FakeHttp([1, 2, 3]))
    with pytest.raises(RpcError, match="unexpected payload"):
        rpc.call("eth_chainId")


def test_chain_id_reports_a_malformed_result():
    for bad in ("not-hex", None):
        rpc = EthRpc(
            "http://rpc.invalid",
            http_client=FakeHttp({"jsonrpc": "2.0", "id": 1, "result": bad}),
        )
        with pytest.raises(RpcError, match="eth_chainId returned"):
            rpc.chain_id()


def test_balance_code_and_nonce_reads():
    http = RoutedHttp(
        {
            "eth_getBalance": hex(1234),
            "eth_getCode": "0xabc",
            "eth_getTransactionCount": hex(7),
            "eth_blockNumber": hex(999),
        }
    )
    rpc = EthRpc("http://rpc.invalid", http_client=http)

    assert rpc.get_balance(L1) == 1234
    assert rpc.get_code(L1) == "0xabc"
    assert rpc.transaction_count(L1) == 7
    assert rpc.block_number() == 999

    empty = RoutedHttp({"eth_getCode": None})
    assert EthRpc("http://rpc.invalid", http_client=empty).get_code(L1) == "0x"


def test_call_contract_and_call_uint_edge_cases():
    rpc = EthRpc("http://rpc.invalid", http_client=RoutedHttp({"eth_call": "0x"}))
    assert rpc.call_contract(L1, "0x00") == "0x"
    assert rpc.call_uint(L1, "0x00") == 0

    rpc = EthRpc("http://rpc.invalid", http_client=RoutedHttp({"eth_call": None}))
    assert rpc.call_contract(L1, "0x00") == "0x"

    rpc = EthRpc("http://rpc.invalid", http_client=RoutedHttp({"eth_call": "0xzz"}))
    with pytest.raises(RpcError, match="eth_call to"):
        rpc.call_uint(L1, "0x00")


def test_estimate_gas_includes_value_only_when_nonzero():
    http = RoutedHttp({"eth_estimateGas": hex(21000)})
    rpc = EthRpc("http://rpc.invalid", http_client=http)

    assert rpc.estimate_gas(sender=L1, to=L1, data="0x00") == 21000
    assert "value" not in http.payloads[-1]["params"][0]

    assert rpc.estimate_gas(sender=L1, to=L1, data="0x00", value=0x10) == 21000
    assert http.payloads[-1]["params"][0]["value"] == hex(0x10)

    bad = EthRpc(
        "http://rpc.invalid", http_client=RoutedHttp({"eth_estimateGas": "nope"})
    )
    with pytest.raises(RpcError, match="eth_estimateGas returned"):
        bad.estimate_gas(sender=L1, to=L1, data="0x00")


def test_fee_data_falls_back_when_priority_fee_is_unsupported():
    base = 10 * l1.GWEI
    http = RoutedHttp(
        {
            "eth_getBlockByNumber": {"baseFeePerGas": hex(base)},
            "eth_gasPrice": hex(12 * l1.GWEI),
            "eth_maxPriorityFeePerGas": RPC_ERROR,
        }
    )

    fees = EthRpc("http://rpc.invalid", http_client=http).fee_data()

    assert fees.base_fee_wei == base
    assert fees.priority_fee_wei == 2 * l1.GWEI  # gas_price - base_fee
    assert fees.max_fee_per_gas == base * 2 + 2 * l1.GWEI


def test_fee_data_floors_a_negligible_fallback_priority_fee():
    base = 10 * l1.GWEI
    http = RoutedHttp(
        {
            "eth_getBlockByNumber": {"baseFeePerGas": hex(base)},
            "eth_gasPrice": hex(base + 1),  # 1 wei, below the floor
            "eth_maxPriorityFeePerGas": RPC_ERROR,
        }
    )

    fees = EthRpc("http://rpc.invalid", http_client=http).fee_data()

    assert fees.priority_fee_wei == l1.MIN_PRIORITY_FEE_WEI


def _word(value):
    return f"{value:064x}"


def test_transaction_detail_reads_a_receipt():
    """tx-1: the normal path — block, confirmations and message nonce."""
    receipt = {
        "blockNumber": hex(988),
        "logs": [
            {
                "topics": [l1.TOPIC_LOG_MESSAGE_TO_L2],
                "data": "0x" + _word(0x60) + _word(34474) + _word(1) + _word(0),
            }
        ],
    }
    rpc = EthRpc(
        "http://rpc.invalid",
        http_client=RoutedHttp(
            {"eth_getTransactionReceipt": receipt, "eth_getTransactionByHash": None}
        ),
    )

    detail = l1.transaction_detail(rpc, "0xabc", head=1000)

    assert detail["state"] == "mined"
    assert detail["mined"] is True
    assert detail["block"] == 988
    assert detail["confirmations"] == 13
    assert detail["message_nonce"] == 34474


def test_transaction_detail_reports_a_pruned_receipt_as_on_chain():
    """tx-2: no receipt, but the node can still see the tx mined."""
    rpc = EthRpc(
        "http://rpc.invalid",
        http_client=RoutedHttp(
            {
                "eth_getTransactionReceipt": None,
                "eth_getTransactionByHash": {"hash": "0xabc", "blockNumber": hex(80)},
            }
        ),
    )

    detail = l1.transaction_detail(rpc, "0xabc", head=100)

    assert detail["state"] == "receipt-unavailable"
    assert detail["mined"] is True
    assert detail["block"] == 80
    assert detail["confirmations"] == 21
    assert detail["message_nonce"] is None


def test_transaction_detail_reports_a_mempool_transaction_as_pending():
    """tx-3: no receipt, tx known but not in a block."""
    rpc = EthRpc(
        "http://rpc.invalid",
        http_client=RoutedHttp(
            {
                "eth_getTransactionReceipt": None,
                "eth_getTransactionByHash": {"hash": "0xabc", "blockNumber": None},
            }
        ),
    )

    detail = l1.transaction_detail(rpc, "0xabc", head=100)

    assert detail["state"] == "pending"
    assert detail["mined"] is False
    assert detail["block"] is None


def test_transaction_detail_reports_a_missing_transaction():
    """tx-4: neither a receipt nor a transaction."""
    rpc = EthRpc(
        "http://rpc.invalid",
        http_client=RoutedHttp(
            {"eth_getTransactionReceipt": None, "eth_getTransactionByHash": None}
        ),
    )

    detail = l1.transaction_detail(rpc, "0xdead", head=100)

    assert detail["state"] == "not-found"
    assert detail["mined"] is False
    assert detail["confirmations"] is None


def test_transaction_detail_does_not_look_up_a_mined_tx_twice():
    """tx-5: the tx-by-hash fallback is only used when the receipt is absent."""
    http = RoutedHttp(
        {
            "eth_getTransactionReceipt": {"blockNumber": hex(1)},
            "eth_getTransactionByHash": None,
        }
    )
    rpc = EthRpc("http://rpc.invalid", http_client=http)

    l1.transaction_detail(rpc, "0xabc", head=2)

    assert [payload["method"] for payload in http.payloads] == [
        "eth_getTransactionReceipt"
    ]
