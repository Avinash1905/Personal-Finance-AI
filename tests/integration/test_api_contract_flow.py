"""Integration tests verifying API payload contracts and error envelopes.

Validates JSON serialization of Decimal currency strings, ISO-8601 timestamps,
idempotency keys, pagination cursors, and consistent HTTP-style error shapes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import re
import unittest
from typing import Any

ISO_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
DECIMAL_STR_RE = re.compile(r"^-?\d+\.\d{2}$")


@dataclass(frozen=True)
class ApiResponse:
    """Normalized representation of an internal service endpoint response."""

    status: int
    body: dict[str, Any]
    headers: dict[str, str]


def make_error(status: int, code: str, message: str, request_id: str) -> ApiResponse:
    """Build a standard RFC-inspired error envelope."""
    return ApiResponse(
        status=status,
        body={
            "error": {
                "code": code,
                "message": message,
                "request_id": request_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        },
        headers={"Content-Type": "application/json", "X-Request-Id": request_id},
    )


def handle_create_transaction(
    payload: dict[str, Any],
    request_id: str,
    seen_keys: dict[str, ApiResponse],
) -> ApiResponse:
    """Reference contract handler for POST /v1/transactions."""
    idem_key = str(payload.get("idempotency_key", "")).strip()
    if idem_key and idem_key in seen_keys:
        cached = seen_keys[idem_key]
        return ApiResponse(cached.status, cached.body, {**cached.headers, "X-Idempotent-Replay": "true"})

    for required in ("account_id", "amount", "currency", "merchant"):
        if not payload.get(required):
            return make_error(400, "missing_field", f"Missing required field: {required}", request_id)

    currency = str(payload["currency"])
    if not ISO_CURRENCY_RE.match(currency):
        return make_error(422, "invalid_currency", f"Invalid ISO-4217 currency: {currency}", request_id)

    raw_amount = str(payload["amount"])
    if not DECIMAL_STR_RE.match(raw_amount):
        return make_error(422, "invalid_amount_format", "Amount must be a decimal string with 2 places", request_id)

    try:
        amount = Decimal(raw_amount)
    except InvalidOperation:
        return make_error(422, "invalid_amount", "Amount could not be parsed", request_id)

    if amount == Decimal("0.00"):
        return make_error(422, "zero_amount", "Transaction amount must be non-zero", request_id)

    response = ApiResponse(
        status=201,
        body={
            "id": f"txn_{abs(hash((idem_key, raw_amount, payload['merchant']))) % 10**8:08d}",
            "account_id": str(payload["account_id"]),
            "amount": f"{amount:.2f}",
            "currency": currency,
            "merchant": str(payload["merchant"]),
            "category": str(payload.get("category", "uncategorized")),
            "status": "posted",
        },
        headers={"Content-Type": "application/json", "X-Request-Id": request_id},
    )
    if idem_key:
        seen_keys[idem_key] = response
    return response


def paginate_items(items: list[dict[str, Any]], limit: int = 2, cursor: int = 0) -> dict[str, Any]:
    """Return a cursor-paginated response envelope."""
    if limit <= 0 or limit > 100:
        raise ValueError("limit must be between 1 and 100")
    window = items[cursor : cursor + limit]
    next_cursor = str(cursor + limit) if (cursor + limit) < len(items) else None
    return {"data": window, "page": {"limit": limit, "count": len(window), "next_cursor": next_cursor}}


class TestApiContractFlow(unittest.TestCase):
    """Contract tests covering response schemas, idempotency, and paging."""

    def setUp(self) -> None:
        self.idempotency_store: dict[str, ApiResponse] = {}

    def test_valid_transaction_returns_201_with_exact_string_amount(self) -> None:
        resp = handle_create_transaction(
            {
                "idempotency_key": "req-001",
                "account_id": "chk_primary",
                "amount": "-84.50",
                "currency": "USD",
                "merchant": "Fresh Market",
            },
            "rid-100",
            self.idempotency_store,
        )
        self.assertEqual(resp.status, 201)
        self.assertEqual(resp.body["amount"], "-84.50")
        self.assertIsInstance(resp.body["amount"], str)
        self.assertEqual(resp.headers["X-Request-Id"], "rid-100")

    def test_idempotency_replay_returns_identical_transaction(self) -> None:
        payload = {
            "idempotency_key": "dup-77",
            "account_id": "chk_primary",
            "amount": "-19.99",
            "currency": "USD",
            "merchant": "Cloud Storage",
        }
        first = handle_create_transaction(payload, "rid-1", self.idempotency_store)
        second = handle_create_transaction(payload, "rid-2", self.idempotency_store)
        self.assertEqual(first.body["id"], second.body["id"])
        self.assertEqual(second.headers.get("X-Idempotent-Replay"), "true")

    def test_rejects_float_style_or_missing_decimals(self) -> None:
        resp = handle_create_transaction(
            {"account_id": "chk_1", "amount": "-20", "currency": "USD", "merchant": "Cafe"},
            "rid-3",
            self.idempotency_store,
        )
        self.assertEqual(resp.status, 422)
        self.assertEqual(resp.body["error"]["code"], "invalid_amount_format")

    def test_rejects_invalid_currency_code(self) -> None:
        resp = handle_create_transaction(
            {"account_id": "chk_1", "amount": "-20.00", "currency": "usd$", "merchant": "Cafe"},
            "rid-4",
            self.idempotency_store,
        )
        self.assertEqual(resp.status, 422)
        self.assertEqual(resp.body["error"]["code"], "invalid_currency")

    def test_cursor_pagination_walks_entire_collection(self) -> None:
        records = [{"id": f"t_{i}"} for i in range(5)]
        seen: list[str] = []
        cursor = 0
        while True:
            page = paginate_items(records, limit=2, cursor=cursor)
            seen.extend(item["id"] for item in page["data"])
            if page["page"]["next_cursor"] is None:
                break
            cursor = int(page["page"]["next_cursor"])
        self.assertEqual(seen, ["t_0", "t_1", "t_2", "t_3", "t_4"])


if __name__ == "__main__":
    unittest.main()
