"""Unit tests for monetary arithmetic and double-entry ledger invariants."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_EVEN
from typing import Dict, List

import pytest


@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: str = "USD"

    def __post_init__(self) -> None:
        object.__setattr__(self, "amount", self.amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN))
        object.__setattr__(self, "currency", self.currency.upper())

    def _assert_same_currency(self, other: "Money") -> None:
        if self.currency != other.currency:
            raise ValueError(f"Currency mismatch: {self.currency} != {other.currency}")

    def __add__(self, other: "Money") -> "Money":
        self._assert_same_currency(other)
        return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: "Money") -> "Money":
        self._assert_same_currency(other)
        return Money(self.amount - other.amount, self.currency)


@dataclass(frozen=True)
class Posting:
    account: str
    debit: Decimal = Decimal("0.00")
    credit: Decimal = Decimal("0.00")


class Ledger:
    def __init__(self) -> None:
        self.entries: List[List[Posting]] = []
        self.balances: Dict[str, Decimal] = {}

    def post_journal(self, postings: List[Posting]) -> None:
        if len(postings) < 2:
            raise ValueError("Journal entry requires at least two postings")
        total_debit = sum((p.debit for p in postings), Decimal("0.00"))
        total_credit = sum((p.credit for p in postings), Decimal("0.00"))
        if total_debit <= Decimal("0.00") or total_debit != total_credit:
            raise ValueError(f"Unbalanced journal entry: DR={total_debit} CR={total_credit}")
        self.entries.append(postings)
        for p in postings:
            self.balances[p.account] = self.balances.get(p.account, Decimal("0.00")) + p.debit - p.credit

    def trial_balance(self) -> Decimal:
        return sum(self.balances.values(), Decimal("0.00"))


def test_money_bankers_rounding_and_precision() -> None:
    assert Money(Decimal("10.125")).amount == Decimal("10.12")
    assert Money(Decimal("10.135")).amount == Decimal("10.14")
    total = Money(Decimal("0.10")) + Money(Decimal("0.20"))
    assert total == Money(Decimal("0.30"))


def test_money_rejects_currency_mismatch() -> None:
    with pytest.raises(ValueError, match="Currency mismatch"):
        _ = Money(Decimal("10.00"), "USD") + Money(Decimal("5.00"), "EUR")


def test_double_entry_journal_balances_to_zero() -> None:
    ledger = Ledger()
    ledger.post_journal([Posting("assets:checking", debit=Decimal("5200.00")), Posting("income:salary", credit=Decimal("5200.00"))])
    ledger.post_journal([Posting("expenses:rent", debit=Decimal("2100.00")), Posting("assets:checking", credit=Decimal("2100.00"))])
    ledger.post_journal(
        [
            Posting("expenses:groceries", debit=Decimal("80.00")),
            Posting("expenses:household", debit=Decimal("20.00")),
            Posting("liabilities:credit_card", credit=Decimal("100.00")),
        ]
    )
    assert ledger.trial_balance() == Decimal("0.00")
    assert ledger.balances["assets:checking"] == Decimal("3100.00")
    assert ledger.balances["liabilities:credit_card"] == Decimal("-100.00")


def test_unbalanced_journal_is_rejected() -> None:
    ledger = Ledger()
    with pytest.raises(ValueError, match="Unbalanced"):
        ledger.post_journal([Posting("expenses:dining", debit=Decimal("50.00")), Posting("assets:checking", credit=Decimal("49.99"))])
