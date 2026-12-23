"""Loan refinancing break-even, fee roll-in, and NPV comparison analyzer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from finai.debt.amortization import calculate_monthly_payment, generate_fixed_schedule

EPSILON = 1e-9


@dataclass(frozen=True)
class CurrentLoan:
    """Snapshot of the borrower's existing loan."""

    remaining_balance: float
    annual_rate: float
    remaining_months: int
    prepayment_penalty: float = 0.0

    def __post_init__(self) -> None:
        if self.remaining_balance <= 0:
            raise ValueError("remaining_balance must be positive")
        if self.annual_rate < 0:
            raise ValueError("annual_rate cannot be negative")
        if self.remaining_months <= 0:
            raise ValueError("remaining_months must be positive")
        if self.prepayment_penalty < 0:
            raise ValueError("prepayment_penalty cannot be negative")


@dataclass(frozen=True)
class RefinanceOffer:
    """Terms of a proposed replacement loan."""

    name: str
    annual_rate: float
    term_months: int
    closing_costs: float = 0.0
    points: float = 0.0
    lender_credit: float = 0.0
    roll_costs_into_loan: bool = False
    cash_out: float = 0.0

    def __post_init__(self) -> None:
        if self.annual_rate < 0:
            raise ValueError("annual_rate cannot be negative")
        if self.term_months <= 0:
            raise ValueError("term_months must be positive")
        if self.closing_costs < 0 or self.points < 0 or self.lender_credit < 0:
            raise ValueError("Fees, points, and credits cannot be negative")
        if self.cash_out < 0:
            raise ValueError("cash_out cannot be negative")


@dataclass(frozen=True)
class RefinanceAnalysis:
    """Comprehensive cost/benefit breakdown for a single refinance offer."""

    offer_name: str
    current_monthly_payment: float
    new_monthly_payment: float
    monthly_savings: float
    total_fees: float
    upfront_cash_needed: float
    new_principal: float
    current_remaining_interest: float
    new_total_interest: float
    lifetime_interest_savings: float
    net_lifetime_savings: float
    simple_break_even_months: float | None
    cumulative_balance_break_even_month: int | None
    npv_savings: float
    horizon_months: int
    horizon_net_savings: float
    worth_refinancing: bool
    rationale: str


def _discount_cash_flows(cash_flows: Sequence[float], annual_discount_rate: float) -> float:
    monthly_disc = annual_discount_rate / 12.0
    if monthly_disc <= EPSILON:
        return sum(cash_flows)
    return sum(cf / ((1.0 + monthly_disc) ** t) for t, cf in enumerate(cash_flows))


