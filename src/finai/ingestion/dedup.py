"""Exact, fingerprint, and fuzzy duplicate transaction detector."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from enum import StrEnum
from typing import TYPE_CHECKING

from finai.core.cache import content_hash

if TYPE_CHECKING:
    from collections.abc import Iterable

    from finai.core.models import Transaction

_NOISE_TOKEN_RE = re.compile(
    r"\b(pos|debit|credit|card|purchase|payment|upi|ach|neft|imps|rtgs|txn|ref|no|id|www|com|inc|llc|ltd|pvt)\b"
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_MULTISPACE_RE = re.compile(r"\s+")
_STORE_NUM_RE = re.compile(r"#\s*\d+\b|\b\d{4,}\b")


class MatchType(StrEnum):
    """Strategy that flagged two transactions as duplicates."""

    EXACT_ID = "exact_id"
    FINGERPRINT = "fingerprint"
    FUZZY = "fuzzy"


@dataclass(frozen=True, slots=True)
class DedupConfig:
    """Tuning knobs for duplicate detection."""

    date_window_days: int = 3
    fuzzy_threshold: float = 0.82
    amount_tolerance: float = 0.0
    require_same_account: bool = True
    require_same_direction: bool = True

    def __post_init__(self) -> None:
        if self.date_window_days < 0:
            raise ValueError("date_window_days must be >= 0")
        if not 0.0 <= self.fuzzy_threshold <= 1.0:
            raise ValueError("fuzzy_threshold must be within [0.0, 1.0]")
        if self.amount_tolerance < 0:
            raise ValueError("amount_tolerance must be >= 0")


@dataclass(frozen=True, slots=True)
class DuplicateMatch:
    """Pair linking an incoming candidate transaction to its matched record."""

    candidate: Transaction
    matched: Transaction
    match_type: MatchType
    score: float
    fingerprint: str


@dataclass(slots=True)
class DedupReport:
    """Summary returned by ``TransactionDeduplicator.deduplicate()``."""

    unique: list[Transaction] = field(default_factory=list)
    duplicates: list[DuplicateMatch] = field(default_factory=list)

    @property
    def total_input(self) -> int:
        return len(self.unique) + len(self.duplicates)

    @property
    def duplicate_ratio(self) -> float:
        return (len(self.duplicates) / self.total_input) if self.total_input else 0.0


def normalize_merchant_text(text: str) -> str:
    """Canonicalize a merchant/description string for fingerprinting and similarity."""
    lowered = text.lower()
    lowered = _STORE_NUM_RE.sub(" ", lowered)
    lowered = _NON_ALNUM_RE.sub(" ", lowered)
    lowered = _NOISE_TOKEN_RE.sub(" ", lowered)
    return _MULTISPACE_RE.sub(" ", lowered).strip()


def transaction_fingerprint(txn: Transaction) -> str:
    """Compute a deterministic SHA-256 fingerprint for a transaction."""
    normalized_desc = normalize_merchant_text(txn.merchant or txn.description)
    parts = (
        txn.account_id,
        txn.posted_date.isoformat(),
        txn.direction.value,
        txn.currency,
        str(txn.amount.amount),
        normalized_desc,
    )
    return content_hash("|".join(parts))


def merchant_similarity(left: str, right: str) -> float:
    """Blend token-set Jaccard overlap and edit-ratio similarity in ``[0, 1]``."""
    a = normalize_merchant_text(left)
    b = normalize_merchant_text(right)
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0

    seq_score = SequenceMatcher(None, a, b).ratio()
    tokens_a = set(a.split())
    tokens_b = set(b.split())
    jaccard = len(tokens_a & tokens_b) / len(tokens_a | tokens_b)
    return round((0.6 * seq_score) + (0.4 * jaccard), 4)


class TransactionDeduplicator:
    """Multi-stage duplicate detector supporting exact, fingerprint, and fuzzy rules."""

    def __init__(self, config: DedupConfig | None = None) -> None:
        self.config = config or DedupConfig()

    def _fuzzy_score(self, candidate: Transaction, existing: Transaction) -> float:
        if self.config.require_same_account and candidate.account_id != existing.account_id:
            return 0.0
        if self.config.require_same_direction and candidate.direction != existing.direction:
            return 0.0
        if candidate.currency != existing.currency:
            return 0.0

        day_delta = abs((candidate.posted_date - existing.posted_date).days)
        if day_delta > self.config.date_window_days:
            return 0.0

        amt_diff = abs(float(candidate.amount.amount - existing.amount.amount))
        if amt_diff > self.config.amount_tolerance:
            return 0.0

        desc_sim = merchant_similarity(
            candidate.merchant or candidate.description,
            existing.merchant or existing.description,
        )
        # Small decay for larger date separation inside the allowed window
        window = max(self.config.date_window_days, 1)
        date_factor = 1.0 - (0.08 * (day_delta / window))
        return round(desc_sim * date_factor, 4)

    def deduplicate(
        self,
        incoming: Iterable[Transaction],
        *,
        existing: Iterable[Transaction] = (),
    ) -> DedupReport:
        """Partition ``incoming`` into unique transactions and duplicate matches."""
        report = DedupReport()
        seen_ids: dict[tuple[str, str], Transaction] = {}
        seen_fps: dict[str, Transaction] = {}
        pool: list[Transaction] = []

        def index_tx(txn: Transaction, fp: str) -> None:
            if txn.external_id:
                seen_ids[(txn.account_id, txn.external_id)] = txn
            seen_fps[fp] = txn
            pool.append(txn)

        for txn in existing:
            index_tx(txn, transaction_fingerprint(txn))

        for candidate in incoming:
            fp = transaction_fingerprint(candidate)

            # Stage 1: exact provider external_id match within the same account
            if candidate.external_id and (candidate.account_id, candidate.external_id) in seen_ids:
                report.duplicates.append(
                    DuplicateMatch(
                        candidate=candidate,
                        matched=seen_ids[(candidate.account_id, candidate.external_id)],
                        match_type=MatchType.EXACT_ID,
                        score=1.0,
                        fingerprint=fp,
                    )
                )
                continue

            # Stage 2: deterministic content fingerprint match
            if fp in seen_fps:
                report.duplicates.append(
                    DuplicateMatch(
                        candidate=candidate,
                        matched=seen_fps[fp],
                        match_type=MatchType.FINGERPRINT,
                        score=1.0,
                        fingerprint=fp,
                    )
                )
                continue

            # Stage 3: fuzzy similarity match within date & amount window
            best_match: Transaction | None = None
            best_score = 0.0
            for prior in pool:
                score = self._fuzzy_score(candidate, prior)
                if score > best_score:
                    best_score = score
                    best_match = prior

            if best_match is not None and best_score >= self.config.fuzzy_threshold:
                report.duplicates.append(
                    DuplicateMatch(
                        candidate=candidate,
                        matched=best_match,
                        match_type=MatchType.FUZZY,
                        score=best_score,
                        fingerprint=fp,
                    )
                )
                continue

            report.unique.append(candidate)
            index_tx(candidate, fp)

        return report


__all__ = [
    "DedupConfig",
    "DedupReport",
    "DuplicateMatch",
    "MatchType",
    "TransactionDeduplicator",
    "merchant_similarity",
    "normalize_merchant_text",
    "transaction_fingerprint",
]
