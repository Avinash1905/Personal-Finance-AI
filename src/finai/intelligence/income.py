"""Income stream classification and paycheck schedule detector."""

from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
import re
from statistics import median
from typing import Iterable, Sequence

_CENT = Decimal("0.01")
_PAYROLL_RE = re.compile(
    r"\b(?:PAYROLL|DIRECT\s+DEP|DIR\s+DEP|SALARY|ADP|GUSTO|PAYCHEX|WORKDAY|RIPPLING)\b",
    re.IGNORECASE,
)
_DIVIDEND_RE = re.compile(r"\b(?:DIVIDEND|DIV\b|DISTRIBUTION|CAPITAL\s+GAIN)\b", re.IGNORECASE)
_INTEREST_RE = re.compile(r"\b(?:INTEREST|APY|INT\s+PAID)\b", re.IGNORECASE)
_BENEFITS_RE = re.compile(
    r"\b(?:SSA\s+TREAS|SOCIAL\s+SECURITY|UNEMPLOYMENT|UI\s+BENEFIT|DISABILITY|VA\s+BENEFIT)\b",
    re.IGNORECASE,
)
_FREELANCE_RE = re.compile(
    r"\b(?:STRIPE|INVOICE|CONSULTING|UPWORK|FIVERR|CONTRACT|1099|CLIENT\s+PMT)\b",
    re.IGNORECASE,
)
_NOISE_RE = re.compile(r"\b(?:REFUND|REVERSAL|CHARGEBACK|TRANSFER\s+FROM|XFER\s+FROM)\b", re.IGNORECASE)


class IncomeKind(str, Enum):
    """Source classification for positive income deposits."""

    SALARY = "salary"
    HOURLY = "hourly"
    FREELANCE = "freelance"
    DIVIDEND = "dividend"
    INTEREST = "interest"
    BENEFITS = "benefits"
    OTHER = "other"


class PayFrequency(str, Enum):
    """Detected deposit schedule frequency."""

    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    SEMIMONTHLY = "semimonthly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    IRREGULAR = "irregular"


@dataclass(frozen=True)
class IncomeDeposit:
    """Inflow transaction evaluated as part of income stream detection."""

    transaction_id: str
    source_key: str
    source_name: str
    posted_date: date
    amount: Decimal  # positive inflow
    description: str


@dataclass(frozen=True)
class IncomeStream:
    """Detected recurring or irregular income source."""

    source_key: str
    source_name: str
    kind: IncomeKind
    frequency: PayFrequency
    average_amount: Decimal
    latest_amount: Decimal
    normalized_monthly: Decimal
    annualized_estimate: Decimal
    stability_score: float  # 0.0 (volatile) - 1.0 (rock solid)
    is_fixed: bool
    next_expected_date: date | None
    last_deposit_date: date
    deposit_count: int
    transaction_ids: tuple[str, ...]


