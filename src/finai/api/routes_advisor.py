"""AI financial advisor API routes with PII masking and audit chaining."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import re
from typing import Any, Dict, List, Tuple
import uuid

from finai.api.app import ServiceContainer
from finai.api.routes_budgets import evaluate_budgets
from finai.api.routes_ledger import compute_trial_balance
from finai.api.routes_portfolio import summarize_portfolio
from finai.api.schemas import AdvisorQueryRequest, dump_model

try:  # pragma: no cover - optional dependency
    from fastapi import APIRouter, Request

    router = APIRouter(prefix="/advisor", tags=["advisor"])
except ImportError:  # pragma: no cover - optional dependency
    APIRouter = None  # type: ignore[assignment]
    Request = Any  # type: ignore[assignment]
    router = None

_PII_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("CARD", re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")),
    ("ACCOUNT_NUM", re.compile(r"\b\d{9,17}\b")),
)


def mask_pii(text: str) -> Tuple[str, int]:
    """Redact common PII patterns before sending prompts to a model backend."""
    count = 0
    redacted = text
    for label, pattern in _PII_PATTERNS:
        redacted, hits = pattern.subn(f"[REDACTED_{label}]", redacted)
        count += hits
    return redacted, count


def compute_audit_hash(prev_hash: str, payload: Dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 link in the advisor audit trail."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{prev_hash}:{canonical}".encode("utf-8")).hexdigest()


def answer_advisor_query(
    container: ServiceContainer,
    request_payload: AdvisorQueryRequest,
    prev_audit_hash: str = "GENESIS",
) -> Dict[str, Any]:
    """Produce a grounded, guardrail-checked advisor response."""
    data = dump_model(request_payload)
    masked_q, masked_count = mask_pii(data["question"])
    lower_q = masked_q.lower()

    warnings: List[str] = [
        "Informational analysis only; not licensed investment, tax, or legal advice."
    ]
    citations: List[Dict[str, Any]] = []
    parts: List[str] = []

    trial = compute_trial_balance(container)
    parts.append(
        f"Current net cash balance across {trial['account_count']} account(s) is "
        f"${trial['total_balance']:,.2f} with net cashflow of ${trial['net_cashflow']:,.2f}."
    )
    citations.append({"source": "ledger.trial_balance", "snippet": str(trial), "confidence": 1.0})

    if data.get("include_budget", True):
        budget = evaluate_budgets(container)
        over_budget = [e["category"] for e in budget["envelopes"] if e["status"] == "exceeded"]
        if over_budget:
            parts.append(f"Over-budget categories this month: {', '.join(over_budget)}.")
            warnings.append(f"Exceeded envelopes detected: {', '.join(over_budget)}.")
        else:
            parts.append(
                f"Budget utilization is ${budget['total_spent']:,.2f} of ${budget['total_limit']:,.2f}."
            )
        citations.append({"source": "budgets.status", "snippet": budget["month"], "confidence": 0.95})

    if data.get("include_portfolio", True) or "portfolio" in lower_q or "invest" in lower_q:
        port = summarize_portfolio(container)
        parts.append(
            f"Portfolio value is ${port['total_value']:,.2f} "
            f"(unrealized P&L ${port['unrealized_gain']:,.2f}, {port['return_pct']:.2f}%)."
        )
        citations.append({"source": "portfolio.summary", "snippet": f"{len(port['holdings'])} holdings", "confidence": 0.98})

    if any(term in lower_q for term in ("guaranteed return", "insider", "all-in")):
        warnings.append("Guardrail triggered: avoid concentrated or speculative guarantees.")

    session_id = data.get("session_id") or f"sess_{uuid.uuid4().hex[:10]}"
    audit_payload = {
        "session_id": session_id,
        "masked_question": masked_q,
        "masked_entities": masked_count,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    audit_hash = compute_audit_hash(prev_audit_hash, audit_payload)

    return {
        "session_id": session_id,
        "answer": " ".join(parts),
        "warnings": warnings,
        "citations": citations,
        "masked_entities": masked_count,
        "audit_hash": audit_hash,
    }


if router is not None:  # pragma: no cover - optional FastAPI wiring

    @router.post("/query")
    def post_query(payload: AdvisorQueryRequest, request: Request) -> Dict[str, Any]:
        prev_hash = getattr(request.app.state, "last_audit_hash", "GENESIS")
        result = answer_advisor_query(request.app.state.container, payload, prev_audit_hash=prev_hash)
        request.app.state.last_audit_hash = result["audit_hash"]
        return result
