"""Open Financial Exchange (OFX 2.2 XML) bank statement exporter.

Generates standards-compliant XML bank statements importable by GnuCash,
Quicken, Monarch, and accounting tools using ``xml.etree.ElementTree``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Sequence
import xml.etree.ElementTree as ET

from finai.exporters import ExportArtifact

CENT = Decimal("0.01")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _ofx_date(value: date) -> str:
    return f"{value.strftime('%Y%m%d')}120000[0:UTC]"


@dataclass(frozen=True)
class OfxTransaction:
    """Normalized transaction serialized into an OFX ``<STMTTRN>`` block."""

    fit_id: str
    posted_date: date
    amount: Decimal
    payee: str
    memo: str = ""
    trn_type: str | None = None

    @property
    def resolved_type(self) -> str:
        if self.trn_type:
            return self.trn_type.upper()
        return "CREDIT" if self.amount >= Decimal("0") else "DEBIT"


def _sub(parent: ET.Element, tag: str, text: str) -> ET.Element:
    el = ET.SubElement(parent, tag)
    el.text = text
    return el


def export_ofx_statement(
    *,
    bank_id: str,
    account_id: str,
    account_type: str = "CHECKING",
    currency: str = "USD",
    start_date: date,
    end_date: date,
    ledger_balance: Decimal,
    transactions: Sequence[OfxTransaction],
    filename_hint: str = "statement.ofx",
) -> ExportArtifact:
    """Build an OFX 2.2 XML bank statement artifact."""
    now_stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S[0:UTC]")
    ofx = ET.Element("OFX")

    signon_msg = ET.SubElement(ofx, "SIGNONMSGSRSV1")
    sonrs = ET.SubElement(signon_msg, "SONRS")
    status = ET.SubElement(sonrs, "STATUS")
    _sub(status, "CODE", "0")
    _sub(status, "SEVERITY", "INFO")
    _sub(sonrs, "DTSERVER", now_stamp)
    _sub(sonrs, "LANGUAGE", "ENG")

    bank_msg = ET.SubElement(ofx, "BANKMSGSRSV1")
    trnrs = ET.SubElement(bank_msg, "STMTTRNRS")
    _sub(trnrs, "TRNUID", f"finai-{end_date.strftime('%Y%m%d')}")
    t_status = ET.SubElement(trnrs, "STATUS")
    _sub(t_status, "CODE", "0")
    _sub(t_status, "SEVERITY", "INFO")

    stmtrs = ET.SubElement(trnrs, "STMTRS")
    _sub(stmtrs, "CURDEF", currency.upper())

    acct_from = ET.SubElement(stmtrs, "BANKACCTFROM")
    _sub(acct_from, "BANKID", bank_id)
    _sub(acct_from, "ACCTID", account_id)
    _sub(acct_from, "ACCTTYPE", account_type.upper())

    tran_list = ET.SubElement(stmtrs, "BANKTRANLIST")
    _sub(tran_list, "DTSTART", _ofx_date(start_date))
    _sub(tran_list, "DTEND", _ofx_date(end_date))

    for txn in sorted(transactions, key=lambda t: (t.posted_date, t.fit_id)):
        node = ET.SubElement(tran_list, "STMTTRN")
        _sub(node, "TRNTYPE", txn.resolved_type)
        _sub(node, "DTPOSTED", _ofx_date(txn.posted_date))
        _sub(node, "TRNAMT", f"{_q2(txn.amount):.2f}")
        _sub(node, "FITID", txn.fit_id)
        _sub(node, "NAME", txn.payee[:32])
        if txn.memo:
            _sub(node, "MEMO", txn.memo[:255])

    bal = ET.SubElement(stmtrs, "LEDGERBAL")
    _sub(bal, "BALAMT", f"{_q2(ledger_balance):.2f}")
    _sub(bal, "DTASOF", _ofx_date(end_date))

    ET.indent(ofx, space="  ")
    xml_body = ET.tostring(ofx, encoding="unicode")
    header = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<?OFX OFXHEADER="200" VERSION="220" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>\n'
    )
    content = header + xml_body + "\n"

    return ExportArtifact(
        format_name="ofx",
        content=content,
        record_count=len(transactions),
        filename_hint=filename_hint,
        media_type="application/x-ofx; charset=utf-8",
    )
