"""Pure order building and validation — no network.

Each test names the criterion it pins (ord-1..ord-9 in the order-lifecycle
spec). The CLI is only thin wiring over these; plan and place share the same
`prepare`, so a preview cannot disagree with what is submitted.
"""

from decimal import Decimal

import pytest

from paradex_cli import orders


def spec(**overrides):
    values = dict(
        symbol="BTC-USD-PERP",
        size_increment=Decimal("0.001"),
        price_tick=Decimal("0.1"),
        min_notional=Decimal("10"),
        max_order_size=Decimal("100"),
    )
    values.update(overrides)
    return orders.MarketSpec(**values)


def request(**overrides):
    values = dict(market="BTC-USD-PERP", side="buy", size="0.01", price="50000")
    values.update(overrides)
    return orders.OrderRequest(**values)


def test_build_order_is_a_limit_gtc_order():
    """ord-1: LIMIT, GTC, the given side, the price as a Decimal."""
    order = orders.build_order(
        market="BTC-USD-PERP",
        side="sell",
        size=Decimal("0.01"),
        price=Decimal("50000"),
        client_id="c-1",
    )

    assert order.order_type is orders.OrderType.Limit
    assert order.instruction == "GTC"
    assert order.order_side is orders.OrderSide.Sell
    assert order.limit_price == Decimal("50000")
    assert order.market == "BTC-USD-PERP"


def test_market_orders_are_rejected_with_a_reason():
    """ord-2: only limit orders; a market order explains why."""
    with pytest.raises(ValueError, match="only limit orders"):
        orders.prepare(request(type="market"), spec=spec())

    with pytest.raises(ValueError, match="only limit orders"):
        orders.resolve_order_type("market")


def test_size_must_be_a_multiple_of_the_increment():
    """ord-3: the increment is enforced and named."""
    with pytest.raises(ValueError, match="order size increment 0.001"):
        orders.prepare(request(size="0.0015"), spec=spec())

    assert orders.validate_size(spec(), "0.003") == Decimal("0.003")


def test_price_must_be_a_multiple_of_the_tick():
    """ord-4: the tick is enforced and named."""
    with pytest.raises(ValueError, match="price tick 0.1"):
        orders.prepare(request(price="50000.05"), spec=spec())

    assert orders.validate_price(spec(), "50000.1") == Decimal("50000.1")


def test_price_mark_uses_the_mark():
    """ord-5: --price mark takes the mark and the preview says so."""
    prepared = orders.prepare(
        request(price="mark"), spec=spec(), mark=Decimal("52000.0")
    )

    assert prepared.price == Decimal("52000.0")
    assert prepared.price_source == "mark"
    assert orders.preview(prepared)["price_source"] == "mark"


def test_limit_requires_a_price():
    """ord-6: no price is rejected; no default is invented."""
    with pytest.raises(ValueError, match="needs --price"):
        orders.prepare(request(price=None), spec=spec())


def test_client_id_is_generated_or_honoured():
    """ord-7: absent means generated; given means used unchanged."""
    generated = orders.resolve_client_id(None)
    assert generated and generated != orders.resolve_client_id(None)

    assert orders.resolve_client_id("my-retry-id") == "my-retry-id"
    assert (
        orders.prepare(request(client_id="my-retry-id"), spec=spec()).client_id
        == "my-retry-id"
    )


def test_reduce_only_reaches_the_order():
    """ord-8: --reduce-only is carried by the SDK order."""
    prepared = orders.prepare(request(reduce_only=True), spec=spec())

    assert prepared.order.reduce_only is True
    assert orders.prepare(request(), spec=spec()).order.reduce_only is False


def test_preview_reports_notional_and_collateral():
    """ord-9: notional is size x price as a Decimal string; collateral is included."""
    prepared = orders.prepare(request(size="0.01", price="50000"), spec=spec())

    preview = orders.preview(prepared, free_collateral="123.45")

    assert preview["notional"] == str(Decimal("0.01") * Decimal("50000"))
    assert preview["price"] == "50000"
    assert preview["free_collateral"] == "123.45"


def test_find_market_reads_the_spec_and_rejects_an_unknown_one():
    """cli-5 support: the market spec comes from /markets, unknown markets raise."""
    results = [
        {
            "symbol": "ETH-USD-PERP",
            "order_size_increment": "0.01",
            "price_tick_size": "0.1",
        },
        {
            "symbol": "BTC-USD-PERP",
            "order_size_increment": "0.00001",
            "price_tick_size": "0.1",
            "min_notional": "10",
        },
    ]

    found = orders.find_market(results, "BTC-USD-PERP")
    assert found.size_increment == Decimal("0.00001")
    assert found.min_notional == Decimal("10")

    with pytest.raises(ValueError, match="no market 'NOPE-USD-PERP'"):
        orders.find_market(results, "NOPE-USD-PERP")


