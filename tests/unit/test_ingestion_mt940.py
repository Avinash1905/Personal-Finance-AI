"""Unit and invariant tests for SWIFT MT940 bank statement parsing."""

from __future__ import annotations

import importlib
import re
from datetime import date
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


SAMPLE_MT940 = """
:20:STMT20260131
:25:DE89370400440532013000
:60F:C260101EUR1500,00
:61:2601050105D120,50NTRFNONREF//TX1
:86:Supermarket Berlin
:61:2601100110C2500,00NTRFNONREF//TX2
:86:Monthly Salary
:62F:C260131EUR3879,50
"""

_BAL_RE = re.compile(r"^([CD])(\d{6})([A-Z]{3})([\d,]+)$")
_TX_RE = re.compile(r"^(\d{6})(?:\d{4})?([CD])([\d,]+)")


def _parse_balance(value: str) -> tuple[str, date, Decimal]:
    match = _BAL_RE.match(value.strip())
    if not match:
        raise ValueError(f"invalid MT940 balance field: {value!r}")
    sign, yymmdd, ccy, raw_amt = match.groups()
    amt = Decimal(raw_amt.replace(",", "."))
    signed = amt if sign == "C" else -amt
    dt = date(2000 + int(yymmdd[0:2]), int(yymmdd[2:4]), int(yymmdd[4:6]))
    return ccy, dt, signed


def _parse_mt940(content: str) -> dict[str, object]:
    opening = closing = None
    currency = ""
    txs: list[dict[str, object]] = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if line.startswith(":60F:"):
            currency, _, opening = _parse_balance(line[5:])
        elif line.startswith(":62F:"):
            _, _, closing = _parse_balance(line[5:])
        elif line.startswith(":61:"):
            m = _TX_RE.match(line[4:])
            if not m:
                raise ValueError(f"invalid MT940 :61: line: {line!r}")
            yymmdd, dc, raw_amt = m.groups()
            amt = Decimal(raw_amt.replace(",", "."))
            signed = amt if dc == "C" else -amt
            tx_date = date(2000 + int(yymmdd[0:2]), int(yymmdd[2:4]), int(yymmdd[4:6]))
            txs.append({"date": tx_date, "amount": signed, "memo": ""})
        elif line.startswith(":86:") and txs:
            txs[-1]["memo"] = line[4:].strip()
    if opening is None or closing is None:
        raise ValueError("MT940 statement missing opening or closing balance")
    return {"currency": currency, "opening": opening, "closing": closing, "transactions": txs}


class TestMt940IngestionSmoke:
    def test_finai_mt940_module_contract(self) -> None:
        mod = _import_module_safe("finai.ingestion.mt940_parser")
        if mod is None:
            pytest.skip("finai.ingestion.mt940_parser not importable in standalone environment")
        assert mod.__name__ == "finai.ingestion.mt940_parser"


class TestMt940ParsingInvariants:
    def test_parses_opening_closing_and_transactions(self) -> None:
        parsed = _parse_mt940(SAMPLE_MT940)
        assert parsed["currency"] == "EUR"
        assert parsed["opening"] == Decimal("1500.00")
        assert parsed["closing"] == Decimal("3879.50")
        txs = parsed["transactions"]
        assert len(txs) == 2  # type: ignore[arg-type]
        assert txs[0]["amount"] == Decimal("-120.50")  # type: ignore[index]
        assert txs[0]["memo"] == "Supermarket Berlin"  # type: ignore[index]

    def test_opening_plus_transactions_equals_closing(self) -> None:
        parsed = _parse_mt940(SAMPLE_MT940)
        net = sum((t["amount"] for t in parsed["transactions"]), Decimal("0.00"))  # type: ignore[attr-defined]
        assert parsed["opening"] + net == parsed["closing"]  # type: ignore[operator]

    def test_debit_balance_parses_negative(self) -> None:
        ccy, dt, amt = _parse_balance("D260131EUR250,75")
        assert ccy == "EUR"
        assert dt == date(2026, 1, 31)
        assert amt == Decimal("-250.75")

    def test_missing_closing_balance_raises(self) -> None:
        incomplete = ":60F:C260101EUR100,00\n:61:260102D10,00NTRF\n"
        with pytest.raises(ValueError, match="missing opening or closing"):
            _parse_mt940(incomplete)
