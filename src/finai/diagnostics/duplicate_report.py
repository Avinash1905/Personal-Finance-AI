"""Exact and near-duplicate transaction detection diagnostic module.

Flags duplicate imports sharing identical account, date, amount, and normalized
merchant text, as well as fuzzy duplicates caused by pending-to-posted date
shifts or minor merchant descriptor edits.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from difflib import SequenceMatcher
import re
from typing import Sequence

from finai.diagnostics import DiagnosticReport, DiagnosticStatus

CENT = Decimal("0.01")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def normalize_merchant(name: str) -> str:
    """Normalize merchant text by removing punctuation, digits, and spacing."""
    lowered = re.sub(r"[^a-z\s]", " ", name.lower())
    return " ".join(lowered.split())


@dataclass(frozen=True)
class TxnCandidate:
    """Minimal transaction descriptor evaluated for duplicate clusters."""

    transaction_id: str
    account_id: str
    posted_date: date
    amount: Decimal
    merchant: str


@dataclass(frozen=True)
class DuplicatePair:
    """Pair of transactions suspected to represent the same underlying charge."""

    first_id: str
    second_id: str
    kind: str  # "exact" or "fuzzy"
    confidence: Decimal
    reason: str


def detect_duplicates(
    transactions: Sequence[TxnCandidate],
    *,
    max_day_gap: int = 2,
    similarity_threshold: float = 0.80,
) -> list[DuplicatePair]:
    """Identify exact and fuzzy duplicate transaction pairs within each account."""
    by_acct_amt: dict[tuple[str, Decimal], list[TxnCandidate]] = defaultdict(list)
    for txn in transactions:
        by_acct_amt[(txn.account_id, _q2(txn.amount))].append(txn)

    pairs: list[DuplicatePair] = []
    for (_, amount), group in sorted(by_acct_amt.items()):
        if len(group) < 2:
            continue
        ordered = sorted(group, key=lambda t: (t.posted_date, t.transaction_id))
        for i in range(len(ordered)):
            for j in range(i + 1, len(ordered)):
                a, b = ordered[i], ordered[j]
                day_gap = abs((b.posted_date - a.posted_date).days)
                if day_gap > max_day_gap:
                    break
                norm_a = normalize_merchant(a.merchant)
                norm_b = normalize_merchant(b.merchant)
                ratio = SequenceMatcher(None, norm_a, norm_b).ratio()

                if day_gap == 0 and norm_a == norm_b:
                    pairs.append(
                        DuplicatePair(
                            first_id=a.transaction_id,
                            second_id=b.transaction_id,
                            kind="exact",
                            confidence=Decimal("1.00"),
                            reason=f"Same account, date ({a.posted_date}), amount ({amount}), and merchant.",
                        )
                    )
                elif ratio >= similarity_threshold:
                    pairs.append(
                        DuplicatePair(
                            first_id=a.transaction_id,
                            second_id=b.transaction_id,
                            kind="fuzzy",
                            confidence=Decimal(f"{ratio:.2f}"),
                            reason=(
                                f"Amount ({amount}) matches within {day_gap} day(s) "
                                f"with merchant similarity {ratio:.2f}."
                            ),
                        )
                    )
    return pairs


def build_duplicate_report(
    transactions: Sequence[TxnCandidate],
    *,
    max_day_gap: int = 2,
) -> tuple[DiagnosticReport, list[DuplicatePair]]:
    """Run duplicate detection and return a formatted diagnostic report."""
    pairs = detect_duplicates(transactions, max_day_gap=max_day_gap)
    report = DiagnosticReport(suite="duplicate_transactions")
    if not pairs:
        report.add(
            "duplicates",
            DiagnosticStatus.OK,
            f"Scanned {len(transactions)} transaction(s); no duplicates found.",
        )
        return report, pairs

    exact_count = sum(1 for p in pairs if p.kind == "exact")
    status = DiagnosticStatus.FAIL if exact_count > 0 else DiagnosticStatus.WARN
    report.add(
        "duplicates",
        status,
        f"Found {len(pairs)} potential duplicate pair(s) ({exact_count} exact).",
        detail=", ".join(f"{p.first_id}<->{p.second_id}" for p in pairs[:5]),
    )
    return report, pairs
