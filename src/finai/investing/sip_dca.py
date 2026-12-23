"""SIP, annual step-up SIP, goal-seeking, and DCA vs lump-sum planner."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

EPSILON = 1e-9


@dataclass(frozen=True)
class SIPYearSnapshot:
    """Yearly progress snapshot of a Systematic Investment Plan (SIP)."""

    year: int
    monthly_contribution: float
    annual_contribution: float
    cumulative_invested: float
    ending_value: float
    real_ending_value: float
    wealth_gained: float


@dataclass(frozen=True)
class SIPProjection:
    """Complete result of a constant or step-up SIP projection."""

    years: int
    starting_monthly_sip: float
    final_monthly_sip: float
    step_up_rate: float
    expected_annual_return: float
    total_invested: float
    ending_value: float
    real_ending_value: float
    total_gain: float
    gain_multiple: float
    yearly_schedule: tuple[SIPYearSnapshot, ...]


@dataclass(frozen=True)
class DCAVsLumpSumResult:
    """Comparison of investing a total budget via lump-sum versus staged DCA."""

    total_budget: float
    periods: int
    lump_sum_shares: float
    lump_sum_final_value: float
    lump_sum_return: float
    dca_shares: float
    dca_avg_cost_per_share: float
    dca_final_value: float
    dca_return: float
    value_difference_lump_minus_dca: float
    winner: str


def project_sip(
    monthly_contribution: float,
    years: int,
    expected_annual_return: float,
    annual_step_up_rate: float = 0.0,
    initial_lump_sum: float = 0.0,
    inflation_rate: float = 0.0,
    invest_at_start_of_month: bool = True,
) -> SIPProjection:
    """Project a Systematic Investment Plan with optional annual step-up and inflation.

    Args:
        monthly_contribution: Initial monthly SIP amount.
        years: Investment horizon in years.
        expected_annual_return: Nominal annual compounded return (e.g. 0.10 for 10%).
        annual_step_up_rate: Yearly percentage increase in monthly SIP (e.g. 0.10 for 10%).
        initial_lump_sum: Optional starting corpus invested at t=0.
        inflation_rate: Annual inflation rate used to compute real purchasing-power value.
        invest_at_start_of_month: Annuity-due (True) vs ordinary annuity (False).
    """
    if monthly_contribution < 0 or initial_lump_sum < 0:
        raise ValueError("Contribution amounts cannot be negative")
    if years <= 0:
        raise ValueError("years must be positive")
    if expected_annual_return <= -1.0 or inflation_rate <= -1.0:
        raise ValueError("Return and inflation rates must be > -1.0")
    if annual_step_up_rate < -0.99:
        raise ValueError("annual_step_up_rate is unrealistically low")

    monthly_rate = math.pow(1.0 + expected_annual_return, 1.0 / 12.0) - 1.0
    balance = float(initial_lump_sum)
    cum_invested = float(initial_lump_sum)
    current_sip = float(monthly_contribution)
    snapshots: list[SIPYearSnapshot] = []

    for year in range(1, years + 1):
        yr_contrib = 0.0
        for _ in range(12):
            if invest_at_start_of_month:
                balance += current_sip
                cum_invested += current_sip
                yr_contrib += current_sip
                balance *= (1.0 + monthly_rate)
            else:
                balance *= (1.0 + monthly_rate)
                balance += current_sip
                cum_invested += current_sip
                yr_contrib += current_sip

        real_val = balance / math.pow(1.0 + inflation_rate, year)
        snapshots.append(
            SIPYearSnapshot(
                year=year,
                monthly_contribution=round(current_sip, 2),
                annual_contribution=round(yr_contrib, 2),
                cumulative_invested=round(cum_invested, 2),
                ending_value=round(balance, 2),
                real_ending_value=round(real_val, 2),
                wealth_gained=round(balance - cum_invested, 2),
            )
        )
        if year < years:
            current_sip *= (1.0 + annual_step_up_rate)

    real_end = snapshots[-1].real_ending_value
    gain = balance - cum_invested
    multiple = (balance / cum_invested) if cum_invested > EPSILON else 0.0

    return SIPProjection(
        years=years,
        starting_monthly_sip=round(monthly_contribution, 2),
        final_monthly_sip=round(snapshots[-1].monthly_contribution, 2),
        step_up_rate=annual_step_up_rate,
        expected_annual_return=expected_annual_return,
        total_invested=round(cum_invested, 2),
        ending_value=round(balance, 2),
        real_ending_value=real_end,
        total_gain=round(gain, 2),
        gain_multiple=round(multiple, 4),
        yearly_schedule=tuple(snapshots),
    )


def required_monthly_sip(
    target_corpus: float,
    years: int,
    expected_annual_return: float,
    initial_lump_sum: float = 0.0,
    annual_step_up_rate: float = 0.0,
) -> float:
    """Solve for the starting monthly SIP required to reach ``target_corpus``.

    Uses exact closed-form math for flat SIP and bisection for step-up SIP.
    """
    if target_corpus <= 0 or years <= 0:
        return 0.0
    lump_fv = initial_lump_sum * math.pow(1.0 + expected_annual_return, years)
    remaining = target_corpus - lump_fv
    if remaining <= 0:
        return 0.0

    if abs(annual_step_up_rate) <= EPSILON:
        r_m = math.pow(1.0 + expected_annual_return, 1.0 / 12.0) - 1.0
        n = years * 12
        if abs(r_m) <= EPSILON:
            return round(remaining / n, 2)
        annuity_factor = ((math.pow(1.0 + r_m, n) - 1.0) / r_m) * (1.0 + r_m)
        return round(remaining / annuity_factor, 2)

    # Monotonic bisection for step-up SIP.
    low, high = 0.0, remaining / (years * 12) + 100.0
    while project_sip(high, years, expected_annual_return, annual_step_up_rate, initial_lump_sum).ending_value < target_corpus:
        high *= 2.0

    for _ in range(80):
        mid = 0.5 * (low + high)
        val = project_sip(mid, years, expected_annual_return, annual_step_up_rate, initial_lump_sum).ending_value
        if abs(val - target_corpus) < 0.01:
            return round(mid, 2)
        if val < target_corpus:
            low = mid
        else:
            high = mid

    return round(0.5 * (low + high), 2)


def compare_dca_vs_lump_sum(
    total_budget: float,
    price_series: Sequence[float],
    cash_annual_yield: float = 0.0,
    periods_per_year: int = 12,
) -> DCAVsLumpSumResult:
    """Compare investing all capital upfront vs splitting evenly across ``price_series``.

    Uninvested DCA cash optionally earns ``cash_annual_yield`` while waiting to deploy.
    """
    if total_budget <= 0:
        raise ValueError("total_budget must be positive")
    if len(price_series) < 2:
        raise ValueError("price_series must contain at least 2 prices")
    if any(p <= 0 for p in price_series):
        raise ValueError("All prices must be positive")

    n = len(price_series)
    end_price = price_series[-1]

    # Lump sum deploys 100% at t=0.
    ls_shares = total_budget / price_series[0]
    ls_final = ls_shares * end_price
    ls_ret = (ls_final / total_budget) - 1.0

    # DCA deploys evenly each period while remaining cash earns optional yield.
    cash_rate = cash_annual_yield / periods_per_year
    remaining_cash = float(total_budget)
    dca_shares = 0.0
    total_deployed = 0.0

    for idx, price in enumerate(price_series):
        remaining_steps = n - idx
        tranche = remaining_cash / remaining_steps
        dca_shares += tranche / price
        total_deployed += tranche
        remaining_cash = (remaining_cash - tranche) * (1.0 + cash_rate)

    dca_final = dca_shares * end_price + remaining_cash
    dca_avg_cost = total_deployed / dca_shares
    dca_ret = (dca_final / total_budget) - 1.0
    diff = ls_final - dca_final

    if abs(diff) < 1e-2:
        winner = "tie"
    elif diff > 0:
        winner = "lump_sum"
    else:
        winner = "dca"

    return DCAVsLumpSumResult(
        total_budget=round(total_budget, 2),
        periods=n,
        lump_sum_shares=round(ls_shares, 6),
        lump_sum_final_value=round(ls_final, 2),
        lump_sum_return=round(ls_ret, 4),
        dca_shares=round(dca_shares, 6),
        dca_avg_cost_per_share=round(dca_avg_cost, 4),
        dca_final_value=round(dca_final, 2),
        dca_return=round(dca_ret, 4),
        value_difference_lump_minus_dca=round(diff, 2),
        winner=winner,
    )