def test_side_is_validated():
    assert orders.parse_side("SELL") == "sell"
    with pytest.raises(ValueError, match="side must be buy or sell"):
        orders.parse_side("sideways")


def test_price_mark_is_snapped_to_the_tick():
    """ord-5: a mark that is off-tick is rounded to a valid price, not rejected."""
    prepared = orders.prepare(
        request(price="mark"), spec=spec(), mark=Decimal("52000.123456")
    )

    assert prepared.price == Decimal("52000.1")
    assert prepared.price_source == "mark"


def test_size_above_the_market_maximum_is_rejected():
    """chk-1: a price-independent size bound is enforced and named."""
    with pytest.raises(ValueError, match="maximum order size 100"):
        orders.prepare(request(size="101"), spec=spec())


def test_size_at_the_maximum_is_accepted():
    """chk-2."""
    assert orders.validate_size(spec(), "100") == Decimal("100")


def test_instruction_parsing_and_order_preview():
    """inst-1: GTC, POST_ONLY (or post-only), and IOC normalise; unknown instructions fail."""
    assert orders.parse_instruction(None) == "GTC"
    assert orders.parse_instruction("") == "GTC"
    assert orders.parse_instruction("gtc") == "GTC"
    assert orders.parse_instruction("post_only") == "POST_ONLY"
    assert orders.parse_instruction("post-only") == "POST_ONLY"
    assert orders.parse_instruction(" IOC ") == "IOC"

    for bad in ("FOK", "RPI", "bogus"):
        with pytest.raises(ValueError, match="instruction"):
            orders.parse_instruction(bad)

    prepared = orders.prepare(request(instruction="post-only"), spec=spec())
    assert prepared.order.instruction == "POST_ONLY"
    assert orders.preview(prepared)["instruction"] == "POST_ONLY"


def test_build_order_forwards_order_id_for_modify():
    """mod-1 unit: Order.id and dump_to_dict()['id'] are set when order_id is supplied."""
    created = orders.prepare(request(), spec=spec())
    assert created.order.id is None
    assert "id" not in created.order.dump_to_dict()

    modified = orders.prepare(request(order_id="ord-42"), spec=spec())
    assert modified.order.id == "ord-42"
    assert modified.order.dump_to_dict()["id"] == "ord-42"


def test_merge_modify_fields_inherits_and_rejects_mismatches():
    """mod-2/mod-3 unit: partial modify inherits open-order fields and rejects bad inputs."""
    existing = {
        "id": "ord-42",
        "market": "BTC-USD-PERP",
        "side": "SELL",
        "type": "LIMIT",
        "size": "0.025",
        "price": "49000.5",
        "instruction": "POST_ONLY",
        "flags": ["REDUCE_ONLY"],
    }

    price_only = orders.merge_modify_fields(
        existing,
        order_id="ord-42",
        price="49500.0",
    )
    assert price_only == orders.OrderRequest(
        market="BTC-USD-PERP",
        side="sell",
        size="0.025",
        price="49500.0",
        type="limit",
        client_id=None,
        reduce_only=True,
        instruction="POST_ONLY",
        order_id="ord-42",
    )

    size_only = orders.merge_modify_fields(
        existing,
        order_id="ord-42",
        size="0.05",
        instruction="ioc",
        reduce_only=False,
    )
    assert size_only.price == "49000.5"
    assert size_only.size == "0.05"
    assert size_only.instruction == "IOC"
    assert size_only.reduce_only is False

    with pytest.raises(ValueError, match="--price or --size"):
        orders.merge_modify_fields(existing, order_id="ord-42")

    with pytest.raises(ValueError, match="BTC-USD-PERP"):
        orders.merge_modify_fields(
            existing, order_id="ord-42", market="ETH-USD-PERP", price="3000"
        )

    with pytest.raises(ValueError, match="sell"):
        orders.merge_modify_fields(
            existing, order_id="ord-42", side="buy", price="49500"
        )

    with pytest.raises(ValueError, match="only limit"):
        orders.merge_modify_fields(
            {**existing, "type": "STOP_MARKET"}, order_id="ord-42", price="49500"
        )
