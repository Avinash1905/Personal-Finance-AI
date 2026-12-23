"""Investment return calculators: XIRR, TWR, Modified Dietz MWR, and CAGR."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math
from typing import Sequence

EPSILON = 1e-10
DAYS_PER_YEAR = 365.0


@dataclass(frozen=True)
class CashFlow:
    """Dated cash flow from the investor's perspective.

    Contributions/deposits are negative; withdrawals/ending value are positive.
    """

    flow_date: date
    amount: float


@dataclass(frozen=True)
class ValuationPoint:
    """Portfolio valuation snapshot paired with external cash flow on that date."""

    valuation_date: date
    market_value: float
    external_cash_flow: float = 0.0  # positive = deposit, negative = withdrawal


def cagr(start_value: float, end_value: float, years: float) -> float:
    """Compute Compound Annual Growth Rate between two portfolio values."""
    if start_value <= 0:
        raise ValueError("start_value must be positive")
    if end_value < 0:
        raise ValueError("end_value cannot be negative")
    if years <= 0:
        raise ValueError("years must be positive")
    if end_value == 0:
        return -1.0
    return math.pow(end_value / start_value, 1.0 / years) - 1.0


def annualize_return(cumulative_return: float, days: int) -> float:
    """Annualize a holding-period return spanning ``days`` calendar days."""
    if days <= 0:
        raise ValueError("days must be positive")
    if cumulative_return <= -1.0:
        return -1.0
    return math.pow(1.0 + cumulative_return, DAYS_PER_YEAR / days) - 1.0


def real_return(nominal_return: float, inflation_rate: float) -> float:
    """Fisher-equation inflation-adjusted real return."""
    if inflation_rate <= -1.0:
        raise ValueError("inflation_rate must be > -1.0")
    return (1.0 + nominal_return) / (1.0 + inflation_rate) - 1.0


def xnpv(rate: float, cash_flows: Sequence[CashFlow]) -> float:
    """Net present value of irregularly dated cash flows."""
    if rate <= -1.0:
        raise ValueError("rate must be > -1.0")
    if not cash_flows:
        raise ValueError("cash_flows cannot be empty")
    origin = min(cf.flow_date for cf in cash_flows)
    total = 0.0
    for cf in cash_flows:
        years = (cf.flow_date - origin).days / DAYS_PER_YEAR
        total += cf.amount / math.pow(1.0 + rate, years)
    return total


def xirr(
    cash_flows: Sequence[CashFlow],
    guess: float = 0.10,
    max_iter: int = 100,
    tol: float = 1e-8,
) -> float:
    """Solve the annualized internal rate of return for irregular cash flows.

    Uses Newton-Raphson first for rapid quadratic convergence, falling back to
    bracketed bisection if the derivative becomes ill-conditioned or diverges.
    """
    if len(cash_flows) < 2:
        raise ValueError("At least two cash flows are required for XIRR")
    has_pos = any(cf.amount > 0 for cf in cash_flows)
    has_neg = any(cf.amount < 0 for cf in cash_flows)
    if not (has_pos and has_neg):
        raise ValueError("cash_flows must contain at least one positive and one negative amount")

    sorted_cf = sorted(cash_flows, key=lambda c: c.flow_date)
    origin = sorted_cf[0].flow_date
    pairs = [((cf.flow_date - origin).days / DAYS_PER_YEAR, cf.amount) for cf in sorted_cf]

    def npv_and_deriv(r: float) -> tuple[float, float]:
        base = 1.0 + r
        f = 0.0
        df = 0.0
        for t, amt in pairs:
            denom = math.pow(base, t)
            f += amt / denom
            if t != 0.0:
                df -= t * amt / (denom * base)
        return f, df

    # Attempt Newton-Raphson.
    rate = max(-0.99, guess)
    for _ in range(max_iter):
        try:
            f, df = npv_and_deriv(rate)
        except (OverflowError, ZeroDivisionError, ValueError):
            break
        if abs(f) < tol:
            return rate
        if abs(df) < EPSILON:
            break
        next_rate = rate - f / df
        if not (-0.9999 < next_rate < 100.0):
            break
        if abs(next_rate - rate) < tol:
            return next_rate
        rate = next_rate

    # Fallback: bracketed bisection search across wide feasible IRR range.
    low, high = -0.99, 10.0
    f_low = xnpv(low, sorted_cf)
    f_high = xnpv(high, sorted_cf)

    # Expand upper bracket if needed.
    expand_steps = 0
    while f_low * f_high > 0 and expand_steps < 10:
        high *= 2.0
        f_high = xnpv(high, sorted_cf)
        expand_steps += 1

    if f_low * f_high > 0:
        raise ValueError("Unable to bracket XIRR root for supplied cash flows")

    for _ in range(200):
        mid = 0.5 * (low + high)
        f_mid = xnpv(mid, sorted_cf)
        if abs(f_mid) < tol or (high - low) * 0.5 < tol:
            return mid
        if f_low * f_mid <= 0:
            high = mid
            f_high = f_mid
        else:
            low = mid
            f_low = f_mid

    return 0.5 * (low + high)


def time_weighted_return(
    valuations: Sequence[ValuationPoint],
    annualize: bool = False,
) -> float:
    """Compute True Time-Weighted Return (TWR) across sub-period valuations.

    Assumes ``external_cash_flow`` occurs at the start of the valuation snapshot
    (after prior sub-period return is realized, or immediately before next period).
    Specifically, for consecutive points ``t-1`` and ``t``:
    ``r_t = (V_t - CF_t) / V_{t-1} - 1``.
    """
    if len(valuations) < 2:
        raise ValueError("At least two valuation points are required for TWR")

    ordered = sorted(valuations, key=lambda v: v.valuation_date)
    growth = 1.0
    for prev, curr in zip(ordered[:-1], ordered[1:]):
        if prev.market_value <= EPSILON:
            raise ValueError("Starting sub-period market_value must be positive")
        adjusted_end = curr.market_value - curr.external_cash_flow
        sub_return = (adjusted_end / prev.market_value) - 1.0
        growth *= (1.0 + sub_return)

    cumulative = growth - 1.0
    if not annualize:
        return cumulative
    total_days = (ordered[-1].valuation_date - ordered[0].valuation_date).days
    if total_days <= 0:
        return cumulative
    return annualize_return(cumulative, total_days)


def modified_dietz_return(
    start_value: float,
    end_value: float,
    start_date: date,
    end_date: date,
    cash_flows: Sequence[CashFlow],
) -> float:
    """Compute Modified Dietz money-weighted return (MWR) over a period.

    Here deposits are positive cash flows and withdrawals are negative.
    """
    total_days = (end_date - start_date).days
    if total_days <= 0:
        raise ValueError("end_date must be after start_date")

    net_cf = 0.0
    weighted_cf = 0.0
    for cf in cash_flows:
        if start_date <= cf.flow_date <= end_date:
            elapsed = (cf.flow_date - start_date).days
            weight = (total_days - elapsed) / total_days
            net_cf += cf.amount
            weighted_cf += weight * cf.amount

    avg_capital = start_value + weighted_cf
    if avg_capital <= EPSILON:
        raise ValueError("Average invested capital must be positive")

    gain = end_value - start_value - net_cf
    return gain / avg_capital
