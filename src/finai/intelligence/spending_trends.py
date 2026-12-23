"""Month-over-month, year-over-year, linear trend, and spend velocity analyzer."""

from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable, Sequence

_CENT = Decimal("0.01")


@dataclass(frozen=True)
class SpendRecord:
    """Single categorized spending record used in trend aggregation."""

    posted_date: date
    category: str
    amount: Decimal  # negative debit or positive spend magnitude


@dataclass(frozen=True)
class CategoryTrend:
    """Multi-horizon trend summary for a single spending category."""

    category: str
    month_key: str  # YYYY-MM
    current_spend: Decimal
    previous_month_spend: Decimal | None
    mom_delta: Decimal | None
    mom_pct: float | None
    year_ago_spend: Decimal | None
    yoy_delta: Decimal | None
    yoy_pct: float | None
    rolling_3m_avg: Decimal
    rolling_6m_avg: Decimal
    slope_per_month: float
    direction: str  # "rising", "falling", "stable"


@dataclass(frozen=True)
class SpendVelocity:
    """Intra-month spending pace compared against a baseline monthly total."""

    category: str
    as_of_date: date
    days_elapsed: int
    days_in_month: int
    spend_to_date: Decimal
    daily_burn_rate: Decimal
    projected_month_end: Decimal
    baseline_monthly: Decimal
    pace_ratio: float | None  # > 1.0 means spending faster than baseline
    status: str  # "ahead", "on_pace", "behind"


@dataclass(frozen=True)
class TrendReport:
    """Portfolio-level spending trend report for a target month."""

    month_key: str
    total_current: Decimal
    total_previous_month: Decimal | None
    total_mom_pct: float | None
    categories: tuple[CategoryTrend, ...]
    top_increases: tuple[CategoryTrend, ...]
    top_decreases: tuple[CategoryTrend, ...]


