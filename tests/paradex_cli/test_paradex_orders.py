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


def test_notional_floors_to_size_increment_on_perp_and_spot():
    """not-1: notional / price floors to size_increment on PERP and SPOT without exceeding budget."""
    perp_spec = spec(
        symbol="BTC-USD-PERP",
        asset_kind="PERP",
        size_increment=Decimal("0.001"),
        price_tick=Decimal("0.1"),
    )
    # 710 / 47333.3 = 0.01500001... -> floors to 0.015 -> 0.015 * 47333.3 = 709.9995 <= 710
    prepared = orders.prepare(
        orders.OrderRequest(
            market="BTC-USD-PERP",
            side="buy",
            size=None,
            notional="710",
            price="47333.3",
        ),
        spec=perp_spec,
    )
    assert prepared.order.size == Decimal("0.015")
    assert prepared.notional == Decimal("0.015") * Decimal("47333.3")
    assert prepared.notional <= Decimal("710")
    assert prepared.size_source == "notional"
    assert prepared.requested_notional == Decimal("710")

    prev = orders.preview(prepared)
    assert prev["size"] == "0.015"
    assert prev["size_source"] == "notional"
    assert prev["requested_notional"] == "710"
    assert prev["notional"] == "709.9995"

    # Also works with --price mark on SPOT markets (and snaps mark first before dividing).
    spot_spec = orders.find_market(
        [
            {
                "symbol": "DIME-USD",
                "asset_kind": "SPOT",
                "order_size_increment": "1",
                "price_tick_size": "0.01",
                "min_notional": "10",
                "max_order_size": "100000",
            }
        ],
        "DIME-USD",
    )
    assert spot_spec.asset_kind == "SPOT"
    spot_prepared = orders.prepare(
        orders.OrderRequest(
            market="DIME-USD",
            side="buy",
            notional="25",
            price="mark",
        ),
        spec=spot_spec,
        mark=Decimal("0.333"),
    )
    # mark 0.333 snaps to 0.33; 25 / 0.33 = 75.7575... -> floors to 75; 75 * 0.33 = 24.75 <= 25
    assert spot_prepared.price == Decimal("0.33")
    assert spot_prepared.order.size == Decimal("75")
    assert spot_prepared.notional == Decimal("24.75")


def test_notional_rejects_option_sub_increment_max_size_and_conflicts():
    """not-2: OPTION rejection, sub-increment floor, > max_order_size, and size/notional conflicts."""
    option_spec = orders.find_market(
        [
            {
                "symbol": "BTC-USD-24SEP27-100000-C",
                "asset_kind": "OPTION",
                "order_size_increment": "0.001",
                "price_tick_size": "1",
                "min_notional": "20",
                "max_order_size": "100",
            }
        ],
        "BTC-USD-24SEP27-100000-C",
    )
    assert option_spec.asset_kind == "OPTION"
    with pytest.raises(ValueError, match="OPTION.*--size"):
        orders.prepare(
            orders.OrderRequest(
                market="BTC-USD-24SEP27-100000-C",
                side="buy",
                notional="500",
                price="925",
            ),
            spec=option_spec,
        )

    # Sub-increment notional: 1 increment = 0.001 * 50000 = 50 USD > 49.99 USD
    with pytest.raises(ValueError, match="order size increment"):
        orders.prepare(
            orders.OrderRequest(
                market="BTC-USD-PERP",
                side="buy",
                notional="49.99",
                price="50000",
            ),
            spec=spec(),
        )

    # Non-positive or non-numeric notional
    for bad in ("0", "-10", "abc"):
        with pytest.raises(ValueError, match="notional"):
            orders.prepare(
                orders.OrderRequest(
                    market="BTC-USD-PERP",
                    side="buy",
                    notional=bad,
                    price="50000",
                ),
                spec=spec(),
            )

    # Exceeds max_order_size (100 * 50000 = 5,000,000; 6,000,000 -> 120 > 100)
    with pytest.raises(ValueError, match="maximum order size 100"):
        orders.prepare(
            orders.OrderRequest(
                market="BTC-USD-PERP",
                side="buy",
                notional="6000000",
                price="50000",
            ),
            spec=spec(),
        )

    # Both --size and --notional, or neither
    with pytest.raises(ValueError, match="either --size or --notional"):
        orders.prepare(
            orders.OrderRequest(
                market="BTC-USD-PERP",
                side="buy",
                size="0.01",
                notional="500",
                price="50000",
            ),
            spec=spec(),
        )
    with pytest.raises(ValueError, match="either --size or --notional"):
        orders.prepare(
            orders.OrderRequest(
                market="BTC-USD-PERP",
                side="buy",
                size=None,
                notional=None,
                price="50000",
            ),
            spec=spec(),
        )