def _q(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _add_months(d: date, months: int) -> date:
    idx = (d.month - 1) + months
    year = d.year + idx // 12
    month = idx % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _is_semimonthly_anchor(dates: Sequence[date]) -> bool:
    if len(dates) < 3:
        return False
    hits = 0
    for d in dates:
        last_day = calendar.monthrange(d.year, d.month)[1]
        if d.day in (1, 2, 14, 15, 16) or d.day >= last_day - 2:
            hits += 1
    return (hits / len(dates)) >= 0.75


def _detect_frequency(dates: Sequence[date]) -> tuple[PayFrequency, Decimal]:
    if len(dates) < 2:
        return PayFrequency.IRREGULAR, Decimal("0")
    gaps = [(dates[i] - dates[i - 1]).days for i in range(1, len(dates))]
    med = float(median(gaps))
    if 6 <= med <= 8:
        return PayFrequency.WEEKLY, Decimal("52") / Decimal("12")
    if 12 <= med <= 16:
        if _is_semimonthly_anchor(dates):
            return PayFrequency.SEMIMONTHLY, Decimal("2")
        return PayFrequency.BIWEEKLY, Decimal("26") / Decimal("12")
    if 16 < med <= 18 and _is_semimonthly_anchor(dates):
        return PayFrequency.SEMIMONTHLY, Decimal("2")
    if 26 <= med <= 35:
        return PayFrequency.MONTHLY, Decimal("1")
    if 80 <= med <= 100:
        return PayFrequency.QUARTERLY, Decimal("1") / Decimal("3")
    return PayFrequency.IRREGULAR, Decimal("0")


def _classify_kind(
    sample_desc: str,
    frequency: PayFrequency,
    amount_cv: float,
) -> IncomeKind:
    if _DIVIDEND_RE.search(sample_desc):
        return IncomeKind.DIVIDEND
    if _INTEREST_RE.search(sample_desc):
        return IncomeKind.INTEREST
    if _BENEFITS_RE.search(sample_desc):
        return IncomeKind.BENEFITS
    if _FREELANCE_RE.search(sample_desc):
        return IncomeKind.FREELANCE
    if _PAYROLL_RE.search(sample_desc):
        return IncomeKind.SALARY if amount_cv <= 0.05 else IncomeKind.HOURLY
    if frequency in (PayFrequency.WEEKLY, PayFrequency.BIWEEKLY, PayFrequency.SEMIMONTHLY, PayFrequency.MONTHLY):
        return IncomeKind.SALARY if amount_cv <= 0.05 else IncomeKind.HOURLY
    return IncomeKind.OTHER


def _next_pay_date(last: date, frequency: PayFrequency) -> date | None:
    if frequency == PayFrequency.WEEKLY:
        return last + timedelta(days=7)
    if frequency == PayFrequency.BIWEEKLY:
        return last + timedelta(days=14)
    if frequency == PayFrequency.SEMIMONTHLY:
        if last.day < 15:
            return date(last.year, last.month, 15)
        next_month = _add_months(date(last.year, last.month, 1), 1)
        return next_month
    if frequency == PayFrequency.MONTHLY:
        return _add_months(last, 1)
    if frequency == PayFrequency.QUARTERLY:
        return _add_months(last, 3)
    return None


class IncomeDetector:
    """Identify recurring paychecks and other income streams from inflows."""

    def __init__(self, min_amount: Decimal = Decimal("5.00")) -> None:
        self.min_amount = min_amount

    def detect(self, deposits: Iterable[IncomeDeposit]) -> list[IncomeStream]:
        """Group eligible inflows by source and summarize detected income streams."""
        grouped: dict[str, list[IncomeDeposit]] = defaultdict(list)
        for dep in deposits:
            if dep.amount < self.min_amount:
                continue
            if _NOISE_RE.search(dep.description):
                continue
            grouped[dep.source_key].append(dep)

        streams: list[IncomeStream] = []
        for source_key, items in grouped.items():
            ordered = sorted(items, key=lambda d: (d.posted_date, d.transaction_id))
            dates = [d.posted_date for d in ordered]
            amounts = [d.amount for d in ordered]
            avg_amt = sum(amounts, Decimal("0")) / Decimal(len(amounts))
            var = sum((float(a - avg_amt) ** 2 for a in amounts)) / len(amounts)
            cv = (var ** 0.5) / float(avg_amt) if avg_amt > 0 else 1.0

            freq, monthly_factor = _detect_frequency(dates)
            if monthly_factor > 0:
                norm_monthly = avg_amt * monthly_factor
            else:
                span_days = max((dates[-1] - dates[0]).days, 30)
                total = sum(amounts, Decimal("0"))
                norm_monthly = total * Decimal("30.4375") / Decimal(span_days)

            amount_stability = max(0.0, 1.0 - min(cv, 1.0))
            schedule_stability = 0.9 if freq != PayFrequency.IRREGULAR else 0.35
            count_bonus = min(1.0, len(ordered) / 6.0)
            stability = round(0.50 * amount_stability + 0.35 * schedule_stability + 0.15 * count_bonus, 4)

            combined_desc = " ".join(d.description for d in ordered[-3:])
            kind = _classify_kind(combined_desc, freq, cv)
            streams.append(
                IncomeStream(
                    source_key=source_key,
                    source_name=ordered[-1].source_name,
                    kind=kind,
                    frequency=freq,
                    average_amount=_q(avg_amt),
                    latest_amount=_q(ordered[-1].amount),
                    normalized_monthly=_q(norm_monthly),
                    annualized_estimate=_q(norm_monthly * Decimal("12")),
                    stability_score=stability,
                    is_fixed=cv <= 0.05 and freq != PayFrequency.IRREGULAR,
                    next_expected_date=_next_pay_date(ordered[-1].posted_date, freq),
                    last_deposit_date=ordered[-1].posted_date,
                    deposit_count=len(ordered),
                    transaction_ids=tuple(d.transaction_id for d in ordered),
                )
            )

        streams.sort(key=lambda s: (-s.normalized_monthly, s.source_name))
        return streams

    @staticmethod
    def total_monthly_income(streams: Sequence[IncomeStream]) -> Decimal:
        """Sum normalized monthly net income across all detected streams."""
        return _q(sum((s.normalized_monthly for s in streams), Decimal("0.00")))

    @staticmethod
    def project_pay_dates(stream: IncomeStream, horizon_days: int = 60) -> list[date]:
        """Project upcoming deposit dates within ``horizon_days`` of the last deposit."""
        if stream.next_expected_date is None or stream.frequency == PayFrequency.IRREGULAR:
            return []
        cutoff = stream.last_deposit_date + timedelta(days=horizon_days)
        projected: list[date] = []
        cursor: date | None = stream.next_expected_date
        while cursor is not None and cursor <= cutoff:
            projected.append(cursor)
            cursor = _next_pay_date(cursor, stream.frequency)
        return projected
