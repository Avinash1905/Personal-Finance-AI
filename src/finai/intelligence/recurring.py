"""Recurring bill and subscription detection via inter-arrival interval clustering."""

from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from statistics import median
from typing import Iterable, Sequence

_CENT = Decimal("0.01")


class Cadence(str, Enum):
    """Supported recurring payment cadences."""

    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    SEMIMONTHLY = "semimonthly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUAL = "annual"


_CADENCE_WINDOWS: tuple[tuple[Cadence, int, int, Decimal], ...] = (
    (Cadence.WEEKLY, 6, 8, Decimal("52") / Decimal("12")),
    (Cadence.BIWEEKLY, 12, 16, Decimal("26") / Decimal("12")),
    (Cadence.SEMIMONTHLY, 14, 17, Decimal("2")),
    (Cadence.MONTHLY, 26, 35, Decimal("1")),
    (Cadence.QUARTERLY, 84, 98, Decimal("1") / Decimal("3")),
    (Cadence.ANNUAL, 350, 380, Decimal("1") / Decimal("12")),
)


@dataclass(frozen=True)
class RecurringInput:
    """Minimal transaction shape required for recurring-series detection."""

    transaction_id: str
    merchant_key: str
    merchant_name: str
    posted_date: date
    amount: Decimal
    category: str | None = None


@dataclass(frozen=True)
class RecurringSeries:
    """Detected recurring bill or subscription series."""

    merchant_key: str
    merchant_name: str
    cadence: Cadence
    average_amount: Decimal
    latest_amount: Decimal
    monthly_equivalent: Decimal
    next_due_date: date
    last_paid_date: date
    occurrence_count: int
    interval_median_days: float
    interval_std_like: float
    amount_is_variable: bool
    price_change_pct: float
    confidence: float
    transaction_ids: tuple[str, ...]
    category: str | None = None


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _mad(values: Sequence[float]) -> float:
    if len(values) < 2:
        return 0.0
    med = median(values)
    return float(median([abs(v - med) for v in values]))


def _add_months(d: date, months: int) -> date:
    month_idx = (d.month - 1) + months
    year = d.year + month_idx // 12
    month = month_idx % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last_day))


def _project_next_date(last_date: date, cadence: Cadence, med_days: float) -> date:
    if cadence == Cadence.WEEKLY:
        return last_date + timedelta(days=7)
    if cadence == Cadence.BIWEEKLY:
        return last_date + timedelta(days=14)
    if cadence == Cadence.SEMIMONTHLY:
        return last_date + timedelta(days=round(med_days))
    if cadence == Cadence.MONTHLY:
        return _add_months(last_date, 1)
    if cadence == Cadence.QUARTERLY:
        return _add_months(last_date, 3)
    return _add_months(last_date, 12)


def _classify_cadence(intervals: Sequence[int]) -> tuple[Cadence, Decimal, float, float] | None:
    if not intervals:
        return None
    med = float(median(intervals))
    mad = _mad([float(i) for i in intervals])
    days_of_gap = sorted(intervals)
    # Distinguish semimonthly from biweekly when median sits in the overlap zone.
    for cadence, lo, hi, monthly_factor in _CADENCE_WINDOWS:
        if lo <= med <= hi:
            if cadence == Cadence.BIWEEKLY and 14.5 <= med <= 16.5:
                continue
            in_band = sum(1 for gap in days_of_gap if lo - 2 <= gap <= hi + 2)
            consistency = in_band / len(days_of_gap)
            if consistency >= 0.66:
                return cadence, monthly_factor, med, mad
    return None


def _compute_price_change(amounts: Sequence[Decimal]) -> float:
    if len(amounts) < 3:
        return 0.0
    baseline = amounts[0]
    latest = amounts[-1]
    if baseline == 0:
        return 0.0
    return round(float((latest - baseline) / baseline) * 100.0, 2)


