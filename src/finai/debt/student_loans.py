"""Student loan repayment planner and income-driven repayment (IDR) comparator."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Sequence

from finai.debt.amortization import calculate_monthly_payment

EPSILON = 1e-6


class RepaymentPlanType(str, Enum):
    """Supported federal-style student loan repayment plans."""

    STANDARD_10 = "standard_10"
    EXTENDED_25 = "extended_25"
    GRADUATED = "graduated"
    IDR_IBR = "idr_ibr"
    IDR_SAVE = "idr_save"
    PSLF_IDR = "pslf_idr"


@dataclass(frozen=True)
class StudentLoanProfile:
    """Borrower and loan profile used to simulate repayment plans."""

    balance: float
    annual_rate: float
    annual_agi: float
    family_size: int = 1
    annual_income_growth: float = 0.03
    federal_poverty_base: float = 15060.0
    poverty_per_additional_person: float = 5380.0
    tax_rate_on_forgiveness: float = 0.22

    def __post_init__(self) -> None:
        if self.balance < 0:
            raise ValueError("balance cannot be negative")
        if self.annual_rate < 0:
            raise ValueError("annual_rate cannot be negative")
        if self.annual_agi < 0:
            raise ValueError("annual_agi cannot be negative")
        if self.family_size < 1:
            raise ValueError("family_size must be >= 1")


@dataclass(frozen=True)
class StudentLoanProjection:
    """Outcome summary for a single repayment plan simulation."""

    plan: RepaymentPlanType
    initial_monthly_payment: float
    final_monthly_payment: float
    peak_monthly_payment: float
    months_in_repayment: int
    total_paid: float
    total_interest_paid: float
    forgiven_balance: float
    estimated_tax_bomb: float
    effective_total_cost: float
    ending_balance: float


def _poverty_guideline(profile: StudentLoanProfile) -> float:
    return profile.federal_poverty_base + (profile.family_size - 1) * profile.poverty_per_additional_person


def discretionary_income(annual_agi: float, poverty_line: float, multiplier: float) -> float:
    """Return annual discretionary income above ``multiplier * poverty_line``."""
    return max(0.0, annual_agi - poverty_line * multiplier)


def _idr_monthly_payment(
    annual_agi: float,
    poverty_line: float,
    pct_of_discretionary: float,
    poverty_multiplier: float,
    standard_cap: float | None = None,
) -> float:
    disc = discretionary_income(annual_agi, poverty_line, poverty_multiplier)
    monthly = (disc * pct_of_discretionary) / 12.0
    if standard_cap is not None:
        monthly = min(monthly, standard_cap)
    return max(0.0, monthly)


def simulate_repayment_plan(
    profile: StudentLoanProfile,
    plan: RepaymentPlanType,
    extra_monthly_payment: float = 0.0,
) -> StudentLoanProjection:
    """Simulate a student loan under the specified repayment plan.

    IDR plans apply annual income growth, recalculate payments yearly, model
    interest subsidy under SAVE (unpaid monthly interest does not accrue), and
    track forgiveness + taxable forgiveness ("tax bomb") for non-PSLF plans.
    """
    if extra_monthly_payment < 0:
        raise ValueError("extra_monthly_payment cannot be negative")

    if profile.balance <= EPSILON:
        return StudentLoanProjection(
            plan=plan,
            initial_monthly_payment=0.0,
            final_monthly_payment=0.0,
            peak_monthly_payment=0.0,
            months_in_repayment=0,
            total_paid=0.0,
            total_interest_paid=0.0,
            forgiven_balance=0.0,
            estimated_tax_bomb=0.0,
            effective_total_cost=0.0,
            ending_balance=0.0,
        )

    balance = float(profile.balance)
    standard_10_pmt = calculate_monthly_payment(balance, profile.annual_rate, 120)
    poverty_line = _poverty_guideline(profile)

    if plan == RepaymentPlanType.STANDARD_10:
        max_months = 120
    elif plan == RepaymentPlanType.EXTENDED_25:
        max_months = 300
    elif plan == RepaymentPlanType.GRADUATED:
        max_months = 120
    elif plan == RepaymentPlanType.IDR_IBR:
        max_months = 240
    elif plan == RepaymentPlanType.IDR_SAVE:
        max_months = 240
    elif plan == RepaymentPlanType.PSLF_IDR:
        max_months = 120
    else:
        raise ValueError(f"Unsupported repayment plan: {plan}")

    extended_pmt = calculate_monthly_payment(balance, profile.annual_rate, 300)
    # Graduated starts near interest-only + small principal and steps up every 2 years.
    min_grad_start = max(balance * (profile.annual_rate / 12.0) * 1.05, standard_10_pmt * 0.50)

    total_paid = 0.0
    total_interest = 0.0
    payments_seen: list[float] = []
    current_agi = profile.annual_agi
    current_poverty = poverty_line
    month = 0

    while balance > EPSILON and month < max_months:
        month += 1
        if month > 1 and (month - 1) % 12 == 0:
            current_agi *= (1.0 + profile.annual_income_growth)
            current_poverty *= 1.025  # approximate annual CPI adjustment

        monthly_interest = balance * (profile.annual_rate / 12.0)

        if plan == RepaymentPlanType.STANDARD_10:
            req_pmt = standard_10_pmt
        elif plan == RepaymentPlanType.EXTENDED_25:
            req_pmt = extended_pmt
        elif plan == RepaymentPlanType.GRADUATED:
            step = (month - 1) // 24  # increases every 24 months
            if step < 4:
                req_pmt = min_grad_start * (1.07 ** step)
            else:
                remaining_m = max_months - month + 1
                req_pmt = calculate_monthly_payment(balance, profile.annual_rate, remaining_m)
        elif plan == RepaymentPlanType.IDR_IBR:
            req_pmt = _idr_monthly_payment(current_agi, current_poverty, 0.10, 1.50, standard_cap=standard_10_pmt)
        elif plan == RepaymentPlanType.IDR_SAVE:
            req_pmt = _idr_monthly_payment(current_agi, current_poverty, 0.05, 2.25, standard_cap=None)
        else:  # PSLF_IDR
            req_pmt = _idr_monthly_payment(current_agi, current_poverty, 0.10, 1.50, standard_cap=standard_10_pmt)

        # SAVE subsidy waives unpaid monthly interest above the required payment.
        if plan == RepaymentPlanType.IDR_SAVE and req_pmt < monthly_interest:
            accrued_interest = req_pmt
        else:
            accrued_interest = monthly_interest

        balance += accrued_interest
        total_interest += accrued_interest

        payment = min(balance, req_pmt + extra_monthly_payment)
        balance = max(0.0, balance - payment)
        if balance < 1e-4:
            balance = 0.0
        total_paid += payment
        payments_seen.append(payment)

    forgiven = 0.0
    tax_bomb = 0.0
    if balance > EPSILON and plan in (
        RepaymentPlanType.IDR_IBR,
        RepaymentPlanType.IDR_SAVE,
        RepaymentPlanType.PSLF_IDR,
    ):
        forgiven = balance
        balance = 0.0
        if plan != RepaymentPlanType.PSLF_IDR:
            tax_bomb = forgiven * profile.tax_rate_on_forgiveness

    return StudentLoanProjection(
        plan=plan,
        initial_monthly_payment=round(payments_seen[0], 2) if payments_seen else 0.0,
        final_monthly_payment=round(payments_seen[-1], 2) if payments_seen else 0.0,
        peak_monthly_payment=round(max(payments_seen), 2) if payments_seen else 0.0,
        months_in_repayment=month,
        total_paid=round(total_paid, 2),
        total_interest_paid=round(total_interest, 2),
        forgiven_balance=round(forgiven, 2),
        estimated_tax_bomb=round(tax_bomb, 2),
        effective_total_cost=round(total_paid + tax_bomb, 2),
        ending_balance=round(balance, 2),
    )


def compare_repayment_plans(
    profile: StudentLoanProfile,
    plans: Sequence[RepaymentPlanType] = (
        RepaymentPlanType.STANDARD_10,
        RepaymentPlanType.EXTENDED_25,
        RepaymentPlanType.GRADUATED,
        RepaymentPlanType.IDR_IBR,
        RepaymentPlanType.IDR_SAVE,
        RepaymentPlanType.PSLF_IDR,
    ),
) -> list[StudentLoanProjection]:
    """Run all requested student loan plans and sort by lowest effective total cost."""
    results = [simulate_repayment_plan(profile, p) for p in plans]
    return sorted(results, key=lambda r: r.effective_total_cost)
