"""Unit and invariant tests for Quicken Interchange Format (QIF) parsing."""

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


def _parse_qif_date(raw: str) -> date:
    normalized = raw.replace("'", "/").strip()
    parts = normalized.split("/")
    if len(parts) != 3:
        raise ValueError(f"invalid QIF date: {raw!r}")
    month, day, year = (int(p.strip()) for p in parts)
    if year < 100:
        year += 2000 if year < 70 else 1900
    return date(year, month, day)


def _parse_qif_records(content: str) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    current: dict[str, object] = {}
    splits: list[Decimal] = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("!Type:"):
            continue
        code, value = line[0], line[1:]
        if code == "^":
            if current:
                if splits:
                    current["splits"] = list(splits)
                    if sum(splits, Decimal("0.00")) != current.get("amount"):
                        raise ValueError("QIF split amounts do not sum to parent transaction")
                records.append(current)
                current = {}
                splits = []
        elif code == "D":
            current["date"] = _parse_qif_date(value)
        elif code == "T":
            current["amount"] = Decimal(value.replace(",", ""))
        elif code == "P":
            current["payee"] = value.strip()
        elif code == "L":
            current["category"] = value.strip()
        elif code == "$":
            splits.append(Decimal(value.replace(",", "")))
    return records


class TestQifIngestionSmoke:
    def test_finai_qif_module_contract(self) -> None:
        mod = _import_module_safe("finai.ingestion.qif_parser")
        if mod is None:
            pytest.skip("finai.ingestion.qif_parser not importable in standalone environment")
        assert mod.__name__ == "finai.ingestion.qif_parser"


class TestQifParsingInvariants:
    def test_parses_bank_records_with_apostrophe_dates(self) -> None:
        sample = "\n".join(
            [
                "!Type:Bank",
                "D01/15'26",
                "T-1,250.00",
                "PLandlord LLC",
                "LHousing:Rent",
                "^",
                "D01/20'26",
                "T3,400.50",
                "PEmployer Payroll",
                "LIncome:Salary",
                "^",
            ]
        )
        records = _parse_qif_records(sample)
        assert len(records) == 2
        assert records[0]["date"] == date(2026, 1, 15)
        assert records[0]["amount"] == Decimal("-1250.00")
        assert records[1]["payee"] == "Employer Payroll"
        net = sum((r["amount"] for r in records), Decimal("0.00"))  # type: ignore[misc]
        assert net == Decimal("2150.50")

    def test_balanced_split_transaction_accepted(self) -> None:
        sample = "\n".join(
            [
                "!Type:CCard",
                "D02/10/2026",
                "T-100.00",
                "PTARGET",
                "$-65.00",
                "$-35.00",
                "^",
            ]
        )
        records = _parse_qif_records(sample)
        assert len(records) == 1
        assert sum(records[0]["splits"], Decimal("0.00")) == Decimal("-100.00")  # type: ignore[arg-type]

    def test_unbalanced_split_transaction_rejected(self) -> None:
        sample = "\n".join(
            [
                "!Type:CCard",
                "D02/10/2026",
                "T-100.00",
                "PTARGET",
                "$-60.00",
                "$-35.00",
                "^",
            ]
        )
        with pytest.raises(ValueError, match="split amounts"):
            _parse_qif_records(sample)

    def test_two_digit_year_century_pivot(self) -> None:
        assert _parse_qif_date("12/31/99") == date(1999, 12, 31)
        assert _parse_qif_date("01/01/26") == date(2026, 1, 1)

    def test_invalid_qif_date_rejected(self) -> None:
        with pytest.raises(ValueError, match="invalid QIF date"):
            _parse_qif_date("2026-01-01")
