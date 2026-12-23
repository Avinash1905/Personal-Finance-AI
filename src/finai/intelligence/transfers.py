"""Internal transfer and credit card payment matching engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum
import re
from typing import Iterable, Sequence

_TRANSFER_RE = re.compile(
    r"\b(?:TRANSFER|XFER|ONLINE\s+PMT|ACH\s+TRANSFER|INTERNAL|SWEEP|ZELLE)\b",
    re.IGNORECASE,
)
_CARD_PAYMENT_RE = re.compile(
    r"\b(?:AUTOPAY|PAYMENT\s+THANK\s+YOU|CRCARDPMT|CARD\s+PMT|CC\s+PAYMENT|"
    r"CHASE\s+CREDIT\s+CRD|AMEX\s+EPAYMENT|CAPITAL\s+ONE\s+MOBILE|CITI\s+AUTOPAY|"
    r"DISCOVER\s+E-PAYMENT)\b",
    re.IGNORECASE,
)


class AccountKind(str, Enum):
    """High-level account types used for transfer compatibility rules."""

    CHECKING = "checking"
    SAVINGS = "savings"
    CREDIT_CARD = "credit_card"
    BROKERAGE = "brokerage"
    LOAN = "loan"


@dataclass(frozen=True)
class TransferLedgerEntry:
    """Single transaction entry considered during transfer pairing."""

    transaction_id: str
    account_id: str
    account_kind: AccountKind
    posted_date: date
    amount: Decimal  # negative outflow, positive inflow
    description: str


@dataclass(frozen=True)
class TransferMatch:
    """Paired debit and credit representing a single internal transfer."""

    outflow: TransferLedgerEntry
    inflow: TransferLedgerEntry
    match_kind: str  # "internal_transfer" or "card_payment"
    amount: Decimal
    day_gap: int
    confidence: float
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class TransferReport:
    """Summary of matched transfers and unmatched transfer-like entries."""

    matches: tuple[TransferMatch, ...]
    unmatched_candidates: tuple[TransferLedgerEntry, ...]
    excluded_transaction_ids: frozenset[str]
    total_matched_volume: Decimal


def _is_transfer_like(entry: TransferLedgerEntry) -> bool:
    return bool(
        _TRANSFER_RE.search(entry.description) or _CARD_PAYMENT_RE.search(entry.description)
    )


def _classify_pair(
    outflow: TransferLedgerEntry,
    inflow: TransferLedgerEntry,
) -> str:
    if inflow.account_kind == AccountKind.CREDIT_CARD or (
        _CARD_PAYMENT_RE.search(outflow.description) or _CARD_PAYMENT_RE.search(inflow.description)
    ):
        return "card_payment"
    return "internal_transfer"


class TransferMatcher:
    """Pair opposite-sign entries across owned accounts to prevent double counting."""

    def __init__(
        self,
        max_settlement_days: int = 5,
        amount_tolerance: Decimal = Decimal("0.00"),
        min_confidence: float = 0.65,
    ) -> None:
        if max_settlement_days < 0:
            raise ValueError("max_settlement_days must be non-negative")
        if amount_tolerance < 0:
            raise ValueError("amount_tolerance must be non-negative")
        self.max_settlement_days = max_settlement_days
        self.amount_tolerance = amount_tolerance
        self.min_confidence = min_confidence

    def _score_candidate(
        self,
        outflow: TransferLedgerEntry,
        inflow: TransferLedgerEntry,
    ) -> tuple[float, int, tuple[str, ...]] | None:
        if outflow.account_id == inflow.account_id:
            return None
        if outflow.amount >= 0 or inflow.amount <= 0:
            return None

        amt_diff = abs(abs(outflow.amount) - inflow.amount)
        if amt_diff > self.amount_tolerance:
            return None

        day_gap = (inflow.posted_date - outflow.posted_date).days
        if abs(day_gap) > self.max_settlement_days:
            return None
        # Allow minor posting skew (inflow may post 1 day earlier on some cards).
        if day_gap < -1:
            return None

        reasons: list[str] = []
        score = 0.0

        if amt_diff == 0:
            score += 0.45
            reasons.append("exact_amount")
        else:
            score += 0.30
            reasons.append("tolerance_amount")

        abs_gap = abs(day_gap)
        if abs_gap == 0:
            score += 0.25
            reasons.append("same_day")
        elif abs_gap <= 2:
            score += 0.20
            reasons.append("near_day")
        else:
            score += max(0.05, 0.20 - 0.04 * (abs_gap - 2))
            reasons.append(f"gap_{abs_gap}d")

        out_hint = _is_transfer_like(outflow)
        in_hint = _is_transfer_like(inflow)
        if out_hint and in_hint:
            score += 0.25
            reasons.append("both_keyword_hints")
        elif out_hint or in_hint:
            score += 0.15
            reasons.append("single_keyword_hint")

        if (
            outflow.account_kind == AccountKind.CHECKING
            and inflow.account_kind in (AccountKind.SAVINGS, AccountKind.CREDIT_CARD, AccountKind.LOAN)
        ):
            score += 0.10
            reasons.append("account_kind_pair")
        elif (
            outflow.account_kind == AccountKind.SAVINGS
            and inflow.account_kind == AccountKind.CHECKING
        ):
            score += 0.10
            reasons.append("savings_to_checking")

        final = min(1.0, round(score, 4))
        if final < self.min_confidence:
            return None
        return final, day_gap, tuple(reasons)

    def match(self, entries: Iterable[TransferLedgerEntry]) -> TransferReport:
        """Match internal transfers and card payments using greedy optimal pairing."""
        all_entries = list(entries)
        outflows = [e for e in all_entries if e.amount < 0]
        inflows = [e for e in all_entries if e.amount > 0]

        candidates: list[tuple[float, int, Decimal, TransferLedgerEntry, TransferLedgerEntry, tuple[str, ...]]] = []
        for out_e in outflows:
            for in_e in inflows:
                scored = self._score_candidate(out_e, in_e)
                if scored is None:
                    continue
                conf, gap, reasons = scored
                candidates.append((conf, abs(gap), abs(out_e.amount), out_e, in_e, reasons))

        candidates.sort(key=lambda c: (-c[0], c[1], -c[2], c[3].transaction_id, c[4].transaction_id))

        used_ids: set[str] = set()
        matches: list[TransferMatch] = []
        for conf, _abs_gap, amt, out_e, in_e, reasons in candidates:
            if out_e.transaction_id in used_ids or in_e.transaction_id in used_ids:
                continue
            used_ids.add(out_e.transaction_id)
            used_ids.add(in_e.transaction_id)
            matches.append(
                TransferMatch(
                    outflow=out_e,
                    inflow=in_e,
                    match_kind=_classify_pair(out_e, in_e),
                    amount=amt,
                    day_gap=(in_e.posted_date - out_e.posted_date).days,
                    confidence=conf,
                    reasons=reasons,
                )
            )

        matches.sort(key=lambda m: (m.outflow.posted_date, m.outflow.transaction_id))
        unmatched = tuple(
            e for e in all_entries if e.transaction_id not in used_ids and _is_transfer_like(e)
        )
        total_volume = sum((m.amount for m in matches), Decimal("0.00"))
        return TransferReport(
            matches=tuple(matches),
            unmatched_candidates=unmatched,
            excluded_transaction_ids=frozenset(used_ids),
            total_matched_volume=total_volume,
        )

    @staticmethod
    def filter_non_transfers(
        entries: Sequence[TransferLedgerEntry],
        report: TransferReport,
    ) -> list[TransferLedgerEntry]:
        """Return entries excluding all paired internal transfer legs."""
        return [e for e in entries if e.transaction_id not in report.excluded_transaction_ids]
