"""Bank-statement vs. internal-ledger reconciliation audit diagnostics.

Matches external statement lines against internal ledger transactions using
exact amount and date-tolerance windows, surfacing missing entries, orphan
bookings, and cumulative balance drift.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Sequence

from finai.diagnostics import DiagnosticReport, DiagnosticStatus

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class ReconItem:
    """Transaction record from either a bank statement or internal ledger."""

    ref_id: str
    posted_date: date
    amount: Decimal
    description: str


@dataclass
class ReconciliationResult:
    """Detailed reconciliation outcome between bank and ledger records."""

    matched_pairs: list[tuple[str, str]] = field(default_factory=list)
    missing_in_ledger: list[ReconItem] = field(default_factory=list)
    unmatched_in_ledger: list[ReconItem] = field(default_factory=list)
    bank_total: Decimal = ZERO
    ledger_total: Decimal = ZERO
    difference: Decimal = ZERO


def reconcile_streams(
    bank_items: Sequence[ReconItem],
    ledger_items: Sequence[ReconItem],
    *,
    date_tolerance_days: int = 3,
) -> ReconciliationResult:
    """Match bank statement items to internal ledger rows with date slack."""
    available_ledger = list(ledger_items)
    matched: list[tuple[str, str]] = []
    missing: list[ReconItem] = []

    for b_item in sorted(bank_items, key=lambda r: (r.posted_date, r.ref_id)):
        b_amt = _q2(b_item.amount)
        best_idx: int | None = None
        best_gap = date_tolerance_days + 1

        for idx, l_item in enumerate(available_ledger):
            if _q2(l_item.amount) != b_amt:
                continue
            gap = abs((l_item.posted_date - b_item.posted_date).days)
            if gap <= date_tolerance_days and gap < best_gap:
                best_gap = gap
                best_idx = idx

        if best_idx is not None:
            l_match = available_ledger.pop(best_idx)
            matched.append((b_item.ref_id, l_match.ref_id))
        else:
            missing.append(b_item)

    bank_sum = _q2(sum((i.amount for i in bank_items), ZERO))
    ledger_sum = _q2(sum((i.amount for i in ledger_items), ZERO))
    return ReconciliationResult(
        matched_pairs=matched,
        missing_in_ledger=missing,
        unmatched_in_ledger=available_ledger,
        bank_total=bank_sum,
        ledger_total=ledger_sum,
        difference=_q2(bank_sum - ledger_sum),
    )


def build_reconciliation_diagnostic(
    account_id: str,
    bank_items: Sequence[ReconItem],
    ledger_items: Sequence[ReconItem],
    *,
    date_tolerance_days: int = 3,
) -> tuple[DiagnosticReport, ReconciliationResult]:
    """Run reconciliation and translate findings into a ``DiagnosticReport``."""
    result = reconcile_streams(
        bank_items, ledger_items, date_tolerance_days=date_tolerance_days
    )
    report = DiagnosticReport(suite=f"reconciliation:{account_id}")

    if result.difference == ZERO and not result.missing_in_ledger and not result.unmatched_in_ledger:
        report.add(
            "reconciliation_balance",
            DiagnosticStatus.OK,
            f"Account '{account_id}' reconciled ({len(result.matched_pairs)} matched).",
        )
    else:
        status = DiagnosticStatus.FAIL if result.difference != ZERO else DiagnosticStatus.WARN
        report.add(
            "reconciliation_balance",
            status,
            f"Balance diff={result.difference} (bank={result.bank_total}, ledger={result.ledger_total}).",
            detail=(
                f"Matched={len(result.matched_pairs)}, "
                f"missing_in_ledger={len(result.missing_in_ledger)}, "
                f"unmatched_in_ledger={len(result.unmatched_in_ledger)}."
            ),
        )
    return report, result
