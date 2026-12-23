"""Debt-to-income (DTI) ratio analysis and borrowing capacity calculator."""

from __future__ import annotations

from dataclasses import dataclass
import math

EPSILON = 1e-9


@dataclass(frozen=True)
class IncomeAndDebts:
    """Gross monthly income and recurring debt obligations."""

    gross_monthly_income: float
    housing_payment: float  # rent or PITI + HOA
    auto_loans: float = 0.0
    student_loans: float = 0.0
    credit_card_minimums: float = 0.0
    other_debt_payments: float = 0.0

    def __post_init__(self) -> None:
        if self.gross_monthly_income <= 0:
            raise ValueError("gross_monthly_income must be positive")
        for field_name in (
            "housing_payment",
            "auto_loans",
            "student_loans",
            "credit_card_minimums",
            "other_debt_payments",
        ):
            if getattr(self, field_name) < 0:
                raise ValueError(f"{field_name} cannot be negative")

    @property
    def non_housing_debt(self) -> float:
        """Total monthly non-housing recurring debt obligations."""
        return self.auto_loans + self.student_loans + self.credit_card_minimums + self.other_debt_payments

    @property
    def total_monthly_debt(self) -> float:
        """Combined monthly housing and non-housing debt."""
        return self.housing_payment + self.non_housing_debt


@dataclass(frozen=True)
class DTIReport:
    """Front-end and back-end DTI assessment against underwriting guidelines."""

    gross_monthly_income: float
    housing_payment: float
    non_housing_debt: float
    total_monthly_debt: float
    front_end_dti: float
    back_end_dti: float
    risk_tier: str
    meets_28_36_rule: bool
    qm_eligible: bool  # Qualified Mortgage generally <= 43% back-end DTI
    residual_monthly_income: float
    debt_reduction_for_36_pct: float
    guidance: str


@dataclass(frozen=True)
class BorrowingCapacity:
    """Maximum monthly payment and loan principal supported by underwriting limits."""

    gross_monthly_income: float
    existing_non_housing_debt: float
    max_front_end_payment: float
    max_back_end_housing_payment: float
    binding_max_housing_payment: float
    binding_constraint: str
    max_principal_at_rate: float
    max_home_price: float
    annual_rate: float
    term_months: int


def _classify_risk(back_end_dti: float) -> str:
    if back_end_dti <= 0.28:
        return "Healthy"
    if back_end_dti <= 0.36:
        return "Manageable"
    if back_end_dti <= 0.43:
        return "Elevated"
    if back_end_dti <= 0.50:
        return "High Risk"
    return "Critical"


def calculate_dti(profile: IncomeAndDebts) -> DTIReport:
    """Compute front-end and back-end DTI ratios and underwriting eligibility."""
    income = profile.gross_monthly_income
    housing = profile.housing_payment
    non_housing = profile.non_housing_debt
    total_debt = housing + non_housing

    front_end = housing / income
    back_end = total_debt / income
    tier = _classify_risk(back_end)
    meets_28_36 = front_end <= 0.28 + 1e-9 and back_end <= 0.36 + 1e-9
    qm_eligible = back_end <= 0.43 + 1e-9
    debt_reduction = max(0.0, total_debt - 0.36 * income)

    if meets_28_36:
        guidance = "Debt ratios satisfy the conservative 28/36 underwriting guideline."
    elif qm_eligible:
        guidance = (
            f"Qualifies under standard 43% QM cap; reducing monthly debt by "
            f"${debt_reduction:,.2f} reaches the 36% target."
        )
    else:
        excess = total_debt - 0.43 * income
        guidance = (
            f"Back-end DTI exceeds 43% Qualified Mortgage ceiling by ${excess:,.2f}/month; "
            "prioritize debt paydown before new borrowing."
        )

    return DTIReport(
        gross_monthly_income=round(income, 2),
        housing_payment=round(housing, 2),
        non_housing_debt=round(non_housing, 2),
        total_monthly_debt=round(total_debt, 2),
        front_end_dti=round(front_end, 4),
        back_end_dti=round(back_end, 4),
        risk_tier=tier,
        meets_28_36_rule=meets_28_36,
        qm_eligible=qm_eligible,
        residual_monthly_income=round(income - total_debt, 2),
        debt_reduction_for_36_pct=round(debt_reduction, 2),
        guidance=guidance,
    )


def max_loan_from_payment(
    monthly_payment: float,
    annual_rate: float,
    term_months: int,
) -> float:
    """Invert the standard amortization formula to find max loan principal."""
    if monthly_payment <= 0 or term_months <= 0:
        return 0.0
    if annual_rate < 0:
        raise ValueError("annual_rate cannot be negative")
    r = annual_rate / 12.0
    if r <= EPSILON:
        return monthly_payment * term_months
    factor = math.pow(1.0 + r, term_months)
    return monthly_payment * (factor - 1.0) / (r * factor)


def estimate_borrowing_capacity(
    gross_monthly_income: float,
    existing_non_housing_debt: float,
    annual_rate: float,
    term_months: int = 360,
    front_end_cap: float = 0.28,
    back_end_cap: float = 0.36,
    down_payment: float = 0.0,
    escrow_ratio: float = 0.20,
) -> BorrowingCapacity:
    """Estimate maximum mortgage/loan capacity under front- and back-end DTI limits.

    Args:
        gross_monthly_income: Pre-tax monthly income.
        existing_non_housing_debt: Recurring auto, student, card, and other debts.
        annual_rate: Assumed annual mortgage/loan rate.
        term_months: Loan amortization duration (default 360 months).
        front_end_cap: Maximum housing-to-income ratio (default 0.28).
        back_end_cap: Maximum total-debt-to-income ratio (default 0.36).
        down_payment: Available cash down payment added to max loan principal.
        escrow_ratio: Share of housing payment reserved for taxes/insurance/HOA.
    """
    if gross_monthly_income <= 0:
        raise ValueError("gross_monthly_income must be positive")
    if existing_non_housing_debt < 0:
        raise ValueError("existing_non_housing_debt cannot be negative")
    if not 0.0 < front_end_cap <= 1.0 or not 0.0 < back_end_cap <= 1.0:
        raise ValueError("DTI caps must be in (0, 1]")
    if not 0.0 <= escrow_ratio < 1.0:
        raise ValueError("escrow_ratio must be in [0, 1)")

    max_front = gross_monthly_income * front_end_cap
    max_back_housing = max(0.0, gross_monthly_income * back_end_cap - existing_non_housing_debt)

    if max_front <= max_back_housing:
        binding_pmt = max_front
        constraint = "front_end"
    else:
        binding_pmt = max_back_housing
        constraint = "back_end"

    pi_available = binding_pmt * (1.0 - escrow_ratio)
    max_principal = max_loan_from_payment(pi_available, annual_rate, term_months)

    return BorrowingCapacity(
        gross_monthly_income=round(gross_monthly_income, 2),
        existing_non_housing_debt=round(existing_non_housing_debt, 2),
        max_front_end_payment=round(max_front, 2),
        max_back_end_housing_payment=round(max_back_housing, 2),
        binding_max_housing_payment=round(binding_pmt, 2),
        binding_constraint=constraint,
        max_principal_at_rate=round(max_principal, 2),
        max_home_price=round(max_principal + max(0.0, down_payment), 2),
        annual_rate=annual_rate,
        term_months=term_months,
    )