def _q(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    idx = (year * 12 + (month - 1)) + delta
    return idx // 12, idx % 12 + 1


def _pct_change(current: Decimal, baseline: Decimal | None) -> float | None:
    if baseline is None or baseline == 0:
        return None
    return round(float((current - baseline) / baseline) * 100.0, 2)


def _ols_slope(values: Sequence[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    x_mean = (n - 1) / 2.0
    y_mean = sum(values) / n
    num = sum((i - x_mean) * (y - y_mean) for i, y in enumerate(values))
    den = sum((i - x_mean) ** 2 for i in range(n))
    return (num / den) if den else 0.0


def _classify_direction(slope: float, mean_val: float, threshold_pct: float = 0.04) -> str:
    if mean_val <= 0:
        return "stable"
    rel = slope / mean_val
    if rel > threshold_pct:
        return "rising"
    if rel < -threshold_pct:
        return "falling"
    return "stable"


class SpendingTrendAnalyzer:
    """Aggregate monthly category spend and compute trends and velocity."""

    def __init__(self, direction_threshold_pct: float = 0.04) -> None:
        self.direction_threshold_pct = direction_threshold_pct

    @staticmethod
    def _monthly_totals(records: Iterable[SpendRecord]) -> dict[str, dict[str, Decimal]]:
        totals: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: Decimal("0.00")))
        for rec in records:
            if rec.amount == 0:
                continue
            magnitude = abs(rec.amount)
            totals[rec.category][_month_key(rec.posted_date)] += magnitude
        return totals

    def analyze(
        self,
        records: Iterable[SpendRecord],
        target_year: int,
        target_month: int,
        top_n: int = 5,
    ) -> TrendReport:
        """Compute MoM, YoY, rolling averages, and OLS slope for ``target_year-target_month``."""
        by_cat = self._monthly_totals(records)
        target_key = f"{target_year:04d}-{target_month:02d}"
        prev_y, prev_m = _shift_month(target_year, target_month, -1)
        prev_key = f"{prev_y:04d}-{prev_m:02d}"
        yoy_y, yoy_m = _shift_month(target_year, target_month, -12)
        yoy_key = f"{yoy_y:04d}-{yoy_m:02d}"

        window_6 = [f"{y:04d}-{m:02d}" for y, m in (_shift_month(target_year, target_month, -k) for k in range(5, -1, -1))]
        window_3 = window_6[-3:]

        trends: list[CategoryTrend] = []
        total_current = Decimal("0.00")
        total_prev = Decimal("0.00")
        saw_prev = False

        for category, month_map in sorted(by_cat.items()):
            curr = _q(month_map.get(target_key, Decimal("0.00")))
            prev = _q(month_map[prev_key]) if prev_key in month_map else None
            yoy = _q(month_map[yoy_key]) if yoy_key in month_map else None
            if curr == 0 and prev is None and yoy is None:
                continue

            total_current += curr
            if prev is not None:
                total_prev += prev
                saw_prev = True

            vals_3 = [month_map.get(k, Decimal("0.00")) for k in window_3]
            vals_6 = [month_map.get(k, Decimal("0.00")) for k in window_6]
            avg_3 = _q(sum(vals_3, Decimal("0.00")) / Decimal(3))
            avg_6 = _q(sum(vals_6, Decimal("0.00")) / Decimal(6))

            float_6 = [float(v) for v in vals_6]
            slope = _ols_slope(float_6)
            mean_6 = sum(float_6) / len(float_6)
            direction = _classify_direction(slope, mean_6, self.direction_threshold_pct)

            mom_delta = _q(curr - prev) if prev is not None else None
            yoy_delta = _q(curr - yoy) if yoy is not None else None
            trends.append(
                CategoryTrend(
                    category=category,
                    month_key=target_key,
                    current_spend=curr,
                    previous_month_spend=prev,
                    mom_delta=mom_delta,
                    mom_pct=_pct_change(curr, prev),
                    year_ago_spend=yoy,
                    yoy_delta=yoy_delta,
                    yoy_pct=_pct_change(curr, yoy),
                    rolling_3m_avg=avg_3,
                    rolling_6m_avg=avg_6,
                    slope_per_month=round(slope, 2),
                    direction=direction,
                )
            )

        with_mom = [t for t in trends if t.mom_delta is not None]
        top_inc = tuple(sorted((t for t in with_mom if t.mom_delta > 0), key=lambda t: -t.mom_delta)[:top_n])
        top_dec = tuple(sorted((t for t in with_mom if t.mom_delta < 0), key=lambda t: t.mom_delta)[:top_n])
        prev_total_out = _q(total_prev) if saw_prev else None
        return TrendReport(
            month_key=target_key,
            total_current=_q(total_current),
            total_previous_month=prev_total_out,
            total_mom_pct=_pct_change(_q(total_current), prev_total_out),
            categories=tuple(sorted(trends, key=lambda t: -t.current_spend)),
            top_increases=top_inc,
            top_decreases=top_dec,
        )

    @staticmethod
    def compute_velocity(
        records: Iterable[SpendRecord],
        as_of_date: date,
        baselines: dict[str, Decimal],
    ) -> list[SpendVelocity]:
        """Project month-end spend from current intra-month burn pace."""
        days_in_month = calendar.monthrange(as_of_date.year, as_of_date.month)[1]
        elapsed = max(as_of_date.day, 1)
        mtd_by_cat: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        for rec in records:
            if (
                rec.posted_date.year == as_of_date.year
                and rec.posted_date.month == as_of_date.month
                and rec.posted_date <= as_of_date
            ):
                mtd_by_cat[rec.category] += abs(rec.amount)

        results: list[SpendVelocity] = []
        all_cats = sorted(set(mtd_by_cat.keys()) | set(baselines.keys()))
        for cat in all_cats:
            spend = _q(mtd_by_cat.get(cat, Decimal("0.00")))
            baseline = _q(baselines.get(cat, Decimal("0.00")))
            daily_burn = _q(spend / Decimal(elapsed))
            projected = _q(daily_burn * Decimal(days_in_month))
            if baseline > 0:
                pace = round(float(projected / baseline), 3)
                if pace > 1.10:
                    status = "ahead"
                elif pace < 0.85:
                    status = "behind"
                else:
                    status = "on_pace"
            else:
                pace = None
                status = "on_pace" if spend == 0 else "ahead"
            results.append(
                SpendVelocity(
                    category=cat,
                    as_of_date=as_of_date,
                    days_elapsed=elapsed,
                    days_in_month=days_in_month,
                    spend_to_date=spend,
                    daily_burn_rate=daily_burn,
                    projected_month_end=projected,
                    baseline_monthly=baseline,
                    pace_ratio=pace,
                    status=status,
                )
            )
        return results
