"""SMS and UPI bank alert transaction extractor."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from finai.core.models import Transaction, TransactionDirection
from finai.core.money import Money
from finai.core.utils import normalize_whitespace, parse_flexible_date, safe_decimal
from finai.ingestion.base import (
    BaseStatementImporter,
    ImportContext,
    ImportResult,
    SourceFormat,
    StatementMetadata,
)

_IGNORE_RE = re.compile(
    r"(?i)\b(otp|one[\s-]?time\s+password|verification\s+code|do\s+not\s+share|pre-?approved|cashback\s+offer|flat\s+\d+%\s+off|apply\s+now)\b"
)

_CURRENCY_SYMBOL_MAP = {
    "₹": "INR",
    "RS": "INR",
    "RS.": "INR",
    "INR": "INR",
    "$": "USD",
    "USD": "USD",
    "€": "EUR",
    "EUR": "EUR",
    "£": "GBP",
    "GBP": "GBP",
}

_AMOUNT_RE = re.compile(
    r"(?i)(?:(?P<ccy>INR|Rs\.?|₹|USD|\$|EUR|€|GBP|£)\s*(?P<amt>\d[\d,]*(?:\.\d{1,2})?))"
    r"|(?:(?P<amt2>\d[\d,]*(?:\.\d{1,2})?)\s*(?P<ccy2>INR|USD|EUR|GBP))"
)

_DEBIT_RE = re.compile(
    r"(?i)\b(debited|spent|withdrawn|paid|sent|purchase[d]?|charged|deducted|dr\.)\b"
)
_CREDIT_RE = re.compile(
    r"(?i)\b(credited|received|deposited|refund(?:ed)?|reversed|cr\.)\b"
)
_ACCOUNT_RE = re.compile(
    r"(?i)(?:a/c|acct|account|card)\s*(?:no\.?|ending|with)?\s*[:\-]?\s*[x*]*(\d{3,4})\b"
)
_VPA_RE = re.compile(r"\b([a-zA-Z0-9.\-_]{2,64}@[a-zA-Z][a-zA-Z0-9]{1,32})\b")
_REF_RE = re.compile(
    r"(?i)\b(?:utr|upi\s*ref(?:\s*no\.?)?|ref(?:\s*no\.?)?|rrn|txn\s*id)[:\s#\-]*([A-Za-z0-9]{6,22})\b"
)
_BALANCE_RE = re.compile(
    r"(?i)(?:avl\.?\s*bal|available\s+balance|bal(?:ance)?)\s*(?:is|:)?\s*(?:INR|Rs\.?|₹|USD|\$|EUR|€|GBP|£)?\s*([\d,]+\.\d{1,2})"
)
_MERCHANT_RE = re.compile(
    r"(?i)\b(?:at|to|towards|info[:\-]|from)\s+([A-Za-z0-9&'.\-/@ ]{2,45}?)(?=\s*(?:\bon\b|\bvia\b|\bref\b|\butr\b|\bupi\b|\bavl\b|\bbal\b|\.|;|,|$))"
)
_DATE_RE = re.compile(
    r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|\d{1,2}[-\s](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[-\s]\d{2,4})\b",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ParsedAlert:
    """Structured financial fields extracted from a single bank SMS/UPI alert."""

    amount: Money
    direction: TransactionDirection
    posted_date: date
    account_suffix: str | None
    merchant: str | None
    upi_vpa: str | None
    reference: str | None
    available_balance: Money | None
    raw_text: str


class SMSUPIParser:
    """Extract normalized transactions from SMS and UPI bank alerts."""

    def __init__(self, *, default_currency: str = "INR", date_order: str = "DMY") -> None:
        self.default_currency = default_currency.upper()
        self.date_order = date_order

    def is_ignorable(self, message: str) -> bool:
        """Return True for OTP, security code, or promotional messages."""
        return bool(_IGNORE_RE.search(message))

    def _extract_currency_amount(self, text: str) -> tuple[Decimal, str] | None:
        match = _AMOUNT_RE.search(text)
        if not match:
            return None
        raw_ccy = (match.group("ccy") or match.group("ccy2") or "").upper()
        raw_amt = match.group("amt") or match.group("amt2")
        if not raw_amt:
            return None
        currency = _CURRENCY_SYMBOL_MAP.get(raw_ccy, self.default_currency)
        return abs(safe_decimal(raw_amt)), currency

    def _detect_direction(self, text: str) -> TransactionDirection | None:
        debit_match = _DEBIT_RE.search(text)
        credit_match = _CREDIT_RE.search(text)
        if debit_match and not credit_match:
            return TransactionDirection.DEBIT
        if credit_match and not debit_match:
            return TransactionDirection.CREDIT
        if debit_match and credit_match:
            # Prefer whichever keyword appears earlier in the alert text
            return (
                TransactionDirection.DEBIT
                if debit_match.start() < credit_match.start()
                else TransactionDirection.CREDIT
            )
        return None

    def parse_message(self, message: str, *, fallback_date: date | None = None) -> ParsedAlert | None:
        """Parse one alert text; returns ``None`` if non-transactional or ignorable."""
        cleaned = normalize_whitespace(message)
        if not cleaned or self.is_ignorable(cleaned):
            return None
        amt_info = self._extract_currency_amount(cleaned)
        direction = self._detect_direction(cleaned)
        if amt_info is None or direction is None:
            return None

        amount_dec, currency = amt_info
        acct_match = _ACCOUNT_RE.search(cleaned)
        vpa_match = _VPA_RE.search(cleaned)
        ref_match = _REF_RE.search(cleaned)
        bal_match = _BALANCE_RE.search(cleaned)
        merchant_match = _MERCHANT_RE.search(cleaned)
        date_match = _DATE_RE.search(cleaned)

        posted = fallback_date or date.today()
        if date_match:
            try:
                posted = parse_flexible_date(date_match.group(1), date_order=self.date_order)
            except ValueError:
                pass

        merchant = normalize_whitespace(merchant_match.group(1)) if merchant_match else None
        if not merchant and vpa_match:
            merchant = vpa_match.group(1)

        available_bal = (
            Money(safe_decimal(bal_match.group(1)), currency) if bal_match else None
        )
        return ParsedAlert(
            amount=Money(amount_dec, currency),
            direction=direction,
            posted_date=posted,
            account_suffix=acct_match.group(1) if acct_match else None,
            merchant=merchant,
            upi_vpa=vpa_match.group(1) if vpa_match else None,
            reference=ref_match.group(1) if ref_match else None,
            available_balance=available_bal,
            raw_text=cleaned,
        )

    def to_transaction(self, alert: ParsedAlert, *, account_id: str) -> Transaction:
        description = alert.merchant or ("UPI Payment" if alert.upi_vpa else alert.raw_text[:80])
        return Transaction(
            account_id=account_id,
            posted_date=alert.posted_date,
            amount=alert.amount,
            direction=alert.direction,
            description=description,
            external_id=alert.reference,
            reference=alert.reference,
            merchant=alert.merchant,
            balance_after=alert.available_balance,
            source="sms_upi",
            raw_payload={
                "account_suffix": alert.account_suffix,
                "upi_vpa": alert.upi_vpa,
                "raw_text": alert.raw_text,
            },
        )


class SMSUPIImporter(BaseStatementImporter):
    """Ingest newline-delimited SMS/UPI bank alerts into canonical transactions."""

    source_format = SourceFormat.SMS_UPI
    extensions = (".sms", ".alerts")

    def _sniff(self, sample: str) -> bool:
        upper = sample.upper()
        has_txn_word = any(k in upper for k in ("DEBITED", "CREDITED", "UPI", "UTR"))
        return has_txn_word and bool(_AMOUNT_RE.search(sample))

    def _parse_text(self, text: str, context: ImportContext) -> ImportResult:
        parser = SMSUPIParser(
            default_currency=context.default_currency,
            date_order=context.date_order if context.date_order else "DMY",
        )
        transactions: list[Transaction] = []
        skipped = 0
        for line in text.splitlines():
            if not line.strip():
                continue
            alert = parser.parse_message(line)
            if alert is None:
                skipped += 1
                continue
            transactions.append(parser.to_transaction(alert, account_id=context.account_id))

        dates = [t.posted_date for t in transactions]
        metadata = StatementMetadata(
            source_format=SourceFormat.SMS_UPI,
            currency=transactions[0].currency if transactions else context.default_currency.upper(),
            period_start=min(dates) if dates else None,
            period_end=max(dates) if dates else None,
        )
        return ImportResult(metadata=metadata, transactions=transactions, skipped_count=skipped)


__all__ = ["ParsedAlert", "SMSUPIImporter", "SMSUPIParser"]
