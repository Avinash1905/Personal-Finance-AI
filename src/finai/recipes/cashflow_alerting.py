"""Forward-looking cashflow alerting and overdraft-risk detection recipe.

Projects daily checking balances across scheduled bills and paychecks, flags
low-buffer dips, detects unusual single-day outflows, and recommends the exact
pre-transfer amount needed to maintain a safe cash cushion.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Sequence

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class ScheduledCashItem:
    """Upcoming bill debit or paycheck credit expected on a given date."""

    label: str
    due_date: date
    amount: Decimal
    kind: str  # "income" or "expense"


@dataclass(frozen=True)
class CashflowAlert:
    """Risk alert emitted when projected cash violates a safety threshold."""

    severity: str  # "info", "warning", "critical"
    alert_date: date
    code: str
    projected_balance: Decimal
    message: str


@dataclass
class CashflowForecastReport:
    """Rolling daily cashflow projection paired with actionable alerts."""

    start_date: date
    horizon_days: int
    starting_balance: Decimal
    minimum_projected_balance: Decimal
    minimum_balance_date: date
    ending_balance: Decimal
    recommended_buffer_top_up: Decimal
    daily_balances: dict[str, Decimal] = field(default_factory=dict)
    alerts: list[CashflowAlert] = field(default_factory=list)


def evaluate_cashflow_alerts(
    start_date: date,
    starting_balance: Decimal,
    scheduled_items: Sequence[ScheduledCashItem],
    horizon_days: int = 30,
    safety_buffer: Decimal = Decimal("500.00"),
    large_outflow_threshold: Decimal = Decimal("1500.00"),
) -> CashflowForecastReport:
    """Project daily balances and raise overdraft or large-debit alerts."""
    if horizon_days <= 0:
        raise ValueError("horizon_days must be positive")

    by_day: dict[date, list[ScheduledCashItem]] = defaultdict(list)
    for item in scheduled_items:
        end_date = start_date + timedelta(days=horizon_days)
        if start_date <= item.due_date < end_date:
            by_day[item.due_date].append(item)

    balance = _q2(starting_balance)
    min_balance = balance
    min_date = start_date
    daily: dict[str, Decimal] = {}
    alerts: list[CashflowAlert] = []
    buffer_q = _q2(safety_buffer)
    large_q = _q2(large_outflow_threshold)

    for offset in range(horizon_days):
        day = start_date + timedelta(days=offset)
        day_outflow = ZERO
        for item in by_day.get(day, ()):
            amt = abs(_q2(item.amount))
            if item.kind == "income":
                balance = _q2(balance + amt)
            else:
                balance = _q2(balance - amt)
                day_outflow += amt

        daily[day.isoformat()] = balance
        if balance < min_balance:
            min_balance = balance
            min_date = day

        if balance < ZERO:
            alerts.append(
                CashflowAlert(
                    severity="critical",
                    alert_date=day,
                    code="overdraft_risk",
                    projected_balance=balance,
                    message=f"Projected overdraft of {balance} on {day.isoformat()}.",
                )
            )
        elif balance < buffer_q:
            alerts.append(
                CashflowAlert(
                    severity="warning",
                    alert_date=day,
                    code="below_safety_buffer",
                    projected_balance=balance,
                    message=(
                        f"Balance dips to {balance} on {day.isoformat()}, "
                        f"below safety buffer {buffer_q}."
                    ),
                )
            )

        if day_outflow >= large_q:
            alerts.append(
                CashflowAlert(
                    severity="info",
                    alert_date=day,
                    code="large_daily_outflow",
                    projected_balance=balance,
                    message=f"Scheduled outflows total {day_outflow} on {day.isoformat()}.",
                )
            )

    top_up = _q2(buffer_q - min_balance) if min_balance < buffer_q else ZERO
    return CashflowForecastReport(
        start_date=start_date,
        horizon_days=horizon_days,
        starting_balance=_q2(starting_balance),
        minimum_projected_balance=min_balance,
        minimum_balance_date=min_date,
        ending_balance=balance,
        recommended_buffer_top_up=top_up,
        daily_balances=daily,
        alerts=alerts,
    )
