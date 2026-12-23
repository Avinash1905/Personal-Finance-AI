"""Credit card average-daily-balance interest and minimum-payment trap analyzer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from finai.debt.amortization import calculate_monthly_payment

EPSILON = 1e-6


@dataclass(frozen=True)
class DailyBalanceEvent:
    """Charge or payment posted on a specific day of a billing cycle."""

    day: int
    amount: float  # positive = charge, negative = payment/credit

    def __post_init__(self) -> None:
        if self.day < 1:
            raise ValueError("day must be >= 1")


@dataclass(frozen=True)
class CreditCardTerms:
    """Contractual APR and minimum-payment policy for a revolving card."""

    balance: float
    apr: float
    min_payment_floor: float = 25.0
    min_payment_pct: float = 0.02
    include_interest_in_min: bool = False
    days_in_year: int = 365

    def __post_init__(self) -> None:
        if self.balance < 0:
            raise ValueError("balance cannot be negative")
        if self.apr < 0:
            raise ValueError("apr cannot be negative")
        if self.min_payment_floor < 0:
            raise ValueError("min_payment_floor cannot be negative")
        if not 0.0 <= self.min_payment_pct <= 1.0:
            raise ValueError("min_payment_pct must be between 0 and 1")
        if self.days_in_year not in (360, 365, 366):
            raise ValueError("days_in_year must be 360, 365, or 366")


@dataclass(frozen=True)
class MinimumTrapReport:
    """Comparison of paying only minimums vs fixed payment or target payoff horizon."""

    starting_balance: float
    apr: float
    effective_ear: float
    initial_minimum_payment: float
    min_only_months: int
    min_only_total_interest: float
    min_only_total_paid: float
    min_only_converged: bool
    fixed_payment_amount: float
    fixed_payment_months: int
    fixed_payment_total_interest: float
    interest_saved_with_fixed: float
    months_saved_with_fixed: int


def effective_annual_rate(apr: float, compounds_per_year: int = 365) -> float:
    """Convert nominal APR to effective annual rate (EAR) with daily compounding."""
    if apr < 0 or compounds_per_year <= 0:
        raise ValueError("Invalid APR or compounding frequency")
    if apr <= EPSILON:
        return 0.0
    return (1.0 + apr / compounds_per_year) ** compounds_per_year - 1.0


def average_daily_balance_interest(
    previous_balance: float,
    apr: float,
    cycle_days: int = 30,
    events: Sequence[DailyBalanceEvent] = (),
    days_in_year: int = 365,
) -> dict[str, float]:
    """Compute billing-cycle finance charge using the Average Daily Balance method.

    Args:
        previous_balance: Statement balance carried into day 1 of the cycle.
        apr: Nominal annual percentage rate (e.g. 0.2499 for 24.99%).
        cycle_days: Number of days in the billing cycle.
        events: Charges (positive) and payments (negative) occurring during the cycle.
        days_in_year: Day-count convention (365 or 360).
    """
    if cycle_days <= 0:
        raise ValueError("cycle_days must be positive")
    if apr < 0:
        raise ValueError("apr cannot be negative")

    events_by_day: dict[int, float] = {}
    for ev in events:
        if ev.day > cycle_days:
            raise ValueError(f"Event day {ev.day} exceeds cycle_days {cycle_days}")
        events_by_day[ev.day] = events_by_day.get(ev.day, 0.0) + ev.amount

    running_bal = float(previous_balance)
    daily_sum = 0.0
    for day in range(1, cycle_days + 1):
        running_bal = max(0.0, running_bal + events_by_day.get(day, 0.0))
        daily_sum += running_bal

    adb = daily_sum / cycle_days
    daily_rate = apr / days_in_year
    finance_charge = adb * daily_rate * cycle_days

    return {
        "average_daily_balance": round(adb, 2),
        "ending_balance_pre_interest": round(running_bal, 2),
        "daily_periodic_rate": round(daily_rate, 6),
        "finance_charge": round(finance_charge, 2),
        "ending_balance_with_interest": round(running_bal + finance_charge, 2),
    }


def calculate_minimum_payment(terms: CreditCardTerms, balance: float, monthly_interest: float) -> float:
    """Compute the required monthly minimum payment under the card policy."""
    if balance <= EPSILON:
        return 0.0
    total_owed = balance + monthly_interest
    if terms.include_interest_in_min:
        # Common issuer rule: max(floor, 1% of balance + monthly interest)
        calc = max(terms.min_payment_floor, balance * terms.min_payment_pct + monthly_interest)
    else:
        calc = max(terms.min_payment_floor, total_owed * terms.min_payment_pct)
    return min(total_owed, calc)


def simulate_minimum_payment_trap(
    terms: CreditCardTerms,
    fixed_monthly_payment: float | None = None,
    max_months: int = 600,
) -> MinimumTrapReport:
    """Compare paying only minimums each month against paying a fixed amount.

    When ``fixed_monthly_payment`` is omitted, the card's initial minimum payment
    is held constant (eliminating declining-minimum decay) to illustrate the trap.
    """
    monthly_rate = (terms.apr / terms.days_in_year) * (365.0 / 12.0)
    ear = effective_annual_rate(terms.apr, terms.days_in_year)

    # Simulate minimum-only payoff.
    bal_min = float(terms.balance)
    min_interest = 0.0
    min_paid = 0.0
    min_months = 0
    first_min = calculate_minimum_payment(terms, bal_min, bal_min * monthly_rate) if bal_min > EPSILON else 0.0

    while bal_min > EPSILON and min_months < max_months:
        min_months += 1
        intr = bal_min * monthly_rate
        pmt = calculate_minimum_payment(terms, bal_min, intr)
        bal_min = max(0.0, bal_min + intr - pmt)
        if bal_min < 1e-4:
            bal_min = 0.0
        min_interest += intr
        min_paid += pmt

    min_converged = bal_min <= EPSILON

    # Simulate fixed elevated payment payoff.
    fixed_amt = fixed_monthly_payment if fixed_monthly_payment is not None else first_min
    bal_fix = float(terms.balance)
    fix_interest = 0.0
    fix_months = 0

    while bal_fix > EPSILON and fix_months < max_months:
        fix_months += 1
        intr = bal_fix * monthly_rate
        if fixed_amt <= intr + EPSILON and bal_fix > EPSILON:
            fix_months = max_months
            fix_interest += intr * (max_months - fix_months + 1)
            break
        pmt = min(bal_fix + intr, fixed_amt)
        bal_fix = max(0.0, bal_fix + intr - pmt)
        if bal_fix < 1e-4:
            bal_fix = 0.0
        fix_interest += intr

    return MinimumTrapReport(
        starting_balance=round(terms.balance, 2),
        apr=terms.apr,
        effective_ear=round(ear, 4),
        initial_minimum_payment=round(first_min, 2),
        min_only_months=min_months,
        min_only_total_interest=round(min_interest, 2),
        min_only_total_paid=round(min_paid, 2),
        min_only_converged=min_converged,
        fixed_payment_amount=round(fixed_amt, 2),
        fixed_payment_months=fix_months,
        fixed_payment_total_interest=round(fix_interest, 2),
        interest_saved_with_fixed=round(min_interest - fix_interest, 2),
        months_saved_with_fixed=min_months - fix_months,
    )


def required_payment_for_target_months(balance: float, apr: float, target_months: int) -> float:
    """Return the fixed monthly payment needed to clear a card balance on schedule."""
    return round(calculate_monthly_payment(balance, apr, target_months), 2)
