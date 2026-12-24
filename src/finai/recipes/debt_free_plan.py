"""Debt-free planning recipe comparing avalanche and snowball schedules.

Models monthly interest accrual, minimum payments, extra-cash rollover, and
milestone payoff dates to help households pick the fastest or cheapest path
out of revolving and installment debt.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Sequence

CENT = Decimal("0.01")
TWELVE = Decimal("12")
ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Liability:
    """Debt obligation tracked in a payoff plan."""

    name: str
    balance: Decimal
    apr: Decimal
    minimum_payment: Decimal


@dataclass(frozen=True)
class StrategyOutcome:
    """Aggregated metrics for one simulated payoff ordering strategy."""

    strategy: str
    months: int
    total_interest: Decimal
    total_paid: Decimal
    payoff_order: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DebtFreePlan:
    """Side-by-side comparison of avalanche, snowball, and minimum-only paths."""

    total_starting_debt: Decimal
    monthly_budget: Decimal
    recommended_strategy: str
    interest_savings_vs_minimum: Decimal
    months_saved_vs_minimum: int
    avalanche: StrategyOutcome
    snowball: StrategyOutcome
    minimum_only: StrategyOutcome


def _simulate(
    liabilities: Sequence[Liability],
    budget: Decimal,
    strategy: str,
    max_months: int = 600,
) -> StrategyOutcome:
    balances = {item.name: _q2(item.balance) for item in liabilities}
    meta = {item.name: item for item in liabilities}
    total_interest = ZERO
    total_paid = ZERO
    payoff_order: list[str] = []
    months = 0

    for month in range(1, max_months + 1):
        active = [name for name, bal in balances.items() if bal > ZERO]
        if not active:
            break
        months = month

        for name in active:
            interest = _q2(balances[name] * meta[name].apr / TWELVE)
            balances[name] += interest
            total_interest += interest

        remaining = _q2(budget) if strategy != "minimum_only" else Decimal("999999999.00")
        for name in active:
            due = _q2(min(balances[name], meta[name].minimum_payment, remaining))
            balances[name] -= due
            remaining -= due
            total_paid += due
            if balances[name] == ZERO and name not in payoff_order:
                payoff_order.append(name)

        if strategy == "minimum_only":
            continue

        if strategy == "avalanche":
            ordered = sorted(active, key=lambda n: (-meta[n].apr, balances[n], n))
        else:
            ordered = sorted(active, key=lambda n: (balances[n], -meta[n].apr, n))

        for name in ordered:
            if remaining <= ZERO:
                break
            if balances[name] <= ZERO:
                continue
            extra = _q2(min(balances[name], remaining))
            balances[name] -= extra
            remaining -= extra
            total_paid += extra
            if balances[name] == ZERO and name not in payoff_order:
                payoff_order.append(name)

    return StrategyOutcome(
        strategy=strategy,
        months=months,
        total_interest=_q2(total_interest),
        total_paid=_q2(total_paid),
        payoff_order=payoff_order,
    )


def build_debt_free_plan(
    liabilities: Sequence[Liability],
    extra_monthly_cash: Decimal = ZERO,
) -> DebtFreePlan:
    """Compare minimum-only, avalanche, and snowball debt payoff schedules."""
    if not liabilities:
        empty = StrategyOutcome("none", 0, ZERO, ZERO, [])
        return DebtFreePlan(ZERO, ZERO, "none", ZERO, 0, empty, empty, empty)

    if extra_monthly_cash < ZERO:
        raise ValueError("extra_monthly_cash cannot be negative")

    total_debt = _q2(sum((item.balance for item in liabilities), ZERO))
    min_sum = _q2(sum((item.minimum_payment for item in liabilities), ZERO))
    monthly_budget = _q2(min_sum + extra_monthly_cash)

    minimum_only = _simulate(liabilities, min_sum, "minimum_only")
    avalanche = _simulate(liabilities, monthly_budget, "avalanche")
    snowball = _simulate(liabilities, monthly_budget, "snowball")

    recommended = "avalanche" if avalanche.total_interest <= snowball.total_interest else "snowball"
    best = avalanche if recommended == "avalanche" else snowball

    return DebtFreePlan(
        total_starting_debt=total_debt,
        monthly_budget=monthly_budget,
        recommended_strategy=recommended,
        interest_savings_vs_minimum=_q2(minimum_only.total_interest - best.total_interest),
        months_saved_vs_minimum=max(0, minimum_only.months - best.months),
        avalanche=avalanche,
        snowball=snowball,
        minimum_only=minimum_only,
    )
