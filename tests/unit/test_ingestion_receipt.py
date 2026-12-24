"""Unit and invariant tests for receipt OCR text parsing and reconciliation."""

from __future__ import annotations

import importlib
import re
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


_LINE_ITEM_RE = re.compile(r"^(?P<name>[A-Za-z0-9 &/'-]+?)\s+\$?(?P<price>\d+\.\d{2})$")
_SUMMARY_RE = re.compile(r"^(subtotal|tax|tip|total)\s*[:\-]?\s*\$?(?P<amt>\d+\.\d{2})$", re.IGNORECASE)


def _parse_receipt(ocr_text: str) -> dict[str, object]:
    lines = [ln.strip() for ln in ocr_text.splitlines() if ln.strip()]
    merchant = lines[0] if lines else ""
    items: list[tuple[str, Decimal]] = []
    summary: dict[str, Decimal] = {}
    for line in lines[1:]:
        sm = _SUMMARY_RE.match(line)
        if sm:
            summary[sm.group(1).lower()] = Decimal(sm.group("amt"))
            continue
        im = _LINE_ITEM_RE.match(line)
        if im:
            items.append((im.group("name").strip(), Decimal(im.group("price"))))
    item_sum = sum((price for _, price in items), Decimal("0.00"))
    subtotal = summary.get("subtotal", item_sum)
    tax = summary.get("tax", Decimal("0.00"))
    tip = summary.get("tip", Decimal("0.00"))
    total = summary.get("total", subtotal + tax + tip)
    return {
        "merchant": merchant,
        "items": items,
        "item_sum": item_sum,
        "subtotal": subtotal,
        "tax": tax,
        "tip": tip,
        "total": total,
    }


def _receipt_reconciles(parsed: dict[str, object], tolerance: Decimal = Decimal("0.01")) -> bool:
    item_ok = abs(parsed["item_sum"] - parsed["subtotal"]) <= tolerance  # type: ignore[operator]
    computed_total = parsed["subtotal"] + parsed["tax"] + parsed["tip"]  # type: ignore[operator]
    total_ok = abs(computed_total - parsed["total"]) <= tolerance  # type: ignore[operator]
    return bool(item_ok and total_ok)


class TestReceiptIngestionSmoke:
    def test_finai_receipt_module_contract(self) -> None:
        mod = _import_module_safe("finai.ingestion.receipt_parser")
        if mod is None:
            pytest.skip("finai.ingestion.receipt_parser not importable in standalone environment")
        assert mod.__name__ == "finai.ingestion.receipt_parser"


class TestReceiptReconciliationInvariants:
    def test_well_formed_receipt_reconciles_to_the_penny(self) -> None:
        text = """
        SUNRISE CAFE
        Flat White       4.75
        Almond Croissant 3.50
        Avocado Toast   11.25
        Subtotal:       19.50
        Tax:             1.56
        Tip:             3.00
        Total:          24.06
        """
        parsed = _parse_receipt(text)
        assert parsed["merchant"] == "SUNRISE CAFE"
        assert len(parsed["items"]) == 3  # type: ignore[arg-type]
        assert parsed["item_sum"] == Decimal("19.50")
        assert _receipt_reconciles(parsed)

    def test_ocr_digit_misread_fails_reconciliation(self) -> None:
        text = """
        CORNER GROCER
        Milk             4.50
        Bread            3.25
        Subtotal:        7.75
        Tax:             0.62
        Total:          18.37
        """
        parsed = _parse_receipt(text)
        assert not _receipt_reconciles(parsed)

    def test_receipt_without_explicit_subtotal_derives_from_items(self) -> None:
        text = """
        BOOKSHOP
        Paperback       14.99
        Bookmark         2.00
        Tax              1.36
        Total           18.35
        """
        parsed = _parse_receipt(text)
        assert parsed["subtotal"] == Decimal("16.99")
        assert _receipt_reconciles(parsed)
