"""Refund, return, reversal, and chargeback pairing engine."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
import re
from typing import Iterable, Sequence

_CENT = Decimal("0.01")
_CHARGEBACK_RE = re.compile(
    r"\b(?:CHARGEBACK|DISPUTE|PROVISIONAL\s+CREDIT|FRAUD\s+CLAIM|CBK)\b",
    re.IGNORECASE,
)
_REVERSAL_RE = re.compile(r"\b(?:REVERSAL|VOID|CANCELLED|CANCELED|REV\b)\b", re.IGNORECASE)
_REFUND_RE = re.compile(r"\b(?:REFUND|RETURN|CREDIT|REIMBURSE|ADJ)\b", re.IGNORECASE)


class RefundType(str, Enum):
    """Classification of a matched credit relative to its original debit."""

    FULL = "full"
    PARTIAL = "partial"
    CHARGEBACK = "chargeback"
    REVERSAL = "reversal"


@dataclass(frozen=True)
class RefundLedgerEntry:
    """Normalized transaction entry consumed by the refund pairing engine."""

    transaction_id: str
    account_id: str
    merchant_key: str
    posted_date: date
    amount: Decimal  # negative debit, positive credit/refund
    description: str
    category: str = "Uncategorized"


@dataclass(frozen=True)
class RefundPair:
    """Link between an original purchase and one refund/chargeback credit."""

    purchase: RefundLedgerEntry
    refund: RefundLedgerEntry
    refund_type: RefundType
    refunded_amount: Decimal
    days_elapsed: int
    confidence: float


@dataclass(frozen=True)
class RefundReport:
    """Aggregated result of refund pairing across a transaction batch."""

    pairs: tuple[RefundPair, ...]
    unmatched_refunds: tuple[RefundLedgerEntry, ...]
    net_spend_by_purchase: dict[str, Decimal]
    category_credits: dict[str, Decimal]
    total_refunded: Decimal


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _classify_refund_type(
    purchase_abs: Decimal,
    refund_amt: Decimal,
    description: str,
    days_elapsed: int,
) -> RefundType:
    if _CHARGEBACK_RE.search(description):
        return RefundType.CHARGEBACK
    if _REVERSAL_RE.search(description) and days_elapsed <= 5 and refund_amt == purchase_abs:
        return RefundType.REVERSAL
    if abs(purchase_abs - refund_amt) <= _CENT:
        return RefundType.FULL
    return RefundType.PARTIAL


def _looks_like_refund(entry: RefundLedgerEntry) -> bool:
    if entry.amount <= 0:
        return False
    return bool(
        _REFUND_RE.search(entry.description)
        or _CHARGEBACK_RE.search(entry.description)
        or _REVERSAL_RE.search(entry.description)
    )


class RefundPairingEngine:
    """Match merchant refunds and chargebacks against prior debit transactions."""

    def __init__(
        self,
        return_window_days: int = 120,
        require_same_account: bool = True,
        allow_partial_refunds: bool = True,
    ) -> None:
        if return_window_days < 1:
            raise ValueError("return_window_days must be positive")
        self.return_window_days = return_window_days
        self.require_same_account = require_same_account
        self.allow_partial_refunds = allow_partial_refunds

    def pair(self, entries: Iterable[RefundLedgerEntry]) -> RefundReport:
        """Pair positive merchant credits with eligible prior debit charges."""
        all_entries = list(entries)
        purchases_by_merchant: dict[str, list[RefundLedgerEntry]] = defaultdict(list)
        remaining_by_purchase: dict[str, Decimal] = {}
        credits: list[RefundLedgerEntry] = []

        for entry in all_entries:
            if entry.amount < 0:
                purchases_by_merchant[entry.merchant_key].append(entry)
                remaining_by_purchase[entry.transaction_id] = abs(entry.amount)
            elif entry.amount > 0:
                credits.append(entry)

        for key in purchases_by_merchant:
            purchases_by_merchant[key].sort(key=lambda t: (t.posted_date, t.transaction_id))
        credits.sort(key=lambda t: (t.posted_date, t.transaction_id))

        pairs: list[RefundPair] = []
        unmatched: list[RefundLedgerEntry] = []
        category_credits: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))

        for credit in credits:
            candidates = purchases_by_merchant.get(credit.merchant_key, [])
            best: tuple[float, int, RefundLedgerEntry] | None = None
            for purchase in candidates:
                if self.require_same_account and purchase.account_id != credit.account_id:
                    continue
                days_elapsed = (credit.posted_date - purchase.posted_date).days
                if days_elapsed < 0 or days_elapsed > self.return_window_days:
                    continue
                remaining = remaining_by_purchase[purchase.transaction_id]
                if remaining + _CENT < credit.amount:
                    continue
                is_exact = abs(remaining - credit.amount) <= _CENT
                if not is_exact and not self.allow_partial_refunds:
                    continue

                score = 0.0
                if is_exact:
                    score += 0.55
                else:
                    ratio = float(credit.amount / max(remaining, _CENT))
                    score += 0.25 + 0.20 * min(1.0, ratio)

                score += max(0.0, 0.25 * (1.0 - days_elapsed / self.return_window_days))
                if _looks_like_refund(credit):
                    score += 0.20
                if best is None or score > best[0] or (score == best[0] and days_elapsed < best[1]):
                    best = (score, days_elapsed, purchase)

            if best is None:
                if _looks_like_refund(credit):
                    unmatched.append(credit)
                continue

            score, days_elapsed, matched_purchase = best
            refund_amt = _quantize(credit.amount)
            remaining_by_purchase[matched_purchase.transaction_id] = max(
                Decimal("0.00"),
                _quantize(remaining_by_purchase[matched_purchase.transaction_id] - refund_amt),
            )
            refund_type = _classify_refund_type(
                abs(matched_purchase.amount),
                refund_amt,
                credit.description,
                days_elapsed,
            )
            pairs.append(
                RefundPair(
                    purchase=matched_purchase,
                    refund=credit,
                    refund_type=refund_type,
                    refunded_amount=refund_amt,
                    days_elapsed=days_elapsed,
                    confidence=round(min(1.0, score), 4),
                )
            )
            category_credits[matched_purchase.category] += refund_amt

        total_refunded = _quantize(sum((p.refunded_amount for p in pairs), Decimal("0.00")))
        return RefundReport(
            pairs=tuple(pairs),
            unmatched_refunds=tuple(unmatched),
            net_spend_by_purchase={k: _quantize(v) for k, v in remaining_by_purchase.items()},
            category_credits={k: _quantize(v) for k, v in category_credits.items()},
            total_refunded=total_refunded,
        )

    @staticmethod
    def net_category_spend(
        entries: Sequence[RefundLedgerEntry],
        report: RefundReport,
    ) -> dict[str, Decimal]:
        """Compute category-level net outflows after subtracting paired refunds."""
        totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        for entry in entries:
            if entry.amount < 0:
                totals[entry.category] += report.net_spend_by_purchase.get(
                    entry.transaction_id, abs(entry.amount)
                )
        return {k: _quantize(v) for k, v in totals.items()}
