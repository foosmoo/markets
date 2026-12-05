"""The anchor sweep, cycle readings and rendering."""

from __future__ import annotations

import pytest

from quant.risk import report
from quant.risk.candles import Bar
from quant.risk.errors import RiskMetricError
from quant.risk.metric import DEFAULT_ANCHOR, relative_risk_metric


def _bars(closes, start: int = 1_500_000_000) -> list[Bar]:
    return [
        Bar(t=start + i * 604_800, open=c, high=c, low=c, close=c, volume=0.0)
        for i, c in enumerate(closes)
    ]


def _times(bars) -> list[int]:
    return [bar.t for bar in bars]


def test_resolve_anchor_handles_date_chart_start_and_static() -> None:
    bars = _bars([100.0] * 3)
    assert report.resolve_anchor("2016-04-04", bars) == DEFAULT_ANCHOR
    assert report.resolve_anchor("chart-start", bars) == bars[0].t
    assert report.resolve_anchor("static", bars) is None
    assert report.resolve_anchor(None, bars) is None


def test_resolve_anchor_rejects_a_bad_spec() -> None:
    bars = _bars([100.0] * 3)
    with pytest.raises(RiskMetricError, match="invalid anchor"):
        report.resolve_anchor("nope", bars)


def test_era_stats_reports_the_spread() -> None:
    bars = _bars([100.0] * 4)
    stats = report.era_stats(
        bars, [0.2, 0.4, 0.4, 0.6], (("all", bars[0].date, "2100-01-01"),)
    )
    assert stats[0]["n"] == 4
    assert stats[0]["min"] == 0.2
    assert stats[0]["max"] == 0.6
    assert stats[0]["std"] == pytest.approx(0.141421, abs=1e-5)


def test_era_stats_handles_an_empty_window() -> None:
    bars = _bars([100.0] * 60)
    metric = relative_risk_metric(
        [b.close for b in bars], _times(bars), anchor=DEFAULT_ANCHOR
    )
    stats = report.era_stats(bars, metric, (("empty", "2100-01-01", "2101-01-01"),))
    assert stats[0]["n"] == 0 and stats[0]["std"] is None


def test_cycle_readings_snap_to_the_nearest_bar() -> None:
    bars = _bars([100.0] * 300)
    metric = relative_risk_metric(
        [b.close for b in bars], _times(bars), anchor=DEFAULT_ANCHOR
    )
    rows = report.cycle_readings(bars, metric, (("probe", bars[100].date),))
    assert rows[0]["date"] == bars[100].date
    assert rows[0]["metric"] == metric[100]


def test_analyse_labels_columns_by_anchor_spec() -> None:
    bars = _bars([100.0 + (i % 20) for i in range(300)])
    result = report.analyse("X", bars, ["2016-04-04", "static"])
    assert "anchor" in result["text"]
    assert "2016-04-04" in result["text"] and "static" in result["text"]
    payload = result["json"]
    assert payload["symbol"] == "X" and payload["bars"] == 300
    assert {row["anchor"] for row in payload["era_std"]} == {"2016-04-04", "static"}
    assert len(result["series"]) == 2
    assert result["baseline"] is not None
    assert result["smoothed"] is None


def test_analyse_can_smooth_the_primary_series() -> None:
    bars = _bars([100.0 + (i % 20) for i in range(60)])
    result = report.analyse(
        "X", bars, [DEFAULT_ANCHOR], smoothing="SMA", smoothing_len=10
    )
    assert result["smoothed"] is not None


def test_render_table_handles_none_and_missing() -> None:
    out = report.render_table(
        ["a", "b"], [{"a": 1.0, "b": None}, {"a": 2.5, "b": True}]
    )
    assert out.splitlines()[0].split() == ["a", "b"]
    assert "true" in out


def test_plot_overlay_writes_a_png(tmp_path) -> None:
    pytest.importorskip("matplotlib")
    bars = _bars([100.0 + (i % 50) for i in range(300)])
    times = _times(bars)
    metric = relative_risk_metric([b.close for b in bars], times, anchor=DEFAULT_ANCHOR)
    baseline = report.baseline_risk_metric(times, anchor=DEFAULT_ANCHOR)
    out = tmp_path / "risk.png"
    report.plot_overlay(bars, [("d", metric)], out, baseline=baseline)
    assert out.exists() and out.stat().st_size > 0
