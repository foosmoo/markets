"""The offset sweep, cycle readings and rendering."""

from __future__ import annotations

import pytest

from quant.risk import report
from quant.risk.candles import Bar
from quant.risk.metric import relative_risk_metric


def _bars(closes, start: int = 1_500_000_000) -> list[Bar]:
    return [
        Bar(t=start + i * 604_800, open=c, high=c, low=c, close=c, volume=0.0)
        for i, c in enumerate(closes)
    ]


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
    metric = relative_risk_metric([b.close for b in bars], offset=242)
    stats = report.era_stats(bars, metric, (("empty", "2100-01-01", "2101-01-01"),))
    assert stats[0]["n"] == 0 and stats[0]["std"] is None


def test_cycle_readings_snap_to_the_nearest_bar() -> None:
    bars = _bars([100.0] * 300)
    metric = relative_risk_metric([b.close for b in bars], offset=242)
    rows = report.cycle_readings(bars, metric, (("probe", bars[100].date),))
    assert rows[0]["date"] == bars[100].date
    assert rows[0]["metric"] == metric[100]


def test_analyse_returns_text_and_json() -> None:
    bars = _bars([100.0 + i for i in range(300)])
    result = report.analyse("X", bars, [242, 444])
    assert "o242" in result["text"] and "o444" in result["text"]
    payload = result["json"]
    assert payload["symbol"] == "X" and payload["bars"] == 300
    assert {row["offset"] for row in payload["era_std"]} == {242, 444}
    assert any("o242" in row for row in payload["cycle_readings"])


def test_render_table_handles_none_and_missing() -> None:
    out = report.render_table(
        ["a", "b"], [{"a": 1.0, "b": None}, {"a": 2.5, "b": True}]
    )
    assert out.splitlines()[0].split() == ["a", "b"]
    assert "true" in out


def test_plot_overlay_writes_a_png(tmp_path) -> None:
    pytest.importorskip("matplotlib")
    bars = _bars([100.0 + (i % 50) for i in range(300)])
    metric = relative_risk_metric([b.close for b in bars], offset=242)
    out = tmp_path / "risk.png"
    report.plot_overlay(bars, [(242, metric)], out)
    assert out.exists() and out.stat().st_size > 0
