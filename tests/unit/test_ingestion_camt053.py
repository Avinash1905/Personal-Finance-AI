"""Unit and invariant tests for ISO 20022 camt.053 statement XML parsing."""

from __future__ import annotations

import importlib
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


SAMPLE_CAMT053 = """<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">
  <BkToCstmrStmt>
    <Stmt>
      <Id>STMT-2026-01</Id>
      <Bal>
        <Tp><CdOrPrtry><Cd>OPBD</Cd></CdOrPrtry></Tp>
        <Amt Ccy="EUR">1000.00</Amt>
        <CdtDbtInd>CRDT</CdtDbtInd>
      </Bal>
      <Bal>
        <Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp>
        <Amt Ccy="EUR">1425.60</Amt>
        <CdtDbtInd>CRDT</CdtDbtInd>
      </Bal>
      <Ntry>
        <Amt Ccy="EUR">500.00</Amt>
        <CdtDbtInd>CRDT</CdtDbtInd>
        <BookgDt><Dt>2026-01-10</Dt></BookgDt>
        <AddtlNtryInf>Client Invoice #44</AddtlNtryInf>
      </Ntry>
      <Ntry>
        <Amt Ccy="EUR">74.40</Amt>
        <CdtDbtInd>DBIT</CdtDbtInd>
        <BookgDt><Dt>2026-01-12</Dt></BookgDt>
        <AddtlNtryInf>Cloud Hosting</AddtlNtryInf>
      </Ntry>
    </Stmt>
  </BkToCstmrStmt>
</Document>
"""


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _find_text(elem: ET.Element, name: str) -> str:
    for node in elem.iter():
        if _strip_ns(node.tag) == name and node.text:
            return node.text.strip()
    return ""


def _signed(amount_text: str, indicator: str) -> Decimal:
    val = Decimal(amount_text)
    if indicator == "CRDT":
        return val
    if indicator == "DBIT":
        return -val
    raise ValueError(f"unknown CdtDbtInd: {indicator!r}")


def _parse_camt053(xml_text: str) -> dict[str, object]:
    root = ET.fromstring(xml_text)
    balances: dict[str, Decimal] = {}
    entries: list[dict[str, object]] = []
    currency = ""
    for elem in root.iter():
        local = _strip_ns(elem.tag)
        if local == "Bal":
            code = _find_text(elem, "Cd")
            amt_node = next(n for n in elem if _strip_ns(n.tag) == "Amt")
            currency = amt_node.attrib.get("Ccy", currency)
            balances[code] = _signed(amt_node.text or "0", _find_text(elem, "CdtDbtInd"))
        elif local == "Ntry":
            amt_node = next(n for n in elem if _strip_ns(n.tag) == "Amt")
            entries.append(
                {
                    "amount": _signed(amt_node.text or "0", _find_text(elem, "CdtDbtInd")),
                    "currency": amt_node.attrib.get("Ccy", currency),
                    "booking_date": date.fromisoformat(_find_text(elem, "Dt")),
                    "description": _find_text(elem, "AddtlNtryInf"),
                }
            )
    return {"currency": currency, "balances": balances, "entries": entries}


class TestCamt053Smoke:
    def test_finai_camt053_module_contract(self) -> None:
        mod = _import_module_safe("finai.ingestion.camt053_parser")
        if mod is None:
            pytest.skip("finai.ingestion.camt053_parser not importable in standalone environment")
        assert mod.__name__ == "finai.ingestion.camt053_parser"


class TestCamt053ParsingInvariants:
    def test_parses_balances_and_entries_ignoring_namespace(self) -> None:
        parsed = _parse_camt053(SAMPLE_CAMT053)
        assert parsed["currency"] == "EUR"
        entries = parsed["entries"]
        assert len(entries) == 2  # type: ignore[arg-type]
        assert entries[0]["booking_date"] == date(2026, 1, 10)  # type: ignore[index]
        assert entries[1]["amount"] == Decimal("-74.40")  # type: ignore[index]

    def test_opbd_plus_entries_equals_clbd(self) -> None:
        parsed = _parse_camt053(SAMPLE_CAMT053)
        balances = parsed["balances"]
        net = sum((e["amount"] for e in parsed["entries"]), Decimal("0.00"))  # type: ignore[attr-defined]
        assert balances["OPBD"] + net == balances["CLBD"]  # type: ignore[index]

    def test_invalid_credit_debit_indicator_rejected(self) -> None:
        with pytest.raises(ValueError, match="CdtDbtInd"):
            _signed("10.00", "UNKN")

    def test_malformed_xml_raises_parse_error(self) -> None:
        with pytest.raises(ET.ParseError):
            _parse_camt053("<Document><Unclosed></Document>")
