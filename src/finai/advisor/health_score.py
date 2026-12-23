"""Composite 0-100 personal financial health scorer with pillar diagnostics."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FinancialHealthInputs:
    """Core household financial metrics used to score overall financial health."""

    monthly_income: float
    monthly_essential_expenses: float
    monthly_total_expenses: float
    liquid_emergency_cash: float
    monthly_debt_payments: float = 0.0
    credit_balance: float = 0.0
    credit_limit: float = 0.0
    invested_retirement_assets: float = 0.0
    annual_income_multiple_target: float = 1.0  # e.g., Fidelity age-based benchmark
    has_health_insurance: bool = True
    has_term_life_if_dependents: bool = True
    has_dependents: bool = False


@dataclass(frozen=True)
class PillarScore:
    """Weighted score contribution for one health dimension."""

    name: str
    weight: float
    raw_score: float  # 0-100
    weighted_points: float
    status: str  # "strong" | "fair" | "weak"
    note: str


@dataclass(frozen=True)
class FinancialHealthReport:
    """Complete 0-100 composite financial health score and next actions."""

    total_score: float
    grade: str
    band: str
    pillars: tuple[PillarScore, ...]
    top_priorities: tuple[str, ...]


def _clamp(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, value))


def _status(score: float) -> str:
    if score >= 80.0:
        return "strong"
    if score >= 55.0:
        return "fair"
    return "weak"


def _grade(score: float) -> tuple[str, str]:
    if score >= 90:
        return "A", "Excellent"
    if score >= 80:
        return "B", "Strong"
    if score >= 65:
        return "C", "Steady"
    if score >= 50:
        return "D", "Vulnerable"
    return "F", "Critical"


def _pillar(name: str, weight: float, raw: float, note: str) -> PillarScore:
    score = round(_clamp(raw), 1)
    return PillarScore(
        name=name,
        weight=weight,
        raw_score=score,
        weighted_points=round(score * weight, 2),
        status=_status(score),
        note=note,
    )


def calculate_health_score(data: FinancialHealthInputs) -> FinancialHealthReport:
    """Compute a weighted 0-100 financial health score across 6 core pillars."""
    if data.monthly_income < 0 or data.monthly_essential_expenses < 0:
        raise ValueError("Income and expenses cannot be negative.")

    # 1. Emergency Fund Runway (25%) — full marks at 6+ months
    months_runway = (
        data.liquid_emergency_cash / data.monthly_essential_expenses
        if data.monthly_essential_expenses > 0
        else 6.0
    )
    ef_raw = (months_runway / 6.0) * 100.0
    ef_note = f"{months_runway:.1f} months of essential expenses covered (target: 6+)."

    # 2. Savings Rate (20%) — full marks at 25%+ savings rate
    savings_rate = (
        (data.monthly_income - data.monthly_total_expenses) / data.monthly_income
        if data.monthly_income > 0
        else 0.0
    )
    sr_raw = (savings_rate / 0.25) * 100.0 if savings_rate > 0 else 0.0
    sr_note = f"Monthly savings rate is {savings_rate * 100:.1f}% (target: 20-25%+)."

    # 3. Debt-to-Income Ratio (20%) — 100 pts at <= 10%, 0 pts at >= 50%
    dti = (data.monthly_debt_payments / data.monthly_income) if data.monthly_income > 0 else 0.0
    if dti <= 0.10:
        dti_raw = 100.0
    elif dti >= 0.50:
        dti_raw = 0.0
    else:
        dti_raw = ((0.50 - dti) / 0.40) * 100.0
    dti_note = f"Debt-to-income ratio is {dti * 100:.1f}% (target: <28%)."

    # 4. Credit Utilization (10%) — 100 pts at <= 10%, 0 pts at >= 80%
    if data.credit_limit <= 0:
        util = 0.0
        util_raw = 75.0
        util_note = "No revolving credit limit reported (neutral baseline score)."
    else:
        util = data.credit_balance / data.credit_limit
        if util <= 0.10:
            util_raw = 100.0
        elif util >= 0.80:
            util_raw = 0.0
        else:
            util_raw = ((0.80 - util) / 0.70) * 100.0
        util_note = f"Credit utilization is {util * 100:.1f}% (target: <10-30%)."

    # 5. Retirement Progress (15%) — vs. annual_income_multiple_target
    annual_income = data.monthly_income * 12.0
    target_assets = max(1.0, annual_income * max(0.25, data.annual_income_multiple_target))
    ret_ratio = data.invested_retirement_assets / target_assets if annual_income > 0 else 0.0
    ret_raw = ret_ratio * 100.0
    ret_note = f"Retirement balance is {ret_ratio * 100:.0f}% of your age benchmark ({data.annual_income_multiple_target:.1f}x income)."

    # 6. Risk / Insurance Protection (10%)
    if data.has_health_insurance and (not data.has_dependents or data.has_term_life_if_dependents):
        ins_raw = 100.0
        ins_note = "Core health and dependent life coverage reported active."
    elif data.has_health_insurance:
        ins_raw = 55.0
        ins_note = "Health coverage active, but term life insurance missing for dependents."
    elif data.has_dependents and data.has_term_life_if_dependents:
        ins_raw = 40.0
        ins_note = "Missing health insurance coverage creates major downside risk."
    else:
        ins_raw = 15.0
        ins_note = "Core health/risk protection appears unaddressed."

    pillars = (
        _pillar("Emergency Fund", 0.25, ef_raw, ef_note),
        _pillar("Savings Rate", 0.20, sr_raw, sr_note),
        _pillar("Debt-to-Income", 0.20, dti_raw, dti_note),
        _pillar("Credit Utilization", 0.10, util_raw, util_note),
        _pillar("Retirement Progress", 0.15, ret_raw, ret_note),
        _pillar("Insurance Protection", 0.10, ins_raw, ins_note),
    )

    total = round(sum(p.weighted_points for p in pillars), 1)
    grade, band = _grade(total)

    weakest = sorted(pillars, key=lambda p: (p.raw_score, -p.weight))
    priorities: list[str] = []
    for p in weakest[:3]:
        if p.raw_score < 85.0:
            priorities.append(f"Improve {p.name} ({p.raw_score:.0f}/100): {p.note}")
    if not priorities:
        priorities.append("Maintain automated savings and rebalance investments annually.")

    return FinancialHealthReport(
        total_score=total,
        grade=grade,
        band=band,
        pillars=pillars,
        top_priorities=tuple(priorities),
    )
