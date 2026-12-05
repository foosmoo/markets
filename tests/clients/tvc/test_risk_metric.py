"""The Relative Risk Metric reimplementation and the offset/cycle analysis.

The metric math is pure, so it is pinned here against the closed form and
against a constant series; the opt-in live test
(``test_risk_metric_e2e.py``) pins it against the Pine script itself.
"""

from __future__ import annotations

import json
import math

import pytest

from clients.tvc import risk_metric
from clients.tvc.risk_metric import Bar, RiskMetricError


def _bars(closes, start: int = 1_500_000_000) -> list[Bar]:
    return [
        Bar(t=start + i * risk_metric.WEEK, open=c, high=c, low=c, close=c, volume=0.0)
        for i, c in enumerate(closes)
    ]


def test_sma_warms_up_then_averages() -> None:
    assert risk_metric.sma([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5]


def test_sma_rejects_nonpositive_length() -> None:
    with pytest.raises(ValueError):
        risk_metric.sma([1, 2, 3], 0)


def test_scaling_factor_is_baseline_plus_one_at_the_offset() -> None:
    assert risk_metric.scaling_factor(242, 242) == pytest.approx(1.9)


def test_metric_is_none_before_the_sma_is_ready() -> None:
    metric = risk_metric.relative_risk_metric([100.0] * 45, offset=242)
    assert metric[:39] == [None] * 39
    assert metric[39] is not None


def test_constant_series_matches_the_closed_form() -> None:
    # close == SMA, so the metric reduces to ln(4) / ln(14 * scaling_factor).
    metric = risk_metric.relative_risk_metric([100.0] * 300, offset=242)
    assert metric[44] == pytest.approx(0.37845, abs=1e-4)
    assert metric[242] == pytest.approx(0.42254, abs=1e-4)
    assert metric[242] == pytest.approx(math.log(4) / math.log(14 * 1.9))


def test_metric_is_none_for_a_nonpositive_close() -> None:
    closes = [100.0] * 45
    closes[44] = 0.0
    metric = risk_metric.relative_risk_metric(closes, offset=242)
    assert metric[44] is None


def test_raising_the_offset_lowers_the_early_metric() -> None:
    closes = [100.0 + i for i in range(300)]
    early = risk_metric.relative_risk_metric(closes, offset=100)
    late = risk_metric.relative_risk_metric(closes, offset=800)
    assert late[44] < early[44]


def test_era_stats_reports_the_spread() -> None:
    bars = _bars([100.0] * 4)
    metric = [0.2, 0.4, 0.4, 0.6]
    eras = (("all", bars[0].date, "2100-01-01"),)
    stats = risk_metric.era_stats(bars, metric, eras)
    assert stats[0]["n"] == 4
    assert stats[0]["min"] == 0.2
    assert stats[0]["max"] == 0.6
    assert stats[0]["std"] == pytest.approx(0.141421, abs=1e-5)


def test_era_stats_handles_an_empty_window() -> None:
    bars = _bars([100.0] * 60)
    metric = risk_metric.relative_risk_metric([b.close for b in bars], offset=242)
    stats = risk_metric.era_stats(
        bars, metric, (("empty", "2100-01-01", "2101-01-01"),)
    )
    assert stats[0]["n"] == 0 and stats[0]["std"] is None


def test_cycle_readings_snap_to_the_nearest_bar() -> None:
    bars = _bars([100.0] * 300)
    metric = risk_metric.relative_risk_metric([b.close for b in bars], offset=242)
    rows = risk_metric.cycle_readings(bars, metric, (("probe", bars[100].date),))
    assert rows[0]["date"] == bars[100].date
    assert rows[0]["metric"] == metric[100]


def test_fetch_ohlcv_parses_bars_and_normalises_milliseconds() -> None:
    payload = {
        "success": True,
        "bars": [{"t": 1_500_000_000_000, "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5}],
    }
    bars = risk_metric.fetch_ohlcv("INDEX:BTCUSD", call=lambda tool, args: payload)
    assert bars[0].close == 1.5
    assert bars[0].t == 1_500_000_000  # milliseconds folded back to seconds


def test_fetch_ohlcv_rejects_a_non_mapping_payload() -> None:
    with pytest.raises(RiskMetricError, match="unexpected payload"):
        risk_metric.fetch_ohlcv("X", call=lambda tool, args: "not a mapping")


def test_fetch_ohlcv_raises_on_an_error_envelope() -> None:
    payload = {"success": False, "error": "REJECTED: no data"}
    with pytest.raises(RiskMetricError, match="REJECTED"):
        risk_metric.fetch_ohlcv("X", call=lambda tool, args: payload)


def test_fetch_ohlcv_raises_on_empty_bars() -> None:
    with pytest.raises(RiskMetricError, match="no bars"):
        risk_metric.fetch_ohlcv(
            "X", call=lambda tool, args: {"success": True, "bars": []}
        )


def test_run_prints_tables(monkeypatch, capsys) -> None:
    bars = _bars([100.0 + i for i in range(300)])
    monkeypatch.setattr(risk_metric, "fetch_ohlcv", lambda *a, **k: bars)
    assert risk_metric.run(symbol="INDEX:BTCUSD", offsets=[242, 444]) == 0
    out = capsys.readouterr().out
    assert "offset" in out and "o242" in out and "o444" in out


def test_run_reports_a_fetch_failure(monkeypatch, capsys) -> None:
    def boom(*args, **kwargs):
        raise RiskMetricError("no bars")

    monkeypatch.setattr(risk_metric, "fetch_ohlcv", boom)
    assert risk_metric.run(symbol="X") == 1
    assert "error: no bars" in capsys.readouterr().err


def test_run_json_output(monkeypatch, capsys) -> None:
    monkeypatch.setattr(risk_metric, "fetch_ohlcv", lambda *a, **k: _bars([100.0] * 60))
    assert risk_metric.run(symbol="X", offsets=[242], as_json=True) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["symbol"] == "X" and payload["bars"] == 60


def test_run_writes_a_plot(monkeypatch, tmp_path) -> None:
    pytest.importorskip("matplotlib")
    monkeypatch.setattr(
        risk_metric,
        "fetch_ohlcv",
        lambda *a, **k: _bars([100.0 + (i % 50) for i in range(60)]),
    )
    out = tmp_path / "run.png"
    assert risk_metric.run(symbol="X", offsets=[242], plot=str(out)) == 0
    assert out.exists()


def test_main_runs(monkeypatch, capsys) -> None:
    monkeypatch.setattr(risk_metric, "fetch_ohlcv", lambda *a, **k: _bars([100.0] * 60))
    assert risk_metric.main(["--symbol", "INDEX:BTCUSD", "--offsets", "242"]) == 0
    assert "o242" in capsys.readouterr().out


def test_fetch_ohlcv_defaults_to_the_client(monkeypatch) -> None:
    from mcp.types import CallToolResult, TextContent

    seen: dict = {}

    async def fake_call_tool(url, tool, arguments, *, limit=None):
        seen.update(url=url, tool=tool, arguments=arguments, limit=limit)
        body = {"success": True, "bars": [{"t": 1, "o": 1, "h": 2, "l": 1, "c": 3}]}
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(body))])

    monkeypatch.setattr("clients.tvc.client.call_tool", fake_call_tool)
    bars = risk_metric.fetch_ohlcv("X", url="http://mcp", limit=7)
    assert bars[0].close == 3.0
    assert seen["tool"] == "mcp-tv-get-ohlcv"
    assert seen["limit"] == 7
    assert seen["arguments"]["symbol"] == "X"


def test_plot_overlay_writes_a_png(tmp_path) -> None:
    pytest.importorskip("matplotlib")
    bars = _bars([100.0 + (i % 50) for i in range(300)])
    metric = risk_metric.relative_risk_metric([b.close for b in bars], offset=242)
    out = tmp_path / "risk.png"
    risk_metric.plot_overlay(bars, [(242, metric)], out)
    assert out.exists() and out.stat().st_size > 0
