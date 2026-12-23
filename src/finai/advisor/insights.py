"""Proactive weekly and monthly financial insight generator."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Mapping


class InsightSeverity(str, Enum):
    """Urgency / sentiment level for a generated insight."""

    POSITIVE = "positive"
    INFO = "info"
    WARNING = "warning"
    ALERT = "alert"


@dataclass(frozen=True)
class FinancialInsight:
    """Single actionable financial nudge surfaced to the user."""

    insight_id: str
    cadence: str  # "weekly" | "monthly"
    severity: InsightSeverity
    title: str
    message: str
    metric_name: str
    metric_value: float
    action: str


@dataclass(frozen=True)
class PeriodSnapshot:
    """Aggregated cash-flow summary for one weekly or monthly reporting window."""

    label: str
    income: float
    expenses: float
    spend_by_category: Mapping[str, float]
    budget_by_category: Mapping[str, float] = None  # type: ignore[assignment]
    recurring_spend: float = 0.0
    currency: str = "USD"

    def __post_init__(self) -> None:
        if self.budget_by_category is None:
            object.__setattr__(self, "budget_by_category", {})

    @property
    def net_cashflow(self) -> float:
        return self.income - self.expenses

    @property
    def savings_rate(self) -> float:
        return (self.net_cashflow / self.income) if self.income > 0 else 0.0


_SEVERITY_RANK: dict[InsightSeverity, int] = {
    InsightSeverity.ALERT: 0,
    InsightSeverity.WARNING: 1,
    InsightSeverity.INFO: 2,
    InsightSeverity.POSITIVE: 3,
}


def generate_weekly_insights(
    current: PeriodSnapshot,
    previous: PeriodSnapshot | None = None,
    *,
    spike_threshold_pct: float = 25.0,
) -> list[FinancialInsight]:
    """Produce prioritized weekly cash-flow and spending-spike nudges."""
    insights: list[FinancialInsight] = []
    cur = current.currency

    if previous is not None and previous.expenses > 0:
        wow_pct = ((current.expenses - previous.expenses) / previous.expenses) * 100.0
        if wow_pct >= spike_threshold_pct:
            insights.append(
                FinancialInsight(
                    insight_id=f"wk-spend-spike-{current.label}",
                    cadence="weekly",
                    severity=InsightSeverity.WARNING,
                    title="Weekly spending jumped",
                    message=(
                        f"Expenses rose {wow_pct:.1f}% vs. {previous.label} "
                        f"({cur} {current.expenses:,.2f} vs. {cur} {previous.expenses:,.2f})."
                    ),
                    metric_name="wow_expense_change_pct",
                    metric_value=round(wow_pct, 2),
                    action="Inspect the largest non-recurring purchases from this week.",
                )
            )
        elif wow_pct <= -15.0:
            insights.append(
                FinancialInsight(
                    insight_id=f"wk-spend-down-{current.label}",
                    cadence="weekly",
                    severity=InsightSeverity.POSITIVE,
                    title="Lower weekly spending",
                    message=(
                        f"Spending fell {abs(wow_pct):.1f}% vs. {previous.label}, "
                        f"saving {cur} {previous.expenses - current.expenses:,.2f}."
                    ),
                    metric_name="wow_expense_change_pct",
                    metric_value=round(wow_pct, 2),
                    action="Sweep the surplus into your emergency fund or investment account.",
                )
            )

        for cat, amt in sorted(current.spend_by_category.items(), key=lambda kv: -kv[1]):
            prev_amt = previous.spend_by_category.get(cat, 0.0)
            if prev_amt >= 25.0 and amt > prev_amt * (1.0 + spike_threshold_pct / 100.0):
                delta_pct = ((amt - prev_amt) / prev_amt) * 100.0
                insights.append(
                    FinancialInsight(
                        insight_id=f"wk-cat-{cat.lower()}-{current.label}",
                        cadence="weekly",
                        severity=InsightSeverity.INFO,
                        title=f"{cat} spending ticked up",
                        message=f"{cat} increased {delta_pct:.0f}% to {cur} {amt:,.2f} this week.",
                        metric_name=f"category_wow_pct:{cat}",
                        metric_value=round(delta_pct, 2),
                        action=f"Check whether {cat} includes a one-off bill or growing habit.",
                    )
                )
                if len([i for i in insights if i.insight_id.startswith("wk-cat-")]) >= 2:
                    break

    if current.expenses > 0 and current.income > 0 and current.net_cashflow < 0:
        insights.append(
            FinancialInsight(
                insight_id=f"wk-negative-cf-{current.label}",
                cadence="weekly",
                severity=InsightSeverity.ALERT,
                title="Weekly deficit detected",
                message=f"Outflows exceeded inflows by {cur} {abs(current.net_cashflow):,.2f}.",
                metric_name="weekly_net_cashflow",
                metric_value=round(current.net_cashflow, 2),
                action="Pause discretionary spending for a few days to restore monthly pacing.",
            )
        )

    insights.sort(key=lambda i: (_SEVERITY_RANK[i.severity], i.insight_id))
    return insights


def generate_monthly_insights(
    current: PeriodSnapshot,
    previous: PeriodSnapshot | None = None,
    *,
    target_savings_rate: float = 0.20,
) -> list[FinancialInsight]:
    """Produce prioritized monthly budget, savings-rate, and subscription insights."""
    insights: list[FinancialInsight] = []
    cur = current.currency

    sr = current.savings_rate
    if current.income > 0:
        if sr < 0:
            insights.append(
                FinancialInsight(
                    insight_id=f"mo-deficit-{current.label}",
                    cadence="monthly",
                    severity=InsightSeverity.ALERT,
                    title="Negative monthly cash flow",
                    message=f"Spending exceeded income by {cur} {abs(current.net_cashflow):,.2f} in {current.label}.",
                    metric_name="monthly_savings_rate",
                    metric_value=round(sr * 100.0, 2),
                    action="Review top budget overruns and defer large non-essential purchases.",
                )
            )
        elif sr >= target_savings_rate:
            insights.append(
                FinancialInsight(
                    insight_id=f"mo-sr-hit-{current.label}",
                    cadence="monthly",
                    severity=InsightSeverity.POSITIVE,
                    title="Savings-rate target achieved",
                    message=(
                        f"You saved {sr * 100:.1f}% ({cur} {current.net_cashflow:,.2f}) in {current.label}, "
                        f"beating your {target_savings_rate * 100:.0f}% target."
                    ),
                    metric_name="monthly_savings_rate",
                    metric_value=round(sr * 100.0, 2),
                    action="Keep auto-transfers aligned with your annual retirement targets.",
                )
            )
        else:
            gap = (target_savings_rate - sr) * current.income
            insights.append(
                FinancialInsight(
                    insight_id=f"mo-sr-gap-{current.label}",
                    cadence="monthly",
                    severity=InsightSeverity.WARNING,
                    title="Below savings-rate goal",
                    message=(
                        f"Savings rate was {sr * 100:.1f}% vs. {target_savings_rate * 100:.0f}% target "
                        f"({cur} {gap:,.2f} short)."
                    ),
                    metric_name="monthly_savings_gap",
                    metric_value=round(gap, 2),
                    action=f"Trim ~{cur} {gap:,.0f} across discretionary categories next month.",
                )
            )

    # Budget variance checks
    for cat, budget in sorted(current.budget_by_category.items()):
        if budget <= 0:
            continue
        actual = current.spend_by_category.get(cat, 0.0)
        if actual > budget:
            over = actual - budget
            pct = (over / budget) * 100.0
            insights.append(
                FinancialInsight(
                    insight_id=f"mo-budget-over-{cat.lower()}-{current.label}",
                    cadence="monthly",
                    severity=InsightSeverity.WARNING if pct < 25 else InsightSeverity.ALERT,
                    title=f"Over budget on {cat}",
                    message=f"Spent {cur} {actual:,.2f} against {cur} {budget:,.2f} budget (+{pct:.1f}%).",
                    metric_name=f"budget_variance:{cat}",
                    metric_value=round(over, 2),
                    action=f"Rebalance {cat} cap or cut recurring items inside this category.",
                )
            )

    # Subscription / recurring creep
    if previous is not None and previous.recurring_spend > 0 and current.recurring_spend > previous.recurring_spend:
        inc = current.recurring_spend - previous.recurring_spend
        pct = (inc / previous.recurring_spend) * 100.0
        if pct >= 10.0 and inc >= 10.0:
            insights.append(
                FinancialInsight(
                    insight_id=f"mo-sub-creep-{current.label}",
                    cadence="monthly",
                    severity=InsightSeverity.INFO,
                    title="Recurring bills crept upward",
                    message=(
                        f"Recurring spend grew {pct:.1f}% (+{cur} {inc:,.2f}/mo, "
                        f"{cur} {inc * 12:,.0f}/yr annualized)."
                    ),
                    metric_name="recurring_mom_delta",
                    metric_value=round(inc, 2),
                    action="Audit newly added subscriptions and cancel unused memberships.",
                )
            )

    insights.sort(key=lambda i: (_SEVERITY_RANK[i.severity], i.insight_id))
    return insights
