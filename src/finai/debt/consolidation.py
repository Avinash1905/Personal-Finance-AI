"""Balance transfer and debt consolidation ROI analyzer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from finai.debt.amortization import calculate_monthly_payment, generate_fixed_schedule
from finai.debt.payoff import DebtAccount, PayoffStrategy, simulate_payoff

EPSILON = 1e-6


@dataclass(frozen=True)
class BalanceTransferOffer:
    """Credit card balance transfer promotional offer."""

    name: str
    transfer_fee_pct: float
    promo_apr: float = 0.0
    promo_months: int = 18
    post_promo_apr: float = 0.2199
    min_transfer_fee: float = 5.0
    credit_limit: float | None = None

    def __post_init__(self) -> None:
        if self.transfer_fee_pct < 0:
            raise ValueError("transfer_fee_pct cannot be negative")
        if self.promo_apr < 0 or self.post_promo_apr < 0:
            raise ValueError("APR values cannot be negative")
        if self.promo_months < 0:
            raise ValueError("promo_months cannot be negative")


@dataclass(frozen=True)
class ConsolidationLoanOffer:
    """Personal loan offer used to consolidate multiple high-APR debts."""

    name: str
    annual_rate: float
    term_months: int
    origination_fee_pct: float = 0.0
    flat_fee: float = 0.0
    deduct_fee_from_proceeds: bool = False

    def __post_init__(self) -> None:
        if self.annual_rate < 0:
            raise ValueError("annual_rate cannot be negative")
        if self.term_months <= 0:
            raise ValueError("term_months must be positive")
        if self.origination_fee_pct < 0 or self.flat_fee < 0:
            raise ValueError("Fees cannot be negative")


@dataclass(frozen=True)
class ConsolidationComparison:
    """Head-to-head comparison of keeping current debts vs consolidating."""

    strategy_name: str
    total_balance_transferred: float
    current_weighted_apr: float
    upfront_fee: float
    baseline_months: int
    consolidated_months: int
    baseline_total_interest: float
    consolidated_total_interest: float
    consolidated_total_cost: float  # interest + fees
    net_savings: float
    roi_on_fees: float | None
    recommended_monthly_payment: float
    worth_doing: bool


def weighted_average_apr(debts: Sequence[DebtAccount]) -> float:
    """Compute balance-weighted APR across a collection of debts."""
    total_bal = sum(d.balance for d in debts)
    if total_bal <= EPSILON:
        return 0.0
    return sum(d.balance * d.annual_rate for d in debts) / total_bal


def _simulate_balance_transfer_payoff(
    starting_balance: float,
    offer: BalanceTransferOffer,
    monthly_payment: float,
    max_months: int = 360,
) -> tuple[int, float]:
    bal = starting_balance
    total_interest = 0.0
    month = 0
    while bal > EPSILON and month < max_months:
        month += 1
        apr = offer.promo_apr if month <= offer.promo_months else offer.post_promo_apr
        intr = bal * (apr / 12.0)
        if monthly_payment <= intr + EPSILON:
            return max_months, total_interest + intr * (max_months - month + 1)
        pmt = min(bal + intr, monthly_payment)
        bal = max(0.0, bal + intr - pmt)
        if bal < 1e-4:
            bal = 0.0
        total_interest += intr
    return month, total_interest


def analyze_balance_transfer(
    debts: Sequence[DebtAccount],
    offer: BalanceTransferOffer,
    monthly_budget: float | None = None,
) -> ConsolidationComparison:
    """Evaluate transferring high-APR debts onto a promotional balance-transfer card.

    Automatically excludes zero-APR debts that would be worse off after paying a
    transfer fee, and respects an optional card credit limit ceiling.
    """
    eligible = sorted(
        [d for d in debts if d.balance > EPSILON and d.annual_rate > offer.promo_apr],
        key=lambda d: d.annual_rate,
        reverse=True,
    )
    if not eligible:
        return ConsolidationComparison(
            strategy_name=offer.name,
            total_balance_transferred=0.0,
            current_weighted_apr=round(weighted_average_apr(debts), 4),
            upfront_fee=0.0,
            baseline_months=0,
            consolidated_months=0,
            baseline_total_interest=0.0,
            consolidated_total_interest=0.0,
            consolidated_total_cost=0.0,
            net_savings=0.0,
            roi_on_fees=None,
            recommended_monthly_payment=0.0,
            worth_doing=False,
        )

    raw_total = sum(d.balance for d in eligible)
    if offer.credit_limit is not None:
        # Reserve headroom for the transfer fee inside the credit limit.
        max_principal = max(0.0, offer.credit_limit / (1.0 + offer.transfer_fee_pct))
        transferred = min(raw_total, max_principal)
    else:
        transferred = raw_total

    fee = max(offer.min_transfer_fee, transferred * offer.transfer_fee_pct) if transferred > 0 else 0.0
    if monthly_budget is None:
        # Default to clearing the balance before the promo window ends.
        promo_target = max(1, offer.promo_months)
        budget = calculate_monthly_payment(transferred + fee, offer.promo_apr, promo_target)
    else:
        budget = monthly_budget

    # Compare baseline avalanche payoff of the transferred portion only.
    scaled_debts: list[DebtAccount] = []
    remaining_to_scale = transferred
    for d in eligible:
        if remaining_to_scale <= EPSILON:
            break
        amt = min(d.balance, remaining_to_scale)
        ratio = amt / d.balance
        scaled_debts.append(
            DebtAccount(
                name=d.name,
                balance=amt,
                annual_rate=d.annual_rate,
                minimum_payment=d.minimum_payment * ratio,
            )
        )
        remaining_to_scale -= amt

    base_min = sum(d.minimum_payment for d in scaled_debts)
    extra_for_base = max(0.0, budget - base_min)
    baseline_plan = simulate_payoff(scaled_debts, extra_monthly_budget=extra_for_base, strategy=PayoffStrategy.AVALANCHE)

    months_bt, intr_bt = _simulate_balance_transfer_payoff(transferred + fee, offer, budget)
    total_cost_bt = intr_bt + fee
    net_savings = baseline_plan.total_interest_paid - total_cost_bt
    roi = (net_savings / fee) if fee > EPSILON else None

    return ConsolidationComparison(
        strategy_name=offer.name,
        total_balance_transferred=round(transferred, 2),
        current_weighted_apr=round(weighted_average_apr(scaled_debts), 4),
        upfront_fee=round(fee, 2),
        baseline_months=baseline_plan.months_to_debt_free,
        consolidated_months=months_bt,
        baseline_total_interest=baseline_plan.total_interest_paid,
        consolidated_total_interest=round(intr_bt, 2),
        consolidated_total_cost=round(total_cost_bt, 2),
        net_savings=round(net_savings, 2),
        roi_on_fees=round(roi, 3) if roi is not None else None,
        recommended_monthly_payment=round(
            calculate_monthly_payment(transferred + fee, offer.promo_apr, max(1, offer.promo_months)),
            2,
        ),
        worth_doing=net_savings > 0.0,
    )


def analyze_consolidation_loan(
    debts: Sequence[DebtAccount],
    offer: ConsolidationLoanOffer,
) -> ConsolidationComparison:
    """Evaluate replacing multiple existing debts with a single fixed-rate loan."""
    active = [d for d in debts if d.balance > EPSILON]
    total_bal = sum(d.balance for d in active)
    if total_bal <= EPSILON:
        return ConsolidationComparison(
            strategy_name=offer.name,
            total_balance_transferred=0.0,
            current_weighted_apr=0.0,
            upfront_fee=0.0,
            baseline_months=0,
            consolidated_months=0,
            baseline_total_interest=0.0,
            consolidated_total_interest=0.0,
            consolidated_total_cost=0.0,
            net_savings=0.0,
            roi_on_fees=None,
            recommended_monthly_payment=0.0,
            worth_doing=False,
        )

    fee = total_bal * offer.origination_fee_pct + offer.flat_fee
    financed_principal = total_bal + fee if offer.deduct_fee_from_proceeds else total_bal
    loan_sched = generate_fixed_schedule(financed_principal, offer.annual_rate, offer.term_months)
    loan_pmt = calculate_monthly_payment(financed_principal, offer.annual_rate, offer.term_months)

    base_min = sum(d.minimum_payment for d in active)
    extra_for_base = max(0.0, loan_pmt - base_min)
    baseline = simulate_payoff(active, extra_monthly_budget=extra_for_base, strategy=PayoffStrategy.AVALANCHE)

    total_cost = loan_sched.total_interest + fee
    net_savings = baseline.total_interest_paid - total_cost
    roi = (net_savings / fee) if fee > EPSILON else None

    return ConsolidationComparison(
        strategy_name=offer.name,
        total_balance_transferred=round(total_bal, 2),
        current_weighted_apr=round(weighted_average_apr(active), 4),
        upfront_fee=round(fee, 2),
        baseline_months=baseline.months_to_debt_free,
        consolidated_months=loan_sched.payoff_periods,
        baseline_total_interest=baseline.total_interest_paid,
        consolidated_total_interest=loan_sched.total_interest,
        consolidated_total_cost=round(total_cost, 2),
        net_savings=round(net_savings, 2),
        roi_on_fees=round(roi, 3) if roi is not None else None,
        recommended_monthly_payment=round(loan_pmt, 2),
        worth_doing=net_savings > 0.0,
    )
