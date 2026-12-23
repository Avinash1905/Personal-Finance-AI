"""Debt modeling, amortization, credit analysis, and payoff planning utilities."""

from __future__ import annotations

from finai.debt.amortization import (
    AmortizationEntry,
    AmortizationSchedule,
    RateAdjustment,
    calculate_monthly_payment,
    compare_extra_payments,
    generate_fixed_schedule,
    generate_variable_schedule,
    remaining_balance_after,
)

__all__ = [
    "AmortizationEntry",
    "AmortizationSchedule",
    "RateAdjustment",
    "calculate_monthly_payment",
    "compare_extra_payments",
    "generate_fixed_schedule",
    "generate_variable_schedule",
    "remaining_balance_after",
]
