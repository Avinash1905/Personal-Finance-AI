"""Receipt OCR/plain-text parser for line items, taxes, tips, and totals."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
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

_SKIP_LINE_RE = re.compile(
    r"(?i)^(thank\s+you|please\s+come\s+again|receipt|invoice|tax\s+invoice|gstin|tin|phone|tel|www\.|http|cashier|order\s*#|server|change\b|amount\s+tendered|cash\b|visa|mastercard|amex)"
)
_SUBTOTAL_RE = re.compile(r"(?i)\bsub[\s\-]?total\b.*?([\$€£₹]?\s*-?\d[\d,]*(?:\.\d{2})?)\s*$")
_DISCOUNT_RE = re.compile(r"(?i)\b(?:discount|savings|promo|coupon|off)\b.*?([\$€£₹]?\s*-?\d[\d,]*(?:\.\d{2})?)\s*$")
_TAX_RE = re.compile(
    r"(?i)\b(cgst|sgst|igst|gst|vat|sales\s+tax|tax)\b(?:\s*@?\s*([\d.]+%))?.*?([\$€£₹]?\s*\d[\d,]*(?:\.\d{2})?)\s*$"
)
_TIP_RE = re.compile(r"(?i)\b(?:tip|gratuity|service\s+charge)\b.*?([\$€£₹]?\s*\d[\d,]*(?:\.\d{2})?)\s*$")
_TOTAL_RE = re.compile(
    r"(?i)^(?:grand\s+|net\s+|amount\s+due|total\s+due|balance\s+due|total)\b(?:\s*\([A-Z]{3}\))?[:\s]*([\$€£₹]?\s*\d[\d,]*(?:\.\d{2})?)\s*$"
)
_ITEM_QTY_PRICE_RE = re.compile(
    r"^(?P<qty>\d+(?:\.\d+)?)\s*[xX@]\s*(?P<desc>.+?)\s+[\$€£₹]?(?P<unit>\d[\d,]*\.\d{2})\s+[\$€£₹]?(?P<total>\d[\d,]*\.\d{2})\s*$"
)
_ITEM_DESC_PRICE_RE = re.compile(
    r"^(?P<desc>.+?)\s+(?:(?P<qty>\d+)\s*[xX]\s*[\$€£₹]?(?P<unit>\d[\d,]*\.\d{2})\s+)?[\$€£₹]?(?P<total>\d[\d,]*\.\d{2})\s*(?P<flag>[TF])?$"
)
_DATE_RE = re.compile(
    r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{2,4})\b",
    flags=re.IGNORECASE,
)
_PAYMENT_RE = re.compile(r"(?i)\b(visa|mastercard|amex|debit|credit|upi|cash)\b.*?(?:\*{2,}|x{2,}|ending\s+)?(\d{4})?")


@dataclass(frozen=True, slots=True)
class ReceiptLineItem:
    """Single purchased line item extracted from a receipt."""

    description: str
    total: Money
    quantity: Decimal = Decimal("1")
    unit_price: Money | None = None
    taxable: bool | None = None


@dataclass(frozen=True, slots=True)
class TaxLine:
    """Named tax entry such as CGST, SGST, VAT, or Sales Tax."""

    label: str
    amount: Money
    rate: str | None = None


@dataclass(slots=True)
class ParsedReceipt:
    """Structured receipt representation with built-in reconciliation check."""

    merchant: str
    receipt_date: date | None
    currency: str
    items: list[ReceiptLineItem] = field(default_factory=list)
    subtotal: Money | None = None
    discount: Money | None = None
    taxes: list[TaxLine] = field(default_factory=list)
    tip: Money | None = None
    total: Money | None = None
    payment_method: str | None = None
    card_last4: str | None = None

    @property
    def items_sum(self) -> Money:
        total = Money.zero(self.currency)
        for item in self.items:
            total = total + item.total
        return total

    @property
    def tax_total(self) -> Money:
        total = Money.zero(self.currency)
        for tax in self.taxes:
            total = total + tax.amount
        return total

    @property
    def computed_total(self) -> Money:
        base = self.subtotal if self.subtotal is not None else self.items_sum
        disc = self.discount if self.discount is not None else Money.zero(self.currency)
        tip = self.tip if self.tip is not None else Money.zero(self.currency)
        return base - disc + self.tax_total + tip

    @property
    def is_reconciled(self) -> bool | None:
        if self.total is None:
            return None
        diff = abs(self.total.amount - self.computed_total.amount)
        return diff <= Decimal("0.02")


class ReceiptParser:
    """Parse plain-text or OCR receipt output into structured line items and totals."""

    def __init__(self, *, default_currency: str = "USD", date_order: str = "MDY") -> None:
        self.default_currency = default_currency.upper()
        self.date_order = date_order

    def _detect_currency(self, text: str) -> str:
        if "₹" in text or re.search(r"\b(?:INR|GST|CGST|SGST)\b", text, flags=re.IGNORECASE):
            return "INR"
        if "€" in text or re.search(r"\bEUR\b", text):
            return "EUR"
        if "£" in text or re.search(r"\bGBP\b", text):
            return "GBP"
        return self.default_currency

    def _extract_merchant(self, lines: list[str]) -> str:
        for line in lines[:5]:
            cleaned = normalize_whitespace(line)
            if not cleaned:
                continue
            if re.match(r"^[\d\s\-()+.,:/]+$", cleaned):
                continue
            if _SKIP_LINE_RE.search(cleaned):
                continue
            return cleaned
        return "Unknown Merchant"

    def parse(self, text: str, *, fallback_date: date | None = None) -> ParsedReceipt:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        currency = self._detect_currency(text)
        merchant = self._extract_merchant(lines)

        receipt_date = fallback_date
        for line in lines:
            dm = _DATE_RE.search(line)
            if dm:
                try:
                    receipt_date = parse_flexible_date(dm.group(1), date_order=self.date_order)
                    break
                except ValueError:
                    continue

        items: list[ReceiptLineItem] = []
        taxes: list[TaxLine] = []
        subtotal: Money | None = None
        discount: Money | None = None
        tip: Money | None = None
        total: Money | None = None
        payment_method: str | None = None
        card_last4: str | None = None

        for line in lines:
            if (pm := _PAYMENT_RE.search(line)) and not payment_method:
                payment_method = pm.group(1).upper()
                card_last4 = pm.group(2)

            if sub := _SUBTOTAL_RE.search(line):
                subtotal = Money(abs(safe_decimal(sub.group(1))), currency)
                continue
            if disc := _DISCOUNT_RE.search(line):
                discount = Money(abs(safe_decimal(disc.group(1))), currency)
                continue
            if tip_m := _TIP_RE.search(line):
                tip = Money(abs(safe_decimal(tip_m.group(1))), currency)
                continue
            if tax_m := _TAX_RE.search(line):
                if "invoice" not in line.lower():
                    taxes.append(
                        TaxLine(
                            label=tax_m.group(1).upper(),
                            rate=tax_m.group(2),
                            amount=Money(abs(safe_decimal(tax_m.group(3))), currency),
                        )
                    )
                continue
            if tot_m := _TOTAL_RE.match(line):
                total = Money(abs(safe_decimal(tot_m.group(1))), currency)
                continue
            if _SKIP_LINE_RE.search(line):
                continue

            if m1 := _ITEM_QTY_PRICE_RE.match(line):
                qty = safe_decimal(m1.group("qty"))
                unit = Money(safe_decimal(m1.group("unit")), currency)
                line_total = Money(safe_decimal(m1.group("total")), currency)
                items.append(
                    ReceiptLineItem(
                        description=normalize_whitespace(m1.group("desc")),
                        quantity=qty,
                        unit_price=unit,
                        total=line_total,
                    )
                )
                continue

            if m2 := _ITEM_DESC_PRICE_RE.match(line):
                desc = normalize_whitespace(m2.group("desc"))
                if desc.lower() in {"total", "subtotal", "tax", "tip", "cash", "change"}:
                    continue
                if not re.search(r"[A-Za-z]", desc):
                    continue
                qty = safe_decimal(m2.group("qty")) if m2.group("qty") else Decimal("1")
                unit = Money(safe_decimal(m2.group("unit")), currency) if m2.group("unit") else None
                line_total = Money(safe_decimal(m2.group("total")), currency)
                flag = m2.group("flag")
                items.append(
                    ReceiptLineItem(
                        description=desc,
                        quantity=qty,
                        unit_price=unit,
                        total=line_total,
                        taxable=(flag == "T") if flag else None,
                    )
                )

        if total is None and items:
            total = Money(
                (subtotal.amount if subtotal else sum((i.total.amount for i in items), Decimal("0")))
                - (discount.amount if discount else Decimal("0"))
                + sum((t.amount.amount for t in taxes), Decimal("0"))
                + (tip.amount if tip else Decimal("0")),
                currency,
            )

        return ParsedReceipt(
            merchant=merchant,
            receipt_date=receipt_date,
            currency=currency,
            items=items,
            subtotal=subtotal,
            discount=discount,
            taxes=taxes,
            tip=tip,
            total=total,
            payment_method=payment_method,
            card_last4=card_last4,
        )

    def to_transaction(self, receipt: ParsedReceipt, *, account_id: str) -> Transaction:
        amount = receipt.total if receipt.total is not None else receipt.items_sum
        return Transaction(
            account_id=account_id,
            posted_date=receipt.receipt_date or date.today(),
            amount=amount,
            direction=TransactionDirection.DEBIT,
            description=receipt.merchant,
            merchant=receipt.merchant,
            source="receipt",
            raw_payload={
                "item_count": len(receipt.items),
                "reconciled": receipt.is_reconciled,
                "tax_total": str(receipt.tax_total.amount),
                "payment_method": receipt.payment_method,
                "card_last4": receipt.card_last4,
            },
        )


class ReceiptImporter(BaseStatementImporter):
    """Wrap ``ReceiptParser`` in the standard ``StatementImporter`` interface."""

    source_format = SourceFormat.RECEIPT
    extensions = (".rcpt", ".receipt")

    def _sniff(self, sample: str) -> bool:
        upper = sample.upper()
        return "SUBTOTAL" in upper and "TOTAL" in upper

    def _parse_text(self, text: str, context: ImportContext) -> ImportResult:
        parser = ReceiptParser(
            default_currency=context.default_currency,
            date_order=context.date_order,
        )
        receipt = parser.parse(text)
        txn = parser.to_transaction(receipt, account_id=context.account_id)
        warnings: list[str] = []
        if receipt.is_reconciled is False:
            warnings.append(
                f"Receipt total {receipt.total} does not match computed total {receipt.computed_total}"
            )
        metadata = StatementMetadata(
            source_format=SourceFormat.RECEIPT,
            currency=receipt.currency,
            period_start=txn.posted_date,
            period_end=txn.posted_date,
            extra={"reconciled": receipt.is_reconciled, "items": len(receipt.items)},
        )
        return ImportResult(metadata=metadata, transactions=[txn], warnings=warnings)


__all__ = [
    "ParsedReceipt",
    "ReceiptImporter",
    "ReceiptLineItem",
    "ReceiptParser",
    "TaxLine",
]
