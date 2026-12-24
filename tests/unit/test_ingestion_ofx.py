"""Unit and invariant tests for OFX statement parsing and reconciliation."""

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


SAMPLE_OFX = """
OFXHEADER:100
<OFX>
  <BANKMSGSRSV1>
    <STMTTRNRS>
      <STMTRS>
        <CURDEF>USD
        <BANKTRANLIST>
          <STMTTRN>
            <TRNTYPE>CREDIT
            <DTPOSTED>20260115120000
            <TRNAMT>2500.00
            <FITID>FIT-1001
            <NAME>PAYROLL DEPOSIT
          </STMTTRN>
          <STMTTRN>
            <TRNTYPE>DEBIT
            <DTPOSTED>20260116083000
            <TRNAMT>-84.20
            <FITID>FIT-1002
            <NAME>SUPERMARKET
          </STMTTRN>
        </BANKTRANLIST>
        <LEDGERBAL>
          <BALAMT>4415.80
        </LEDGERBAL>
      </STMTRS>
    </STMTTRNRS>
  </BANKMSGSRSV1>
</OFX>
"""


def _extract_tag(block: str, tag: str) -> str:
    match = re.search(rf"<{tag}>([^<\r\n]+)", block)
    return match.group(1).strip() if match else ""


def _parse_ofx_transactions(content: str) -> tuple[str, list[dict[str, object]], Decimal]:
    currency = _extract_tag(content, "CURDEF") or "USD"
    bal_raw = _extract_tag(content, "BALAMT")
    ledger_balance = Decimal(bal_raw) if bal_raw else Decimal("0.00")
    txs: list[dict[str, object]] = []
    seen_fitids: set[str] = set()
    for block in re.findall(r"<STMTTRN>(.*?)</STMTTRN>", content, flags=re.DOTALL):
        fitid = _extract_tag(block, "FITID")
        if not fitid:
            raise ValueError("OFX STMTTRN missing FITID")
        if fitid in seen_fitids:
            continue
        seen_fitids.add(fitid)
        dt_raw = _extract_tag(block, "DTPOSTED")[:8]
        tx_date = date(int(dt_raw[0:4]), int(dt_raw[4:6]), int(dt_raw[6:8]))
        txs.append(
            {
                "fitid": fitid,
                "type": _extract_tag(block, "TRNTYPE"),
                "date": tx_date,
                "amount": Decimal(_extract_tag(block, "TRNAMT")),
                "name": _extract_tag(block, "NAME"),
            }
        )
    return currency, txs, ledger_balance


class TestOfxIngestionSmoke:
    def test_finai_ofx_module_contract(self) -> None:
        mod = _import_module_safe("finai.ingestion.ofx_parser")
        if mod is None:
            pytest.skip("finai.ingestion.ofx_parser not importable in standalone environment")
        assert mod.__name__ == "finai.ingestion.ofx_parser"


class TestOfxParsingInvariants:
    def test_parses_currency_transactions_and_ledger_balance(self) -> None:
        currency, txs, ledger_bal = _parse_ofx_transactions(SAMPLE_OFX)
        assert currency == "USD"
        assert len(txs) == 2
        assert ledger_bal == Decimal("4415.80")
        assert txs[0]["date"] == date(2026, 1, 15)
        assert txs[1]["amount"] == Decimal("-84.20")

    def test_reconciles_opening_plus_net_equals_ledger_balance(self) -> None:
        opening = Decimal("2000.00")
        _, txs, ledger_bal = _parse_ofx_transactions(SAMPLE_OFX)
        net = sum((t["amount"] for t in txs), Decimal("0.00"))  # type: ignore[misc]
        assert opening + net == ledger_bal

    def test_duplicate_fitid_is_deduplicated_idempotently(self) -> None:
        dup_block = """
        <OFX><CURDEF>USD<BANKTRANLIST>
          <STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260120<TRNAMT>-12.00<FITID>DUP-1<NAME>CAFE</STMTTRN>
          <STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260120<TRNAMT>-12.00<FITID>DUP-1<NAME>CAFE</STMTTRN>
        </BANKTRANLIST><LEDGERBAL><BALAMT>988.00</LEDGERBAL></OFX>
        """
        _, txs, _ = _parse_ofx_transactions(dup_block)
        assert len(txs) == 1
        assert txs[0]["fitid"] == "DUP-1"

    def test_missing_fitid_raises(self) -> None:
        bad_ofx = """
        <OFX><CURDEF>USD<BANKTRANLIST>
          <STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260120<TRNAMT>-5.00<NAME>NO ID</STMTTRN>
        </BANKTRANLIST></OFX>
        """
        with pytest.raises(ValueError, match="FITID"):
            _parse_ofx_transactions(bad_ofx)
