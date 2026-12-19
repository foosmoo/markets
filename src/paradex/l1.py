"""Minimal Ethereum JSON-RPC and ABI helpers for the deposit planner.

Nothing here signs: the module only reads chain state and encodes calldata, so
the CLI never needs an Ethereum private key. It stays on ``httpx`` rather than
pulling in web3.py, which keeps the dependency list identical to the rest of
the project.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Sequence

import httpx

DEFAULT_RPC_URL = "https://ethereum-rpc.publicnode.com"
GWEI: int = 10**9

# Nodes sometimes suggest a negligible tip. Pinning the plan's fee fields to
# that produces transactions that can sit unminned, so keep a small floor.
MIN_PRIORITY_FEE_WEI: int = 100_000_000  # 0.1 gwei

# Function selectors for the calls the planner makes.
SELECTOR_APPROVE = "095ea7b3"  # approve(address,uint256)
SELECTOR_ALLOWANCE = "dd62ed3e"  # allowance(address,address)
SELECTOR_BALANCE_OF = "70a08231"  # balanceOf(address)
SELECTOR_DECIMALS = "313ce567"  # decimals()
SELECTOR_DEPOSIT = "e2bbb158"  # deposit(uint256,uint256): legacy / single-token bridge
SELECTOR_DEPOSIT_TOKEN = (
    "0efe6a8b"  # deposit(address,uint256,uint256): multi-token bridge
)
SELECTOR_DEPOSIT_WITH_MESSAGE = (
    "be58b18e"  # depositWithMessage(address,uint256,uint256,uint256[])
)

_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")

# LogMessageToL2(address,uint256,uint256,uint256[],uint256,uint256) on the
# Starknet core contract: the L1->L2 message a deposit emits.
TOPIC_LOG_MESSAGE_TO_L2 = (
    "0xdb80dd488acf86d17c747445b0eabb5d57c541d3bd7b6b87af987858e5066b2b"
)


class RpcError(ValueError):
    """Raised when the RPC endpoint rejects a request or is unreachable."""


def normalise_address(address: str) -> str:
    """Validate an Ethereum address and return it lowercased."""
    text = address.strip()
    if not _ADDRESS_RE.match(text):
        raise RpcError(f"{address!r} is not a 0x-prefixed 20-byte Ethereum address")
    return text.lower()


def pad_uint(value: int) -> str:
    """Encode a non-negative integer as one 32-byte ABI word."""
    if value < 0:
        raise RpcError(f"cannot ABI-encode negative value {value}")
    if value >= 1 << 256:
        raise RpcError(f"value {value} does not fit in a uint256")
    return f"{value:064x}"


def pad_address(address: str) -> str:
    """Encode an address as one 32-byte ABI word."""
    return pad_uint(int(normalise_address(address), 16))


def _encode_call(selector: str, *words: str) -> str:
    return "0x" + selector + "".join(words)


def encode_balance_of(owner: str) -> str:
    return _encode_call(SELECTOR_BALANCE_OF, pad_address(owner))


def encode_allowance(owner: str, spender: str) -> str:
    return _encode_call(SELECTOR_ALLOWANCE, pad_address(owner), pad_address(spender))


def encode_decimals() -> str:
    return "0x" + SELECTOR_DECIMALS


def encode_approve(spender: str, amount: int) -> str:
    return _encode_call(SELECTOR_APPROVE, pad_address(spender), pad_uint(amount))


def encode_deposit(amount: int, l2_recipient: str | int) -> str:
    recipient = int(l2_recipient, 16) if isinstance(l2_recipient, str) else l2_recipient
    return _encode_call(SELECTOR_DEPOSIT, pad_uint(amount), pad_uint(recipient))


def encode_deposit_with_message(
    token: str,
    amount: int,
    l2_recipient: str | int,
    message: Sequence[int] = (),
) -> str:
    """Encode ``depositWithMessage(address token, uint256 amount, uint256 l2Recipient, uint256[] message)``.

    Paradex deposits route through this call with ``l2Recipient`` set to the
    Paraclear contract and the user's account carried in ``message``. Sending
    the account as the recipient instead leaves the deposit queued forever.
    """
    recipient = int(l2_recipient, 16) if isinstance(l2_recipient, str) else l2_recipient
    words = [pad_address(token), pad_uint(amount), pad_uint(recipient)]
    words.append(
        pad_uint(128)
    )  # offset to the dynamic array, past the 3 heads + this word
    words.append(pad_uint(len(message)))
    words.extend(pad_uint(item) for item in message)
    return "0x" + SELECTOR_DEPOSIT_WITH_MESSAGE + "".join(words)


def encode_token_deposit(token: str, amount: int, l2_recipient: str | int) -> str:
    """Encode ``deposit(address token, uint256 amount, uint256 l2Recipient)``.

    This is the deposit entry point on the 2.0 multi-token bridge. The older
    single-token bridge only has ``deposit(uint256,uint256)``, so callers should
    try both.
    """
    recipient = int(l2_recipient, 16) if isinstance(l2_recipient, str) else l2_recipient
    return _encode_call(
        SELECTOR_DEPOSIT_TOKEN,
        pad_address(token),
        pad_uint(amount),
        pad_uint(recipient),
    )


def transaction_detail(rpc: EthRpc, tx_hash: str, head: int) -> dict[str, Any]:
    """Where a transaction is, as far as this node can tell.

    The receipt is the source of truth for the outcome and the L1->L2 message
    nonce, but RPC providers prune old receipts. When the receipt is gone the
    transaction itself still answers "did it mine": a block number is on chain, a
    null one is in the mempool. Raising on an RPC error is deliberate — a node
    that cannot answer must not look like a dropped transaction.

    ``state`` is one of:

    - ``mined``: receipt present; outcome and nonce known.
    - ``receipt-unavailable``: on chain per the tx, but this node no longer keeps
      the receipt, so the outcome and nonce are unknown.
    - ``pending``: known to the node, not in a block yet.
    - ``not-found``: neither a receipt nor a transaction.
    """
    receipt = rpc.call("eth_getTransactionReceipt", [tx_hash])
    if not receipt:
        transaction = rpc.call("eth_getTransactionByHash", [tx_hash])
        if not transaction:
            return {
                "state": "not-found",
                "mined": False,
                "block": None,
                "confirmations": None,
                "message_nonce": None,
            }
        block_hex = transaction.get("blockNumber")
        if block_hex is None:
            return {
                "state": "pending",
                "mined": False,
                "block": None,
                "confirmations": None,
                "message_nonce": None,
            }
        block = int(block_hex, 16)
        return {
            "state": "receipt-unavailable",
            "mined": True,
            "block": block,
            "confirmations": head - block + 1 if head >= block else 0,
            "message_nonce": None,
        }

    block = int(receipt["blockNumber"], 16)
    nonce: int | None = None
    for log in receipt.get("logs") or []:
        topics = log.get("topics") or []
        if topics and str(topics[0]).lower() == TOPIC_LOG_MESSAGE_TO_L2:
            raw = log.get("data", "0x")[2:]
            words = [int(raw[i : i + 64], 16) for i in range(0, len(raw) - 63, 64)]
            # data is [payloadOffset, nonce, fee, ...], so the nonce is word 1
            if len(words) >= 2:
                nonce = words[1]
            break

    return {
        "state": "mined",
        "mined": True,
        "block": block,
        "confirmations": head - block + 1 if head >= block else 0,
        "message_nonce": nonce,
    }


@dataclass(frozen=True)
class FeeData:
    """Gas pricing snapshot used to upper-bound what a transaction can cost."""

    base_fee_wei: int
    priority_fee_wei: int
    max_fee_per_gas: int
    gas_price_wei: int

    @property
    def is_eip1559(self) -> bool:
        """True when the chain reported a base fee, so type-2 fields apply."""
        return self.base_fee_wei > 0

    def max_cost_wei(self, gas: int) -> int:
        return gas * self.max_fee_per_gas


class EthRpc:
    """Thin Ethereum JSON-RPC client limited to the calls the planner needs."""

    def __init__(
        self,
        url: str = DEFAULT_RPC_URL,
        timeout: float = 20.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.url = url
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            timeout=timeout, follow_redirects=True
        )
        self._request_id = 0

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> EthRpc:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def call(self, method: str, params: list[Any] | None = None) -> Any:
        """Issue one JSON-RPC request and return its ``result`` field."""
        self._request_id += 1
        payload = {
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": method,
            "params": params or [],
        }
        try:
            response = self._client.post(self.url, json=payload)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RpcError(f"{method} failed against {self.url}: {exc}") from exc

        try:
            body = response.json()
        except (json.JSONDecodeError, ValueError) as exc:
            raise RpcError(
                f"{method} returned a non-JSON response from {self.url}"
            ) from exc

        if not isinstance(body, dict):
            raise RpcError(f"{method} returned an unexpected payload: {body!r}")
        if body.get("error") is not None:
            raise RpcError(f"{method} rejected by {self.url}: {body['error']}")
        return body.get("result")

    def chain_id(self) -> int:
        result = self.call("eth_chainId")
        try:
            return int(result, 16)
        except (TypeError, ValueError) as exc:
            raise RpcError(f"eth_chainId returned {result!r}") from exc

    def block_number(self) -> int:
        return int(self.call("eth_blockNumber"), 16)

    def get_balance(self, address: str) -> int:
        return int(
            self.call("eth_getBalance", [normalise_address(address), "latest"]), 16
        )

    def get_code(self, address: str) -> str:
        result = self.call("eth_getCode", [normalise_address(address), "latest"])
        return str(result or "0x")

    def call_contract(self, to: str, data: str) -> str:
        result = self.call(
            "eth_call", [{"to": normalise_address(to), "data": data}, "latest"]
        )
        return str(result or "0x")

    def call_uint(self, to: str, data: str) -> int:
        result = self.call_contract(to, data)
        if result in ("0x", ""):
            return 0
        try:
            return int(result, 16)
        except ValueError as exc:
            raise RpcError(f"eth_call to {to} returned {result!r}") from exc

    def estimate_gas(self, *, sender: str, to: str, data: str, value: int = 0) -> int:
        tx: dict[str, Any] = {
            "from": normalise_address(sender),
            "to": normalise_address(to),
            "data": data,
        }
        if value:
            tx["value"] = hex(value)
        result = self.call("eth_estimateGas", [tx])
        try:
            return int(result, 16)
        except (TypeError, ValueError) as exc:
            raise RpcError(f"eth_estimateGas returned {result!r}") from exc

    def transaction_count(self, address: str) -> int:
        return int(
            self.call(
                "eth_getTransactionCount", [normalise_address(address), "latest"]
            ),
            16,
        )

    def fee_data(self) -> FeeData:
        """Return an EIP-1559 fee snapshot, falling back to legacy gas pricing."""
        block = self.call("eth_getBlockByNumber", ["latest", False]) or {}
        raw_base = block.get("baseFeePerGas") if isinstance(block, dict) else None
        base_fee = int(raw_base, 16) if raw_base else 0
        gas_price = int(self.call("eth_gasPrice"), 16)

        if not base_fee:
            return FeeData(0, gas_price, gas_price, gas_price)

        try:
            priority = int(self.call("eth_maxPriorityFeePerGas"), 16)
        except RpcError:
            priority = gas_price - base_fee
        priority = max(priority, MIN_PRIORITY_FEE_WEI)

        # Allow for a base fee rise over the next few blocks rather than
        # pinning to the current value.
        max_fee = base_fee * 2 + priority
        return FeeData(base_fee, priority, max_fee, gas_price)
