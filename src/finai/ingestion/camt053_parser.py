"""ISO 20022 CAMT.053 XML bank-to-customer statement parser."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date

from finai.core.exceptions import StatementParseError
from finai.core.models import Transaction, TransactionDirection, TransactionStatus
from finai.core.money import Money
from finai.core.utils import normalize_whitespace, safe_decimal
from finai.ingestion.base import (
    BaseStatementImporter,
    ImportContext,
    ImportResult,
    ParseErrorDetail,
    SourceFormat,
    StatementMetadata,
)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _find(parent: ET.Element | None, *path: str) -> ET.Element | None:
    """Namespace-agnostic nested child element lookup."""
    node = parent
    for segment in path:
        if node is None:
            return None
        match = None
        for child in node:
            if _local_name(child.tag) == segment:
                match = child
                break
        node = match
    return node


def _findall(parent: ET.Element | None, tag: str) -> list[ET.Element]:
    if parent is None:
        return []
    return [child for child in parent if _local_name(child.tag) == tag]


def _text(parent: ET.Element | None, *path: str) -> str | None:
    elem = _find(parent, *path) if path else parent
    if elem is None or elem.text is None:
        return None
    cleaned = elem.text.strip()
    return cleaned or None


def _parse_iso_date(raw: str | None) -> date | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if "T" in cleaned:
        cleaned = cleaned.split("T", 1)[0]
    return date.fromisoformat(cleaned)


def _parse_status(raw: str | None) -> TransactionStatus:
    code = (raw or "").upper()
    if code == "BOOK":
        return TransactionStatus.POSTED
    if code == "PDNG":
        return TransactionStatus.PENDING
    return TransactionStatus.POSTED


def _parse_balance(bal_elem: ET.Element, default_currency: str) -> tuple[str, Money, date | None]:
    code = _text(bal_elem, "Tp", "CdOrPrtry", "Cd") or ""
    amt_elem = _find(bal_elem, "Amt")
    if amt_elem is None or not amt_elem.text:
        raise ValueError("CAMT.053 balance missing Amt element")
    ccy = (amt_elem.attrib.get("Ccy") or default_currency).upper()
    amount = abs(safe_decimal(amt_elem.text))
    indicator = (_text(bal_elem, "CdtDbtInd") or "CRDT").upper()
    money = Money(-amount if indicator == "DBIT" else amount, ccy)
    bal_date = _parse_iso_date(_text(bal_elem, "Dt", "Dt") or _text(bal_elem, "Dt", "DtTm"))
    return code, money, bal_date


class CAMT053Importer(BaseStatementImporter):
    """Parse ISO 20022 `camt.053` XML statements across v02/v04/v08 namespaces."""

    source_format = SourceFormat.CAMT053
    extensions = (".xml", ".camt", ".camt053")

    def _sniff(self, sample: str) -> bool:
        return "camt.053" in sample or "BkToCstmrStmt" in sample

    def _extract_entry(
        self,
        entry: ET.Element,
        context: ImportContext,
        default_currency: str,
    ) -> Transaction:
        amt_elem = _find(entry, "Amt")
        if amt_elem is None or not amt_elem.text:
            raise ValueError("CAMT.053 Ntry missing Amt element")
        ccy = (amt_elem.attrib.get("Ccy") or default_currency).upper()
        amount = abs(safe_decimal(amt_elem.text))
        indicator = (_text(entry, "CdtDbtInd") or "").upper()
        if indicator == "DBIT":
            direction = TransactionDirection.DEBIT
        elif indicator == "CRDT":
            direction = TransactionDirection.CREDIT
        else:
            raise ValueError(f"Invalid CdtDbtInd value: {indicator!r}")

        booking_date = _parse_iso_date(
            _text(entry, "BookgDt", "Dt") or _text(entry, "BookgDt", "DtTm")
        )
        value_date = _parse_iso_date(
            _text(entry, "ValDt", "Dt") or _text(entry, "ValDt", "DtTm")
        )
        posted_date = booking_date or value_date
        if posted_date is None:
            raise ValueError("CAMT.053 Ntry missing BookgDt and ValDt")

        status_raw = _text(entry, "Sts", "Cd") or _text(entry, "Sts")
        acct_svcr_ref = _text(entry, "AcctSvcrRef")

        tx_dtls = _find(entry, "NtryDtls", "TxDtls")
        counterparty: str | None = None
        remittance_parts: list[str] = []
        end_to_end_id: str | None = None

        if tx_dtls is not None:
            end_to_end_id = _text(tx_dtls, "Refs", "EndToEndId")
            party_node = "Cdtr" if direction is TransactionDirection.DEBIT else "Dbtr"
            counterparty = _text(tx_dtls, "RltdPties", party_node, "Nm")
            if not counterparty:
                counterparty = _text(tx_dtls, "RltdPties", party_node, "Pty", "Nm")
            rmt_inf = _find(tx_dtls, "RmtInf")
            for ustrd in _findall(rmt_inf, "Ustrd"):
                if ustrd.text and ustrd.text.strip():
                    remittance_parts.append(ustrd.text.strip())
            strd_ref = _text(rmt_inf, "Strd", "CdtrRefInf", "Ref")
            if strd_ref:
                remittance_parts.append(f"Ref: {strd_ref}")

        addtl_info = _text(entry, "AddtlNtryInf")
        memo = normalize_whitespace(" ".join(remittance_parts) or addtl_info or "")
        description = normalize_whitespace(
            " - ".join(p for p in (counterparty, memo) if p)
            or addtl_info
            or acct_svcr_ref
            or "CAMT.053 Entry"
        )

        return Transaction(
            account_id=context.account_id,
            posted_date=posted_date,
            value_date=value_date or posted_date,
            amount=Money(amount, ccy),
            direction=direction,
            status=_parse_status(status_raw),
            description=description,
            external_id=acct_svcr_ref,
            reference=end_to_end_id or acct_svcr_ref,
            merchant=counterparty,
            memo=memo,
            source=SourceFormat.CAMT053.value,
            raw_payload={
                "status": status_raw,
                "indicator": indicator,
                "end_to_end_id": end_to_end_id,
                "additional_info": addtl_info,
            },
        )

    def _parse_text(self, text: str, context: ImportContext) -> ImportResult:
        try:
            root = ET.fromstring(text.lstrip("\ufeff").strip())
        except ET.ParseError as exc:
            raise StatementParseError(
                f"Invalid CAMT.053 XML: {exc}",
                source_format=SourceFormat.CAMT053.value,
                cause=exc,
            ) from exc

        doc = _find(root, "BkToCstmrStmt") or (root if _local_name(root.tag) == "BkToCstmrStmt" else None)
        if doc is None:
            raise StatementParseError(
                "Missing BkToCstmrStmt element in CAMT.053 XML",
                source_format=SourceFormat.CAMT053.value,
            )

        msg_id = _text(doc, "GrpHdr", "MsgId")
        stmts = _findall(doc, "Stmt")
        if not stmts:
            raise StatementParseError(
                "CAMT.053 document contains no Stmt elements",
                source_format=SourceFormat.CAMT053.value,
            )

        account_ref: str | None = None
        bank_id: str | None = None
        currency = context.default_currency.upper()
        opening_bal: Money | None = None
        closing_bal: Money | None = None
        available_bal: Money | None = None
        period_start: date | None = None
        period_end: date | None = None
        transactions: list[Transaction] = []
        errors: list[ParseErrorDetail] = []

        for stmt in stmts:
            account_ref = account_ref or (
                _text(stmt, "Acct", "Id", "IBAN")
                or _text(stmt, "Acct", "Id", "Othr", "Id")
            )
            bank_id = bank_id or _text(stmt, "Acct", "Svcr", "FinInstnId", "BICFI") or _text(
                stmt, "Acct", "Svcr", "FinInstnId", "BIC"
            )
            stmt_ccy = _text(stmt, "Acct", "Ccy")
            if stmt_ccy:
                currency = stmt_ccy.upper()

            period_start = period_start or _parse_iso_date(_text(stmt, "FrToDt", "FrDtTm"))
            period_end = period_end or _parse_iso_date(_text(stmt, "FrToDt", "ToDtTm"))

            for bal_elem in _findall(stmt, "Bal"):
                try:
                    code, money, _ = _parse_balance(bal_elem, currency)
                    currency = money.currency
                    if code == "OPBD":
                        opening_bal = money
                    elif code == "CLBD":
                        closing_bal = money
                    elif code == "CLAV":
                        available_bal = money
                except Exception as exc:
                    errors.append(ParseErrorDetail(message=str(exc)))

            for idx, entry in enumerate(_findall(stmt, "Ntry"), start=1):
                try:
                    transactions.append(self._extract_entry(entry, context, currency))
                except Exception as exc:
                    if context.strict:
                        raise StatementParseError(
                            str(exc),
                            source_format=SourceFormat.CAMT053.value,
                            line_number=idx,
                            cause=exc,
                        ) from exc
                    errors.append(
                        ParseErrorDetail(
                            message=str(exc),
                            line_number=idx,
                            raw_fragment=ET.tostring(entry, encoding="unicode")[:200],
                        )
                    )

        dates = [t.posted_date for t in transactions]
        metadata = StatementMetadata(
            source_format=SourceFormat.CAMT053,
            account_ref=account_ref,
            bank_id=bank_id,
            currency=currency,
            period_start=period_start or (min(dates) if dates else None),
            period_end=period_end or (max(dates) if dates else None),
            opening_balance=opening_bal,
            closing_balance=closing_bal,
            available_balance=available_bal,
            extra={"message_id": msg_id, "statement_count": len(stmts)},
        )
        return ImportResult(metadata=metadata, transactions=transactions, errors=errors)


__all__ = ["CAMT053Importer"]
