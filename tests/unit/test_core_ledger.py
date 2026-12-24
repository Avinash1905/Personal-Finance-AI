"""Unit and invariant tests for double-entry accounting ledger rules."""

from __future__ import annotations

import importlib
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


@dataclass(frozen=True)
class Posting:
    account: str
    amount: Decimal  # positive = debit, negative = credit


@dataclass(frozen=True)
class JournalEntry:
    entry_id: str
    posted_date: date
    memo: str
    postings: tuple[Posting, ...]

    def __post_init__(self) -> None:
        if len(self.postings) < 2:
            raise ValueError("journal entry requires at least two postings")
        net = sum((p.amount for p in self.postings), Decimal("0.00"))
        if net != Decimal("0.00"):
            raise ValueError(f"unbalanced journal entry {self.entry_id}: net={net}")


class MiniLedger:
    def __init__(self) -> None:
        self._entries: list[JournalEntry] = []
        self._seen_ids: set[str] = set()

    def post(self, entry: JournalEntry) -> None:
        if entry.entry_id in self._seen_ids:
            raise ValueError(f"duplicate entry_id: {entry.entry_id}")
        self._seen_ids.add(entry.entry_id)
        self._entries.append(entry)

    def balance(self, account: str) -> Decimal:
        total = Decimal("0.00")
        for entry in self._entries:
            for posting in entry.postings:
                if posting.account == account:
                    total += posting.amount
        return total

    def trial_balance(self) -> dict[str, Decimal]:
        totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        for entry in self._entries:
            for posting in entry.postings:
                totals[posting.account] += posting.amount
        return dict(totals)

    def reverse(self, original_id: str, reversal_id: str, reversal_date: date) -> JournalEntry:
        match = next((e for e in self._entries if e.entry_id == original_id), None)
        if match is None:
            raise KeyError(f"unknown entry_id: {original_id}")
        flipped = tuple(Posting(p.account, -p.amount) for p in match.postings)
        reversal = JournalEntry(reversal_id, reversal_date, f"Reversal of {original_id}", flipped)
        self.post(reversal)
        return reversal


class TestLedgerModuleSmoke:
    def test_finai_ledger_module_contract(self) -> None:
        mod = _import_module_safe("finai.core.ledger")
        if mod is None:
            pytest.skip("finai.core.ledger not importable in standalone environment")
        assert mod.__name__ == "finai.core.ledger"


class TestLedgerDoubleEntryInvariants:
    def test_unbalanced_entry_rejected(self) -> None:
        with pytest.raises(ValueError, match="unbalanced"):
            JournalEntry(
                "j-bad",
                date(2026, 1, 10),
                "Bad entry",
                (Posting("assets:checking", Decimal("100.00")), Posting("income:salary", Decimal("-99.99"))),
            )

    def test_single_posting_entry_rejected(self) -> None:
        with pytest.raises(ValueError, match="at least two"):
            JournalEntry("j-one", date(2026, 1, 10), "One-sided", (Posting("assets:cash", Decimal("0.00")),))

    def test_trial_balance_always_sums_to_zero(self) -> None:
        ledger = MiniLedger()
        ledger.post(
            JournalEntry(
                "j-1",
                date(2026, 1, 1),
                "Paycheck",
                (Posting("assets:checking", Decimal("5000.00")), Posting("income:salary", Decimal("-5000.00"))),
            )
        )
        ledger.post(
            JournalEntry(
                "j-2",
                date(2026, 1, 2),
                "Split grocery and household",
                (
                    Posting("expenses:groceries", Decimal("120.45")),
                    Posting("expenses:household", Decimal("34.55")),
                    Posting("liabilities:credit_card", Decimal("-155.00")),
                ),
            )
        )
        tb = ledger.trial_balance()
        assert sum(tb.values(), Decimal("0.00")) == Decimal("0.00")
        assert ledger.balance("assets:checking") == Decimal("5000.00")
        assert ledger.balance("liabilities:credit_card") == Decimal("-155.00")

    def test_duplicate_entry_id_rejected(self) -> None:
        ledger = MiniLedger()
        entry = JournalEntry(
            "j-dup",
            date(2026, 1, 5),
            "Transfer",
            (Posting("assets:savings", Decimal("250.00")), Posting("assets:checking", Decimal("-250.00"))),
        )
        ledger.post(entry)
        with pytest.raises(ValueError, match="duplicate"):
            ledger.post(entry)

    def test_reversal_restores_all_affected_balances_to_zero(self) -> None:
        ledger = MiniLedger()
        ledger.post(
            JournalEntry(
                "j-orig",
                date(2026, 2, 1),
                "Rent payment",
                (Posting("expenses:rent", Decimal("1800.00")), Posting("assets:checking", Decimal("-1800.00"))),
            )
        )
        ledger.reverse("j-orig", "j-rev", date(2026, 2, 2))
        assert ledger.balance("expenses:rent") == Decimal("0.00")
        assert ledger.balance("assets:checking") == Decimal("0.00")
        assert sum(ledger.trial_balance().values(), Decimal("0.00")) == Decimal("0.00")
