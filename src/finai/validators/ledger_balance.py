"""Double-entry ledger integrity and trial-balance validator.

Enforces the fundamental accounting invariant (debits equal credits) per
journal entry, per currency, and across the entire ledger, while rejecting
single-leg entries, negative posting values, and mixed-currency imbalances.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Sequence

from finai.validators import Severity, ValidationReport

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class PostingLeg:
    """Single debit or credit line inside a double-entry journal entry."""

    account_id: str
    side: str  # "debit" or "credit"
    amount: Decimal
    currency: str = "USD"


@dataclass(frozen=True)
class JournalEntry:
    """Atomic collection of posting legs recorded at the same moment."""

    entry_id: str
    posted_date: str
    description: str
    legs: tuple[PostingLeg, ...]


def validate_journal_entry(entry: JournalEntry) -> ValidationReport:
    """Validate double-entry invariants for a single journal entry."""
    report = ValidationReport(validator="journal_entry_validator")

    if len(entry.legs) < 2:
        report.add(
            "ledger_insufficient_legs",
            f"Journal entry '{entry.entry_id}' must contain at least 2 posting legs.",
            field="legs",
            context={"entry_id": entry.entry_id},
        )
        return report

    debits: dict[str, Decimal] = defaultdict(lambda: ZERO)
    credits: dict[str, Decimal] = defaultdict(lambda: ZERO)
    seen_accounts: set[str] = set()

    for idx, leg in enumerate(entry.legs):
        if not leg.account_id.strip():
            report.add(
                "ledger_empty_account",
                f"Leg {idx} in entry '{entry.entry_id}' has an empty account_id.",
                field=f"legs[{idx}].account_id",
            )
        if leg.amount <= ZERO:
            report.add(
                "ledger_non_positive_leg",
                f"Leg {idx} amount must be strictly positive, got {leg.amount}.",
                field=f"legs[{idx}].amount",
            )
        side = leg.side.lower().strip()
        ccy = leg.currency.upper().strip()
        if side == "debit":
            debits[ccy] += _q2(leg.amount)
        elif side == "credit":
            credits[ccy] += _q2(leg.amount)
        else:
            report.add(
                "ledger_invalid_side",
                f"Leg {idx} side must be 'debit' or 'credit', got {leg.side!r}.",
                field=f"legs[{idx}].side",
            )
        seen_accounts.add(leg.account_id)

    for ccy in sorted(set(debits.keys()) | set(credits.keys())):
        d_total = _q2(debits[ccy])
        c_total = _q2(credits[ccy])
        if d_total != c_total:
            diff = _q2(d_total - c_total)
            report.add(
                "ledger_unbalanced_entry",
                f"Entry '{entry.entry_id}' is unbalanced in {ccy}: debits={d_total}, credits={c_total} (diff={diff}).",
                field="legs",
                context={"entry_id": entry.entry_id, "currency": ccy, "diff": str(diff)},
            )

    if len(seen_accounts) == 1:
        report.add(
            "ledger_self_transfer",
            f"Entry '{entry.entry_id}' debits and credits the same account.",
            field="legs",
            severity=Severity.WARNING,
            context={"entry_id": entry.entry_id},
        )

    return report


def validate_trial_balance(entries: Sequence[JournalEntry]) -> tuple[ValidationReport, dict[str, Decimal]]:
    """Validate every entry and compute net debit-minus-credit trial balance per currency."""
    report = ValidationReport(validator="trial_balance_validator")
    net_by_ccy: dict[str, Decimal] = defaultdict(lambda: ZERO)
    seen_ids: set[str] = set()

    for entry in entries:
        if entry.entry_id in seen_ids:
            report.add(
                "ledger_duplicate_entry_id",
                f"Duplicate journal entry_id detected: '{entry.entry_id}'.",
                field="entry_id",
            )
        seen_ids.add(entry.entry_id)
        report.merge(validate_journal_entry(entry))
        for leg in entry.legs:
            ccy = leg.currency.upper().strip()
            if leg.side.lower().strip() == "debit":
                net_by_ccy[ccy] += _q2(leg.amount)
            elif leg.side.lower().strip() == "credit":
                net_by_ccy[ccy] -= _q2(leg.amount)

    final_balances = {k: _q2(v) for k, v in sorted(net_by_ccy.items())}
    for ccy, net in final_balances.items():
        if net != ZERO:
            report.add(
                "trial_balance_nonzero",
                f"Trial balance in {ccy} is non-zero ({net}).",
                context={"currency": ccy, "net": str(net)},
            )
    return report, final_balances
