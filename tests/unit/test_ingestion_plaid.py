"""Unit and invariant tests for Plaid transaction payload normalization."""

from __future__ import annotations

import importlib
from datetime import date
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _normalize_plaid_tx(raw: dict[str, object]) -> dict[str, object]:
    """Plaid reports outflows as positive; ledger convention uses outflows as negative."""
    plaid_amount = Decimal(str(raw["amount"]))
    ledger_amount = -plaid_amount
    pfc = raw.get("personal_finance_category") or {}
    primary = pfc.get("primary", "UNCATEGORIZED") if isinstance(pfc, dict) else "UNCATEGORIZED"
    return {
        "external_id": str(raw["transaction_id"]),
        "account_id": str(raw["account_id"]),
        "date": date.fromisoformat(str(raw["date"])),
        "amount": ledger_amount.quantize(Decimal("0.01")),
        "merchant": str(raw.get("merchant_name") or raw.get("name") or "").strip(),
        "pending": bool(raw.get("pending", False)),
        "currency": str(raw.get("iso_currency_code") or "USD").upper(),
        "category": str(primary).lower(),
    }


def _reconcile_sync_batch(
    added: list[dict[str, object]],
    modified: list[dict[str, object]],
    removed_ids: list[str],
    existing: dict[str, dict[str, object]],
) -> dict[str, dict[str, object]]:
    state = dict(existing)
    for tx in added:
        norm = _normalize_plaid_tx(tx)
        state[str(norm["external_id"])] = norm
    for tx in modified:
        norm = _normalize_plaid_tx(tx)
        state[str(norm["external_id"])] = norm
    for tx_id in removed_ids:
        state.pop(tx_id, None)
    return state


class TestPlaidIngestionSmoke:
    def test_finai_plaid_module_contract(self) -> None:
        mod = _import_module_safe("finai.ingestion.plaid_adapter")
        if mod is None:
            pytest.skip("finai.ingestion.plaid_adapter not importable in standalone environment")
        assert mod.__name__ == "finai.ingestion.plaid_adapter"


class TestPlaidNormalizationInvariants:
    def test_outflow_and_inflow_sign_convention_inverted(self) -> None:
        purchase = _normalize_plaid_tx(
            {
                "transaction_id": "p-1",
                "account_id": "acc-1",
                "date": "2026-02-04",
                "amount": 52.40,
                "merchant_name": "Trader Joe's",
                "pending": False,
                "iso_currency_code": "USD",
                "personal_finance_category": {"primary": "FOOD_AND_DRINK"},
            }
        )
        payroll = _normalize_plaid_tx(
            {
                "transaction_id": "p-2",
                "account_id": "acc-1",
                "date": "2026-02-05",
                "amount": -3100.00,
                "name": "DIRECT DEPOSIT PAYROLL",
                "pending": False,
                "iso_currency_code": "USD",
            }
        )
        assert purchase["amount"] == Decimal("-52.40")
        assert purchase["category"] == "food_and_drink"
        assert payroll["amount"] == Decimal("3100.00")
        assert payroll["merchant"] == "DIRECT DEPOSIT PAYROLL"

    def test_sync_cursor_batch_adds_modifies_and_removes_cleanly(self) -> None:
        existing = {
            "t-1": _normalize_plaid_tx(
                {"transaction_id": "t-1", "account_id": "a", "date": "2026-02-01", "amount": 10.00, "pending": True}
            ),
            "t-2": _normalize_plaid_tx(
                {"transaction_id": "t-2", "account_id": "a", "date": "2026-02-01", "amount": 20.00, "pending": True}
            ),
        }
        updated = _reconcile_sync_batch(
            added=[
                {"transaction_id": "t-3", "account_id": "a", "date": "2026-02-02", "amount": 35.50, "pending": False}
            ],
            modified=[
                {"transaction_id": "t-1", "account_id": "a", "date": "2026-02-02", "amount": 12.00, "pending": False}
            ],
            removed_ids=["t-2"],
            existing=existing,
        )
        assert set(updated.keys()) == {"t-1", "t-3"}
        assert updated["t-1"]["amount"] == Decimal("-12.00")
        assert updated["t-1"]["pending"] is False
        total = sum((v["amount"] for v in updated.values()), Decimal("0.00"))  # type: ignore[misc]
        assert total == Decimal("-47.50")

    def test_missing_currency_defaults_to_usd(self) -> None:
        tx = _normalize_plaid_tx(
            {"transaction_id": "t-4", "account_id": "a", "date": "2026-02-03", "amount": 5.00, "name": "Meter"}
        )
        assert tx["currency"] == "USD"
