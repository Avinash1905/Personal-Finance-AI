"""Daily and weekly safe-to-spend calculator with obligation reservations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from .base import quantize_money


@dataclass(frozen=True)
class SafeToSpendInputs:
    """Snapshot of liquid cash and reserved obligations over a horizon."""

    as_of_date: date
    horizon_end_date: date
    liquid_cash: Decimal
    upcoming_bills: Decimal = Decimal("0.00")
    pending_transactions: Decimal = Decimal("0.00")
    earmarked_savings: Decimal = Decimal("0.00")
    card_statement_balance: Decimal = Decimal("0.00")
    safety_buffer: Decimal = Decimal("0.00")
    expected_income_in_horizon: Decimal = Decimal("0.00")
    include_expected_income: bool = False
    weekend_weight: float = 1.5  # weekend day spend multiplier relative to weekday

    def __post_init__(self) -> None:
        if self.horizon_end_date < self.as_of_date:
            raise ValueError("horizon_end_date must be on or after as_of_date")
        if self.weekend_weight <= 0:
            raise ValueError("weekend_weight must be positive")


@dataclass(frozen=True)
class SafeToSpendBreakdown:
    """Computed discretionary allowance and line-by-line deduction breakdown."""

    days_remaining: int
    starting_cash: Decimal
    income_added: Decimal
    total_reserved: Decimal
    total_safe_to_spend: Decimal
    daily_allowance: Decimal
    weekly_allowance: Decimal
    weekday_allowance: Decimal
    weekend_allowance: Decimal
    is_deficit: bool
    deficit_amount: Decimal
    status_message: str


def _count_weekday_weekend(start: date, end: date) -> tuple[int, int]:
    weekdays = 0
    weekends = 0
    cursor = start
    while cursor <= end:
        if cursor.weekday() >= 5:
            weekends += 1
        else:
            weekdays += 1
        cursor += timedelta(days=1)
    return weekdays, weekends


class SafeToSpendEngine:
    """Compute realistic daily and weekly safe-to-spend allowances."""

    def calculate(self, inputs: SafeToSpendInputs) -> SafeToSpendBreakdown:
        """Compute safe-to-spend after reserving all non-discretionary obligations."""
        days_remaining = (inputs.horizon_end_date - inputs.as_of_date).days + 1
        starting = quantize_money(inputs.liquid_cash)
        income_added = (
            quantize_money(max(Decimal("0.00"), inputs.expected_income_in_horizon))
            if inputs.include_expected_income
            else Decimal("0.00")
        )
        total_reserved = quantize_money(
            max(Decimal("0.00"), inputs.upcoming_bills)
            + max(Decimal("0.00"), inputs.pending_transactions)
            + max(Decimal("0.00"), inputs.earmarked_savings)
            + max(Decimal("0.00"), inputs.card_statement_balance)
            + max(Decimal("0.00"), inputs.safety_buffer)
        )
        raw_safe = quantize_money(starting + income_added - total_reserved)

        if raw_safe < 0:
            deficit = quantize_money(abs(raw_safe))
            return SafeToSpendBreakdown(
                days_remaining=days_remaining,
                starting_cash=starting,
                income_added=income_added,
                total_reserved=total_reserved,
                total_safe_to_spend=Decimal("0.00"),
                daily_allowance=Decimal("0.00"),
                weekly_allowance=Decimal("0.00"),
                weekday_allowance=Decimal("0.00"),
                weekend_allowance=Decimal("0.00"),
                is_deficit=True,
                deficit_amount=deficit,
                status_message=(
                    f"Deficit of {deficit} after reserving bills, savings, and buffer. "
                    "Pause discretionary spending until next inflow."
                ),
            )

        daily = quantize_money(raw_safe / Decimal(days_remaining))
        weekly = quantize_money(min(raw_safe, daily * Decimal("7")))

        weekdays, weekends = _count_weekday_weekend(inputs.as_of_date, inputs.horizon_end_date)
        denom = Decimal(weekdays) + Decimal(weekends) * Decimal(str(inputs.weekend_weight))
        if denom > 0:
            weekday_allow = quantize_money(raw_safe / denom)
            weekend_allow = quantize_money(weekday_allow * Decimal(str(inputs.weekend_weight)))
        else:
            weekday_allow = daily
            weekend_allow = daily

        return SafeToSpendBreakdown(
            days_remaining=days_remaining,
            starting_cash=starting,
            income_added=income_added,
            total_reserved=total_reserved,
            total_safe_to_spend=raw_safe,
            daily_allowance=daily,
            weekly_allowance=weekly,
            weekday_allowance=weekday_allow,
            weekend_allowance=weekend_allow,
            is_deficit=False,
            deficit_amount=Decimal("0.00"),
            status_message=f"Safe to spend {daily}/day ({weekly}/week) across {days_remaining} days.",
        )

    def recalculate_after_spend(
        self,
        inputs: SafeToSpendInputs,
        spent_today: Decimal,
    ) -> tuple[SafeToSpendBreakdown, Decimal]:
        """Recompute remaining daily allowance after a purchase and report delta vs plan."""
        before = self.calculate(inputs)
        spend = quantize_money(max(Decimal("0.00"), spent_today))
        updated_inputs = SafeToSpendInputs(
            as_of_date=inputs.as_of_date,
            horizon_end_date=inputs.horizon_end_date,
            liquid_cash=quantize_money(inputs.liquid_cash - spend),
            upcoming_bills=inputs.upcoming_bills,
            pending_transactions=inputs.pending_transactions,
            earmarked_savings=inputs.earmarked_savings,
            card_statement_balance=inputs.card_statement_balance,
            safety_buffer=inputs.safety_buffer,
            expected_income_in_horizon=inputs.expected_income_in_horizon,
            include_expected_income=inputs.include_expected_income,
            weekend_weight=inputs.weekend_weight,
        )
        after = self.calculate(updated_inputs)
        delta_daily = quantize_money(after.daily_allowance - before.daily_allowance)
        return after, delta_daily

    def what_if_purchase(
        self,
        inputs: SafeToSpendInputs,
        purchase_amount: Decimal,
    ) -> dict[str, Decimal | bool]:
        """Evaluate whether a planned purchase keeps safe-to-spend non-negative."""
        after, delta_daily = self.recalculate_after_spend(inputs, purchase_amount)
        return {
            "affordable": not after.is_deficit,
            "remaining_safe_to_spend": after.total_safe_to_spend,
            "new_daily_allowance": after.daily_allowance,
            "daily_impact": delta_daily,
            "shortfall": after.deficit_amount,
        }