def test_merge_modify_fields_supports_notional_and_rejects_conflict():
    """modn-1 unit: merge_modify_fields clears inherited size when notional is supplied."""
    existing = {
        "id": "ord-42",
        "market": "BTC-USD-PERP",
        "side": "BUY",
        "type": "LIMIT",
        "size": "0.01",
        "price": "50000",
        "instruction": "POST_ONLY",
        "flags": [],
    }
    merged = orders.merge_modify_fields(
        existing,
        order_id="ord-42",
        notional="1250",
    )
    assert merged.size is None
    assert merged.notional == "1250"
    assert merged.price == "50000"
    assert merged.instruction == "POST_ONLY"

    with pytest.raises(ValueError, match="either --size or --notional"):
        orders.merge_modify_fields(
            existing,
            order_id="ord-42",
            size="0.02",
            notional="1000",
        )


def test_evaluate_bbo_spread_empty_unavailable_and_post_only_crossing():
    """bbo-1/bbo-2 unit: BBO spread math, empty/unavailable states, and POST_ONLY crossing check."""
    ok = orders.evaluate_bbo(
        {"bid": "47280", "bid_size": "0.5", "ask": "47320", "ask_size": "0.25"},
        side="buy",
        price=Decimal("47250"),
        instruction="POST_ONLY",
    )
    assert ok["bbo_status"] == "ok"
    assert ok["bbo"]["bid"] == "47280"
    assert ok["bbo"]["ask"] == "47320"
    assert ok["bbo"]["spread"] == "40"
    # 40 / 47300 * 10000 = 8.4566... -> 8.46 bps
    assert ok["bbo"]["spread_bps"] == "8.46"
    assert ok["post_only_crosses"] is False
    assert ok["bbo_warning"] is None

    # POST_ONLY buy at or above ask warns; GTC buy at or above ask does not warn.
    cross_buy = orders.evaluate_bbo(
        {"bid": "47280", "ask": "47320"},
        side="buy",
        price=Decimal("47320"),
        instruction="POST_ONLY",
    )
    assert cross_buy["post_only_crosses"] is True
    assert "POST_ONLY" in cross_buy["bbo_warning"]
    assert "47320" in cross_buy["bbo_warning"]

    cross_sell = orders.evaluate_bbo(
        {"bid": "47280", "ask": "47320"},
        side="sell",
        price=Decimal("47280"),
        instruction="POST_ONLY",
    )
    assert cross_sell["post_only_crosses"] is True
    assert "47280" in cross_sell["bbo_warning"]

    gtc_cross = orders.evaluate_bbo(
        {"bid": "47280", "ask": "47320"},
        side="buy",
        price=Decimal("47320"),
        instruction="GTC",
    )
    assert gtc_cross["post_only_crosses"] is False
    assert gtc_cross["bbo_warning"] is None

    # Empty testnet book (0 / 0)
    empty = orders.evaluate_bbo(
        {"bid": "0", "ask": "0", "bid_size": "0", "ask_size": "0"},
        side="buy",
        price=Decimal("45000"),
        instruction="POST_ONLY",
    )
    assert empty["bbo_status"] == "empty"
    assert empty["bbo"]["bid"] is None
    assert empty["bbo"]["ask"] is None
    assert empty["bbo"]["spread"] is None
    assert empty["post_only_crosses"] is False

    # Unavailable BBO fetch
    unavail = orders.evaluate_bbo(
        None,
        side="buy",
        price=Decimal("45000"),
        instruction="POST_ONLY",
        error="503 Service Unavailable",
    )
    assert unavail["bbo_status"] == "unavailable"
    assert unavail["bbo"] is None
    assert unavail["bbo_error"] == "503 Service Unavailable"
    assert unavail["post_only_crosses"] is False
