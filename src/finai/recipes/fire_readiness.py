"""FIRE readiness assessment recipe calculating Lean, Regular, and Fat FI.

Produces progress ratios, savings rate, Coast-FIRE threshold, estimated years
to independence, and a composite readiness score (0-100) using ``Decimal``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")
ONE = Decimal("1")
HUNDRED = Decimal("100")
ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class FireInputs:
    """Financial snapshot driving FIRE milestone calculations."""

    current_age: int
    target_age: int
    invested_assets: Decimal
    emergency_cash: Decimal
    annual_income_after_tax: Decimal
    annual_core_expenses: Decimal
    annual_full_expenses: Decimal
    annual_contribution: Decimal
    nominal_return: Decimal = Decimal("0.07")
    inflation_rate: Decimal = Decimal("0.025")
    swr: Decimal = Decimal("0.04")


@dataclass(frozen=True)
class FireAssessment:
    """Calculated independence targets, ETA, and qualitative readiness tier."""

    lean_fi_number: Decimal
    regular_fi_number: Decimal
    fat_fi_number: Decimal
    coast_fi_target: Decimal
    progress_pct: Decimal
    savings_rate_pct: Decimal
    emergency_runway_months: Decimal
    estimated_years_to_fi: int | None
    estimated_fi_age: int | None
    readiness_score: int
    tier: str
    next_actions: list[str] = field(default_factory=list)


def _years_to_target(
    start_balance: Decimal,
    annual_contrib: Decimal,
    real_return: Decimal,
    target: Decimal,
    max_years: int = 80,
) -> int | None:
    if start_balance >= target:
        return 0
    bal = start_balance
    for year in range(1, max_years + 1):
        bal = bal * (ONE + real_return) + annual_contrib
        if bal >= target:
            return year
    return None


def assess_fire_readiness(inputs: FireInputs) -> FireAssessment:
    """Evaluate a household's progress toward financial independence."""
    if inputs.swr <= ZERO or inputs.swr >= ONE:
        raise ValueError("Safe withdrawal rate must be strictly between 0 and 1")
    if inputs.annual_full_expenses <= ZERO:
        raise ValueError("annual_full_expenses must be positive")

    lean_fi = _q2(inputs.annual_core_expenses / inputs.swr)
    regular_fi = _q2(inputs.annual_full_expenses / inputs.swr)
    fat_fi = _q2((inputs.annual_full_expenses * Decimal("1.5")) / inputs.swr)

    real_return = (ONE + inputs.nominal_return) / (ONE + inputs.inflation_rate) - ONE
    years_left = max(0, inputs.target_age - inputs.current_age)
    coast_target = _q2(regular_fi / ((ONE + real_return) ** years_left))

    progress = _q2((inputs.invested_assets / regular_fi) * HUNDRED)
    savings_rate = (
        _q2((inputs.annual_contribution / inputs.annual_income_after_tax) * HUNDRED)
        if inputs.annual_income_after_tax > ZERO
        else ZERO
    )
    monthly_expense = inputs.annual_full_expenses / Decimal("12")
    runway_months = _q2(inputs.emergency_cash / monthly_expense)

    eta = _years_to_target(
        inputs.invested_assets,
        inputs.annual_contribution,
        real_return,
        regular_fi,
    )
    fi_age = (inputs.current_age + eta) if eta is not None else None

    score = 0
    score += int(min(Decimal("40"), progress * Decimal("0.40")))
    score += int(min(Decimal("30"), savings_rate * Decimal("0.60")))
    score += int(min(Decimal("20"), runway_months * Decimal("3.33")))
    if inputs.invested_assets >= coast_target:
        score += 10
    score = max(0, min(100, score))

    if progress >= HUNDRED:
        tier = "financially_independent"
    elif inputs.invested_assets >= lean_fi:
        tier = "lean_fi"
    elif inputs.invested_assets >= coast_target:
        tier = "coast_fi"
    elif score >= 60:
        tier = "on_track"
    else:
        tier = "building_base"

    actions: list[str] = []
    if runway_months < Decimal("6.00"):
        actions.append("Top up emergency cash reserve toward 6 months of expenses.")
    if savings_rate < Decimal("25.00"):
        actions.append("Increase automated savings rate closer to 25%+ of net income.")
    if eta is not None and fi_age is not None and fi_age > inputs.target_age:
        actions.append(
            f"Projected FI age ({fi_age}) exceeds target ({inputs.target_age}); "
            "boost contributions or trim recurring expenses."
        )
    if not actions:
        actions.append("Maintain contribution discipline and rebalance semi-annually.")

    return FireAssessment(
        lean_fi_number=lean_fi,
        regular_fi_number=regular_fi,
        fat_fi_number=fat_fi,
        coast_fi_target=coast_target,
        progress_pct=progress,
        savings_rate_pct=savings_rate,
        emergency_runway_months=runway_months,
        estimated_years_to_fi=eta,
        estimated_fi_age=fi_age,
        readiness_score=score,
        tier=tier,
        next_actions=actions,
    )
