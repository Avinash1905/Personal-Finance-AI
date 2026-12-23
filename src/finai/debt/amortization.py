"""Fixed-rate and variable-rate loan amortization schedules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import calendar
import math
from typing import Mapping, Sequence

EPSILON = 1e-9


def _add_months(anchor: date, months: int) -> date:
    """Return a date shifted by ``months`` calendar months, clamping day-of-month."""
    month_index = (anchor.month - 1) + months
    year = anchor.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(anchor.day, last_day))


@dataclass(frozen=True)
class RateAdjustment:
    """Scheduled annual interest rate change for a variable-rate loan."""

    effective_period: int
    annual_rate: float

    def __post_init__(self) -> None:
        if self.effective_period < 1:
            raise ValueError("effective_period must be >= 1")
        if self.annual_rate < 0:
            raise ValueError("annual_rate cannot be negative")


@dataclass(frozen=True)
class AmortizationEntry:
    """Single installment row in an amortization schedule."""

    period: int
    payment_date: date | None
    annual_rate: float
    beginning_balance: float
    scheduled_payment: float
    extra_payment: float
    interest_paid: float
    principal_paid: float
    ending_balance: float
    cumulative_interest: float
    cumulative_principal: float


@dataclass(frozen=True)
class AmortizationSchedule:
    """Complete loan amortization schedule with aggregate totals."""

    principal: float
    term_months: int
    initial_annual_rate: float
    payments_per_year: int
    entries: tuple[AmortizationEntry, ...]
    total_interest: float
    total_principal: float
    total_paid: float
    total_extra_paid: float
    payoff_periods: int

    @property
    def weighted_average_rate(self) -> float:
        """Balance-weighted effective annual interest rate across the schedule."""
        total_bal = sum(e.beginning_balance for e in self.entries)
        if total_bal <= EPSILON:
            return self.initial_annual_rate
        return sum(e.beginning_balance * e.annual_rate for e in self.entries) / total_bal

    @property
    def payoff_date(self) -> date | None:
        """Final payment date when a start date was supplied."""
        return self.entries[-1].payment_date if self.entries else None


def calculate_monthly_payment(
    principal: float,
    annual_rate: float,
    term_months: int,
    payments_per_year: int = 12,
) -> float:
    """Compute the level installment payment for an amortizing loan.

    Handles zero-interest loans cleanly without division by zero.
    """
    if principal < 0:
        raise ValueError("principal cannot be negative")
    if annual_rate < 0:
        raise ValueError("annual_rate cannot be negative")
    if term_months <= 0:
        raise ValueError("term_months must be positive")
    if payments_per_year <= 0:
        raise ValueError("payments_per_year must be positive")
    if principal <= EPSILON:
        return 0.0

    total_periods = max(1, round(term_months * payments_per_year / 12))
    periodic_rate = annual_rate / payments_per_year
    if periodic_rate <= EPSILON:
        return principal / total_periods

    factor = math.pow(1.0 + periodic_rate, total_periods)
    return principal * (periodic_rate * factor) / (factor - 1.0)


def generate_fixed_schedule(
    principal: float,
    annual_rate: float,
    term_months: int,
    extra_payment: float = 0.0,
    one_time_extras: Mapping[int, float] | None = None,
    start_date: date | None = None,
    interest_only_periods: int = 0,
    payments_per_year: int = 12,
) -> AmortizationSchedule:
    """Generate a fixed-rate loan amortization schedule.

    Args:
        principal: Original loan balance.
        annual_rate: Nominal annual interest rate as a decimal (e.g. 0.065 for 6.5%).
        term_months: Total contractual loan duration in months.
        extra_payment: Recurring additional principal paid every installment.
        one_time_extras: Optional mapping of 1-indexed period -> lump-sum extra principal.
        start_date: Optional first payment date; subsequent dates advance by period.
        interest_only_periods: Initial periods where scheduled principal is zero.
        payments_per_year: Installment frequency (12 monthly, 26 biweekly, 24 semi-monthly).
    """
    return generate_variable_schedule(
        principal=principal,
        initial_annual_rate=annual_rate,
        term_months=term_months,
        rate_adjustments=(),
        extra_payment=extra_payment,
        one_time_extras=one_time_extras,
        start_date=start_date,
        interest_only_periods=interest_only_periods,
        payments_per_year=payments_per_year,
    )


def generate_variable_schedule(
    principal: float,
    initial_annual_rate: float,
    term_months: int,
    rate_adjustments: Sequence[RateAdjustment] = (),
    extra_payment: float = 0.0,
    one_time_extras: Mapping[int, float] | None = None,
    start_date: date | None = None,
    interest_only_periods: int = 0,
    payments_per_year: int = 12,
) -> AmortizationSchedule:
    """Generate an amortization schedule with optional variable-rate resets.

    At each ``RateAdjustment`` period the required payment is re-amortized over the
    remaining contractual term using the updated annual rate.
    """
    if principal < 0:
        raise ValueError("principal cannot be negative")
    if initial_annual_rate < 0:
        raise ValueError("initial_annual_rate cannot be negative")
    if term_months <= 0:
        raise ValueError("term_months must be positive")
    if extra_payment < 0:
        raise ValueError("extra_payment cannot be negative")
    if interest_only_periods < 0:
        raise ValueError("interest_only_periods cannot be negative")
    if payments_per_year <= 0:
        raise ValueError("payments_per_year must be positive")

    total_periods = max(1, round(term_months * payments_per_year / 12))
    if interest_only_periods >= total_periods:
        raise ValueError("interest_only_periods must be less than total periods")

    adj_map = {adj.effective_period: adj.annual_rate for adj in rate_adjustments}
    extras_map = dict(one_time_extras or {})

    balance = float(principal)
    current_rate = float(initial_annual_rate)
    amort_periods_left = total_periods - interest_only_periods
    scheduled_pmt = _period_payment(balance, current_rate, amort_periods_left, payments_per_year)

    entries: list[AmortizationEntry] = []
    cum_interest = 0.0
    cum_principal = 0.0
    cum_extra = 0.0
    period = 0

    while balance > EPSILON and period < total_periods:
        period += 1
        remaining_periods = total_periods - period + 1
        if period in adj_map:
            current_rate = adj_map[period]
            rem_amort = max(1, remaining_periods - max(0, interest_only_periods - period + 1))
            scheduled_pmt = _period_payment(balance, current_rate, rem_amort, payments_per_year)
        elif period == interest_only_periods + 1 and interest_only_periods > 0:
            scheduled_pmt = _period_payment(balance, current_rate, remaining_periods, payments_per_year)

        periodic_rate = current_rate / payments_per_year
        interest_due = balance * periodic_rate

        if period <= interest_only_periods:
            base_pmt = interest_due
            base_principal = 0.0
        else:
            base_pmt = min(scheduled_pmt, balance + interest_due)
            base_principal = max(0.0, base_pmt - interest_due)

        requested_extra = extra_payment + max(0.0, extras_map.get(period, 0.0))
        available_for_extra = max(0.0, balance - base_principal)
        actual_extra = min(requested_extra, available_for_extra)

        total_principal_paid = base_principal + actual_extra
        ending_balance = max(0.0, balance - total_principal_paid)
        if ending_balance < 1e-6:
            total_principal_paid += ending_balance
            ending_balance = 0.0

        cum_interest += interest_due
        cum_principal += total_principal_paid
        cum_extra += actual_extra

        pay_date = None
        if start_date is not None:
            if payments_per_year == 12:
                pay_date = _add_months(start_date, period - 1)
            else:
                day_step = round(365.25 / payments_per_year)
                pay_date = date.fromordinal(start_date.toordinal() + (period - 1) * day_step)

        entries.append(
            AmortizationEntry(
                period=period,
                payment_date=pay_date,
                annual_rate=current_rate,
                beginning_balance=round(balance, 2),
                scheduled_payment=round(base_pmt, 2),
                extra_payment=round(actual_extra, 2),
                interest_paid=round(interest_due, 2),
                principal_paid=round(total_principal_paid, 2),
                ending_balance=round(ending_balance, 2),
                cumulative_interest=round(cum_interest, 2),
                cumulative_principal=round(cum_principal, 2),
            )
        )
        balance = ending_balance

    return AmortizationSchedule(
        principal=round(principal, 2),
        term_months=term_months,
        initial_annual_rate=initial_annual_rate,
        payments_per_year=payments_per_year,
        entries=tuple(entries),
        total_interest=round(cum_interest, 2),
        total_principal=round(cum_principal, 2),
        total_paid=round(cum_interest + cum_principal, 2),
        total_extra_paid=round(cum_extra, 2),
        payoff_periods=len(entries),
    )


def _period_payment(balance: float, annual_rate: float, periods: int, payments_per_year: int) -> float:
    """Internal helper returning the exact level payment for ``periods`` installments."""
    if balance <= EPSILON or periods <= 0:
        return 0.0
    r = annual_rate / payments_per_year
    if r <= EPSILON:
        return balance / periods
    factor = math.pow(1.0 + r, periods)
    return balance * (r * factor) / (factor - 1.0)


def remaining_balance_after(
    principal: float,
    annual_rate: float,
    term_months: int,
    payments_made: int,
) -> float:
    """Closed-form remaining balance after ``payments_made`` monthly installments."""
    if payments_made <= 0:
        return round(principal, 2)
    if payments_made >= term_months:
        return 0.0
    r = annual_rate / 12.0
    if r <= EPSILON:
        return round(principal * (1.0 - payments_made / term_months), 2)
    f_n = math.pow(1.0 + r, term_months)
    f_p = math.pow(1.0 + r, payments_made)
    return round(principal * (f_n - f_p) / (f_n - 1.0), 2)


def compare_extra_payments(
    principal: float,
    annual_rate: float,
    term_months: int,
    extra_monthly_payment: float,
) -> dict[str, float | int]:
    """Compare baseline amortization against adding a recurring extra monthly payment."""
    baseline = generate_fixed_schedule(principal, annual_rate, term_months)
    accelerated = generate_fixed_schedule(
        principal,
        annual_rate,
        term_months,
        extra_payment=extra_monthly_payment,
    )
    return {
        "baseline_interest": baseline.total_interest,
        "accelerated_interest": accelerated.total_interest,
        "interest_saved": round(baseline.total_interest - accelerated.total_interest, 2),
        "baseline_months": baseline.payoff_periods,
        "accelerated_months": accelerated.payoff_periods,
        "months_saved": baseline.payoff_periods - accelerated.payoff_periods,
    }
