"""Asset allocation drift detection and rebalancing trade planner."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from finai.investing.base import AssetClass, Portfolio

EPSILON = 1e-9


@dataclass(frozen=True)
class DriftItem:
    """Comparison of current versus target weight for a single bucket."""

    bucket: str
    current_value: float
    current_weight: float
    target_weight: float
    drift: float  # current_weight - target_weight
    relative_drift: float  # drift / target_weight when target > 0
    breached_threshold: bool


@dataclass(frozen=True)
class RebalanceTrade:
    """Recommended buy or sell trade to bring allocation back toward target."""

    bucket: str
    action: str  # "BUY" | "SELL" | "HOLD"
    dollar_amount: float
    current_value: float
    target_value: float
    post_trade_weight: float


@dataclass(frozen=True)
class RebalancePlan:
    """Complete drift analysis and actionable rebalancing order plan."""

    total_value_before: float
    cash_contribution: float
    total_value_after: float
    buy_only_mode: bool
    needs_rebalance: bool
    drift_items: tuple[DriftItem, ...]
    trades: tuple[RebalanceTrade, ...]
    total_buys: float
    total_sells: float
    turnover_ratio: float
    max_abs_drift: float


def _normalize_targets(targets: Mapping[AssetClass | str, float]) -> dict[str, float]:
    """Validate and convert target keys to canonical string names summing to 1.0."""
    if not targets:
        raise ValueError("Target allocation cannot be empty")
    normalized: dict[str, float] = {}
    for key, weight in targets.items():
        if weight < 0:
            raise ValueError(f"Negative target weight for {key}: {weight}")
        label = key.value if isinstance(key, AssetClass) else str(key)
        normalized[label] = float(weight)

    total = sum(normalized.values())
    if abs(total - 1.0) > 1e-4:
        raise ValueError(f"Target weights must sum to 1.0 (got {total:.4f})")
    return {k: v / total for k, v in normalized.items()}


def _current_bucket_values(portfolio: Portfolio, by_asset_class: bool = True) -> dict[str, float]:
    values: dict[str, float] = {}
    if by_asset_class:
        for pos in portfolio.positions:
            key = pos.security.asset_class.value
            values[key] = values.get(key, 0.0) + pos.market_value
        if abs(portfolio.cash) > EPSILON:
            cash_key = AssetClass.CASH.value
            values[cash_key] = values.get(cash_key, 0.0) + portfolio.cash
    else:
        for pos in portfolio.positions:
            values[pos.security.symbol] = pos.market_value
        if abs(portfolio.cash) > EPSILON:
            values["CASH"] = portfolio.cash
    return values


def analyze_drift(
    portfolio: Portfolio,
    targets: Mapping[AssetClass | str, float],
    abs_threshold: float = 0.05,
    rel_threshold: float | None = 0.25,
    by_asset_class: bool = True,
) -> list[DriftItem]:
    """Calculate allocation drift using absolute and optional relative tolerance bands."""
    norm_targets = _normalize_targets(targets)
    current_vals = _current_bucket_values(portfolio, by_asset_class=by_asset_class)
    total_val = sum(current_vals.values())
    all_buckets = sorted(set(norm_targets) | set(current_vals))

    items: list[DriftItem] = []
    for bucket in all_buckets:
        cur_val = current_vals.get(bucket, 0.0)
        cur_w = cur_val / total_val if total_val > EPSILON else 0.0
        tgt_w = norm_targets.get(bucket, 0.0)
        drift = cur_w - tgt_w
        rel_drift = (drift / tgt_w) if tgt_w > EPSILON else (1.0 if abs(drift) > EPSILON else 0.0)

        breached = abs(drift) > abs_threshold + EPSILON
        if not breached and rel_threshold is not None and tgt_w > EPSILON:
            breached = abs(rel_drift) > rel_threshold + EPSILON

        items.append(
            DriftItem(
                bucket=bucket,
                current_value=round(cur_val, 2),
                current_weight=round(cur_w, 4),
                target_weight=round(tgt_w, 4),
                drift=round(drift, 4),
                relative_drift=round(rel_drift, 4),
                breached_threshold=breached,
            )
        )

    return sorted(items, key=lambda d: abs(d.drift), reverse=True)


def build_rebalance_plan(
    portfolio: Portfolio,
    targets: Mapping[AssetClass | str, float],
    cash_contribution: float = 0.0,
    buy_only: bool = False,
    abs_threshold: float = 0.05,
    rel_threshold: float | None = 0.25,
    min_trade_amount: float = 50.0,
    by_asset_class: bool = True,
) -> RebalancePlan:
    """Build actionable trades to restore a portfolio toward target allocation.

    When ``buy_only=True``, no existing assets are sold; incoming ``cash_contribution``
    is allocated proportionally to underweight buckets to minimize realized tax events.
    """
    if cash_contribution < 0:
        raise ValueError("cash_contribution cannot be negative")
    if min_trade_amount < 0:
        raise ValueError("min_trade_amount cannot be negative")

    norm_targets = _normalize_targets(targets)
    current_vals = _current_bucket_values(portfolio, by_asset_class=by_asset_class)
    total_before = sum(current_vals.values())
    total_after = total_before + cash_contribution

    drift_items = analyze_drift(
        portfolio,
        norm_targets,
        abs_threshold=abs_threshold,
        rel_threshold=rel_threshold,
        by_asset_class=by_asset_class,
    )
    all_buckets = sorted(set(norm_targets) | set(current_vals))

    trades: list[RebalanceTrade] = []
    if buy_only:
        deficits: dict[str, float] = {}
        for bucket in all_buckets:
            cur_val = current_vals.get(bucket, 0.0)
            tgt_val = total_after * norm_targets.get(bucket, 0.0)
            if tgt_val > cur_val + EPSILON:
                deficits[bucket] = tgt_val - cur_val

        total_deficit = sum(deficits.values())
        for bucket in all_buckets:
            cur_val = current_vals.get(bucket, 0.0)
            tgt_val = total_after * norm_targets.get(bucket, 0.0)
            deficit = deficits.get(bucket, 0.0)
            if cash_contribution > EPSILON and total_deficit > EPSILON and deficit > EPSILON:
                alloc = cash_contribution * (deficit / total_deficit)
            else:
                alloc = 0.0
            if alloc < min_trade_amount:
                alloc = 0.0
            action = "BUY" if alloc > EPSILON else "HOLD"
            post_w = (cur_val + alloc) / total_after if total_after > EPSILON else 0.0
            trades.append(
                RebalanceTrade(
                    bucket=bucket,
                    action=action,
                    dollar_amount=round(alloc, 2),
                    current_value=round(cur_val, 2),
                    target_value=round(tgt_val, 2),
                    post_trade_weight=round(post_w, 4),
                )
            )
    else:
        for bucket in all_buckets:
            cur_val = current_vals.get(bucket, 0.0)
            tgt_val = total_after * norm_targets.get(bucket, 0.0)
            delta = tgt_val - cur_val
            if abs(delta) < min_trade_amount:
                action = "HOLD"
                amt = 0.0
                post_val = cur_val
            elif delta > 0:
                action = "BUY"
                amt = delta
                post_val = cur_val + amt
            else:
                action = "SELL"
                amt = abs(delta)
                post_val = cur_val - amt
            post_w = post_val / total_after if total_after > EPSILON else 0.0
            trades.append(
                RebalanceTrade(
                    bucket=bucket,
                    action=action,
                    dollar_amount=round(amt, 2),
                    current_value=round(cur_val, 2),
                    target_value=round(tgt_val, 2),
                    post_trade_weight=round(post_w, 4),
                )
            )

    total_buys = sum(t.dollar_amount for t in trades if t.action == "BUY")
    total_sells = sum(t.dollar_amount for t in trades if t.action == "SELL")
    turnover = (total_buys + total_sells) / (2.0 * total_after) if total_after > EPSILON else 0.0
    max_drift = max((abs(d.drift) for d in drift_items), default=0.0)
    needs_reb = any(d.breached_threshold for d in drift_items)

    return RebalancePlan(
        total_value_before=round(total_before, 2),
        cash_contribution=round(cash_contribution, 2),
        total_value_after=round(total_after, 2),
        buy_only_mode=buy_only,
        needs_rebalance=needs_reb,
        drift_items=tuple(drift_items),
        trades=tuple(trades),
        total_buys=round(total_buys, 2),
        total_sells=round(total_sells, 2),
        turnover_ratio=round(turnover, 4),
        max_abs_drift=round(max_drift, 4),
    )
