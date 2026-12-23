"""50/30/20 and custom percentage-rule budget planners with drift analysis."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN
from enum import Enum
from typing import Mapping

from .base import BudgetAllocationError, BudgetLineItem, BudgetPeriod, BudgetPlan, CategoryType, quantize_money

_CENT = Decimal("0.01")


class BudgetBucket(str, Enum):
    """Macro allocation buckets for percentage-based budgeting rules."""

    NEEDS = "needs"
    WANTS = "wants"
    SAVINGS = "savings"


@dataclass(frozen=True)
class PercentageRule:
    """Target percentage split across Needs, Wants, and Savings summing to 100%."""

    name: str
    needs_pct: Decimal
    wants_pct: Decimal
    savings_pct: Decimal

    def __post_init__(self) -> None:
        for label, val in (
            ("needs_pct", self.needs_pct),
            ("wants_pct", self.wants_pct),
            ("savings_pct", self.savings_pct),
        ):
            if val < 0:
                raise BudgetAllocationError(f"{label} must be non-negative, got {val}")
        total = self.needs_pct + self.wants_pct + self.savings_pct
        if abs(total - Decimal("100")) > Decimal("0.01"):
            raise BudgetAllocationError(f"Rule percentages must sum to 100, got {total}")

    def as_map(self) -> dict[BudgetBucket, Decimal]:
        return {
            BudgetBucket.NEEDS: self.needs_pct,
            BudgetBucket.WANTS: self.wants_pct,
            BudgetBucket.SAVINGS: self.savings_pct,
        }


RULE_50_30_20 = PercentageRule("50/30/20", Decimal("50"), Decimal("30"), Decimal("20"))
RULE_60_20_20 = PercentageRule("60/20/20", Decimal("60"), Decimal("20"), Decimal("20"))
RULE_70_20_10 = PercentageRule("70/20/10", Decimal("70"), Decimal("20"), Decimal("10"))
RULE_80_20 = PercentageRule("80/20", Decimal("80"), Decimal("0"), Decimal("20"))

DEFAULT_CATEGORY_BUCKETS: Mapping[str, BudgetBucket] = {
    "housing": BudgetBucket.NEEDS,
    "rent": BudgetBucket.NEEDS,
    "mortgage": BudgetBucket.NEEDS,
    "utilities": BudgetBucket.NEEDS,
    "groceries": BudgetBucket.NEEDS,
    "insurance": BudgetBucket.NEEDS,
    "healthcare": BudgetBucket.NEEDS,
    "transport": BudgetBucket.NEEDS,
    "childcare": BudgetBucket.NEEDS,
    "debt minimum": BudgetBucket.NEEDS,
    "dining": BudgetBucket.WANTS,
    "entertainment": BudgetBucket.WANTS,
    "shopping": BudgetBucket.WANTS,
    "travel": BudgetBucket.WANTS,
    "subscriptions": BudgetBucket.WANTS,
    "coffee": BudgetBucket.WANTS,
    "hobbies": BudgetBucket.WANTS,
    "savings": BudgetBucket.SAVINGS,
    "emergency fund": BudgetBucket.SAVINGS,
    "investments": BudgetBucket.SAVINGS,
    "retirement": BudgetBucket.SAVINGS,
    "extra debt payoff": BudgetBucket.SAVINGS,
}


@dataclass(frozen=True)
class BucketAllocation:
    """Target currency amount and percentage assigned to a single bucket."""

    bucket: BudgetBucket
    target_pct: Decimal
    target_amount: Decimal


@dataclass(frozen=True)
class BucketDrift:
    """Comparison of actual spend against a bucket's target allocation."""

    bucket: BudgetBucket
    target_amount: Decimal
    actual_amount: Decimal
    variance: Decimal  # actual - target
    target_pct: float
    actual_pct: float
    drift_pct_points: float
    recommendation: str


@dataclass(frozen=True)
class RuleBudgetReport:
    """Full comparison report between a percentage rule and actual spending."""

    rule_name: str
    net_income: Decimal
    total_actual: Decimal
    drifts: tuple[BucketDrift, ...]
    is_balanced: bool


def _allocate_buckets(net_income: Decimal, rule: PercentageRule) -> dict[BudgetBucket, Decimal]:
    income = quantize_money(net_income)
    if income < 0:
        raise BudgetAllocationError("net_income must be non-negative")
    items = list(rule.as_map().items())
    weight_sum = sum((w for _, w in items), Decimal("0"))
    floored: dict[BudgetBucket, Decimal] = {}
    remainders: list[tuple[Decimal, BudgetBucket]] = []
    used = Decimal("0.00")
    for bucket, pct in items:
        exact = (income * pct) / weight_sum
        base = exact.quantize(_CENT, rounding=ROUND_DOWN)
        floored[bucket] = base
        remainders.append((exact - base, bucket))
        used += base

    leftover_cents = int(((income - used) / _CENT).to_integral_value())
    remainders.sort(key=lambda x: (-x[0], x[1].value))
    for _, bucket in remainders[:leftover_cents]:
        floored[bucket] = quantize_money(floored[bucket] + _CENT)
    return floored


