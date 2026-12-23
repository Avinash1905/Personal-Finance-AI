"""Paycheck-by-paycheck bill allocator with bill smoothing and 3-paycheck detection."""

from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import Enum
from typing import Sequence

from .base import quantize_money


class PaySchedule(str, Enum):
    """Supported paycheck deposit schedules."""

    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    SEMIMONTHLY = "semimonthly"
    MONTHLY = "monthly"


@dataclass(frozen=True)
class PaycheckBill:
    """Monthly bill allocated against upcoming paychecks."""

    name: str
    amount: Decimal
    due_day: int  # 1..31, clamped to month length
    smooth_across_paychecks: bool = False
    is_savings: bool = False

    def __post_init__(self) -> None:
        if self.amount < 0:
            raise ValueError(f"Bill amount for '{self.name}' must be non-negative")
        if not (1 <= self.due_day <= 31):
            raise ValueError(f"due_day must be in 1..31, got {self.due_day}")


@dataclass(frozen=True)
class PaycheckAllocationItem:
    """Single reservation charged against a specific paycheck."""

    name: str
    amount: Decimal
    due_date: date | None
    kind: str  # "bill_full", "bill_reserve", "savings"


@dataclass(frozen=True)
class PaycheckPlan:
    """Itemized allocation checklist for one paycheck."""

    pay_date: date
    paycheck_amount: Decimal
    allocations: tuple[PaycheckAllocationItem, ...]
    total_allocated: Decimal
    leftover_discretionary: Decimal
    is_shortfall: bool
    shortfall_amount: Decimal
    is_extra_paycheck: bool = False


@dataclass(frozen=True)
class PaycheckCycleReport:
    """Multi-paycheck allocation plan across a planning window."""

    schedule: PaySchedule
    pay_dates: tuple[date, ...]
    plans: tuple[PaycheckPlan, ...]
    extra_paycheck_months: tuple[str, ...]
    total_income: Decimal
    total_allocated: Decimal
    total_leftover: Decimal


def _clamped_date(year: int, month: int, day: int) -> date:
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last))


def _add_months(d: date, months: int) -> date:
    idx = (d.month - 1) + months
    year = d.year + idx // 12
    month = idx % 12 + 1
    return _clamped_date(year, month, d.day)


def generate_pay_dates(
    first_pay_date: date,
    schedule: PaySchedule,
    end_date: date,
) -> list[date]:
    """Generate all paycheck dates in ``[first_pay_date, end_date]``."""
    if end_date < first_pay_date:
        return []
    dates: list[date] = []
    cursor = first_pay_date
    step = 0
    while cursor <= end_date:
        dates.append(cursor)
        step += 1
        if schedule == PaySchedule.WEEKLY:
            cursor = first_pay_date + timedelta(days=7 * step)
        elif schedule == PaySchedule.BIWEEKLY:
            cursor = first_pay_date + timedelta(days=14 * step)
        elif schedule == PaySchedule.SEMIMONTHLY:
            if cursor.day < 15:
                cursor = date(cursor.year, cursor.month, 15)
            else:
                nxt = _add_months(date(cursor.year, cursor.month, 1), 1)
                cursor = date(nxt.year, nxt.month, 1)
        else:
            cursor = _add_months(first_pay_date, step)
    return dates


def _months_in_range(start: date, end: date) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append((y, m))
        m += 1
        if m > 12:
            m = 1
            y += 1
    return out


