from datetime import date

import pytest

from quant.rebalance_arb.ndx_methodology import (
    apply_company_constraints,
    apply_security_constraints,
    cap_and_redistribute,
    next_rebalance,
    previous_rebalance,
    project_weights,
    schedule_for,
    special_rebalance_breaches,
    third_friday,
)


def test_third_friday():
    assert third_friday(2026, 12) == date(2026, 12, 18)
    assert third_friday(2026, 9) == date(2026, 9, 18)
    assert third_friday(2027, 3) == date(2027, 3, 19)


def test_december_2026_schedule():
    s = schedule_for(2026, 12)
    assert s.reference_date == date(2026, 11, 30)
    assert s.announcement_date == date(2026, 12, 11)
    assert s.trade_date == date(2026, 12, 18)
    assert s.effective_date == date(2026, 12, 21)
    assert s.is_annual


def test_schedule_when_third_friday_is_good_friday():
    # 21 March 2008 was both the third Friday and Good Friday
    s = schedule_for(2008, 3)
    assert s.trade_date == date(2008, 3, 20)
    assert s.effective_date == date(2008, 3, 24)
    assert not s.is_annual


def test_next_and_previous_rebalance():
    assert next_rebalance(date(2026, 11, 21)).trade_date == date(2026, 12, 18)
    assert next_rebalance(date(2026, 12, 18)).trade_date == date(2026, 12, 18)
    assert next_rebalance(date(2026, 12, 19)).trade_date == date(2027, 3, 19)
    assert previous_rebalance(schedule_for(2026, 12)).trade_date == date(2026, 9, 18)
    assert previous_rebalance(schedule_for(2027, 3)).trade_date == date(2026, 12, 18)


def test_cap_and_redistribute_shares_one_adjustment_factor():
    out = cap_and_redistribute(
        {"a": 0.5, "b": 0.3, "c": 0.2}, {"a": 0.4, "b": 0.4, "c": 0.4}
    )
    assert out == pytest.approx({"a": 0.4, "b": 0.36, "c": 0.24})


def test_no_constraints_bind_leaves_weights_unchanged():
    weights = {f"c{i}": 1.0 for i in range(50)}
    out, applied = apply_company_constraints(weights)
    assert applied == []
    assert out == pytest.approx({k: 0.02 for k in weights})


def test_company_stage1_caps_at_20_percent():
    weights = {"big": 0.30, **{f"c{i}": 0.70 / 35 for i in range(35)}}
    out, applied = apply_company_constraints(weights)
    assert out["big"] == pytest.approx(0.20)
    assert sum(out.values()) == pytest.approx(1.0)
    assert applied and applied[0].startswith("Company stage 1")


def test_company_stage2_scales_cohort_to_40_percent():
    weights = {
        **{f"big{i}": 0.055 for i in range(10)},
        **{f"c{i}": 0.01 for i in range(45)},
    }
    out, applied = apply_company_constraints(weights)
    assert sum(out[f"big{i}"] for i in range(10)) == pytest.approx(0.40)
    assert out["big0"] == pytest.approx(0.04)
    assert out["c0"] == pytest.approx(0.60 / 45)
    assert sum(out.values()) == pytest.approx(1.0)
    assert any(a.startswith("Company stage 2") for a in applied)


def test_company_stage2_preserves_rank_order_for_names_just_below_threshold():
    weights = {
        **{f"big{i}": 0.06 for i in range(8)},
        "near": 0.044,
        **{f"c{i}": 0.476 / 40 for i in range(40)},
    }
    out, _ = apply_company_constraints(weights)
    smallest_cohort = min(out[f"big{i}"] for i in range(8))
    assert out["near"] <= smallest_cohort + 1e-12
    assert out["near"] >= max(out[f"c{i}"] for i in range(40))
    assert sum(out.values()) == pytest.approx(1.0)


def test_security_stage1_caps_at_14_percent():
    weights = {"huge": 0.16, **{f"s{i}": 0.84 / 40 for i in range(40)}}
    out, applied = apply_security_constraints(weights)
    assert out["huge"] == pytest.approx(0.14)
    assert applied[0].startswith("Security stage 1")


def test_security_stage2_scales_top5_and_caps_the_rest():
    weights = {
        **{f"top{i}": 0.09 for i in range(5)},
        "sixth": 0.05,
        **{f"s{i}": 0.50 / 50 for i in range(50)},
    }
    out, applied = apply_security_constraints(weights)
    assert sum(out[f"top{i}"] for i in range(5)) == pytest.approx(0.385)
    assert out["sixth"] == pytest.approx(0.044)
    assert sum(out.values()) == pytest.approx(1.0)
    assert any(a.startswith("Security stage 2") for a in applied)


def test_project_weights_combines_share_classes_for_company_constraints():
    # Two Alphabet classes at 13% each: neither breaches 24% alone, but together they do
    mmc = {"GOOGL": 13.0, "GOOG": 13.0, **{f"s{i}": 74.0 / 40 for i in range(40)}}
    company_of = {"GOOGL": "Alphabet Inc.", "GOOG": "Alphabet Inc."}
    projection = project_weights(mmc, company_of, annual=False)

    assert projection.final["GOOGL"] + projection.final["GOOG"] == pytest.approx(0.20)
    assert projection.final["GOOGL"] == pytest.approx(projection.final["GOOG"])
    assert projection.uncapped["GOOGL"] == pytest.approx(0.13)


def test_project_weights_applies_security_constraints_only_in_december():
    mmc = {
        **{f"top{i}": 9.0 for i in range(5)},
        **{f"s{i}": 55.0 / 55 for i in range(55)},
    }
    quarterly = project_weights(mmc, {}, annual=False)
    annual = project_weights(mmc, {}, annual=True)

    assert quarterly.final == pytest.approx(quarterly.uncapped)
    assert sum(annual.final[f"top{i}"] for i in range(5)) == pytest.approx(0.385)


def test_special_rebalance_breaches():
    assert (
        special_rebalance_breaches({"a": 0.10, **{f"c{i}": 0.03 for i in range(30)}})
        == []
    )
    assert len(special_rebalance_breaches({"a": 0.25, "b": 0.75})) == 2
    assert special_rebalance_breaches(
        {**{f"c{i}": 0.05 for i in range(10)}, "rest": 0.0}
    ) == ["Companies above 4.5% sum to 50.00%, exceeding 48%"]
