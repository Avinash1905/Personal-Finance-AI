"""Ledger, account, and transaction API routes.

Business logic lives in plain Python functions so routes remain thin and can
be exercised without FastAPI installed.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from finai.api.app import ServiceContainer
from finai.api.schemas import AccountCreateRequest, TransactionCreateRequest, dump_model

try:  # pragma: no cover - optional dependency
    from fastapi import APIRouter, Query, Request

    router = APIRouter(tags=["ledger"])
except ImportError:  # pragma: no cover - optional dependency
    APIRouter = None  # type: ignore[assignment]
    Query = None  # type: ignore[assignment]
    Request = Any  # type: ignore[assignment]
    router = None


def create_account(container: ServiceContainer, payload: AccountCreateRequest) -> Dict[str, Any]:
    """Register a new account inside the service container."""
    data = dump_model(payload)
    account_id = f"acct_{uuid.uuid4().hex[:10]}"
    record: Dict[str, Any] = {
        "id": account_id,
        "name": data["name"],
        "kind": data["kind"],
        "currency": data["currency"],
        "balance": round(float(data.get("opening_balance", 0.0)), 2),
        "institution": data.get("institution"),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    container.accounts[account_id] = record
    return record


def list_accounts(container: ServiceContainer) -> List[Dict[str, Any]]:
    """Return accounts ordered by display name."""
    return sorted(container.accounts.values(), key=lambda row: row["name"].lower())


def record_transaction(
    container: ServiceContainer,
    payload: TransactionCreateRequest,
) -> Dict[str, Any]:
    """Append a transaction and update the owning account balance."""
    data = dump_model(payload)
    account_id = data["account_id"]
    if account_id not in container.accounts:
        raise KeyError(f"Unknown account_id: {account_id}")

    amount = round(float(data["amount"]), 2)
    direction = data["direction"]
    delta = -amount if direction == "debit" else amount
    container.accounts[account_id]["balance"] = round(
        float(container.accounts[account_id]["balance"]) + delta,
        2,
    )
    container.accounts[account_id]["updated_at"] = datetime.now(timezone.utc).isoformat()

    tx_record: Dict[str, Any] = {
        "id": f"tx_{uuid.uuid4().hex[:12]}",
        "account_id": account_id,
        "merchant": data["merchant"],
        "amount": amount,
        "direction": direction,
        "currency": data["currency"],
        "category": data.get("category") or "uncategorized",
        "posted_at": data.get("posted_at") or date.today().isoformat(),
        "confidence": 1.0,
        "is_anomaly": amount >= 2500.0 and direction == "debit",
        "notes": data.get("notes", ""),
        "tags": list(data.get("tags") or []),
    }
    container.transactions.append(tx_record)
    return tx_record


def query_transactions(
    container: ServiceContainer,
    account_id: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
) -> Dict[str, Any]:
    """Filter and paginate recorded transactions."""
    if limit <= 0 or limit > 500:
        raise ValueError("limit must be between 1 and 500")
    if offset < 0:
        raise ValueError("offset must be non-negative")

    rows = container.transactions
    if account_id:
        rows = [r for r in rows if r["account_id"] == account_id]
    if category:
        target = category.lower()
        rows = [r for r in rows if r["category"].lower() == target]

    ordered = sorted(rows, key=lambda r: (r["posted_at"], r["id"]), reverse=True)
    page = ordered[offset : offset + limit]
    return {"items": page, "total": len(ordered), "limit": limit, "offset": offset}


def compute_trial_balance(container: ServiceContainer) -> Dict[str, Any]:
    """Summarize total debits, credits, and net cash across all accounts."""
    debits = round(sum(t["amount"] for t in container.transactions if t["direction"] == "debit"), 2)
    credits = round(sum(t["amount"] for t in container.transactions if t["direction"] == "credit"), 2)
    net_worth = round(sum(float(a["balance"]) for a in container.accounts.values()), 2)
    return {
        "total_debits": debits,
        "total_credits": credits,
        "net_cashflow": round(credits - debits, 2),
        "total_balance": net_worth,
        "account_count": len(container.accounts),
        "transaction_count": len(container.transactions),
    }


if router is not None:  # pragma: no cover - optional FastAPI wiring

    @router.post("/accounts", status_code=201)
    def post_account(payload: AccountCreateRequest, request: Request) -> Dict[str, Any]:
        return create_account(request.app.state.container, payload)

    @router.get("/accounts")
    def get_accounts(request: Request) -> Dict[str, Any]:
        items = list_accounts(request.app.state.container)
        return {"items": items, "total": len(items)}

    @router.post("/transactions", status_code=201)
    def post_transaction(payload: TransactionCreateRequest, request: Request) -> Dict[str, Any]:
        return record_transaction(request.app.state.container, payload)

    @router.get("/transactions")
    def get_transactions(
        request: Request,
        account_id: Optional[str] = Query(default=None),
        category: Optional[str] = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> Dict[str, Any]:
        return query_transactions(request.app.state.container, account_id, category, limit, offset)

    @router.get("/ledger/trial-balance")
    def get_trial_balance(request: Request) -> Dict[str, Any]:
        return compute_trial_balance(request.app.state.container)
