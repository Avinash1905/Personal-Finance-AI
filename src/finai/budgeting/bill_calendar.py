"""Bill calendar occurrence generator and daily cash buffer checker."""

from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import Enum
from typing import Iterable, Sequence

from .base import quantize_money


class BillFrequency(str, Enum):
    """Supported recurring bill frequencies."""

    ONCE = "once"
    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUAL = "annual"


@dataclass(frozen=True)
class BillDefinition:
    """Recurring or one-time bill specification."""

    name: str
    amount: Decimal
    anchor_date: date
    frequency: BillFrequency = BillFrequency.MONTHLY
    category: str = "Bills"
    autopay: bool = False
    weekend_shift: str = "none"  # "none", "previous_business_day", "next_business_day"

    def __post_init__(self) -> None:
        if self.amount < 0:
            raise ValueError(f"Bill amount for '{self.name}' must be non-negative")


@dataclass(frozen=True)
class ScheduledBill:
    """Concrete calendar occurrence of a bill."""

    name: str
    due_date: date
    amount: Decimal
    category: str
    autopay: bool


@dataclass(frozen=True)
class ExpectedInflow:
    """Known upcoming deposit included in buffer simulations."""

    deposit_date: date
    amount: Decimal
    label: str = "Income"


@dataclass(frozen=True)
class DailyCashProjection:
    """Simulated daily balance including scheduled inflows and bills."""

    day: date
    inflows: Decimal
    bills_due: Decimal
    ending_balance: Decimal
    below_buffer: bool
    is_negative: bool


@dataclass(frozen=True)
class BufferCheckResult:
    """Summary of cash-buffer safety across a projected horizon."""

    opening_balance: Decimal
    safety_buffer: Decimal
    min_balance: Decimal
    min_balance_date: date
    first_breach_date: date | None
    first_overdraft_date: date | None
    shortfall_to_buffer: Decimal
    total_bills_due: Decimal
    total_inflows: Decimal
    timeline: tuple[DailyCashProjection, ...]


def _add_months(anchor: date, months: int) -> date:
    idx = (anchor.month - 1) + months
    year = anchor.year + idx // 12
    month = idx % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(anchor.day, last_day))


def _adjust_weekend(target: date, policy: str) -> date:
    if policy == "previous_business_day":
        while target.weekday() >= 5:
            target -= timedelta(days=1)
    elif policy == "next_business_day":
        while target.weekday() >= 5:
            target += timedelta(days=1)
    return target


class BillCalendar:
    """Expand bill definitions into calendar occurrences and check cash buffers."""

    def __init__(self, bills: Sequence[BillDefinition] = ()) -> None:
        self._bills: list[BillDefinition] = list(bills)

    def add_bill(self, bill: BillDefinition) -> None:
        self._bills.append(bill)

    def occurrences(self, start_date: date, end_date: date) -> list[ScheduledBill]:
        """Generate all bill occurrences falling within ``[start_date, end_date]``."""
        if end_date < start_date:
            raise ValueError("end_date must be on or after start_date")

        results: list[ScheduledBill] = []
        for bill in self._bills:
            step_idx = 0
            while True:
                if bill.frequency == BillFrequency.ONCE:
                    raw_date = bill.anchor_date
                    if step_idx > 0:
                        break
                elif bill.frequency == BillFrequency.WEEKLY:
                    raw_date = bill.anchor_date + timedelta(days=7 * step_idx)
                elif bill.frequency == BillFrequency.BIWEEKLY:
                    raw_date = bill.anchor_date + timedelta(days=14 * step_idx)
                elif bill.frequency == BillFrequency.MONTHLY:
                    raw_date = _add_months(bill.anchor_date, step_idx)
                elif bill.frequency == BillFrequency.QUARTERLY:
                    raw_date = _add_months(bill.anchor_date, 3 * step_idx)
                else:
                    raw_date = _add_months(bill.anchor_date, 12 * step_idx)

                due = _adjust_weekend(raw_date, bill.weekend_shift)
                if due > end_date and raw_date > end_date + timedelta(days=3):
                    break
                if start_date <= due <= end_date:
                    results.append(
                        ScheduledBill(
                            name=bill.name,
                            due_date=due,
                            amount=quantize_money(bill.amount),
                            category=bill.category,
                            autopay=bill.autopay,
                        )
                    )
                step_idx += 1

        results.sort(key=lambda b: (b.due_date, -b.amount, b.name))
        return results

    def check_buffer(
        self,
        opening_balance: Decimal,
        start_date: date,
        end_date: date,
        safety_buffer: Decimal = Decimal("500.00"),
        inflows: Iterable[ExpectedInflow] = (),
    ) -> BufferCheckResult:
        """Simulate daily balances and detect safety-buffer or overdraft breaches."""
        if end_date < start_date:
            raise ValueError("end_date must be on or after start_date")

        opening = quantize_money(opening_balance)
        buffer_amt = quantize_money(safety_buffer)
        bills_by_day: dict[date, Decimal] = defaultdict(lambda: Decimal("0.00"))
        inflows_by_day: dict[date, Decimal] = defaultdict(lambda: Decimal("0.00"))

        scheduled = self.occurrences(start_date, end_date)
        for bill in scheduled:
            bills_by_day[bill.due_date] += bill.amount
        for inflow in inflows:
            if start_date <= inflow.deposit_date <= end_date:
                inflows_by_day[inflow.deposit_date] += quantize_money(inflow.amount)

        timeline: list[DailyCashProjection] = []
        running = opening
        min_bal = opening
        min_date = start_date
        first_breach: date | None = None
        first_overdraft: date | None = None
        total_bills = Decimal("0.00")
        total_inflows = Decimal("0.00")

        cursor = start_date
        while cursor <= end_date:
            day_in = quantize_money(inflows_by_day.get(cursor, Decimal("0.00")))
            day_bills = quantize_money(bills_by_day.get(cursor, Decimal("0.00")))
            running = quantize_money(running + day_in - day_bills)
            total_inflows = quantize_money(total_inflows + day_in)
            total_bills = quantize_money(total_bills + day_bills)

            below = running < buffer_amt
            negative = running < 0
            if running < min_bal or cursor == start_date:
                min_bal = running
                min_date = cursor
            if below and first_breach is None:
                first_breach = cursor
            if negative and first_overdraft is None:
                first_overdraft = cursor

            timeline.append(
                DailyCashProjection(
                    day=cursor,
                    inflows=day_in,
                    bills_due=day_bills,
                    ending_balance=running,
                    below_buffer=below,
                    is_negative=negative,
                )
            )
            cursor += timedelta(days=1)

        shortfall = quantize_money(max(Decimal("0.00"), buffer_amt - min_bal))
        return BufferCheckResult(
            opening_balance=opening,
            safety_buffer=buffer_amt,
            min_balance=min_bal,
            min_balance_date=min_date,
            first_breach_date=first_breach,
            first_overdraft_date=first_overdraft,
            shortfall_to_buffer=shortfall,
            total_bills_due=total_bills,
            total_inflows=total_inflows,
            timeline=tuple(timeline),
        )