class RuleBudgetPlanner:
    """Create percentage-rule budgets and evaluate category spend drift."""

    def __init__(
        self,
        rule: PercentageRule = RULE_50_30_20,
        category_map: Mapping[str, BudgetBucket] | None = None,
        tolerance_pct_points: float = 3.0,
    ) -> None:
        self.rule = rule
        merged = dict(DEFAULT_CATEGORY_BUCKETS)
        if category_map:
            for key, bucket in category_map.items():
                merged[key.strip().lower()] = bucket
        self._category_map = merged
        self.tolerance_pct_points = tolerance_pct_points

    def allocate(self, net_income: Decimal) -> tuple[BucketAllocation, ...]:
        """Distribute ``net_income`` across buckets conserving every cent."""
        amounts = _allocate_buckets(net_income, self.rule)
        pcts = self.rule.as_map()
        return tuple(
            BucketAllocation(bucket=b, target_pct=pcts[b], target_amount=amounts[b])
            for b in (BudgetBucket.NEEDS, BudgetBucket.WANTS, BudgetBucket.SAVINGS)
        )

    def to_budget_plan(self, period: BudgetPeriod, net_income: Decimal) -> BudgetPlan:
        """Convert this rule's macro allocation into a standard ``BudgetPlan``."""
        allocs = self.allocate(net_income)
        type_map = {
            BudgetBucket.NEEDS: CategoryType.ESSENTIAL,
            BudgetBucket.WANTS: CategoryType.DISCRETIONARY,
            BudgetBucket.SAVINGS: CategoryType.SAVINGS,
        }
        lines = tuple(
            BudgetLineItem(
                category=a.bucket.value.capitalize(),
                allocated=a.target_amount,
                category_type=type_map[a.bucket],
                notes=f"{a.target_pct}% target under {self.rule.name}",
            )
            for a in allocs
        )
        return BudgetPlan(
            name=f"{self.rule.name} Rule Budget",
            period=period,
            expected_income=quantize_money(net_income),
            lines=lines,
        )

    def classify_category(self, category: str) -> BudgetBucket:
        """Map a granular category label to its macro budget bucket."""
        return self._category_map.get(category.strip().lower(), BudgetBucket.WANTS)

    def compare_actuals(
        self,
        net_income: Decimal,
        actual_by_category: Mapping[str, Decimal],
    ) -> RuleBudgetReport:
        """Compare actual category spending against the configured percentage rule."""
        income = quantize_money(net_income)
        targets = _allocate_buckets(income, self.rule)
        pct_map = self.rule.as_map()
        actuals: dict[BudgetBucket, Decimal] = defaultdict(lambda: Decimal("0.00"))
        for category, amt in actual_by_category.items():
            bucket = self.classify_category(category)
            actuals[bucket] += quantize_money(abs(amt))

        drifts: list[BucketDrift] = []
        balanced = True
        for bucket in (BudgetBucket.NEEDS, BudgetBucket.WANTS, BudgetBucket.SAVINGS):
            target_amt = targets[bucket]
            actual_amt = quantize_money(actuals.get(bucket, Decimal("0.00")))
            variance = quantize_money(actual_amt - target_amt)
            target_pct = float(pct_map[bucket])
            actual_pct = round(float(actual_amt / income) * 100.0, 2) if income > 0 else 0.0
            drift_pp = round(actual_pct - target_pct, 2)
            if abs(drift_pp) > self.tolerance_pct_points:
                balanced = False

            if bucket == BudgetBucket.SAVINGS:
                rec = (
                    "On track or ahead of savings target."
                    if drift_pp >= -self.tolerance_pct_points
                    else f"Increase savings by {abs(variance)} to meet {target_pct:.0f}% target."
                )
            elif drift_pp > self.tolerance_pct_points:
                rec = f"Reduce {bucket.value} by {variance} to align with {target_pct:.0f}% target."
            elif drift_pp < -self.tolerance_pct_points:
                rec = f"{bucket.value.capitalize()} is {abs(variance)} under target; reallocate surplus to savings."
            else:
                rec = f"{bucket.value.capitalize()} is within target tolerance."

            drifts.append(
                BucketDrift(
                    bucket=bucket,
                    target_amount=target_amt,
                    actual_amount=actual_amt,
                    variance=variance,
                    target_pct=target_pct,
                    actual_pct=actual_pct,
                    drift_pct_points=drift_pp,
                    recommendation=rec,
                )
            )

        total_actual = quantize_money(sum(actuals.values(), Decimal("0.00")))
        return RuleBudgetReport(
            rule_name=self.rule.name,
            net_income=income,
            total_actual=total_actual,
            drifts=tuple(drifts),
            is_balanced=balanced,
        )
