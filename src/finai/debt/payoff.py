"""Multi-debt payoff simulator supporting avalanche, snowball, and custom strategies."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Mapping, Sequence

EPSILON = 1e-6


class PayoffStrategy(str, Enum):
    """Ordering strategy for allocating extra monthly debt payments."""

    AVALANCHE = "avalanche"
    SNOWBALL = "snowball"
    HIGHEST_MIN_PAYMENT = "highest_min_payment"
    CASH_FLOW_INDEX = "cash_flow_index"
    CUSTOM = "custom"


@dataclass(frozen=True)
class DebtAccount:
    """Single revolving or installment debt account."""

    name: str
    balance: float
    annual_rate: float
    minimum_payment: float
    priority: int = 100

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("Debt account name cannot be empty")
        if self.balance < 0:
            raise ValueError(f"balance cannot be negative for {self.name}")
        if self.annual_rate < 0:
            raise ValueError(f"annual_rate cannot be negative for {self.name}")
        if self.minimum_payment < 0:
            raise ValueError(f"minimum_payment cannot be negative for {self.name}")


@dataclass(frozen=True)
class DebtPayoffOrder:
    """Summary of when and at what interest cost a single debt reaches zero."""

    name: str
    payoff_month: int
    total_interest_paid: float
    total_paid: float


@dataclass(frozen=True)
class MonthlyDebtSnapshot:
    """Portfolio-wide debt status for a single simulation month."""

    month: int
    total_payment: float
    total_interest: float
    total_principal: float
    ending_total_balance: float
    balances_by_account: dict[str, float]


@dataclass(frozen=True)
class PayoffPlan:
    """Complete result of simulating a multi-debt payoff strategy."""

    strategy: PayoffStrategy
    months_to_debt_free: int
    total_interest_paid: float
    total_principal_paid: float
    total_paid: float
    starting_balance: float
    extra_monthly_budget: float
    payoff_order: tuple[DebtPayoffOrder, ...]
    timeline: tuple[MonthlyDebtSnapshot, ...]
    converged: bool


def _rank_key(
    strategy: PayoffStrategy,
    custom_key: Callable[[DebtAccount, float], float] | None,
) -> Callable[[tuple[DebtAccount, float]], tuple[float, float, str]]:
    """Build deterministic sort key for prioritizing active debts."""

    def key_fn(item: tuple[DebtAccount, float]) -> tuple[float, float, str]:
        acct, bal = item
        if strategy == PayoffStrategy.AVALANCHE:
            return (-acct.annual_rate, bal, acct.name)
        if strategy == PayoffStrategy.SNOWBALL:
            return (bal, -acct.annual_rate, acct.name)
        if strategy == PayoffStrategy.HIGHEST_MIN_PAYMENT:
            return (-acct.minimum_payment, -acct.annual_rate, acct.name)
        if strategy == PayoffStrategy.CASH_FLOW_INDEX:
            # Lower balance / minimum_payment frees up cash flow fastest.
            cfi = bal / acct.minimum_payment if acct.minimum_payment > EPSILON else float("inf")
            return (cfi, -acct.annual_rate, acct.name)
        if strategy == PayoffStrategy.CUSTOM:
            score = custom_key(acct, bal) if custom_key is not None else float(acct.priority)
            return (score, -acct.annual_rate, acct.name)
        raise ValueError(f"Unsupported strategy: {strategy}")

    return key_fn


def simulate_payoff(
    debts: Sequence[DebtAccount],
    extra_monthly_budget: float = 0.0,
    strategy: PayoffStrategy = PayoffStrategy.AVALANCHE,
    roll_freed_minimums: bool = True,
    one_time_windfalls: Mapping[int, float] | None = None,
    max_months: int = 600,
    custom_key: Callable[[DebtAccount, float], float] | None = None,
) -> PayoffPlan:
    """Simulate month-by-month payoff of multiple debts under the selected strategy.

    Args:
        debts: Collection of debt accounts to pay down.
        extra_monthly_budget: Additional amount above total initial minimums each month.
        strategy: Ordering heuristic for directing extra payments.
        roll_freed_minimums: When True, minimums of paid-off debts roll into the pool.
        one_time_windfalls: Optional mapping of 1-indexed month -> extra lump sum.
        max_months: Safety cap preventing infinite loops on negative amortization.
        custom_key: Optional priority scorer when ``strategy == PayoffStrategy.CUSTOM``.
    """
    if extra_monthly_budget < 0:
        raise ValueError("extra_monthly_budget cannot be negative")
    if max_months <= 0:
        raise ValueError("max_months must be positive")

    active_debts = [d for d in debts if d.balance > EPSILON]
    names = [d.name for d in active_debts]
    if len(names) != len(set(names)):
        raise ValueError("Debt account names must be unique")

    if not active_debts:
        return PayoffPlan(
            strategy=strategy,
            months_to_debt_free=0,
            total_interest_paid=0.0,
            total_principal_paid=0.0,
            total_paid=0.0,
            starting_balance=0.0,
            extra_monthly_budget=round(extra_monthly_budget, 2),
            payoff_order=(),
            timeline=(),
            converged=True,
        )

    starting_balance = sum(d.balance for d in active_debts)
    initial_min_pool = sum(d.minimum_payment for d in active_debts)
    windfalls = dict(one_time_windfalls or {})
    sorter = _rank_key(strategy, custom_key)

    balances: dict[str, float] = {d.name: float(d.balance) for d in active_debts}
    interest_by_acct: dict[str, float] = {d.name: 0.0 for d in active_debts}
    paid_by_acct: dict[str, float] = {d.name: 0.0 for d in active_debts}
    payoff_order: list[DebtPayoffOrder] = []
    timeline: list[MonthlyDebtSnapshot] = []

    total_interest = 0.0
    total_principal = 0.0
    month = 0

    while any(b > EPSILON for b in balances.values()) and month < max_months:
        month += 1
        month_interest = 0.0
        month_principal = 0.0
        month_payment = 0.0

        # 1. Accrue monthly interest on all open debts.
        owed_interest: dict[str, float] = {}
        for d in active_debts:
            bal = balances[d.name]
            if bal <= EPSILON:
                continue
            intr = bal * (d.annual_rate / 12.0)
            owed_interest[d.name] = intr
            balances[d.name] = bal + intr
            interest_by_acct[d.name] += intr
            month_interest += intr

        # 2. Compute monthly cash available and pay required minimums first.
        active_min_sum = sum(d.minimum_payment for d in active_debts if balances[d.name] > EPSILON)
        if roll_freed_minimums:
            monthly_budget = initial_min_pool + extra_monthly_budget + max(0.0, windfalls.get(month, 0.0))
        else:
            monthly_budget = active_min_sum + extra_monthly_budget + max(0.0, windfalls.get(month, 0.0))

        remaining_budget = monthly_budget
        for d in active_debts:
            bal = balances[d.name]
            if bal <= EPSILON:
                continue
            min_due = min(d.minimum_payment, bal)
            payment = min(min_due, remaining_budget)
            balances[d.name] -= payment
            paid_by_acct[d.name] += payment
            month_payment += payment
            remaining_budget -= payment

        # 3. Direct surplus budget to highest-priority open debts.
        if remaining_budget > EPSILON:
            ranked = sorted(
                [(d, balances[d.name]) for d in active_debts if balances[d.name] > EPSILON],
                key=sorter,
            )
            for d, _ in ranked:
                if remaining_budget <= EPSILON:
                    break
                bal = balances[d.name]
                extra_pay = min(bal, remaining_budget)
                balances[d.name] -= extra_pay
                paid_by_acct[d.name] += extra_pay
                month_payment += extra_pay
                remaining_budget -= extra_pay

        # 4. Record any accounts paid off this month.
        for d in active_debts:
            if balances[d.name] <= EPSILON and all(o.name != d.name for o in payoff_order):
                balances[d.name] = 0.0
                payoff_order.append(
                    DebtPayoffOrder(
                        name=d.name,
                        payoff_month=month,
                        total_interest_paid=round(interest_by_acct[d.name], 2),
                        total_paid=round(paid_by_acct[d.name], 2),
                    )
                )

        month_principal = max(0.0, month_payment - month_interest)
        total_interest += month_interest
        total_principal += month_principal
        end_total = sum(balances.values())

        timeline.append(
            MonthlyDebtSnapshot(
                month=month,
                total_payment=round(month_payment, 2),
                total_interest=round(month_interest, 2),
                total_principal=round(month_principal, 2),
                ending_total_balance=round(end_total, 2),
                balances_by_account={k: round(v, 2) for k, v in balances.items()},
            )
        )

    converged = all(b <= EPSILON for b in balances.values())
    return PayoffPlan(
        strategy=strategy,
        months_to_debt_free=month,
        total_interest_paid=round(total_interest, 2),
        total_principal_paid=round(total_principal, 2),
        total_paid=round(total_interest + starting_balance if converged else sum(paid_by_acct.values()), 2),
        starting_balance=round(starting_balance, 2),
        extra_monthly_budget=round(extra_monthly_budget, 2),
        payoff_order=tuple(payoff_order),
        timeline=tuple(timeline),
        converged=converged,
    )


def compare_strategies(
    debts: Sequence[DebtAccount],
    extra_monthly_budget: float = 0.0,
    strategies: Sequence[PayoffStrategy] = (
        PayoffStrategy.AVALANCHE,
        PayoffStrategy.SNOWBALL,
        PayoffStrategy.HIGHEST_MIN_PAYMENT,
        PayoffStrategy.CASH_FLOW_INDEX,
    ),
) -> dict[str, dict[str, float | int | bool]]:
    """Compare payoff duration, total interest, and savings versus avalanche baseline."""
    plans = {
        strat: simulate_payoff(debts, extra_monthly_budget=extra_monthly_budget, strategy=strat)
        for strat in strategies
    }
    best_interest = min(p.total_interest_paid for p in plans.values())
    result: dict[str, dict[str, float | int | bool]] = {}
    for strat, plan in plans.items():
        result[strat.value] = {
            "months": plan.months_to_debt_free,
            "total_interest": plan.total_interest_paid,
            "interest_vs_optimal": round(plan.total_interest_paid - best_interest, 2),
            "first_debt_paid_month": plan.payoff_order[0].payoff_month if plan.payoff_order else 0,
            "converged": plan.converged,
        }
    return result
