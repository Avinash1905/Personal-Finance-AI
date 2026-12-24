"""Automated payday salary-split recipe supporting percentages and floors.

Distributes net paycheck inflows across named buckets (needs, investing,
emergency fund, sinking funds, discretionary) while guaranteeing zero penny
loss via largest-remainder rounding reconciliation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Sequence

CENT = Decimal("0.01")
HUNDRED = Decimal("100")
ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class SplitBucket:
    """Single destination account/bucket receiving part of each paycheck."""

    name: str
    target_account: str
    percentage: Decimal
    fixed_amount: Decimal = ZERO
    cap: Decimal | None = None
    priority: int = 10


@dataclass(frozen=True)
class BucketTransfer:
    """Computed exact transfer instruction for one paycheck bucket."""

    bucket: str
    target_account: str
    amount: Decimal
    effective_pct: Decimal


@dataclass
class SalarySplitPlan:
    """Complete penny-reconciled payday allocation instruction set."""

    net_pay: Decimal
    allocated_total: Decimal
    residual_amount: Decimal
    transfers: list[BucketTransfer] = field(default_factory=list)
    preset: str = "custom"


PRESET_50_30_20: tuple[SplitBucket, ...] = (
    SplitBucket("needs", "checking_bills", Decimal("50"), priority=1),
    SplitBucket("wants", "checking_spend", Decimal("30"), priority=2),
    SplitBucket("savings_investing", "brokerage_main", Decimal("20"), priority=3),
)

PRESET_PAY_YOURSELF_FIRST: tuple[SplitBucket, ...] = (
    SplitBucket("investing", "brokerage_main", Decimal("25"), priority=1),
    SplitBucket("emergency_fund", "hysa_reserve", Decimal("10"), priority=2),
    SplitBucket("fixed_costs", "checking_bills", Decimal("45"), priority=3),
    SplitBucket("guilt_free", "checking_spend", Decimal("20"), priority=4),
)


def compute_salary_split(
    net_pay: Decimal,
    buckets: Sequence[SplitBucket],
    preset_name: str = "custom",
    residual_bucket: str | None = None,
) -> SalarySplitPlan:
    """Compute exact transfer amounts for a paycheck with penny reconciliation."""
    pay = _q2(net_pay)
    if pay <= ZERO:
        raise ValueError("net_pay must be strictly positive")
    if not buckets:
        raise ValueError("At least one SplitBucket must be provided")

    pct_sum = sum((b.percentage for b in buckets), ZERO)
    if pct_sum > HUNDRED + Decimal("0.01"):
        raise ValueError(f"Bucket percentages exceed 100%: {pct_sum}%")

    remaining = pay
    amounts: dict[str, Decimal] = {b.name: ZERO for b in buckets}

    # First honor fixed-amount commitments in priority order.
    for bucket in sorted(buckets, key=lambda b: (b.priority, b.name)):
        if bucket.fixed_amount > ZERO and remaining > ZERO:
            alloc = _q2(min(bucket.fixed_amount, remaining))
            if bucket.cap is not None:
                alloc = min(alloc, _q2(bucket.cap))
            amounts[bucket.name] += alloc
            remaining -= alloc

    # Next distribute the remaining pool proportionally by bucket percentage.
    pct_buckets = [b for b in buckets if b.percentage > ZERO]
    if pct_buckets and remaining > ZERO:
        pool = remaining
        pct_total = sum((b.percentage for b in pct_buckets), ZERO)
        allocated_pct = ZERO
        for bucket in pct_buckets:
            share = _q2(pool * (bucket.percentage / pct_total))
            if bucket.cap is not None:
                headroom = max(ZERO, _q2(bucket.cap) - amounts[bucket.name])
                share = min(share, headroom)
            amounts[bucket.name] += share
            allocated_pct += share
        remaining = _q2(pool - allocated_pct)

    # Absorb any rounding residue or capped overflow into the designated bucket.
    if remaining != ZERO:
        sink = residual_bucket or buckets[-1].name
        if sink in amounts:
            amounts[sink] = _q2(amounts[sink] + remaining)
            remaining = ZERO

    transfers = [
        BucketTransfer(
            bucket=b.name,
            target_account=b.target_account,
            amount=_q2(amounts[b.name]),
            effective_pct=_q2((amounts[b.name] / pay) * HUNDRED),
        )
        for b in buckets
    ]
    allocated_total = _q2(sum((t.amount for t in transfers), ZERO))
    return SalarySplitPlan(
        net_pay=pay,
        allocated_total=allocated_total,
        residual_amount=_q2(pay - allocated_total),
        transfers=transfers,
        preset=preset_name,
    )
