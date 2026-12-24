"""Monthly close workflow recipe for personal ledgers.

Aggregates inflows and outflows for a target ``YYYY-MM`` period, computes net
savings and savings rate, flags uncategorized or un-reconciled items, checks
category budget variances, and produces an actionable closing checklist.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Mapping, Sequence

CENT = Decimal("0.01")
HUNDRED = Decimal("100")
ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class LedgerEntry:
    """Minimal transaction record consumed by the monthly close workflow."""

    entry_id: str
    posted_date: str
    merchant: str
    amount: Decimal
    category: str = ""
    reconciled: bool = False
    is_transfer: bool = False


@dataclass(frozen=True)
class BudgetVariance:
    """Variance between planned budget and realized category spend."""

    category: str
    budgeted: Decimal
    actual: Decimal
    variance: Decimal
    over_budget: bool


@dataclass
class MonthlyCloseReport:
    """Structured output generated at the conclusion of a monthly close."""

    period: str
    total_income: Decimal
    total_expenses: Decimal
    net_savings: Decimal
    savings_rate_pct: Decimal
    uncategorized_ids: list[str] = field(default_factory=list)
    unreconciled_ids: list[str] = field(default_factory=list)
    variances: list[BudgetVariance] = field(default_factory=list)
    category_totals: dict[str, Decimal] = field(default_factory=dict)
    checklist: list[str] = field(default_factory=list)
    closed_cleanly: bool = False


def run_monthly_close(
    period: str,
    entries: Sequence[LedgerEntry],
    budgets: Mapping[str, Decimal] | None = None,
    opening_balance: Decimal = ZERO,
    closing_statement_balance: Decimal | None = None,
) -> MonthlyCloseReport:
    """Execute end-of-month reconciliation and budget variance analysis."""
    period_entries = [e for e in entries if e.posted_date.startswith(period)]
    income = ZERO
    expenses = ZERO
    uncategorized: list[str] = []
    unreconciled: list[str] = []
    by_category: dict[str, Decimal] = defaultdict(lambda: ZERO)
    cash_delta = ZERO

    for entry in period_entries:
        amt = _q2(entry.amount)
        cash_delta += amt
        if not entry.reconciled:
            unreconciled.append(entry.entry_id)
        if entry.is_transfer:
            continue
        cat = entry.category.strip().lower()
        if not cat or cat == "uncategorized":
            uncategorized.append(entry.entry_id)
            cat = "uncategorized"
        if amt > ZERO:
            income += amt
        else:
            spend = -amt
            expenses += spend
            by_category[cat] += spend

    income = _q2(income)
    expenses = _q2(expenses)
    net_savings = _q2(income - expenses)
    savings_rate = _q2((net_savings / income) * HUNDRED) if income > ZERO else ZERO

    variances: list[BudgetVariance] = []
    for cat, cap in sorted((budgets or {}).items()):
        actual = _q2(by_category.get(cat.lower(), ZERO))
        cap_q = _q2(cap)
        diff = _q2(cap_q - actual)
        variances.append(
            BudgetVariance(
                category=cat.lower(),
                budgeted=cap_q,
                actual=actual,
                variance=diff,
                over_budget=diff < ZERO,
            )
        )

    checklist: list[str] = []
    if uncategorized:
        checklist.append(f"Categorize {len(uncategorized)} uncategorized transaction(s).")
    if unreconciled:
        checklist.append(f"Reconcile {len(unreconciled)} pending transaction(s) against bank feeds.")
    over_cats = [v.category for v in variances if v.over_budget]
    if over_cats:
        checklist.append(f"Review over-budget categories: {', '.join(over_cats)}.")

    statement_ok = True
    if closing_statement_balance is not None:
        computed_close = _q2(opening_balance + cash_delta)
        target_close = _q2(closing_statement_balance)
        if computed_close != target_close:
            statement_ok = False
            delta = _q2(target_close - computed_close)
            checklist.append(
                f"Resolve statement balance difference of {delta} "
                f"(ledger={computed_close}, statement={target_close})."
            )

    if not checklist:
        checklist.append("All ledger checks passed; period is ready to lock.")

    return MonthlyCloseReport(
        period=period,
        total_income=income,
        total_expenses=expenses,
        net_savings=net_savings,
        savings_rate_pct=savings_rate,
        uncategorized_ids=uncategorized,
        unreconciled_ids=unreconciled,
        variances=variances,
        category_totals={k: _q2(v) for k, v in sorted(by_category.items())},
        checklist=checklist,
        closed_cleanly=not uncategorized and not unreconciled and statement_ok,
    )
