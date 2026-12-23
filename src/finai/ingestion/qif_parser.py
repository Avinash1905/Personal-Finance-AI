"""Quicken Interchange Format (QIF) statement parser."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from finai.core.exceptions import StatementParseError
from finai.core.models import SplitLine, Transaction, TransactionDirection, TransactionStatus
from finai.core.money import Money
from finai.core.utils import normalize_whitespace, parse_flexible_date, safe_decimal
from finai.ingestion.base import (
    BaseStatementImporter,
    ImportContext,
    ImportResult,
    ParseErrorDetail,
    SourceFormat,
    StatementMetadata,
)

# Quicken uses apostrophe for post-2000 years, e.g. "4/12'25" or "4/12' 5"
_QIF_APOS_DATE_RE = re.compile(r"^(\d{1,2})/(\d{1,2})'\s*(\d{1,2})$")
_SUPPORTED_TYPES = {"Bank", "Cash", "CCard", "Invst", "Oth A", "Oth L"}


def parse_qif_date(raw: str, *, date_order: str = "MDY") -> date:
    """Parse Quicken dates including apostrophe year notation."""
    cleaned = raw.strip()
    match = _QIF_APOS_DATE_RE.match(cleaned)
    if match:
        first, second, yr_part = (int(p) for p in match.groups())
        year = 2000 + yr_part
        if date_order.upper() == "DMY":
            return date(year, second, first)
        return date(year, first, second)
    return parse_flexible_date(cleaned, date_order=date_order)


def _map_status(cleared: str | None) -> TransactionStatus:
    if not cleared:
        return TransactionStatus.POSTED
    flag = cleared.strip().upper()
    if flag in {"X", "R"}:
        return TransactionStatus.RECONCILED
    if flag in {"*", "C"}:
        return TransactionStatus.POSTED
    return TransactionStatus.PENDING


class QIFImporter(BaseStatementImporter):
    """Parse QIF bank, cash, credit-card, and investment records."""

    source_format = SourceFormat.QIF
    extensions = (".qif",)

    def _sniff(self, sample: str) -> bool:
        for line in sample.splitlines()[:5]:
            stripped = line.strip()
            if stripped.startswith("!Type:") or stripped.startswith("!Account"):
                return True
        return False

    def _build_transaction(
        self,
        record: dict[str, str],
        splits_raw: list[dict[str, str]],
        section_type: str,
        context: ImportContext,
    ) -> Transaction:
        if "D" not in record:
            raise ValueError("QIF record missing required date field 'D'")
        posted = parse_qif_date(record["D"], date_order=context.date_order)
        raw_amount = record.get("T") or record.get("U")
        if raw_amount is None:
            if section_type == "Invst" and "Q" in record and "I" in record:
                raw_amt_dec = safe_decimal(record["Q"]) * safe_decimal(record["I"])
            else:
                raise ValueError("QIF record missing amount field 'T'/'U'")
        else:
            raw_amt_dec = safe_decimal(raw_amount)

        direction = TransactionDirection.DEBIT if raw_amt_dec < 0 else TransactionDirection.CREDIT
        payee = normalize_whitespace(record.get("P") or record.get("Y") or "")
        memo = normalize_whitespace(record.get("M") or "")
        action = record.get("N") or ""
        description = payee or memo or action or f"QIF {section_type}"
        if payee and memo and memo.lower() not in payee.lower():
            description = f"{payee} - {memo}"

        currency = context.default_currency.upper()
        splits: list[SplitLine] = []
        for split in splits_raw:
            s_amt_raw = split.get("$")
            if s_amt_raw is None:
                continue
            s_amt = abs(safe_decimal(s_amt_raw))
            splits.append(
                SplitLine(
                    amount=Money(s_amt, currency),
                    category=split.get("S") or "Uncategorized",
                    memo=normalize_whitespace(split.get("E") or ""),
                )
            )

        raw_payload: dict[str, object] = dict(record)
        if section_type == "Invst":
            raw_payload["investment"] = {
                "action": action,
                "security": record.get("Y"),
                "price": record.get("I"),
                "quantity": record.get("Q"),
                "commission": record.get("O"),
            }

        return Transaction(
            account_id=context.account_id,
            posted_date=posted,
            amount=Money(abs(raw_amt_dec), currency),
            direction=direction,
            status=_map_status(record.get("C")),
            description=description,
            reference=record.get("N") if section_type != "Invst" else None,
            merchant=payee or None,
            category=record.get("L") or None,
            memo=memo,
            splits=tuple(splits),
            source=f"qif:{section_type.lower()}",
            raw_payload=raw_payload,
        )

    def _parse_text(self, text: str, context: ImportContext) -> ImportResult:
        section_type = "Bank"
        account_name: str | None = None
        in_account_block = False
        current: dict[str, str] = {}
        splits_raw: list[dict[str, str]] = []
        active_split: dict[str, str] | None = None

        transactions: list[Transaction] = []
        errors: list[ParseErrorDetail] = []
        saw_header = False

        for line_no, raw_line in enumerate(text.splitlines(), start=1):
            line = raw_line.rstrip("\r\n")
            if not line.strip():
                continue
            if line.startswith("!"):
                saw_header = True
                if line.startswith("!Account"):
                    in_account_block = True
                elif line.startswith("!Type:"):
                    in_account_block = False
                    section_type = line.split(":", 1)[1].strip()
                continue

            code, value = line[0], line[1:]
            if code == "^":
                if in_account_block:
                    account_name = current.get("N") or account_name
                    in_account_block = False
                elif current:
                    if active_split:
                        splits_raw.append(active_split)
                    try:
                        transactions.append(
                            self._build_transaction(current, splits_raw, section_type, context)
                        )
                    except Exception as exc:
                        if context.strict:
                            raise StatementParseError(
                                str(exc),
                                source_format=SourceFormat.QIF.value,
                                line_number=line_no,
                                cause=exc,
                            ) from exc
                        errors.append(
                            ParseErrorDetail(message=str(exc), line_number=line_no, raw_fragment=str(current)[:200])
                        )
                current = {}
                splits_raw = []
                active_split = None
                continue

            if code == "S":
                if active_split is not None:
                    splits_raw.append(active_split)
                active_split = {"S": value.strip()}
            elif code in {"E", "$"} and active_split is not None:
                active_split[code] = value.strip()
            else:
                current[code] = value.strip()

        if current and not in_account_block:
            if active_split:
                splits_raw.append(active_split)
            try:
                transactions.append(
                    self._build_transaction(current, splits_raw, section_type, context)
                )
            except Exception as exc:
                errors.append(ParseErrorDetail(message=str(exc), raw_fragment=str(current)[:200]))

        if not saw_header and not transactions and not errors:
            raise StatementParseError(
                "Invalid QIF content: missing !Type header and transaction records",
                source_format=SourceFormat.QIF.value,
            )

        dates = [t.posted_date for t in transactions]
        metadata = StatementMetadata(
            source_format=SourceFormat.QIF,
            account_ref=account_name,
            currency=context.default_currency.upper(),
            period_start=min(dates) if dates else None,
            period_end=max(dates) if dates else None,
            extra={
                "section_type": section_type,
                "supported_section": section_type in _SUPPORTED_TYPES,
                "split_transactions": sum(1 for t in transactions if t.splits),
            },
        )
        return ImportResult(metadata=metadata, transactions=transactions, errors=errors)


__all__ = ["QIFImporter", "parse_qif_date"]
