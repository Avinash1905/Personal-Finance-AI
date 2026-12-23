"""Inflation discounting, real-rate math, and goal future-cost projector."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

DEFAULT_CATEGORY_INFLATION: dict[str, float] = {
    "general": 0.03,
    "housing": 0.04,
    "education": 0.065,
    "healthcare": 0.07,
    "travel": 0.045,
    "wedding": 0.06,
    "india_general": 0.055,
    "india_education": 0.09,
    "india_healthcare": 0.10,
}


@dataclass(frozen=True)
class GoalInput:
    """Financial goal described in today's dollars/rupees."""

    name: str
    current_cost: float
    years_until_goal: int
    category: str = "general"
    inflation_rate: float | None = None
    expected_return_rate: float = 0.08
    current_saved: float = 0.0


@dataclass(frozen=True)
class GoalProjection:
    """Inflation-adjusted target cost and required funding pace."""

    name: str
    category: str
    years_until_goal: int
    inflation_rate: float
    current_cost: float
    future_cost: float
    inflation_multiplier: float
    projected_existing_savings: float
    funding_gap: float
    required_monthly_contribution: float
    required_lump_sum_today: float
    purchasing_power_of_current_cost: float


@dataclass(frozen=True)
class PurchasingPowerPoint:
    """Purchasing power decay snapshot for a fixed nominal amount."""

    year: int
    nominal_amount: float
    real_value: float
    cumulative_erosion_pct: float


def real_return_rate(nominal_rate: float, inflation_rate: float) -> float:
    """Exact Fisher equation: ``(1 + nominal) / (1 + inflation) - 1``."""
    if inflation_rate <= -1.0:
        raise ValueError("Inflation rate must exceed -100%.")
    return (1.0 + nominal_rate) / (1.0 + inflation_rate) - 1.0


def future_value_of_cost(current_cost: float, inflation_rate: float, years: int) -> float:
    """Compound today's cost forward at ``inflation_rate`` for ``years``."""
    if current_cost < 0 or years < 0:
        raise ValueError("Cost and years must be non-negative.")
    return round(current_cost * ((1.0 + inflation_rate) ** years), 2)


def present_value_purchasing_power(future_amount: float, inflation_rate: float, years: int) -> float:
    """Discount a nominal future amount back to today's purchasing power."""
    if years < 0:
        raise ValueError("Years cannot be negative.")
    if inflation_rate <= -1.0:
        raise ValueError("Inflation rate must exceed -100%.")
    return round(future_amount / ((1.0 + inflation_rate) ** years), 2)


def purchasing_power_schedule(
    amount: float,
    inflation_rate: float,
    years: int,
) -> list[PurchasingPowerPoint]:
    """Generate year-by-year purchasing-power erosion of ``amount``."""
    if amount <= 0 or years < 0:
        raise ValueError("Amount must be positive and years non-negative.")
    points: list[PurchasingPowerPoint] = []
    for yr in range(0, years + 1):
        real_val = present_value_purchasing_power(amount, inflation_rate, yr)
        erosion = (1.0 - real_val / amount) * 100.0
        points.append(
            PurchasingPowerPoint(
                year=yr,
                nominal_amount=round(amount, 2),
                real_value=real_val,
                cumulative_erosion_pct=round(erosion, 2),
            )
        )
    return points


def required_monthly_sip(target_future_value: float, annual_return: float, years: int) -> float:
    """Monthly end-of-period contribution needed to reach ``target_future_value``."""
    if target_future_value <= 0:
        return 0.0
    months = years * 12
    if months <= 0:
        return round(target_future_value, 2)
    monthly_rate = (1.0 + annual_return) ** (1.0 / 12.0) - 1.0
    if abs(monthly_rate) < 1e-12:
        return round(target_future_value / months, 2)
    factor = ((1.0 + monthly_rate) ** months - 1.0) / monthly_rate
    return round(target_future_value / factor, 2)


def project_goal(goal: GoalInput) -> GoalProjection:
    """Project inflation-adjusted goal cost and required savings plan."""
    if goal.current_cost < 0 or goal.years_until_goal < 0:
        raise ValueError("Goal cost and horizon must be non-negative.")
    infl = (
        goal.inflation_rate
        if goal.inflation_rate is not None
        else DEFAULT_CATEGORY_INFLATION.get(goal.category.lower(), DEFAULT_CATEGORY_INFLATION["general"])
    )
    future_cost = future_value_of_cost(goal.current_cost, infl, goal.years_until_goal)
    multiplier = round((1.0 + infl) ** goal.years_until_goal, 4)

    projected_saved = round(goal.current_saved * ((1.0 + goal.expected_return_rate) ** goal.years_until_goal), 2)
    gap = max(0.0, round(future_cost - projected_saved, 2))
    monthly_sip = required_monthly_sip(gap, goal.expected_return_rate, goal.years_until_goal)
    lump_sum_today = round(gap / ((1.0 + goal.expected_return_rate) ** goal.years_until_goal), 2) if goal.years_until_goal > 0 else gap
    pp_of_nominal = present_value_purchasing_power(goal.current_cost, infl, goal.years_until_goal)

    return GoalProjection(
        name=goal.name,
        category=goal.category,
        years_until_goal=goal.years_until_goal,
        inflation_rate=infl,
        current_cost=round(goal.current_cost, 2),
        future_cost=future_cost,
        inflation_multiplier=multiplier,
        projected_existing_savings=projected_saved,
        funding_gap=gap,
        required_monthly_contribution=monthly_sip,
        required_lump_sum_today=lump_sum_today,
        purchasing_power_of_current_cost=pp_of_nominal,
    )


def project_goals(goals: Iterable[GoalInput]) -> tuple[list[GoalProjection], float]:
    """Project multiple goals and return ``(projections, total_monthly_sip)``."""
    results = [project_goal(g) for g in goals]
    results.sort(key=lambda p: (p.years_until_goal, -p.required_monthly_contribution))
    total_monthly = round(sum(r.required_monthly_contribution for r in results), 2)
    return results, total_monthly
