"""Schema validator for normalized transaction ingestion payloads.

Validates required fields, ISO-8601 date strings, transaction statuses,
category identifiers, merchant lengths, tag lists, and monetary precision
via ``currency_validator``.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import re
from typing import Any, Mapping, Sequence

from finai.validators import Severity, ValidationReport
from finai.validators.currency_validator import validate_currency_amount

REQUIRED_FIELDS = ("transaction_id", "account_id", "posted_date", "amount", "currency", "merchant")
ALLOWED_STATUSES = frozenset({"pending", "posted", "reconciled", "reversed", "void"})
CATEGORY_RE = re.compile(r"^[a-z][a-z0-9_/-]{1,48}$")


def _parse_iso_date(raw: Any) -> date | None:
    if isinstance(raw, date):
        return raw
    if not isinstance(raw, str):
        return None
    try:
        return date.fromisoformat(raw.strip()[:10])
    except ValueError:
        return None


def validate_transaction(payload: Mapping[str, Any]) -> ValidationReport:
    """Validate a single transaction dict against the canonical finai schema."""
    report = ValidationReport(validator="transaction_schema")

    for field_name in REQUIRED_FIELDS:
        if field_name not in payload or payload[field_name] in (None, ""):
            report.add(
                "txn_missing_field",
                f"Required field '{field_name}' is missing or empty.",
                field=field_name,
            )

    txn_id = payload.get("transaction_id")
    if isinstance(txn_id, str) and len(txn_id.strip()) > 128:
        report.add(
            "txn_id_too_long",
            "transaction_id must not exceed 128 characters.",
            field="transaction_id",
        )

    posted_raw = payload.get("posted_date")
    posted_dt = _parse_iso_date(posted_raw)
    if posted_raw not in (None, "") and posted_dt is None:
        report.add(
            "txn_invalid_date",
            f"posted_date must be valid ISO-8601 (YYYY-MM-DD), got {posted_raw!r}.",
            field="posted_date",
        )
    elif posted_dt is not None and posted_dt.year < 1970:
        report.add(
            "txn_date_too_old",
            f"posted_date {posted_dt.isoformat()} precedes Unix epoch.",
            field="posted_date",
            severity=Severity.WARNING,
        )

    if "amount" in payload and "currency" in payload and payload["amount"] not in (None, ""):
        raw_amt = payload["amount"]
        if isinstance(raw_amt, (Decimal, str, int)):
            report.merge(
                validate_currency_amount(
                    raw_amt,
                    str(payload["currency"]),
                    allow_negative=True,
                    allow_zero=False,
                    strict_scale=True,
                )
            )
        else:
            report.add(
                "txn_bad_amount_type",
                f"amount must be Decimal, str, or int, got {type(raw_amt).__name__}.",
                field="amount",
            )

    merchant = payload.get("merchant")
    if isinstance(merchant, str) and len(merchant.strip()) > 200:
        report.add(
            "txn_merchant_too_long",
            "merchant name must not exceed 200 characters.",
            field="merchant",
            severity=Severity.WARNING,
        )

    status = payload.get("status", "posted")
    if not isinstance(status, str) or status.lower().strip() not in ALLOWED_STATUSES:
        report.add(
            "txn_invalid_status",
            f"status must be one of {sorted(ALLOWED_STATUSES)}, got {status!r}.",
            field="status",
        )

    category = payload.get("category")
    if category is not None and str(category).strip() != "":
        cat = str(category).strip().lower()
        if not CATEGORY_RE.match(cat):
            report.add(
                "txn_invalid_category",
                f"Category '{category}' must be lowercase alphanumeric/underscore/slash.",
                field="category",
                severity=Severity.WARNING,
            )

    tags = payload.get("tags")
    if tags is not None:
        if not isinstance(tags, (list, tuple, set)):
            report.add("txn_invalid_tags", "tags must be a list of strings.", field="tags")
        elif any(not isinstance(t, str) or not t.strip() for t in tags):
            report.add("txn_empty_tag", "All tags must be non-empty strings.", field="tags")

    return report


def validate_transaction_batch(records: Sequence[Mapping[str, Any]]) -> ValidationReport:
    """Validate a batch of transactions and flag duplicate transaction_ids."""
    combined = ValidationReport(validator="transaction_batch_schema")
    seen_ids: set[str] = set()
    for idx, record in enumerate(records):
        sub = validate_transaction(record)
        for issue in sub.issues:
            combined.add(
                issue.code,
                f"[row {idx}] {issue.message}",
                field=issue.field,
                severity=issue.severity,
                context={**issue.context, "row": str(idx)},
            )
        txn_id = str(record.get("transaction_id", "")).strip()
        if txn_id:
            if txn_id in seen_ids:
                combined.add(
                    "txn_duplicate_id",
                    f"[row {idx}] Duplicate transaction_id '{txn_id}'.",
                    field="transaction_id",
                    context={"row": str(idx), "transaction_id": txn_id},
                )
            seen_ids.add(txn_id)
    return combined
