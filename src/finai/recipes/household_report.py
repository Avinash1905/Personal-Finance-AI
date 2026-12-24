"""Consolidated household financial statement and health scorecard recipe.

Combines balance sheet items, monthly cashflow metrics, member contributions,
liquidity/solvency ratios, and debt-to-income indicators into a single
executive summary suitable for Markdown, JSON, or HTML export pipelines.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Sequence

CENT = Decimal("0.01")
HUNDRED = Decimal("100")
ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class MemberSnapshot:
    """Financial summary contributed by one household member."""

    member_id: str
    display_name: str
    monthly_income: Decimal
    monthly_expenses: Decimal
    liquid_assets: Decimal
    invested_assets: Decimal
    total_liabilities: Decimal
    monthly_debt_service: Decimal = ZERO


@dataclass
class HouseholdReport:
    """Unified household balance sheet, cashflow ratios, and health score."""

    period: str
    member_count: int
    total_assets: Decimal
    liquid_assets: Decimal
    invested_assets: Decimal
    total_liabilities: Decimal
    net_worth: Decimal
    monthly_income: Decimal
    monthly_expenses: Decimal
    monthly_surplus: Decimal
    savings_rate_pct: Decimal
    emergency_months: Decimal
    debt_to_asset_pct: Decimal
    debt_to_income_pct: Decimal
    member_income_share_pct: dict[str, Decimal] = field(default_factory=dict)
    health_grade: str = "C"
    highlights: list[str] = field(default_factory=list)


def _grade_household(
    savings_rate: Decimal,
    emergency_months: Decimal,
    dti: Decimal,
    debt_to_asset: Decimal,
) -> str:
    points = 0
    if savings_rate >= Decimal("25"):
        points += 3
    elif savings_rate >= Decimal("15"):
        points += 2
    elif savings_rate >= Decimal("5"):
        points += 1

    if emergency_months >= Decimal("6"):
        points += 3
    elif emergency_months >= Decimal("3"):
        points += 2
    elif emergency_months >= Decimal("1"):
        points += 1

    if dti <= Decimal("20"):
        points += 2
    elif dti <= Decimal("36"):
        points += 1

    if debt_to_asset <= Decimal("30"):
        points += 2
    elif debt_to_asset <= Decimal("60"):
        points += 1

    if points >= 9:
        return "A"
    if points >= 7:
        return "B"
    if points >= 5:
        return "C"
    if points >= 3:
        return "D"
    return "F"


def build_household_report(
    period: str,
    members: Sequence[MemberSnapshot],
) -> HouseholdReport:
    """Roll up member balance sheets and cashflows into a household scorecard."""
    if not members:
        raise ValueError("At least one household member is required")

    liquid = _q2(sum((m.liquid_assets for m in members), ZERO))
    invested = _q2(sum((m.invested_assets for m in members), ZERO))
    assets = _q2(liquid + invested)
    liabilities = _q2(sum((m.total_liabilities for m in members), ZERO))
    net_worth = _q2(assets - liabilities)

    income = _q2(sum((m.monthly_income for m in members), ZERO))
    expenses = _q2(sum((m.monthly_expenses for m in members), ZERO))
    debt_service = _q2(sum((m.monthly_debt_service for m in members), ZERO))
    surplus = _q2(income - expenses)

    savings_rate = _q2((surplus / income) * HUNDRED) if income > ZERO else ZERO
    emergency_months = _q2(liquid / expenses) if expenses > ZERO else ZERO
    debt_to_asset = _q2((liabilities / assets) * HUNDRED) if assets > ZERO else ZERO
    dti = _q2((debt_service / income) * HUNDRED) if income > ZERO else ZERO

    shares = {
        m.display_name: (_q2((m.monthly_income / income) * HUNDRED) if income > ZERO else ZERO)
        for m in members
    }
    grade = _grade_household(savings_rate, emergency_months, dti, debt_to_asset)

    highlights: list[str] = [
        f"Household net worth stands at {net_worth} across {len(members)} member(s).",
        f"Monthly surplus is {surplus} ({savings_rate}% savings rate).",
    ]
    if emergency_months < Decimal("3.00"):
        highlights.append("Liquidity alert: emergency reserve is below 3 months of expenses.")
    if dti > Decimal("36.00"):
        highlights.append("Leverage alert: debt-to-income exceeds the 36% guideline.")

    return HouseholdReport(
        period=period,
        member_count=len(members),
        total_assets=assets,
        liquid_assets=liquid,
        invested_assets=invested,
        total_liabilities=liabilities,
        net_worth=net_worth,
        monthly_income=income,
        monthly_expenses=expenses,
        monthly_surplus=surplus,
        savings_rate_pct=savings_rate,
        emergency_months=emergency_months,
        debt_to_asset_pct=debt_to_asset,
        debt_to_income_pct=dti,
        member_income_share_pct=shares,
        health_grade=grade,
        highlights=highlights,
    )
