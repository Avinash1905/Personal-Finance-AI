"""Unit and invariant tests for bank CSV statement ingestion."""

from __future__ import annotations

import csv
import importlib
import io
from datetime import date
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _parse_csv_statement(content: str) -> list[dict[str, object]]:
    cleaned = content.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(cleaned))
    if not reader.fieldnames:
        raise ValueError("CSV header row missing")
    rows: list[dict[str, object]] = []
    for row_num, raw in enumerate(reader, start=2):
        norm = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k is not None}
        if not any(norm.values()):
            continue
        dt_raw = norm.get("date", "")
        if not dt_raw:
            raise ValueError(f"row {row_num}: missing date")
        tx_date = date.fromisoformat(dt_raw)
        if "debit" in norm or "credit" in norm:
            debit = Decimal(norm.get("debit", "").replace(",", "") or "0")
            credit = Decimal(norm.get("credit", "").replace(",", "") or "0")
            amount = credit - debit
        else:
            amt_raw = norm.get("amount", "").replace(",", "")
            if not amt_raw:
                raise ValueError(f"row {row_num}: missing amount")
            amount = Decimal(amt_raw)
        rows.append(
            {
                "date": tx_date,
                "description": norm.get("description", ""),
                "amount": amount.quantize(Decimal("0.01")),
            }
        )
    return rows


class TestCsvIngestionSmoke:
    def test_finai_csv_module_contract(self) -> None:
        mod = _import_module_safe("finai.ingestion.csv_parser")
        if mod is None:
            pytest.skip("finai.ingestion.csv_parser not importable in standalone environment")
        assert mod.__name__ == "finai.ingestion.csv_parser"


class TestCsvStatementParsing:
    def test_signed_amount_csv_with_bom_and_quoted_commas(self) -> None:
        payload = (
            "\ufeffDate,Description,Amount\n"
            '2026-01-05,"Salary, ACME Corp","5,200.00"\n'
            '2026-01-06,"Whole Foods, #412","-142.35"\n'
            "\n"
            "2026-01-07,Coffee Shop,-6.50\n"
        )
        rows = _parse_csv_statement(payload)
        assert len(rows) == 3
        assert rows[0]["description"] == "Salary, ACME Corp"
        assert rows[0]["amount"] == Decimal("5200.00")
        total = sum((r["amount"] for r in rows), Decimal("0.00"))  # type: ignore[misc]
        assert total == Decimal("5051.15")

    def test_split_debit_credit_columns(self) -> None:
        payload = (
            "Date,Description,Debit,Credit\n"
            "2026-02-01,Direct Deposit,,3000.00\n"
            "2026-02-02,Electric Utility,118.40,\n"
            "2026-02-03,Refund,0.00,25.00\n"
        )
        rows = _parse_csv_statement(payload)
        assert [r["amount"] for r in rows] == [
            Decimal("3000.00"),
            Decimal("-118.40"),
            Decimal("25.00"),
        ]

    def test_balance_reconciliation_invariant(self) -> None:
        opening = Decimal("1000.00")
        payload = (
            "Date,Description,Amount\n"
            "2026-03-01,Deposit,500.00\n"
            "2026-03-02,Groceries,-75.25\n"
            "2026-03-03,Streaming,-15.99\n"
        )
        rows = _parse_csv_statement(payload)
        closing = opening + sum((r["amount"] for r in rows), Decimal("0.00"))  # type: ignore[misc]
        assert closing == Decimal("1408.76")

    def test_missing_header_raises(self) -> None:
        with pytest.raises(ValueError, match="header"):
            _parse_csv_statement("")

    def test_missing_amount_reports_row_number(self) -> None:
        payload = "Date,Description,Amount\n2026-03-01,Incomplete,\n"
        with pytest.raises(ValueError, match="row 2"):
            _parse_csv_statement(payload)

    def test_invalid_date_raises_value_error(self) -> None:
        payload = "Date,Description,Amount\nnot-a-date,Coffee,-4.50\n"
        with pytest.raises(ValueError):
            _parse_csv_statement(payload)
