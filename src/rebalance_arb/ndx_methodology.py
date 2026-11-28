"""
Nasdaq-100 rebalance schedule and weighting constraints.

Follows the NDX Index Methodology and Nasdaq Index Weight Calculations guidelines (2026 editions):
  - Capped units are set to their constraint; all uncapped units share one adjustment factor.
  - Company-level constraints apply at every quarterly rebalance.
  - Security-level constraints additionally apply at the December reconstitution.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import cache

import exchange_calendars as xcals
import pandas as pd

COMPANY_TRIGGER_CAP = 0.24
COMPANY_CAP = 0.20
COHORT_THRESHOLD = 0.045
COHORT_TRIGGER = 0.48
COHORT_TARGET = 0.40
SECURITY_TRIGGER_CAP = 0.15
SECURITY_CAP = 0.14
TOP5_COUNT = 5
TOP5_TRIGGER = 0.40
TOP5_TARGET = 0.385
OUTSIDE_TOP5_CAP = 0.044
REBALANCE_MONTHS = (3, 6, 9, 12)
MAX_CONSTRAINT_PASSES = 20
EPS = 1e-12


@cache
def nyse_calendar() -> xcals.ExchangeCalendar:
    return xcals.get_calendar("XNYS")


def third_friday(year: int, month: int) -> date:
    d = date(year, month, 15)  # the third Friday always falls on the 15th-21st
    return d + timedelta(days=(4 - d.weekday()) % 7)


def last_trading_day_of_month(year: int, month: int) -> date:
    month_end = date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
    return (
        nyse_calendar()
        .date_to_session(pd.Timestamp(month_end), direction="previous")
        .date()
    )


@dataclass(frozen=True)
class RebalanceSchedule:
    reference_date: date  # last trading day of Feb/May/Aug/Nov; weights are set from this day's data
    announcement_date: (
        date  # after the close, six trading days before the effective date
    )
    trade_date: date  # last close before the effective date (normally the third Friday)
    effective_date: date  # market open on the first trading day after the third Friday

    @property
    def is_annual(self) -> bool:
        """December is the annual reconstitution, which adds security-level constraints."""
        return self.trade_date.month == 12


def schedule_for(year: int, month: int) -> RebalanceSchedule:
    if month not in REBALANCE_MONTHS:
        raise ValueError(
            f"Nasdaq-100 rebalances in months {REBALANCE_MONTHS}, not {month}"
        )
    cal = nyse_calendar()
    effective = cal.date_to_session(
        pd.Timestamp(third_friday(year, month) + timedelta(days=1)), direction="next"
    )
    return RebalanceSchedule(
        reference_date=last_trading_day_of_month(year, month - 1),
        announcement_date=cal.session_offset(effective, -6).date(),
        trade_date=cal.previous_session(effective).date(),
        effective_date=effective.date(),
    )


def next_rebalance(as_of: date) -> RebalanceSchedule:
    """The first rebalance whose trade date is on or after `as_of`."""
    year, month = as_of.year, as_of.month
    while True:
        quarter_month = next((m for m in REBALANCE_MONTHS if m >= month), None)
        if quarter_month is None:
            year, month = year + 1, 1
            continue
        schedule = schedule_for(year, quarter_month)
        if schedule.trade_date >= as_of:
            return schedule
        month = quarter_month + 1


def previous_rebalance(schedule: RebalanceSchedule) -> RebalanceSchedule:
    month = schedule.trade_date.month - 3
    year = schedule.trade_date.year
    if month < 1:
        year, month = year - 1, month + 12
    return schedule_for(year, month)


def cap_and_redistribute(
    weights: dict[str, float],
    caps: dict[str, float],
    total: float | None = None,
) -> dict[str, float]:
    """
    Sets every unit whose scaled weight would breach its cap to the cap, and scales all
    remaining units by one shared adjustment factor so the weights sum to `total`.
    """
    target = sum(weights.values()) if total is None else total
    capped: dict[str, float] = {}
    while True:
        free = {k: w for k, w in weights.items() if k not in capped}
        free_sum = sum(free.values())
        factor = (target - sum(capped.values())) / free_sum if free_sum > 0 else 0.0
        newly_capped = {
            k: caps[k]
            for k, w in free.items()
            if k in caps and w * factor > caps[k] + EPS
        }
        if not newly_capped:
            return {**{k: w * factor for k, w in free.items()}, **capped}
        capped.update(newly_capped)


def _normalize(weights: dict[str, float]) -> dict[str, float]:
    total = sum(weights.values())
    return {k: w / total for k, w in weights.items()}


def _scale_group_and_cap_rest(
    weights: dict[str, float],
    group: set[str],
    group_target: float,
    rest_cap: float,
) -> dict[str, float]:
    """Scales `group` to an aggregate weight, then caps everyone else (rank-order preservation)."""
    group_sum = sum(weights[k] for k in group)
    scaled = {k: weights[k] * group_target / group_sum for k in group}
    rest = {k: w for k, w in weights.items() if k not in group}
    rest = cap_and_redistribute(
        rest, {k: rest_cap for k in rest}, total=1.0 - group_target
    )
    return {**scaled, **rest}


def apply_company_constraints(
    company_weights: dict[str, float],
) -> tuple[dict[str, float], list[str]]:
    """
    Stage 1: if any company exceeds 24%, cap all companies at 20%.
    Stage 2: if companies above 4.5% sum to 48% or more, scale that cohort to 40%. To preserve rank
             order, no company outside the cohort may end above the smallest cohort weight.
    Repeated until neither constraint is breached.
    """
    w = _normalize(company_weights)
    applied: list[str] = []
    for _ in range(MAX_CONSTRAINT_PASSES):
        changed = False
        if max(w.values()) > COMPANY_TRIGGER_CAP + EPS:
            w = cap_and_redistribute(w, {k: COMPANY_CAP for k in w})
            applied.append(
                f"Company stage 1: a company exceeded {COMPANY_TRIGGER_CAP:.0%}, capped at {COMPANY_CAP:.0%}"
            )
            changed = True
        cohort = {k for k, v in w.items() if v > COHORT_THRESHOLD + EPS}
        cohort_sum = sum(w[k] for k in cohort)
        if cohort and cohort_sum >= COHORT_TRIGGER - EPS:
            floor = min(w[k] for k in cohort) * COHORT_TARGET / cohort_sum
            w = _scale_group_and_cap_rest(w, cohort, COHORT_TARGET, floor)
            applied.append(
                f"Company stage 2: {len(cohort)} companies above {COHORT_THRESHOLD:.1%} summed to "
                f"{cohort_sum:.2%}, scaled to {COHORT_TARGET:.0%}"
            )
            changed = True
        if not changed:
            break
    return w, applied


def apply_security_constraints(
    security_weights: dict[str, float],
) -> tuple[dict[str, float], list[str]]:
    """
    December only.
    Stage 1: if any security exceeds 15%, cap all securities at 14%.
    Stage 2: if the five largest securities sum to 40% or more, scale them to 38.5%; every other
             security is capped at the lesser of 4.4% or the fifth-largest weight.
    Repeated until neither constraint is breached.
    """
    w = _normalize(security_weights)
    applied: list[str] = []
    for _ in range(MAX_CONSTRAINT_PASSES):
        changed = False
        if max(w.values()) > SECURITY_TRIGGER_CAP + EPS:
            w = cap_and_redistribute(w, {k: SECURITY_CAP for k in w})
            applied.append(
                f"Security stage 1: a security exceeded {SECURITY_TRIGGER_CAP:.0%}, capped at {SECURITY_CAP:.0%}"
            )
            changed = True
        top = set(sorted(w, key=w.get, reverse=True)[:TOP5_COUNT])
        top_sum = sum(w[k] for k in top)
        if len(w) > TOP5_COUNT and top_sum >= TOP5_TRIGGER - EPS:
            fifth = min(w[k] for k in top) * TOP5_TARGET / top_sum
            w = _scale_group_and_cap_rest(
                w, top, TOP5_TARGET, min(OUTSIDE_TOP5_CAP, fifth)
            )
            applied.append(
                f"Security stage 2: top {TOP5_COUNT} summed to {top_sum:.2%}, scaled to {TOP5_TARGET:.1%}"
            )
            changed = True
        if not changed:
            break
    return w, applied


def aggregate_by_company(
    security_weights: dict[str, float], company_of: dict[str, str]
) -> dict[str, float]:
    out: dict[str, float] = {}
    for ticker, w in security_weights.items():
        company = company_of.get(ticker, ticker)
        out[company] = out.get(company, 0.0) + w
    return out


def special_rebalance_breaches(company_weights: dict[str, float]) -> list[str]:
    """End-of-day constraints whose breach can trigger an out-of-cycle special rebalance."""
    breaches = []
    largest = max(company_weights, key=company_weights.get)
    if company_weights[largest] > COMPANY_TRIGGER_CAP:
        breaches.append(
            f"{largest} weight {company_weights[largest]:.2%} exceeds {COMPANY_TRIGGER_CAP:.0%}"
        )
    cohort_sum = sum(v for v in company_weights.values() if v > COHORT_THRESHOLD)
    if cohort_sum > COHORT_TRIGGER:
        breaches.append(
            f"Companies above {COHORT_THRESHOLD:.1%} sum to {cohort_sum:.2%}, exceeding {COHORT_TRIGGER:.0%}"
        )
    return breaches


@dataclass
class WeightProjection:
    uncapped: dict[str, float]  # security weights from Modified Market Capitalization
    final: dict[str, float]  # security weights after the applicable constraints
    constraints_applied: list[str] = field(default_factory=list)


def project_weights(
    security_mmc: dict[str, float],
    company_of: dict[str, str],
    annual: bool,
) -> WeightProjection:
    """
    Projects post-rebalance security weights. Company-level constraints apply to each company's
    combined share classes, and each company's weight is split back across its securities pro rata.
    """
    uncapped = _normalize(security_mmc)
    company_initial = aggregate_by_company(uncapped, company_of)
    company_final, applied = apply_company_constraints(company_initial)

    final = {
        t: company_final[company_of.get(t, t)]
        * w
        / company_initial[company_of.get(t, t)]
        for t, w in uncapped.items()
    }
    if annual:
        final, security_applied = apply_security_constraints(final)
        applied += security_applied

    return WeightProjection(uncapped=uncapped, final=final, constraints_applied=applied)
