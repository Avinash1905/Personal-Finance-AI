"""Budget-vs-actual variance analysis and threshold alert generator."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Mapping

from .base import BudgetPeriod, BudgetPlan, quantize_money


class AlertSeverity(str, Enum):
    """Urgency rating for generated budget variance alerts."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class VarianceStatus(str, Enum):
    """Spending health classification for a budgeted category."""

    UNDER = "under"
    ON_TRACK = "on_track"
    CAUTION = "caution"
    OVER = "over"
    UNBUDGETED = "unbudgeted"


@dataclass(frozen=True)
class CategoryVariance:
    """Line-item comparison between planned budget and actual spend."""

    category: str
    budgeted: Decimal
    actual: Decimal
    remaining: Decimal  # budgeted - actual
    variance_pct: float | None  # (actual - budgeted) / budgeted * 100
    expected_to_date: Decimal
    projected_end_spend: Decimal
    utilization_pct: float | None
    status: VarianceStatus


@dataclass(frozen=True)
class BudgetAlert:
    """Actionable alert emitted when a category crosses spend or pace thresholds."""

    category: str
    code: str
    severity: AlertSeverity
    message: str
    actual: Decimal
    budgeted: Decimal


@dataclass(frozen=True)
class VarianceReport:
    """Complete budget-vs-actual report across all categories in a period."""

    period: BudgetPeriod
    as_of_date: date
    elapsed_fraction: float
    total_budgeted: Decimal
    total_actual: Decimal
    total_remaining: Decimal
    overall_utilization_pct: float | None
    variances: tuple[CategoryVariance, ...]
    alerts: tuple[BudgetAlert, ...]
    top_overruns: tuple[CategoryVariance, ...]


class VarianceAnalyzer:
    """Compare actual category spending against a ``BudgetPlan`` and emit alerts."""

    def __init__(
        self,
        warning_utilization: float = 0.80,
        pace_tolerance: float = 0.15,
        min_unbudgeted_alert: Decimal = Decimal("20.00"),
    ) -> None:
        self.warning_utilization = warning_utilization
        self.pace_tolerance = pace_tolerance
        self.min_unbudgeted_alert = min_unbudgeted_alert

    def analyze(
        self,
        plan: BudgetPlan,
        actual_by_category: Mapping[str, Decimal],
        as_of_date: date | None = None,
    ) -> VarianceReport:
        """Evaluate budget variances and generate deduplicated actionable alerts."""
        as_of = as_of_date or plan.period.end_date
        elapsed_frac = plan.period.elapsed_fraction(as_of)
        budget_map = plan.allocation_map()
        all_categories = sorted(set(budget_map.keys()) | set(actual_by_category.keys()))

        variances: list[CategoryVariance] = []
        alerts: list[BudgetAlert] = []
        total_budgeted = Decimal("0.00")
        total_actual = Decimal("0.00")

        for category in all_categories:
            budgeted = quantize_money(budget_map.get(category, Decimal("0.00")))
            actual = quantize_money(abs(actual_by_category.get(category, Decimal("0.00"))))
            remaining = quantize_money(budgeted - actual)
            expected_to_date = quantize_money(budgeted * Decimal(str(elapsed_frac)))
            projected_end = (
                quantize_money(actual / Decimal(str(elapsed_frac)))
                if elapsed_frac > 0
                else actual
            )
            total_budgeted = quantize_money(total_budgeted + budgeted)
            total_actual = quantize_money(total_actual + actual)

            if budgeted == 0:
                status = VarianceStatus.UNBUDGETED if actual > 0 else VarianceStatus.ON_TRACK
                util_pct = None
                var_pct = None
                if actual >= self.min_unbudgeted_alert:
                    alerts.append(
                        BudgetAlert(
                            category=category,
                            code="unbudgeted_spend",
                            severity=AlertSeverity.WARNING,
                            message=f"Unbudgeted spending of {actual} recorded in '{category}'.",
                            actual=actual,
                            budgeted=budgeted,
                        )
                    )
            else:
                util_ratio = float(actual / budgeted)
                util_pct = round(util_ratio * 100.0, 2)
                var_pct = round((util_ratio - 1.0) * 100.0, 2)

                if actual > budgeted:
                    status = VarianceStatus.OVER
                    over_by = quantize_money(actual - budgeted)
                    alerts.append(
                        BudgetAlert(
                            category=category,
                            code="budget_exceeded",
                            severity=AlertSeverity.CRITICAL,
                            message=f"'{category}' exceeded budget by {over_by} ({util_pct:.1f}% used).",
                            actual=actual,
                            budgeted=budgeted,
                        )
                    )
                elif util_ratio >= self.warning_utilization:
                    status = VarianceStatus.CAUTION
                    alerts.append(
                        BudgetAlert(
                            category=category,
                            code="approaching_limit",
                            severity=AlertSeverity.WARNING,
                            message=f"'{category}' has used {util_pct:.1f}% of budget ({remaining} remaining).",
                            actual=actual,
                            budgeted=budgeted,
                        )
                    )
                elif elapsed_frac >= 0.25 and projected_end > budgeted * Decimal(str(1.0 + self.pace_tolerance)):
                    status = VarianceStatus.CAUTION
                    alerts.append(
                        BudgetAlert(
                            category=category,
                            code="projected_overrun",
                            severity=AlertSeverity.WARNING,
                            message=(
                                f"At current pace, '{category}' is projected to hit {projected_end} "
                                f"vs {budgeted} budget."
                            ),
                            actual=actual,
                            budgeted=budgeted,
                        )
                    )
                elif util_ratio <= max(0.0, elapsed_frac - self.pace_tolerance):
                    status = VarianceStatus.UNDER
                else:
                    status = VarianceStatus.ON_TRACK

            variances.append(
                CategoryVariance(
                    category=category,
                    budgeted=budgeted,
                    actual=actual,
                    remaining=remaining,
                    variance_pct=var_pct,
                    expected_to_date=expected_to_date,
                    projected_end_spend=projected_end,
                    utilization_pct=util_pct,
                    status=status,
                )
            )

        severity_order = {
            AlertSeverity.CRITICAL: 0,
            AlertSeverity.WARNING: 1,
            AlertSeverity.INFO: 2,
        }
        alerts.sort(key=lambda a: (severity_order[a.severity], -(a.actual - a.budgeted), a.category))
        overruns = tuple(
            sorted(
                (v for v in variances if v.remaining < 0),
                key=lambda v: v.remaining,
            )
        )
        overall_util = (
            round(float(total_actual / total_budgeted) * 100.0, 2)
            if total_budgeted > 0
            else None
        )
        return VarianceReport(
            period=plan.period,
            as_of_date=as_of,
            elapsed_fraction=elapsed_frac,
            total_budgeted=total_budgeted,
            total_actual=total_actual,
            total_remaining=quantize_money(total_budgeted - total_actual),
            overall_utilization_pct=overall_util,
            variances=tuple(sorted(variances, key=lambda v: v.remaining)),
            alerts=tuple(alerts),
            top_overruns=overruns,
        )
