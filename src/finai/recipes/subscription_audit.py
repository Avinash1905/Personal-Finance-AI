"""Recurring subscription audit and price-creep detection recipe.

Identifies periodic charges by merchant and cadence, annualizes total recurring
spend, highlights recent price hikes and potential duplicate services, and
estimates annual savings from cancelling flagged subscriptions.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from statistics import median
from typing import Sequence

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class ChargeRecord:
    """Debit transaction inspected for recurring subscription cadence."""

    merchant: str
    posted_date: date
    amount: Decimal
    category: str = "subscriptions"


@dataclass(frozen=True)
class DetectedSubscription:
    """Summary of one recurring merchant charge stream."""

    merchant: str
    cadence: str
    typical_amount: Decimal
    latest_amount: Decimal
    annualized_cost: Decimal
    occurrences: int
    price_hike_pct: Decimal
    flags: tuple[str, ...]


@dataclass
class SubscriptionAuditReport:
    """Aggregate findings produced by auditing recurring charges."""

    subscriptions: list[DetectedSubscription] = field(default_factory=list)
    monthly_run_rate: Decimal = ZERO
    annual_run_rate: Decimal = ZERO
    price_hike_merchants: list[str] = field(default_factory=list)
    duplicate_categories: dict[str, list[str]] = field(default_factory=dict)
    potential_annual_savings: Decimal = ZERO


def _normalize_merchant(name: str) -> str:
    return " ".join(name.upper().strip().split())


def _classify_cadence(gaps: list[int]) -> tuple[str, Decimal] | None:
    if not gaps:
        return None
    med = median(gaps)
    if 6 <= med <= 8:
        return "weekly", Decimal("52")
    if 13 <= med <= 16:
        return "biweekly", Decimal("26")
    if 26 <= med <= 35:
        return "monthly", Decimal("12")
    if 85 <= med <= 98:
        return "quarterly", Decimal("4")
    if 350 <= med <= 380:
        return "annual", Decimal("1")
    return None


def audit_subscriptions(
    charges: Sequence[ChargeRecord],
    hike_threshold_pct: Decimal = Decimal("5.00"),
    min_occurrences: int = 2,
) -> SubscriptionAuditReport:
    """Detect recurring subscriptions, price creep, and duplicate services."""
    grouped: dict[str, list[ChargeRecord]] = defaultdict(list)
    for charge in charges:
        if charge.amount > ZERO:
            grouped[_normalize_merchant(charge.merchant)].append(charge)

    detected: list[DetectedSubscription] = []
    price_hikes: list[str] = []
    by_category: dict[str, list[str]] = defaultdict(list)

    for merchant, records in sorted(grouped.items()):
        if len(records) < min_occurrences:
            continue
        ordered = sorted(records, key=lambda r: r.posted_date)
        gaps = [
            (ordered[i].posted_date - ordered[i - 1].posted_date).days
            for i in range(1, len(ordered))
        ]
        cadence_info = _classify_cadence(gaps)
        if cadence_info is None:
            continue
        cadence_name, multiplier = cadence_info

        amounts = [_q2(r.amount) for r in ordered]
        first_amt = amounts[0]
        latest_amt = amounts[-1]
        typical_amt = _q2(Decimal(str(median(amounts))))
        annualized = _q2(latest_amt * multiplier)

        hike_pct = ZERO
        if first_amt > ZERO and latest_amt > first_amt:
            hike_pct = _q2(((latest_amt - first_amt) / first_amt) * Decimal("100"))

        flags: list[str] = []
        if hike_pct >= hike_threshold_pct:
            flags.append("price_hike")
            price_hikes.append(merchant)
        if annualized >= Decimal("300.00"):
            flags.append("high_annual_cost")

        cat = ordered[-1].category.lower()
        by_category[cat].append(merchant)

        detected.append(
            DetectedSubscription(
                merchant=merchant,
                cadence=cadence_name,
                typical_amount=typical_amt,
                latest_amount=latest_amt,
                annualized_cost=annualized,
                occurrences=len(ordered),
                price_hike_pct=hike_pct,
                flags=tuple(flags),
            )
        )

    duplicate_categories = {
        cat: sorted(merchants)
        for cat, merchants in by_category.items()
        if len(merchants) >= 2 and cat not in {"utilities", "housing", "insurance"}
    }

    annual_total = _q2(sum((s.annualized_cost for s in detected), ZERO))
    monthly_total = _q2(annual_total / Decimal("12"))
    potential_savings = ZERO
    for merchants in duplicate_categories.values():
        costs = sorted(s.annualized_cost for s in detected if s.merchant in merchants)
        potential_savings += sum(costs[:-1], ZERO)

    return SubscriptionAuditReport(
        subscriptions=sorted(detected, key=lambda s: s.annualized_cost, reverse=True),
        monthly_run_rate=monthly_total,
        annual_run_rate=annual_total,
        price_hike_merchants=sorted(price_hikes),
        duplicate_categories=duplicate_categories,
        potential_annual_savings=_q2(potential_savings),
    )
