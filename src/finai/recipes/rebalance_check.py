"""Portfolio drift detection and tax-aware rebalancing recipe.

Compares current asset-class weights against target allocations, supports
contribution-only (no-sell) rebalancing to minimize realized capital gains,
and generates exact trade deltas using ``Decimal`` arithmetic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Mapping

CENT = Decimal("0.01")
HUNDRED = Decimal("100")
ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class AssetDrift:
    """Allocation delta for a single asset class."""

    asset_class: str
    current_value: Decimal
    current_weight_pct: Decimal
    target_weight_pct: Decimal
    drift_pct: Decimal
    trade_amount: Decimal
    action: str


@dataclass
class RebalancePlan:
    """Actionable portfolio rebalancing summary."""

    total_value_before: Decimal
    new_contribution: Decimal
    total_value_after: Decimal
    tolerance_pct: Decimal
    max_abs_drift_pct: Decimal
    needs_rebalance: bool
    trades: list[AssetDrift] = field(default_factory=list)
    contribution_allocations: dict[str, Decimal] = field(default_factory=dict)


def _allocate_new_cash(
    current: Mapping[str, Decimal],
    targets: Mapping[str, Decimal],
    new_cash: Decimal,
) -> dict[str, Decimal]:
    """Direct incoming cash exclusively toward the most underweight assets."""
    if new_cash <= ZERO:
        return {k: ZERO for k in targets}

    post_total = sum(current.values(), ZERO) + new_cash
    deficits: dict[str, Decimal] = {}
    for asset, target_pct in targets.items():
        desired = post_total * (target_pct / HUNDRED)
        gap = desired - current.get(asset, ZERO)
        if gap > ZERO:
            deficits[asset] = gap

    deficit_sum = sum(deficits.values(), ZERO)
    if deficit_sum <= ZERO:
        return {asset: _q2(new_cash * (pct / HUNDRED)) for asset, pct in targets.items()}

    allocations: dict[str, Decimal] = {}
    allocated = ZERO
    items = list(deficits.items())
    for idx, (asset, gap) in enumerate(items):
        if idx == len(items) - 1:
            share = _q2(new_cash - allocated)
        else:
            share = _q2(new_cash * (gap / deficit_sum))
            allocated += share
        allocations[asset] = share
    for asset in targets:
        allocations.setdefault(asset, ZERO)
    return allocations


def evaluate_rebalance(
    holdings: Mapping[str, Decimal],
    target_weights_pct: Mapping[str, Decimal],
    tolerance_pct: Decimal = Decimal("5.00"),
    new_contribution: Decimal = ZERO,
    min_trade_amount: Decimal = Decimal("50.00"),
) -> RebalancePlan:
    """Compute portfolio weight drift and exact buy/sell rebalancing trades."""
    weight_sum = _q2(sum(target_weights_pct.values(), ZERO))
    if abs(weight_sum - HUNDRED) > Decimal("0.05"):
        raise ValueError(f"Target weights must sum to 100%, got {weight_sum}%")
    if new_contribution < ZERO:
        raise ValueError("new_contribution cannot be negative")

    all_assets = sorted(set(holdings.keys()) | set(target_weights_pct.keys()))
    total_before = _q2(sum((holdings.get(a, ZERO) for a in all_assets), ZERO))
    total_after = _q2(total_before + new_contribution)

    trades: list[AssetDrift] = []
    max_drift = ZERO

    for asset in all_assets:
        cur_val = _q2(holdings.get(asset, ZERO))
        target_pct = _q2(target_weights_pct.get(asset, ZERO))
        cur_pct = _q2((cur_val / total_before) * HUNDRED) if total_before > ZERO else ZERO
        drift = _q2(cur_pct - target_pct)
        if abs(drift) > max_drift:
            max_drift = abs(drift)

        target_val = _q2(total_after * (target_pct / HUNDRED))
        delta = _q2(target_val - cur_val)
        if abs(delta) < min_trade_amount:
            action = "hold"
        elif delta > ZERO:
            action = "buy"
        else:
            action = "sell"

        trades.append(
            AssetDrift(
                asset_class=asset,
                current_value=cur_val,
                current_weight_pct=cur_pct,
                target_weight_pct=target_pct,
                drift_pct=drift,
                trade_amount=delta,
                action=action,
            )
        )

    cash_alloc = _allocate_new_cash(
        {a: holdings.get(a, ZERO) for a in all_assets},
        {a: target_weights_pct.get(a, ZERO) for a in all_assets},
        _q2(new_contribution),
    )

    return RebalancePlan(
        total_value_before=total_before,
        new_contribution=_q2(new_contribution),
        total_value_after=total_after,
        tolerance_pct=_q2(tolerance_pct),
        max_abs_drift_pct=max_drift,
        needs_rebalance=max_drift >= _q2(tolerance_pct),
        trades=trades,
        contribution_allocations=cash_alloc,
    )
