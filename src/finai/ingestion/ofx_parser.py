"""OFX / QFX bank and credit-card statement parser (SGML 1.x and XML 2.x)."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal

from finai.core.exceptions import StatementParseError
from finai.core.models import Transaction, TransactionDirection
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

_OFX_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})")
_SGML_TAG_RE = re.compile(r"<([A-Za-z0-9_.]+)>([^<\r\n]+)")
_XML_DECL_RE = re.compile(r"<\?[^?]+\?>")


def parse_ofx_headers(text: str) -> tuple[dict[str, str], str]:
    """Split OFX SGML/XML headers from the ``<OFX>`` body."""
    match = re.search(r"<OFX[\s>]", text, flags=re.IGNORECASE)
    if match is None:
        raise StatementParseError(
            "Missing <OFX> root element",
            source_format=SourceFormat.OFX.value,
        )
    header_block = text[: match.start()]
    body = text[match.start() :]
    headers: dict[str, str] = {}
    for line in header_block.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("<?"):
            continue
        if ":" in stripped:
            key, value = stripped.split(":", 1)
            headers[key.strip().upper()] = value.strip()
    return headers, body


def sgml_to_xml(body: str) -> str:
    """Close unclosed OFX 1.x SGML leaf tags so ``ElementTree`` can parse cleanly."""
    cleaned = _XML_DECL_RE.sub("", body).strip()
    # Close leaf tags like <TRNAMT>-42.50 -> <TRNAMT>-42.50</TRNAMT>
    lines: list[str] = []
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if re.match(r"^<([A-Za-z0-9_.]+)>[^<]+</\1>$", line):
            lines.append(line)
            continue
        leaf = _SGML_TAG_RE.match(line)
        if leaf and not line.endswith(f"</{leaf.group(1)}>"):
            tag = leaf.group(1)
            value = html.escape(html.unescape(leaf.group(2).strip()))
            lines.append(f"<{tag}>{value}</{tag}>")
        else:
            # Handle multiple inline SGML leaf tags on a single line
            def _close_inline(m: re.Match[str]) -> str:
                tag_name = m.group(1)
                raw_val = m.group(2).strip()
                escaped = html.escape(html.unescape(raw_val))
                return f"<{tag_name}>{escaped}</{tag_name}>"

            lines.append(_SGML_TAG_RE.sub(_close_inline, line))
    return "\n".join(lines)


def parse_ofx_date(raw: str | None) -> date | None:
    """Parse OFX date/datetime strings (e.g. ``20250412120000[-5:EST]``)."""
    if not raw:
        return None
    match = _OFX_DATE_RE.match(raw.strip())
    if not match:
        raise ValueError(f"Invalid OFX date: {raw!r}")
    year, month, day = (int(part) for part in match.groups())
    return date(year, month, day)


def _child_text(element: ET.Element, path: str) -> str | None:
    found = element.find(path)
    if found is None or found.text is None:
        return None
    text = found.text.strip()
    return text or None


def _strip_namespaces(root: ET.Element) -> None:
    for elem in root.iter():
        if "}" in elem.tag:
            elem.tag = elem.tag.split("}", 1)[1]


def _parse_balance(container: ET.Element | None, path: str, currency: str) -> tuple[Money | None, date | None]:
    if container is None:
        return None, None
    bal_elem = container.find(path)
    if bal_elem is None:
        return None, None
    amt_raw = _child_text(bal_elem, "BALAMT")
    if amt_raw is None:
        return None, None
    dt_as_of = parse_ofx_date(_child_text(bal_elem, "DTASOF"))
    return Money(safe_decimal(amt_raw), currency), dt_as_of


class OFXImporter(BaseStatementImporter):
    """Parse OFX and QFX SGML/XML statements into normalized transactions."""

    source_format = SourceFormat.OFX
    extensions = (".ofx", ".qfx")

    def _sniff(self, sample: str) -> bool:
        upper = sample.upper()
        return "OFXHEADER:" in upper or "<OFX>" in upper or "<STMTTRN>" in upper

    def _load_tree(self, text: str) -> tuple[dict[str, str], ET.Element]:
        headers, body = parse_ofx_headers(text)
        try:
            root = ET.fromstring(body)
        except ET.ParseError:
            normalized = sgml_to_xml(body)
            try:
                root = ET.fromstring(normalized)
            except ET.ParseError as exc:
                raise StatementParseError(
                    f"Malformed OFX document: {exc}",
                    source_format=SourceFormat.OFX.value,
                    cause=exc,
                ) from exc
        _strip_namespaces(root)
        return headers, root

    def _parse_text(self, text: str, context: ImportContext) -> ImportResult:
        headers, root = self._load_tree(text)
        fmt = (
            SourceFormat.QFX
            if (context.file_name and context.file_name.lower().endswith(".qfx"))
            else SourceFormat.OFX
        )

        # Find bank or credit-card statement response container
        stmt = root.find(".//STMTRS")
        acct_path = "BANKACCTFROM"
        if stmt is None:
            stmt = root.find(".//CCSTMTRS")
            acct_path = "CCACCTFROM"

        currency = (
            _child_text(stmt, "CURDEF") if stmt is not None else None
        ) or context.default_currency
        currency = currency.upper()

        bank_id = None
        account_ref = None
        if stmt is not None:
            bank_id = _child_text(stmt, f"{acct_path}/BANKID")
            account_ref = _child_text(stmt, f"{acct_path}/ACCTID")

        period_start = parse_ofx_date(_child_text(stmt, "BANKTRANLIST/DTSTART")) if stmt is not None else None
        period_end = parse_ofx_date(_child_text(stmt, "BANKTRANLIST/DTEND")) if stmt is not None else None
        closing_balance, _ = _parse_balance(stmt, "LEDGERBAL", currency)
        available_balance, _ = _parse_balance(stmt, "AVAILBAL", currency)

        transactions: list[Transaction] = []
        errors: list[ParseErrorDetail] = []

        trn_nodes = stmt.findall(".//STMTTRN") if stmt is not None else root.findall(".//STMTTRN")
        for idx, node in enumerate(trn_nodes, start=1):
            try:
                raw_amt = _child_text(node, "TRNAMT")
                if raw_amt is None:
                    raise ValueError("Missing TRNAMT element")
                amt_dec = safe_decimal(raw_amt)
                trn_type = (_child_text(node, "TRNTYPE") or "").upper()
                if amt_dec < 0:
                    direction = TransactionDirection.DEBIT
                elif amt_dec > 0:
                    direction = TransactionDirection.CREDIT
                elif trn_type in {"DEBIT", "POS", "ATM", "FEE", "SRVCHG", "CHECK", "PAYMENT"}:
                    direction = TransactionDirection.DEBIT
                else:
                    direction = TransactionDirection.CREDIT

                dt_posted = parse_ofx_date(_child_text(node, "DTPOSTED"))
                if dt_posted is None:
                    raise ValueError("Missing DTPOSTED element")

                name = _child_text(node, "NAME") or ""
                memo = _child_text(node, "MEMO") or ""
                description = normalize_whitespace(f"{name} {memo}".strip() or name or memo or trn_type)
                fitid = _child_text(node, "FITID")
                check_num = _child_text(node, "CHECKNUM")
                ref_num = _child_text(node, "REFNUM") or check_num
                trn_ccy = (_child_text(node, "CURRENCY/CURSYM") or currency).upper()

                transactions.append(
                    Transaction(
                        account_id=context.account_id,
                        posted_date=dt_posted,
                        amount=Money(abs(amt_dec), trn_ccy),
                        direction=direction,
                        description=description,
                        external_id=fitid,
                        reference=ref_num,
                        merchant=normalize_whitespace(name) if name else None,
                        memo=normalize_whitespace(memo),
                        source=fmt.value,
                        raw_payload={
                            "TRNTYPE": trn_type,
                            "FITID": fitid,
                            "NAME": name,
                            "MEMO": memo,
                        },
                    )
                )
            except Exception as exc:
                if context.strict:
                    raise StatementParseError(
                        str(exc),
                        source_format=fmt.value,
                        line_number=idx,
                        cause=exc,
                    ) from exc
                errors.append(
                    ParseErrorDetail(message=str(exc), line_number=idx, raw_fragment=ET.tostring(node, encoding="unicode")[:200])
                )

        if period_start is None and transactions:
            period_start = min(t.posted_date for t in transactions)
        if period_end is None and transactions:
            period_end = max(t.posted_date for t in transactions)

        metadata = StatementMetadata(
            source_format=fmt,
            account_ref=account_ref,
            bank_id=bank_id,
            currency=currency,
            period_start=period_start,
            period_end=period_end,
            closing_balance=closing_balance,
            available_balance=available_balance,
            extra={"headers": headers, "statement_type": acct_path},
        )
        return ImportResult(metadata=metadata, transactions=transactions, errors=errors)


__all__ = [
    "OFXImporter",
    "parse_ofx_date",
    "parse_ofx_headers",
    "sgml_to_xml",
]
