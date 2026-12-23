"""Budget envelope management and utilization API routes."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from finai.api.app import ServiceContainer
from finai.api.schemas import BudgetUpsertRequest, dump_model

try:  # pragma: no cover - optional dependency
    from fastapi import APIRouter, Query, Request

    router = APIRouter(prefix="/budgets", tags=["budgets"])
except ImportError:  # pragma: no cover - optional dependency
    APIRouter = None  # type: ignore[assignment]
    Query = None  # type: ignore[assignment]
    Request = Any  # type: ignore[assignment]
    router = None


def upsert_budget(container: ServiceContainer, payload: BudgetUpsertRequest) -> Dict[str, Any]:
    """Create or update a monthly spending envelope for a category."""
    data = dump_model(payload)
    key = data["category"].strip().lower()
    existing = container.budgets.get(key, {})
    record = {
        "category": data["category"].strip(),
        "monthly_limit": round(float(data["monthly_limit"]), 2),
        "rollover_enabled": bool(data.get("rollover_enabled", False)),
        "rollover_balance": round(float(existing.get("rollover_balance", 0.0)), 2),
        "currency": data["currency"],
    }
    container.budgets[key] = record
    return record


def evaluate_budgets(
    container: ServiceContainer,
    month: Optional[str] = None,
) -> Dict[str, Any]:
    """Calculate spend vs. limit for all configured envelopes for ``YYYY-MM``."""
    target_month = month or date.today().strftime("%Y-%m")
    if len(target_month) != 7 or target_month[4] != "-":
        raise ValueError("month must use YYYY-MM format")

    spent_by_cat: Dict[str, float] = {}
    for tx in container.transactions:
        if tx["direction"] != "debit":
            continue
        if not str(tx["posted_at"]).startswith(target_month):
            continue
        cat_key = str(tx["category"]).lower()
        spent_by_cat[cat_key] = spent_by_cat.get(cat_key, 0.0) + float(tx["amount"])

    statuses: List[Dict[str, Any]] = []
    total_limit = 0.0
    total_spent = 0.0
    for key, env in sorted(container.budgets.items()):
        limit = float(env["monthly_limit"])
        rollover = float(env.get("rollover_balance", 0.0)) if env.get("rollover_enabled") else 0.0
        effective_limit = limit + rollover
        spent = round(spent_by_cat.get(key, 0.0), 2)
        remaining = round(effective_limit - spent, 2)
        util_pct = round((spent / effective_limit) * 100.0, 2) if effective_limit > 0 else 0.0
        if util_pct >= 100.0:
            status = "exceeded"
        elif util_pct >= 80.0:
            status = "warning"
        else:
            status = "on_track"
        total_limit += effective_limit
        total_spent += spent
        statuses.append(
            {
                "category": env["category"],
                "monthly_limit": round(limit, 2),
                "rollover_balance": round(rollover, 2),
                "spent": spent,
                "remaining": remaining,
                "utilization_pct": util_pct,
                "status": status,
                "currency": env["currency"],
            }
        )

    return {
        "month": target_month,
        "envelopes": statuses,
        "total_limit": round(total_limit, 2),
        "total_spent": round(total_spent, 2),
        "total_remaining": round(total_limit - total_spent, 2),
    }


def apply_month_rollover(container: ServiceContainer, from_month: str) -> Dict[str, Any]:
    """Carry unused balances forward for envelopes with rollover enabled."""
    report = evaluate_budgets(container, month=from_month)
    updated = 0
    for env_status in report["envelopes"]:
        key = env_status["category"].lower()
        record = container.budgets.get(key)
        if record and record.get("rollover_enabled"):
            record["rollover_balance"] = round(max(0.0, float(env_status["remaining"])), 2)
            updated += 1
    return {"from_month": from_month, "rolled_over_count": updated}


if router is not None:  # pragma: no cover - optional FastAPI wiring

    @router.put("")
    def put_budget(payload: BudgetUpsertRequest, request: Request) -> Dict[str, Any]:
        return upsert_budget(request.app.state.container, payload)

    @router.get("/status")
    def get_budget_status(
        request: Request,
        month: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        return evaluate_budgets(request.app.state.container, month=month)

    @router.post("/rollover")
    def post_rollover(
        request: Request,
        from_month: str = Query(..., min_length=7, max_length=7),
    ) -> Dict[str, Any]:
        return apply_month_rollover(request.app.state.container, from_month=from_month)
