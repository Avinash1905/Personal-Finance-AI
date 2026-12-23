"""SWIFT MT940 customer bank statement parser."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from finai.core.exceptions import StatementParseError
from finai.core.models import Transaction, TransactionDirection
from finai.core.money import Money
from finai.core.utils import normalize_whitespace
from finai.ingestion.base import (
    BaseStatementImporter,
    ImportContext,
    ImportResult,
    ParseErrorDetail,
    SourceFormat,
    StatementMetadata,
)

_TAG_LINE_RE = re.compile(r"^:(\d{2}[A-Z]?):(.*)$")
_BAL_RE = re.compile(r"^([CD])(\d{2})(\d{2})(\d{2})([A-Z]{3})([\d,]+)$")
_TAG61_RE = re.compile(
    r"^(?P<val_yy>\d{2})(?P<val_mm>\d{2})(?P<val_dd>\d{2})"
    r"(?P<entry_mmdd>\d{4})?"
    r"(?P<dc>R?[CD])"
    r"(?P<funds_code>[A-Z])?"
    r"(?P<amount>\d+(?:,\d*)?)"
    r"(?P<tx_type>[A-Z][A-Z0-9]{3})"
    r"(?P<ref>[^/\r\n]*)"
    r"(?://(?P<bank_ref>[^\r\n]*))?"
)
_SUBFIELD_RE = re.compile(r"\?(\d{2})([^?]*)")


@dataclass(frozen=True, slots=True)
class MT940Balance:
    """Opening, closing, or available balance parsed from `:60x:`, `:62x:`, or `:64:`."""

    value_date: date
    money: Money
    is_debit: bool

    @property
    def signed_money(self) -> Money:
        return -self.money if self.is_debit else self.money


def _mt_date(yy: str, mm: str, dd: str) -> date:
    year_short = int(yy)
    year = 2000 + year_short if year_short < 80 else 1900 + year_short
    return date(year, int(mm), int(dd))


def _mt_decimal(raw: str) -> Decimal:
    return Decimal(raw.replace(",", "."))


def parse_mt940_balance(value: str) -> MT940Balance:
    """Parse an MT940 balance field such as ``C250401EUR1234,56``."""
    compact = value.strip().replace(" ", "")
    match = _BAL_RE.match(compact)
    if not match:
        raise ValueError(f"Invalid MT940 balance field: {value!r}")
    dc, yy, mm, dd, ccy, amt_raw = match.groups()
    return MT940Balance(
        value_date=_mt_date(yy, mm, dd),
        money=Money(_mt_decimal(amt_raw), ccy),
        is_debit=(dc == "D"),
    )


def parse_tag_61(value: str) -> dict[str, object]:
    """Parse a `:61:` statement line into structured components."""
    first_line = value.splitlines()[0].strip()
    match = _TAG61_RE.match(first_line)
    if not match:
        raise ValueError(f"Malformed MT940 :61: line: {first_line!r}")
    val_date = _mt_date(match.group("val_yy"), match.group("val_mm"), match.group("val_dd"))
    entry_date = val_date
    entry_mmdd = match.group("entry_mmdd")
    if entry_mmdd:
        entry_date = date(val_date.year, int(entry_mmdd[:2]), int(entry_mmdd[2:]))

    dc_code = match.group("dc")
    # Reversal marks invert the normal direction (RD = reversal debit -> credit inflow)
    if dc_code in {"D", "RC"}:
        direction = TransactionDirection.DEBIT
    else:
        direction = TransactionDirection.CREDIT

    return {
        "value_date": val_date,
        "entry_date": entry_date,
        "dc_code": dc_code,
        "direction": direction,
        "amount": _mt_decimal(match.group("amount")),
        "tx_type": match.group("tx_type"),
        "reference": match.group("ref").strip() or None,
        "bank_reference": (match.group("bank_ref") or "").strip() or None,
    }


def parse_tag_86(value: str) -> dict[str, str]:
    """Extract structured `?XX` subfields (SEPA/ZKA) from `:86:` narrative."""
    flattened = normalize_whitespace(value.replace("\r", "").replace("\n", ""))
    subfields: dict[str, str] = {}
    matches = list(_SUBFIELD_RE.finditer(flattened))
    if not matches:
        return {"raw": flattened}
    for m in matches:
        code = m.group(1)
        val = normalize_whitespace(m.group(2))
        if val:
            subfields[code] = val
    subfields["raw"] = flattened
    return subfields


def tokenize_mt940_tags(text: str) -> list[tuple[str, str]]:
    """Split an MT940 message into ordered ``(tag, value)`` pairs."""
    tags: list[tuple[str, str]] = []
    current_tag: str | None = None
    buffer: list[str] = []

    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r")
        if line.strip() == "-":
            if current_tag is not None:
                tags.append((current_tag, "\n".join(buffer).strip()))
                current_tag = None
                buffer = []
            continue
        match = _TAG_LINE_RE.match(line)
        if match:
            if current_tag is not None:
                tags.append((current_tag, "\n".join(buffer).strip()))
            current_tag = match.group(1)
            buffer = [match.group(2)]
        elif current_tag is not None:
            buffer.append(line)

    if current_tag is not None:
        tags.append((current_tag, "\n".join(buffer).strip()))
    return tags


class MT940Importer(BaseStatementImporter):
    """Parse SWIFT MT940 statement files into canonical transactions."""

    source_format = SourceFormat.MT940
    extensions = (".sta", ".mt940", ".940")

    def _sniff(self, sample: str) -> bool:
        return ":20:" in sample and ":60" in sample and ":61:" in sample

    def _parse_text(self, text: str, context: ImportContext) -> ImportResult:
        tags = tokenize_mt940_tags(text)
        if not tags:
            raise StatementParseError(
                "No SWIFT MT940 tags found in input",
                source_format=SourceFormat.MT940.value,
            )

        account_ref: str | None = None
        stmt_ref: str | None = None
        opening: MT940Balance | None = None
        closing: MT940Balance | None = None
        available: MT940Balance | None = None
        currency = context.default_currency.upper()

        transactions: list[Transaction] = []
        errors: list[ParseErrorDetail] = []
        pending_tx: dict[str, object] | None = None

        def flush_pending(narrative: str = "") -> None:
            nonlocal pending_tx
            if pending_tx is None:
                return
            fields = parse_tag_86(narrative) if narrative else {}
            counterparty = " ".join(
                part for part in (fields.get("32"), fields.get("33")) if part
            ).strip()
            purpose = " ".join(
                fields[k] for k in sorted(fields) if k.isdigit() and 20 <= int(k) <= 29
            ).strip()
            description = normalize_whitespace(
                " - ".join(p for p in (counterparty, purpose) if p)
                or fields.get("raw")
                or str(pending_tx.get("reference") or pending_tx.get("tx_type") or "MT940")
            )
            transactions.append(
                Transaction(
                    account_id=context.account_id,
                    posted_date=pending_tx["entry_date"],  # type: ignore[arg-type]
                    value_date=pending_tx["value_date"],  # type: ignore[arg-type]
                    amount=Money(pending_tx["amount"], currency),  # type: ignore[arg-type]
                    direction=pending_tx["direction"],  # type: ignore[arg-type]
                    description=description,
                    reference=pending_tx.get("reference"),  # type: ignore[arg-type]
                    external_id=pending_tx.get("bank_reference"),  # type: ignore[arg-type]
                    merchant=counterparty or None,
                    memo=purpose,
                    source=SourceFormat.MT940.value,
                    raw_payload={
                        "tx_type": pending_tx.get("tx_type"),
                        "dc_code": pending_tx.get("dc_code"),
                        "subfields": fields,
                    },
                )
            )
            pending_tx = None

        for idx, (tag, val) in enumerate(tags, start=1):
            try:
                if tag == "20":
                    stmt_ref = val.strip()
                elif tag == "25":
                    account_ref = val.strip()
                elif tag in {"60F", "60M"}:
                    opening = parse_mt940_balance(val)
                    currency = opening.money.currency
                elif tag in {"62F", "62M"}:
                    flush_pending()
                    closing = parse_mt940_balance(val)
                    currency = closing.money.currency
                elif tag == "64":
                    available = parse_mt940_balance(val)
                elif tag == "61":
                    flush_pending()
                    pending_tx = parse_tag_61(val)
                elif tag == "86":
                    flush_pending(val)
            except Exception as exc:
                if context.strict:
                    raise StatementParseError(
                        str(exc),
                        source_format=SourceFormat.MT940.value,
                        line_number=idx,
                        cause=exc,
                    ) from exc
                errors.append(
                    ParseErrorDetail(message=str(exc), line_number=idx, raw_fragment=f":{tag}:{val}"[:200])
                )

        flush_pending()
        dates = [t.posted_date for t in transactions]
        metadata = StatementMetadata(
            source_format=SourceFormat.MT940,
            account_ref=account_ref,
            currency=currency,
            period_start=opening.value_date if opening else (min(dates) if dates else None),
            period_end=closing.value_date if closing else (max(dates) if dates else None),
            opening_balance=opening.signed_money if opening else None,
            closing_balance=closing.signed_money if closing else None,
            available_balance=available.signed_money if available else None,
            extra={"statement_reference": stmt_ref},
        )
        return ImportResult(metadata=metadata, transactions=transactions, errors=errors)


__all__ = [
    "MT940Balance",
    "MT940Importer",
    "parse_mt940_balance",
    "parse_tag_61",
    "parse_tag_86",
    "tokenize_mt940_tags",
]