class RecurringDetector:
    """Detect recurring bills and subscriptions from debit transactions."""

    def __init__(
        self,
        min_occurrences: int = 3,
        max_interval_mad_ratio: float = 0.22,
        variable_amount_cv: float = 0.08,
        max_amount_cv: float = 0.65,
        as_of: date | None = None,
    ) -> None:
        self.min_occurrences = max(min_occurrences, 2)
        self.max_interval_mad_ratio = max_interval_mad_ratio
        self.variable_amount_cv = variable_amount_cv
        self.max_amount_cv = max_amount_cv
        self.as_of = as_of

    def detect(self, transactions: Iterable[RecurringInput]) -> list[RecurringSeries]:
        """Group outflows by merchant key and return detected recurring series."""
        grouped: dict[str, list[RecurringInput]] = defaultdict(list)
        for tx in transactions:
            if tx.amount < 0:
                grouped[tx.merchant_key].append(tx)

        results: list[RecurringSeries] = []
        for merchant_key, items in grouped.items():
            series = self._analyze_group(merchant_key, items)
            if series is not None:
                results.append(series)

        results.sort(key=lambda s: (s.next_due_date, -s.monthly_equivalent))
        return results

    def _analyze_group(
        self,
        merchant_key: str,
        items: list[RecurringInput],
    ) -> RecurringSeries | None:
        ordered = sorted(items, key=lambda t: (t.posted_date, t.transaction_id))
        # Collapse duplicate postings within 2 days keeping the latest entry.
        deduped: list[RecurringInput] = []
        for tx in ordered:
            if deduped and (tx.posted_date - deduped[-1].posted_date).days <= 2:
                if abs(tx.amount) == abs(deduped[-1].amount):
                    continue
            deduped.append(tx)

        if len(deduped) < self.min_occurrences:
            return None

        intervals = [
            (deduped[i].posted_date - deduped[i - 1].posted_date).days
            for i in range(1, len(deduped))
        ]
        classified = _classify_cadence(intervals)
        if classified is None:
            return None
        cadence, monthly_factor, med_days, mad_days = classified
        if med_days <= 0 or (mad_days / med_days) > self.max_interval_mad_ratio:
            return None

        abs_amounts = [abs(tx.amount) for tx in deduped]
        avg_amt = sum(abs_amounts, Decimal("0")) / Decimal(len(abs_amounts))
        if avg_amt <= 0:
            return None

        variance = sum((float(a - avg_amt) ** 2 for a in abs_amounts)) / len(abs_amounts)
        std_amt = variance ** 0.5
        amount_cv = std_amt / float(avg_amt)
        if amount_cv > self.max_amount_cv:
            return None

        last_tx = deduped[-1]
        next_due = _project_next_date(last_tx.posted_date, cadence, med_days)
        if self.as_of is not None:
            # Skip clearly cancelled subscriptions far past their expected due date.
            max_overdue = max(int(med_days * 1.8), 14)
            if (self.as_of - next_due).days > max_overdue:
                return None

        interval_score = max(0.0, 1.0 - (mad_days / med_days) / self.max_interval_mad_ratio)
        amount_score = max(0.0, 1.0 - amount_cv / self.max_amount_cv)
        count_score = min(1.0, len(deduped) / 6.0)
        confidence = round(0.45 * interval_score + 0.30 * amount_score + 0.25 * count_score, 4)

        latest_amt = abs(last_tx.amount)
        monthly_eq = _quantize(latest_amt * monthly_factor)
        return RecurringSeries(
            merchant_key=merchant_key,
            merchant_name=last_tx.merchant_name,
            cadence=cadence,
            average_amount=_quantize(avg_amt),
            latest_amount=_quantize(latest_amt),
            monthly_equivalent=monthly_eq,
            next_due_date=next_due,
            last_paid_date=last_tx.posted_date,
            occurrence_count=len(deduped),
            interval_median_days=round(med_days, 2),
            interval_std_like=round(mad_days, 2),
            amount_is_variable=amount_cv > self.variable_amount_cv,
            price_change_pct=_compute_price_change(abs_amounts),
            confidence=confidence,
            transaction_ids=tuple(tx.transaction_id for tx in deduped),
            category=last_tx.category,
        )

    @staticmethod
    def total_monthly_commitment(series_list: Sequence[RecurringSeries]) -> Decimal:
        """Sum normalized monthly cost across all detected recurring series."""
        total = sum((s.monthly_equivalent for s in series_list), Decimal("0"))
        return _quantize(total)
