"""Portfolio analytics, valuation, and rebalancing API routes."""

from __future__ import annotations

from typing import Any, Dict, List

from finai.api.app import ServiceContainer

try:  # pragma: no cover - optional dependency
    from fastapi import APIRouter, Request

    router = APIRouter(prefix="/portfolio", tags=["portfolio"])
except ImportError:  # pragma: no cover - optional dependency
    APIRouter = None  # type: ignore[assignment]
    Request = Any  # type: ignore[assignment]
    router = None


def summarize_portfolio(container: ServiceContainer) -> Dict[str, Any]:
    """Aggregate holding values, cost basis, unrealized gain, and weights."""
    enriched: List[Dict[str, Any]] = []
    total_value = 0.0
    total_cost = 0.0

    for item in container.holdings:
        qty = float(item["quantity"])
        avg_cost = float(item["avg_cost"])
        price = float(item["market_price"])
        mv = qty * price
        basis = qty * avg_cost
        total_value += mv
        total_cost += basis
        enriched.append(
            {
                "symbol": str(item["symbol"]).upper(),
                "asset_class": item.get("asset_class", "equity"),
                "quantity": round(qty, 6),
                "avg_cost": round(avg_cost, 4),
                "market_price": round(price, 4),
                "market_value": round(mv, 2),
                "unrealized_gain": round(mv - basis, 2),
                "weight_pct": 0.0,
            }
        )

    for row in enriched:
        row["weight_pct"] = round((row["market_value"] / total_value) * 100.0, 2) if total_value > 0 else 0.0

    enriched.sort(key=lambda r: r["market_value"], reverse=True)
    unrealized = round(total_value - total_cost, 2)
    return {
        "total_value": round(total_value, 2),
        "cost_basis": round(total_cost, 2),
        "unrealized_gain": unrealized,
        "return_pct": round((unrealized / total_cost) * 100.0, 2) if total_cost > 0 else 0.0,
        "holdings": enriched,
    }


def compute_rebalance_plan(
    container: ServiceContainer,
    target_weights: Dict[str, float],
    drift_threshold_pct: float = 2.0,
) -> Dict[str, Any]:
    """Suggest buy/sell trades to align current holdings with target weights."""
    total_target = sum(target_weights.values())
    if abs(total_target - 100.0) > 0.5:
        raise ValueError("target_weights must sum to approximately 100%")

    summary = summarize_portfolio(container)
    total_value = float(summary["total_value"])
    current_map = {row["symbol"]: row for row in summary["holdings"]}
    symbols = sorted(set(current_map) | {k.upper() for k in target_weights})

    actions: List[Dict[str, Any]] = []
    for sym in symbols:
        cur = current_map.get(sym)
        cur_weight = float(cur["weight_pct"]) if cur else 0.0
        tgt_weight = float(target_weights.get(sym, 0.0))
        drift = round(tgt_weight - cur_weight, 2)
        if abs(drift) < drift_threshold_pct:
            continue
        trade_value = round(total_value * (drift / 100.0), 2)
        actions.append(
            {
                "symbol": sym,
                "action": "BUY" if trade_value > 0 else "SELL",
                "current_weight_pct": cur_weight,
                "target_weight_pct": tgt_weight,
                "drift_pct": drift,
                "estimated_value": abs(trade_value),
            }
        )
    return {"total_value": total_value, "actions": actions}


def add_or_update_holding(container: ServiceContainer, holding: Dict[str, Any]) -> Dict[str, Any]:
    """Upsert a position by uppercase ticker symbol."""
    symbol = str(holding["symbol"]).upper()
    if float(holding["quantity"]) < 0 or float(holding["market_price"]) < 0:
        raise ValueError("quantity and market_price must be non-negative")
    record = {
        "symbol": symbol,
        "asset_class": holding.get("asset_class", "equity"),
        "quantity": float(holding["quantity"]),
        "avg_cost": float(holding["avg_cost"]),
        "market_price": float(holding["market_price"]),
    }
    for idx, existing in enumerate(container.holdings):
        if str(existing["symbol"]).upper() == symbol:
            container.holdings[idx] = record
            return record
    container.holdings.append(record)
    return record


if router is not None:  # pragma: no cover - optional FastAPI wiring

    @router.get("/summary")
    def get_summary(request: Request) -> Dict[str, Any]:
        return summarize_portfolio(request.app.state.container)

    @router.post("/holdings")
    def upsert_holding(holding: Dict[str, Any], request: Request) -> Dict[str, Any]:
        return add_or_update_holding(request.app.state.container, holding)

    @router.post("/rebalance")
    def post_rebalance(target_weights: Dict[str, float], request: Request) -> Dict[str, Any]:
        return compute_rebalance_plan(request.app.state.container, target_weights)
