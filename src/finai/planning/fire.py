"""Lean, Fat, Coast, and Barista FIRE planning engine."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum


class FireVariant(str, Enum):
    """Common Financial Independence, Retire Early variants."""

    LEAN = "lean"
    STANDARD = "standard"
    FAT = "fat"
    COAST = "coast"
    BARISTA = "barista"


@dataclass(frozen=True)
class FireInputs:
    """Input assumptions for FIRE target and timeline calculations."""

    current_age: int
    target_retirement_age: int
    current_invested: float
    annual_income: float
    annual_expenses: float
    expected_nominal_return: float = 0.08
    inflation_rate: float = 0.025
    safe_withdrawal_rate: float = 0.04
    lean_multiplier: float = 0.70
    fat_multiplier: float = 1.60
    barista_annual_income: float = 24000.0

    def __post_init__(self) -> None:
        if self.target_retirement_age <= self.current_age:
            raise ValueError("Target retirement age must exceed current age.")
        if self.current_invested < 0:
            raise ValueError("Current invested balance cannot be negative.")
        if self.annual_expenses <= 0:
            raise ValueError("Annual expenses must be positive.")
        if not (0 < self.safe_withdrawal_rate < 0.2):
            raise ValueError("Safe withdrawal rate must be between 0 and 0.2.")

    @property
    def real_return(self) -> float:
        """Fisher-equation inflation-adjusted expected return."""
        return (1.0 + self.expected_nominal_return) / (1.0 + self.inflation_rate) - 1.0

    @property
    def annual_savings(self) -> float:
        return self.annual_income - self.annual_expenses

    @property
    def savings_rate(self) -> float:
        return self.annual_savings / self.annual_income if self.annual_income > 0 else 0.0


@dataclass(frozen=True)
class FireTarget:
    """Metrics for a single FIRE variant."""

    variant: FireVariant
    annual_spending_target: float
    required_portfolio: float
    progress_pct: float
    years_to_target: float | None
    age_at_target: float | None
    achieved: bool


@dataclass(frozen=True)
class FireProjectionPoint:
    """Annual real-dollar projection snapshot."""

    year: int
    age: int
    starting_balance: float
    annual_contribution: float
    investment_growth: float
    ending_balance: float
    pct_of_standard_fi: float


@dataclass(frozen=True)
class FirePlanReport:
    """Comprehensive FIRE plan across all variants."""

    real_return_rate: float
    savings_rate: float
    monthly_savings: float
    targets: dict[FireVariant, FireTarget]
    coast_number_now: float
    is_coast_fi: bool
    trajectory: tuple[FireProjectionPoint, ...]
    savings_rate_sensitivity: tuple[tuple[float, float | None], ...]


def years_to_target(
    current_balance: float,
    annual_contribution: float,
    target_balance: float,
    real_return: float,
) -> float | None:
    """Solve for years needed to reach ``target_balance`` with continuous compounding steps."""
    if current_balance >= target_balance:
        return 0.0
    if real_return == 0.0:
        if annual_contribution <= 0:
            return None
        return (target_balance - current_balance) / annual_contribution

    denom = current_balance * real_return + annual_contribution
    numer = target_balance * real_return + annual_contribution
    if denom <= 0 or numer <= 0 or numer / denom <= 0:
        return None
    years = math.log(numer / denom) / math.log(1.0 + real_return)
    return round(years, 2) if years >= 0 and math.isfinite(years) else None


def coast_fire_number(target_fi_number: float, real_return: float, years_until_retirement: int) -> float:
    """Present portfolio value required today to compound to FI with zero added contributions."""
    if years_until_retirement <= 0:
        return target_fi_number
    if real_return <= -1.0:
        raise ValueError("Real return must be greater than -100%.")
    return target_fi_number / ((1.0 + real_return) ** years_until_retirement)


def _build_target(
    variant: FireVariant,
    spending: float,
    required: float,
    current: float,
    annual_savings: float,
    real_return: float,
    current_age: int,
) -> FireTarget:
    progress = min(100.0, (current / required) * 100.0) if required > 0 else 100.0
    yrs = years_to_target(current, annual_savings, required, real_return)
    age_at = round(current_age + yrs, 1) if yrs is not None else None
    return FireTarget(
        variant=variant,
        annual_spending_target=round(spending, 2),
        required_portfolio=round(required, 2),
        progress_pct=round(progress, 2),
        years_to_target=yrs,
        age_at_target=age_at,
        achieved=current >= required,
    )


def build_fire_plan(inputs: FireInputs, *, projection_years: int | None = None) -> FirePlanReport:
    """Generate Lean, Standard, Fat, Coast, and Barista FIRE targets and trajectory."""
    r = inputs.real_return
    swr = inputs.safe_withdrawal_rate
    horizon = inputs.target_retirement_age - inputs.current_age

    std_spending = inputs.annual_expenses
    lean_spending = std_spending * inputs.lean_multiplier
    fat_spending = std_spending * inputs.fat_multiplier
    barista_gap = max(0.0, std_spending - inputs.barista_annual_income)

    std_num = std_spending / swr
    lean_num = lean_spending / swr
    fat_num = fat_spending / swr
    coast_num = coast_fire_number(std_num, r, horizon)
    barista_num = barista_gap / swr

    savings = inputs.annual_savings
    targets = {
        FireVariant.LEAN: _build_target(
            FireVariant.LEAN, lean_spending, lean_num, inputs.current_invested, savings, r, inputs.current_age
        ),
        FireVariant.STANDARD: _build_target(
            FireVariant.STANDARD, std_spending, std_num, inputs.current_invested, savings, r, inputs.current_age
        ),
        FireVariant.FAT: _build_target(
            FireVariant.FAT, fat_spending, fat_num, inputs.current_invested, savings, r, inputs.current_age
        ),
        FireVariant.COAST: _build_target(
            FireVariant.COAST, std_spending, coast_num, inputs.current_invested, savings, r, inputs.current_age
        ),
        FireVariant.BARISTA: _build_target(
            FireVariant.BARISTA, barista_gap, barista_num, inputs.current_invested, savings, r, inputs.current_age
        ),
    }

    steps = projection_years if projection_years is not None else max(10, horizon)
    trajectory: list[FireProjectionPoint] = []
    balance = inputs.current_invested
    for yr in range(1, steps + 1):
        growth = balance * r
        end = max(0.0, balance + growth + savings)
        pct = min(999.9, (end / std_num) * 100.0) if std_num > 0 else 100.0
        trajectory.append(
            FireProjectionPoint(
                year=yr,
                age=inputs.current_age + yr,
                starting_balance=round(balance, 2),
                annual_contribution=round(savings, 2),
                investment_growth=round(growth, 2),
                ending_balance=round(end, 2),
                pct_of_standard_fi=round(pct, 2),
            )
        )
        balance = end

    # Savings-rate sensitivity table (10% to 70% savings rate)
    sensitivity: list[tuple[float, float | None]] = []
    if inputs.annual_income > 0:
        for sr in (0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70):
            hyp_savings = inputs.annual_income * sr
            hyp_expenses = inputs.annual_income * (1.0 - sr)
            hyp_target = hyp_expenses / swr
            sensitivity.append((sr, years_to_target(inputs.current_invested, hyp_savings, hyp_target, r)))

    return FirePlanReport(
        real_return_rate=round(r, 6),
        savings_rate=round(inputs.savings_rate, 4),
        monthly_savings=round(savings / 12.0, 2),
        targets=targets,
        coast_number_now=round(coast_num, 2),
        is_coast_fi=inputs.current_invested >= coast_num,
        trajectory=tuple(trajectory),
        savings_rate_sensitivity=tuple(sensitivity),
    )