class PaycheckPlanner:
    """Assign monthly bills and savings across individual paychecks."""

    def __init__(self, safety_floor: Decimal = Decimal("0.00")) -> None:
        self.safety_floor = quantize_money(max(Decimal("0.00"), safety_floor))

    def build_plan(
        self,
        first_pay_date: date,
        end_date: date,
        schedule: PaySchedule,
        net_paycheck_amount: Decimal,
        bills: Sequence[PaycheckBill],
    ) -> PaycheckCycleReport:
        """Allocate each bill to preceding paycheck(s) across the planning window."""
        pay_dates = generate_pay_dates(first_pay_date, schedule, end_date)
        pay_amt = quantize_money(net_paycheck_amount)
        if not pay_dates:
            return PaycheckCycleReport(
                schedule=schedule,
                pay_dates=(),
                plans=(),
                extra_paycheck_months=(),
                total_income=Decimal("0.00"),
                total_allocated=Decimal("0.00"),
                total_leftover=Decimal("0.00"),
            )

        # Detect 3-paycheck months (for biweekly) or 5-paycheck months (for weekly).
        by_month: dict[str, list[int]] = defaultdict(list)
        for idx, pdate in enumerate(pay_dates):
            by_month[f"{pdate.year:04d}-{pdate.month:02d}"].append(idx)

        extra_months: list[str] = []
        extra_indices: set[int] = set()
        threshold = 3 if schedule == PaySchedule.BIWEEKLY else (5 if schedule == PaySchedule.WEEKLY else 99)
        for mk, idxs in sorted(by_month.items()):
            if len(idxs) >= threshold:
                extra_months.append(mk)
                extra_indices.add(idxs[-1])

        buckets: list[list[PaycheckAllocationItem]] = [[] for _ in pay_dates]
        months = _months_in_range(first_pay_date, end_date)
        for year, month in months:
            for bill in bills:
                due = _clamped_date(year, month, bill.due_day)
                if due < first_pay_date or due > end_date:
                    continue
                eligible = [i for i, pd in enumerate(pay_dates) if pd <= due]
                if not eligible:
                    continue
                kind_base = "savings" if bill.is_savings else "bill_full"
                if bill.smooth_across_paychecks and len(eligible) >= 2:
                    # Spread across the 2 most recent paychecks on or before due date.
                    targets = eligible[-2:]
                    half = quantize_money(bill.amount / Decimal(len(targets)))
                    remainder = quantize_money(bill.amount - half * Decimal(len(targets)))
                    for pos, target_idx in enumerate(targets):
                        amt = quantize_money(half + (remainder if pos == len(targets) - 1 else Decimal("0.00")))
                        buckets[target_idx].append(
                            PaycheckAllocationItem(
                                name=f"{bill.name} (reserve {pos + 1}/{len(targets)})",
                                amount=amt,
                                due_date=due,
                                kind="savings" if bill.is_savings else "bill_reserve",
                            )
                        )
                else:
                    buckets[eligible[-1]].append(
                        PaycheckAllocationItem(
                            name=bill.name,
                            amount=quantize_money(bill.amount),
                            due_date=due,
                            kind=kind_base,
                        )
                    )

        plans: list[PaycheckPlan] = []
        total_income = Decimal("0.00")
        total_alloc = Decimal("0.00")
        total_left = Decimal("0.00")
        for idx, pdate in enumerate(pay_dates):
            items = tuple(sorted(buckets[idx], key=lambda x: (x.due_date or pdate, x.name)))
            alloc_sum = quantize_money(sum((it.amount for it in items), Decimal("0.00")))
            raw_left = quantize_money(pay_amt - alloc_sum - self.safety_floor)
            is_short = raw_left < 0
            shortfall = quantize_money(abs(raw_left)) if is_short else Decimal("0.00")
            leftover = Decimal("0.00") if is_short else raw_left
            total_income = quantize_money(total_income + pay_amt)
            total_alloc = quantize_money(total_alloc + alloc_sum)
            total_left = quantize_money(total_left + leftover)
            plans.append(
                PaycheckPlan(
                    pay_date=pdate,
                    paycheck_amount=pay_amt,
                    allocations=items,
                    total_allocated=alloc_sum,
                    leftover_discretionary=leftover,
                    is_shortfall=is_short,
                    shortfall_amount=shortfall,
                    is_extra_paycheck=idx in extra_indices,
                )
            )

        return PaycheckCycleReport(
            schedule=schedule,
            pay_dates=tuple(pay_dates),
            plans=tuple(plans),
            extra_paycheck_months=tuple(extra_months),
            total_income=total_income,
            total_allocated=total_alloc,
            total_leftover=total_left,
        )
