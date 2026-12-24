"""Budget envelope and spending-cap rule validator.

Validates monthly budget configurations against net income, flags negative or
duplicate category allocations, checks rollover policies, and audits zero-based
budget completeness.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Mapping, Sequence

from finai.validators import Severity, ValidationReport

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
ALLOWED_ROLLOVER = frozenset({"none", "carry_positive", "carry_both", "sweep_savings"})


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class BudgetRule:
    """Single category cap or envelope definition inside a monthly plan."""

    category: str
    monthly_limit: Decimal
    rollover_policy: str = "none"
    alert_threshold_pct: Decimal = Decimal("85.00")
    essential: bool = False


def validate_budget_plan(
    monthly_net_income: Decimal,
    rules: Sequence[BudgetRule],
    *,
    require_zero_based: bool = False,
    essential_cap_pct: Decimal = Decimal("60.00"),
) -> ValidationReport:
    """Validate structural correctness and affordability of a budget plan."""
    report = ValidationReport(validator="budget_rules")
    income = _q2(monthly_net_income)
    if income <= ZERO:
        report.add(
            "budget_invalid_income",
            f"monthly_net_income must be positive, got {income}.",
            field="monthly_net_income",
        )
        return report

    if not rules:
        report.add("budget_empty", "Budget plan must define at least one category rule.", field="rules")
        return report

    seen_categories: set[str] = set()
    total_allocated = ZERO
    essential_total = ZERO

    for rule in rules:
        cat = rule.category.strip().lower()
        if not cat:
            report.add("budget_empty_category", "Budget category name cannot be empty.", field="category")
            continue
        if cat in seen_categories:
            report.add(
                "budget_duplicate_category",
                f"Duplicate budget rule found for category '{cat}'.",
                field="category",
                context={"category": cat},
            )
        seen_categories.add(cat)

        limit = _q2(rule.monthly_limit)
        if limit < ZERO:
            report.add(
                "budget_negative_limit",
                f"Category '{cat}' has negative limit {limit}.",
                field="monthly_limit",
                context={"category": cat},
            )
        else:
            total_allocated += limit
            if rule.essential:
                essential_total += limit

        if rule.rollover_policy not in ALLOWED_ROLLOVER:
            report.add(
                "budget_invalid_rollover",
                f"Category '{cat}' uses unsupported rollover policy '{rule.rollover_policy}'.",
                field="rollover_policy",
                context={"category": cat},
            )

        if not (Decimal("1.00") <= rule.alert_threshold_pct <= Decimal("100.00")):
            report.add(
                "budget_invalid_threshold",
                f"Category '{cat}' alert_threshold_pct must be within [1, 100].",
                field="alert_threshold_pct",
                severity=Severity.WARNING,
                context={"category": cat},
            )

    total_allocated = _q2(total_allocated)
    if total_allocated > income:
        deficit = _q2(total_allocated - income)
        report.add(
            "budget_over_allocated",
            f"Budget allocations ({total_allocated}) exceed net income ({income}) by {deficit}.",
            context={"allocated": str(total_allocated), "income": str(income), "deficit": str(deficit)},
        )
    elif require_zero_based and total_allocated != income:
        unassigned = _q2(income - total_allocated)
        report.add(
            "budget_unassigned_income",
            f"Zero-based budget leaves {unassigned} unassigned.",
            severity=Severity.WARNING,
            context={"unassigned": str(unassigned)},
        )

    essential_pct = _q2((essential_total / income) * Decimal("100"))
    if essential_pct > _q2(essential_cap_pct):
        report.add(
            "budget_high_essentials_ratio",
            f"Essential categories consume {essential_pct}% of income (guideline <= {essential_cap_pct}%).",
            severity=Severity.WARNING,
        )

    return report


def check_spend_against_rules(
    rules: Sequence[BudgetRule],
    actual_spend: Mapping[str, Decimal],
) -> ValidationReport:
    """Emit threshold warnings and overspend errors for current-period spend."""
    report = ValidationReport(validator="budget_spend_check")
    for rule in rules:
        cat = rule.category.strip().lower()
        limit = _q2(rule.monthly_limit)
        spent = _q2(actual_spend.get(cat, ZERO))
        if limit == ZERO and spent > ZERO:
            report.add(
                "budget_unplanned_spend",
                f"Spent {spent} in zero-budgeted category '{cat}'.",
                field=cat,
                severity=Severity.WARNING,
            )
            continue
        if spent > limit:
            report.add(
                "budget_exceeded",
                f"Category '{cat}' exceeded limit ({spent} > {limit}).",
                field=cat,
            )
        elif limit > ZERO:
            pct = _q2((spent / limit) * Decimal("100"))
            if pct >= rule.alert_threshold_pct:
                report.add(
                    "budget_near_limit",
                    f"Category '{cat}' reached {pct}% of its {limit} limit.",
                    field=cat,
                    severity=Severity.WARNING,
                )
    return report