def analyze_refinance(
    current: CurrentLoan,
    offer: RefinanceOffer,
    expected_hold_months: int | None = None,
    annual_discount_rate: float = 0.05,
) -> RefinanceAnalysis:
    """Evaluate a refinancing offer against holding the existing loan to maturity.

    Computes both simple payment-delta break-even and true balance-plus-cash-flow
    break-even accounting for loan term resets and rolled-in closing costs.
    """
    if annual_discount_rate < 0:
        raise ValueError("annual_discount_rate cannot be negative")

    base_new_amount = current.remaining_balance + offer.cash_out
    points_cost = base_new_amount * (offer.points / 100.0)
    gross_fees = max(0.0, offer.closing_costs + points_cost + current.prepayment_penalty - offer.lender_credit)

    if offer.roll_costs_into_loan:
        new_principal = base_new_amount + gross_fees
        upfront_cash = 0.0
    else:
        new_principal = base_new_amount
        upfront_cash = gross_fees

    curr_pmt = calculate_monthly_payment(current.remaining_balance, current.annual_rate, current.remaining_months)
    new_pmt = calculate_monthly_payment(new_principal, offer.annual_rate, offer.term_months)
    monthly_savings = curr_pmt - new_pmt

    curr_sched = generate_fixed_schedule(current.remaining_balance, current.annual_rate, current.remaining_months)
    new_sched = generate_fixed_schedule(new_principal, offer.annual_rate, offer.term_months)

    lifetime_interest_savings = curr_sched.total_interest - new_sched.total_interest
    # Adjust for cash-out principal being borrowed separately
    net_lifetime_savings = (
        curr_sched.total_paid - (new_sched.total_paid - offer.cash_out) - upfront_cash
    )

    simple_be: float | None = None
    if monthly_savings > EPSILON and gross_fees > EPSILON:
        simple_be = round(gross_fees / monthly_savings, 1)
    elif monthly_savings > EPSILON and gross_fees <= EPSILON:
        simple_be = 0.0

    # Month-by-month economic position: cumulative cash saved + equity difference.
    horizon = expected_hold_months if expected_hold_months is not None else max(
        current.remaining_months, offer.term_months
    )
    if horizon <= 0:
        raise ValueError("expected_hold_months must be positive")

    cum_cf_benefit = -upfront_cash
    cash_flows: list[float] = [-upfront_cash]
    true_be_month: int | None = 0 if upfront_cash <= EPSILON and offer.roll_costs_into_loan is False else None
    horizon_net_savings = 0.0

    max_len = max(horizon, current.remaining_months, offer.term_months)
    for m in range(1, max_len + 1):
        c_row = curr_sched.entries[m - 1] if m <= len(curr_sched.entries) else None
        n_row = new_sched.entries[m - 1] if m <= len(new_sched.entries) else None
        c_pay = (c_row.scheduled_payment if c_row else 0.0)
        n_pay = (n_row.scheduled_payment if n_row else 0.0)
        c_bal = c_row.ending_balance if c_row else 0.0
        n_bal = max(0.0, (n_row.ending_balance if n_row else 0.0) - offer.cash_out)

        delta_cf = c_pay - n_pay
        cum_cf_benefit += delta_cf
        net_position = cum_cf_benefit + (c_bal - n_bal)

        if m <= horizon:
            cash_flows.append(delta_cf)
            if m == horizon:
                horizon_net_savings = net_position

        if true_be_month is None and net_position >= 0.0:
            true_be_month = m

    # Add terminal payoff balance advantage into NPV at expected hold horizon.
    c_end_bal = curr_sched.entries[horizon - 1].ending_balance if horizon <= len(curr_sched.entries) else 0.0
    n_end_bal = (
        max(0.0, new_sched.entries[horizon - 1].ending_balance - offer.cash_out)
        if horizon <= len(new_sched.entries)
        else 0.0
    )
    cash_flows[-1] += c_end_bal - n_end_bal
    npv = _discount_cash_flows(cash_flows, annual_discount_rate)

    worth = npv > 0.0 and (true_be_month is not None and true_be_month <= horizon)
    if worth:
        rationale = (
            f"Positive NPV (${npv:,.2f}) over {horizon} months; "
            f"breaks even in month {true_be_month}."
        )
    elif monthly_savings <= 0 and net_lifetime_savings <= 0:
        rationale = "Higher payment and higher total cost than keeping the current loan."
    elif true_be_month is None or true_be_month > horizon:
        rationale = f"Does not break even within the {horizon}-month expected hold window."
    else:
        rationale = f"Negative NPV (${npv:,.2f}) at {annual_discount_rate:.1%} discount rate."

    return RefinanceAnalysis(
        offer_name=offer.name,
        current_monthly_payment=round(curr_pmt, 2),
        new_monthly_payment=round(new_pmt, 2),
        monthly_savings=round(monthly_savings, 2),
        total_fees=round(gross_fees, 2),
        upfront_cash_needed=round(upfront_cash, 2),
        new_principal=round(new_principal, 2),
        current_remaining_interest=curr_sched.total_interest,
        new_total_interest=new_sched.total_interest,
        lifetime_interest_savings=round(lifetime_interest_savings, 2),
        net_lifetime_savings=round(net_lifetime_savings, 2),
        simple_break_even_months=simple_be,
        cumulative_balance_break_even_month=true_be_month,
        npv_savings=round(npv, 2),
        horizon_months=horizon,
        horizon_net_savings=round(horizon_net_savings, 2),
        worth_refinancing=worth,
        rationale=rationale,
    )


def compare_offers(
    current: CurrentLoan,
    offers: Sequence[RefinanceOffer],
    expected_hold_months: int | None = None,
    annual_discount_rate: float = 0.05,
) -> list[RefinanceAnalysis]:
    """Analyze and rank multiple refinance offers by descending NPV savings."""
    analyses = [
        analyze_refinance(
            current,
            offer,
            expected_hold_months=expected_hold_months,
            annual_discount_rate=annual_discount_rate,
        )
        for offer in offers
    ]
    return sorted(analyses, key=lambda a: a.npv_savings, reverse=True)


def max_acceptable_fees(
    current: CurrentLoan,
    new_annual_rate: float,
    new_term_months: int,
    target_break_even_months: int,
) -> float:
    """Maximum upfront fees allowed to break even on payment delta within target months."""
    if target_break_even_months <= 0:
        raise ValueError("target_break_even_months must be positive")
    curr_pmt = calculate_monthly_payment(current.remaining_balance, current.annual_rate, current.remaining_months)
    new_pmt = calculate_monthly_payment(current.remaining_balance, new_annual_rate, new_term_months)
    monthly_delta = curr_pmt - new_pmt
    return round(max(0.0, monthly_delta * target_break_even_months), 2)
