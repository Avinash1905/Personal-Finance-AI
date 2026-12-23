"""Sinking-fund savings goal tracker, APY contribution solver, and auto-save rules."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_CEILING
from enum import Enum
import math
from typing import Iterable, Sequence

from .base import quantize_money


class GoalPriority(int, Enum):
    """Relative priority for allocating constrained monthly savings budgets."""

    CRITICAL = 1
    HIGH = 2
    MEDIUM = 3
    LOW = 4


class AutoSaveRuleKind(str, Enum):
    """Supported automated savings triggers."""

    FIXED_MONTHLY = "fixed_monthly"
    PERCENT_OF_INCOME = "percent_of_income"
    ROUND_UP = "round_up"
    SURPLUS_SWEEP = "surplus_sweep"


@dataclass(frozen=True)
class SavingsGoal:
    """Target sinking-fund or savings milestone."""

    goal_id: str
    name: str
    target_amount: Decimal
    current_balance: Decimal = Decimal("0.00")
    target_date: date | None = None
    annual_apy: float = 0.0  # e.g. 0.045 for 4.5% APY
    priority: GoalPriority = GoalPriority.MEDIUM
    planned_monthly_contribution: Decimal = Decimal("0.00")

    def __post_init__(self) -> None:
        if self.target_amount <= 0:
            raise ValueError("target_amount must be positive")
        if self.current_balance < 0:
            raise ValueError("current_balance must be non-negative")
        if self.annual_apy < 0:
            raise ValueError("annual_apy must be non-negative")


@dataclass(frozen=True)
class AutoSaveRule:
    """Rule automatically funneling cash into a savings goal."""

    rule_id: str
    goal_id: str
    kind: AutoSaveRuleKind
    value: Decimal  # dollar amount, percentage (e.g. 10), or round-up increment (e.g. 1 or 5)
    active: bool = True


@dataclass(frozen=True)
class GoalProgress:
    """Computed funding status and ETA for a single savings goal."""

    goal_id: str
    name: str
    percent_complete: float
    remaining_amount: Decimal
    months_to_deadline: int | None
    required_monthly: Decimal
    projected_eta: date | None
    status: str  # "completed", "on_track", "behind", "unscheduled"


def _add_months(anchor: date, months: int) -> date:
    idx = (anchor.month - 1) + months
    year = anchor.year + idx // 12
    month = idx % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(anchor.day, last_day))


def _months_between(start: date, end: date) -> int:
    if end <= start:
        return 0
    return max(1, (end.year - start.year) * 12 + (end.month - start.month) + (1 if end.day > start.day else 0))


def _required_monthly_pmt(
    present: float,
    target: float,
    months: int,
    annual_apy: float,
) -> float:
    if target <= present:
        return 0.0
    if months <= 0:
        return target - present
    r = (1.0 + annual_apy) ** (1.0 / 12.0) - 1.0 if annual_apy > 0 else 0.0
    if r == 0.0:
        return (target - present) / months
    growth = (1.0 + r) ** months
    fv_gap = target - present * growth
    if fv_gap <= 0.0:
        return 0.0
    return fv_gap * r / (growth - 1.0)


def _months_to_reach(
    present: float,
    target: float,
    monthly_contrib: float,
    annual_apy: float,
    max_months: int = 600,
) -> int | None:
    if present >= target:
        return 0
    r = (1.0 + annual_apy) ** (1.0 / 12.0) - 1.0 if annual_apy > 0 else 0.0
    if monthly_contrib <= 0 and r == 0.0:
        return None
    bal = present
    for month in range(1, max_months + 1):
        bal = bal * (1.0 + r) + monthly_contrib
        if bal >= target:
            return month
    return None


class SavingsGoalEngine:
    """Track sinking funds, compute APY-adjusted contributions, and run auto-save rules."""

    def evaluate_goal(self, goal: SavingsGoal, as_of: date) -> GoalProgress:
        """Compute completion progress, required monthly funding, and ETA."""
        remaining = quantize_money(max(Decimal("0.00"), goal.target_amount - goal.current_balance))
        pct = round(min(100.0, float(goal.current_balance / goal.target_amount) * 100.0), 2)
        if remaining == 0:
            return GoalProgress(
                goal_id=goal.goal_id,
                name=goal.name,
                percent_complete=100.0,
                remaining_amount=Decimal("0.00"),
                months_to_deadline=0 if goal.target_date else None,
                required_monthly=Decimal("0.00"),
                projected_eta=as_of,
                status="completed",
            )

        months_left = _months_between(as_of, goal.target_date) if goal.target_date else None
        req_pmt = (
            quantize_money(
                _required_monthly_pmt(
                    float(goal.current_balance),
                    float(goal.target_amount),
                    months_left,
                    goal.annual_apy,
                )
            )
            if months_left is not None
            else Decimal("0.00")
        )
        eta_months = _months_to_reach(
            float(goal.current_balance),
            float(goal.target_amount),
            float(goal.planned_monthly_contribution),
            goal.annual_apy,
        )
        projected_eta = _add_months(as_of, eta_months) if eta_months is not None else None

        if months_left is None:
            status = "on_track" if goal.planned_monthly_contribution > 0 else "unscheduled"
        elif goal.planned_monthly_contribution >= req_pmt:
            status = "on_track"
        else:
            status = "behind"

        return GoalProgress(
            goal_id=goal.goal_id,
            name=goal.name,
            percent_complete=pct,
            remaining_amount=remaining,
            months_to_deadline=months_left,
            required_monthly=req_pmt,
            projected_eta=projected_eta,
            status=status,
        )

    def allocate_monthly_budget(
        self,
        goals: Sequence[SavingsGoal],
        available_monthly_savings: Decimal,
        as_of: date,
    ) -> dict[str, Decimal]:
        """Distribute limited monthly savings across goals by priority and deadline."""
        remaining_budget = quantize_money(max(Decimal("0.00"), available_monthly_savings))
        progress_map = {g.goal_id: self.evaluate_goal(g, as_of) for g in goals}
        ordered = sorted(
            goals,
            key=lambda g: (
                g.priority.value,
                progress_map[g.goal_id].months_to_deadline if progress_map[g.goal_id].months_to_deadline is not None else 9999,
                g.name,
            ),
        )
        allocations: dict[str, Decimal] = {g.goal_id: Decimal("0.00") for g in goals}
        for goal in ordered:
            if remaining_budget <= 0:
                break
            prog = progress_map[goal.goal_id]
            if prog.remaining_amount == 0:
                continue
            target_contrib = prog.required_monthly if prog.required_monthly > 0 else prog.remaining_amount
            grant = quantize_money(min(target_contrib, prog.remaining_amount, remaining_budget))
            allocations[goal.goal_id] = grant
            remaining_budget = quantize_money(remaining_budget - grant)
        return allocations

    @staticmethod
    def evaluate_auto_save_rules(
        rules: Iterable[AutoSaveRule],
        period_income: Decimal = Decimal("0.00"),
        purchase_amounts: Sequence[Decimal] = (),
        period_surplus: Decimal = Decimal("0.00"),
    ) -> dict[str, Decimal]:
        """Compute total automated contributions generated per goal_id."""
        totals: dict[str, Decimal] = {}
        for rule in rules:
            if not rule.active:
                continue
            amount = Decimal("0.00")
            if rule.kind == AutoSaveRuleKind.FIXED_MONTHLY:
                amount = max(Decimal("0.00"), rule.value)
            elif rule.kind == AutoSaveRuleKind.PERCENT_OF_INCOME:
                amount = max(Decimal("0.00"), period_income * rule.value / Decimal("100"))
            elif rule.kind == AutoSaveRuleKind.ROUND_UP:
                step = rule.value if rule.value > 0 else Decimal("1.00")
                for purchase in purchase_amounts:
                    mag = abs(purchase)
                    if mag <= 0:
                        continue
                    ceiled = (mag / step).to_integral_value(rounding=ROUND_CEILING) * step
                    amount += ceiled - mag
            elif rule.kind == AutoSaveRuleKind.SURPLUS_SWEEP:
                pct = rule.value if rule.value > 0 else Decimal("100")
                amount = max(Decimal("0.00"), period_surplus * pct / Decimal("100"))

            q_amt = quantize_money(amount)
            if q_amt > 0:
                totals[rule.goal_id] = quantize_money(totals.get(rule.goal_id, Decimal("0.00")) + q_amt)
        return totals
