"""Double-entry accounting ledger engine and trial balance reporting."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import StrEnum
from uuid import uuid4

from finai.core.exceptions import (
    AccountNotFoundError,
    CurrencyMismatchError,
    DuplicateAccountError,
    LedgerImbalanceError,
    ValidationError,
)
from finai.core.models import Account, AccountType
from finai.core.money import Money


class EntrySide(StrEnum):
    """Side of a double-entry posting line."""

    DEBIT = "debit"
    CREDIT = "credit"


@dataclass(frozen=True, slots=True)
class LedgerLine:
    """Immutable single debit or credit posting against an account."""

    account_id: str
    side: EntrySide
    amount: Money
    memo: str = ""

    def __post_init__(self) -> None:
        if not self.account_id.strip():
            raise ValidationError("LedgerLine.account_id must not be empty", field="account_id")
        if not self.amount.is_positive:
            raise ValidationError(
                "LedgerLine.amount must be strictly positive",
                field="amount",
                value=str(self.amount),
            )

    @classmethod
    def debit(cls, account_id: str, amount: Money, memo: str = "") -> LedgerLine:
        return cls(account_id=account_id, side=EntrySide.DEBIT, amount=amount, memo=memo)

    @classmethod
    def credit(cls, account_id: str, amount: Money, memo: str = "") -> LedgerLine:
        return cls(account_id=account_id, side=EntrySide.CREDIT, amount=amount, memo=memo)

    def invert(self) -> LedgerLine:
        flipped = EntrySide.CREDIT if self.side is EntrySide.DEBIT else EntrySide.DEBIT
        return LedgerLine(
            account_id=self.account_id,
            side=flipped,
            amount=self.amount,
            memo=f"Reversal: {self.memo}" if self.memo else "Reversal",
        )


@dataclass(frozen=True, slots=True)
class JournalEntry:
    """Balanced group of debit and credit postings committed atomically."""

    entry_date: date
    description: str
    lines: tuple[LedgerLine, ...]
    entry_id: str = field(default_factory=lambda: f"je_{uuid4().hex[:12]}")
    reference: str | None = None
    reverses_entry_id: str | None = None
    posted_at: datetime = field(default_factory=lambda: datetime.now(tz=UTC))
    metadata: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if len(self.lines) < 2:
            raise ValidationError("JournalEntry must contain at least two lines")

    @property
    def currencies(self) -> frozenset[str]:
        return frozenset(line.amount.currency for line in self.lines)

    def totals_by_currency(self) -> dict[str, tuple[Money, Money]]:
        """Return ``{currency: (total_debits, total_credits)}``."""
        totals: dict[str, list[Money]] = {}
        for line in self.lines:
            cur = line.amount.currency
            if cur not in totals:
                totals[cur] = [Money.zero(cur), Money.zero(cur)]
            if line.side is EntrySide.DEBIT:
                totals[cur][0] = totals[cur][0] + line.amount
            else:
                totals[cur][1] = totals[cur][1] + line.amount
        return {cur: (pair[0], pair[1]) for cur, pair in totals.items()}

    def is_balanced(self) -> bool:
        return all(debits == credits for debits, credits in self.totals_by_currency().values())

    def assert_balanced(self) -> None:
        for cur, (debits, credits) in self.totals_by_currency().items():
            if debits != credits:
                raise LedgerImbalanceError(str(debits.amount), str(credits.amount), cur)


@dataclass(frozen=True, slots=True)
class StatementLine:
    """Single row of an account statement with running balance."""

    entry_id: str
    entry_date: date
    description: str
    side: EntrySide
    amount: Money
    running_balance: Money
    memo: str = ""


@dataclass(frozen=True, slots=True)
class TrialBalanceRow:
    """Aggregated debit/credit totals and normal balance for one account."""

    account_id: str
    account_name: str
    account_type: AccountType
    currency: str
    debits: Money
    credits: Money
    net_balance: Money


@dataclass(frozen=True, slots=True)
class TrialBalance:
    """Snapshot proving debits equal credits across the chart of accounts."""

    as_of: date
    currency: str
    rows: tuple[TrialBalanceRow, ...]

    @property
    def total_debits(self) -> Money:
        total = Money.zero(self.currency)
        for row in self.rows:
            total = total + row.debits
        return total

    @property
    def total_credits(self) -> Money:
        total = Money.zero(self.currency)
        for row in self.rows:
            total = total + row.credits
        return total

    @property
    def is_balanced(self) -> bool:
        return self.total_debits == self.total_credits


class LedgerEngine:
    """Strict in-memory double-entry ledger engine."""

    def __init__(self) -> None:
        self._accounts: dict[str, Account] = {}
        self._entries: list[JournalEntry] = []
        self._entry_index: dict[str, JournalEntry] = {}
        self._reversed_ids: set[str] = set()

    def register_account(self, account: Account) -> Account:
        if account.account_id in self._accounts:
            raise DuplicateAccountError(
                f"Account already registered: {account.account_id}",
                context={"account_id": account.account_id},
            )
        self._accounts[account.account_id] = account
        return account

    def get_account(self, account_id: str) -> Account:
        if account_id not in self._accounts:
            raise AccountNotFoundError(account_id)
        return self._accounts[account_id]

    @property
    def accounts(self) -> list[Account]:
        return list(self._accounts.values())

    @property
    def entries(self) -> list[JournalEntry]:
        return list(self._entries)

    def post(self, entry: JournalEntry) -> JournalEntry:
        """Validate account existence, currency compatibility, and balance invariant."""
        entry.assert_balanced()
        for line in entry.lines:
            account = self.get_account(line.account_id)
            if line.amount.currency != account.currency:
                raise CurrencyMismatchError(account.currency, line.amount.currency)
        if entry.entry_id in self._entry_index:
            raise ValidationError(f"Journal entry already posted: {entry.entry_id}")
        self._entries.append(entry)
        self._entry_index[entry.entry_id] = entry
        if entry.reverses_entry_id:
            self._reversed_ids.add(entry.reverses_entry_id)
        return entry

    def post_simple(
        self,
        *,
        entry_date: date,
        description: str,
        debit_account_id: str,
        credit_account_id: str,
        amount: Money,
        reference: str | None = None,
    ) -> JournalEntry:
        """Convenience helper for standard two-line postings."""
        entry = JournalEntry(
            entry_date=entry_date,
            description=description,
            reference=reference,
            lines=(
                LedgerLine.debit(debit_account_id, amount),
                LedgerLine.credit(credit_account_id, amount),
            ),
        )
        return self.post(entry)

    def reverse_entry(self, entry_id: str, *, reversal_date: date | None = None) -> JournalEntry:
        """Create and post an offsetting entry that nullifies ``entry_id``."""
        if entry_id not in self._entry_index:
            raise ValidationError(f"Unknown journal entry: {entry_id}")
        if entry_id in self._reversed_ids:
            raise ValidationError(f"Journal entry already reversed: {entry_id}")
        original = self._entry_index[entry_id]
        reversal = JournalEntry(
            entry_date=reversal_date or original.entry_date,
            description=f"Reversal of {original.description}",
            reference=original.reference,
            reverses_entry_id=original.entry_id,
            lines=tuple(line.invert() for line in original.lines),
        )
        return self.post(reversal)

    def _apply_delta(self, account: Account, side: EntrySide, amount: Money) -> Money:
        if account.is_debit_normal:
            return amount if side is EntrySide.DEBIT else -amount
        return amount if side is EntrySide.CREDIT else -amount

    def account_balance(self, account_id: str, *, as_of: date | None = None) -> Money:
        """Compute the normal-sign balance for an account, optionally as of a date."""
        account = self.get_account(account_id)
        balance = account.opening_balance or Money.zero(account.currency)
        for entry in self._entries:
            if as_of is not None and entry.entry_date > as_of:
                continue
            for line in entry.lines:
                if line.account_id == account_id:
                    balance = balance + self._apply_delta(account, line.side, line.amount)
        return balance

    def account_statement(
        self,
        account_id: str,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[StatementLine]:
        """Generate chronological statement lines with running balance."""
        account = self.get_account(account_id)
        running = account.opening_balance or Money.zero(account.currency)
        ordered = sorted(self._entries, key=lambda e: (e.entry_date, e.posted_at))
        rows: list[StatementLine] = []
        for entry in ordered:
            if end_date is not None and entry.entry_date > end_date:
                continue
            for line in entry.lines:
                if line.account_id != account_id:
                    continue
                running = running + self._apply_delta(account, line.side, line.amount)
                if start_date is not None and entry.entry_date < start_date:
                    continue
                rows.append(
                    StatementLine(
                        entry_id=entry.entry_id,
                        entry_date=entry.entry_date,
                        description=entry.description,
                        side=line.side,
                        amount=line.amount,
                        running_balance=running,
                        memo=line.memo,
                    )
                )
        return rows

    def trial_balance(self, currency: str, *, as_of: date | None = None) -> TrialBalance:
        """Build a trial balance for all accounts denominated in ``currency``."""
        target = currency.strip().upper()
        cutoff = as_of or date.today()
        debits: dict[str, Money] = {}
        credits: dict[str, Money] = {}
        for account in self._accounts.values():
            if account.currency == target:
                debits[account.account_id] = Money.zero(target)
                credits[account.account_id] = Money.zero(target)

        for entry in self._entries:
            if as_of is not None and entry.entry_date > as_of:
                continue
            for line in entry.lines:
                if line.amount.currency != target or line.account_id not in debits:
                    continue
                if line.side is EntrySide.DEBIT:
                    debits[line.account_id] = debits[line.account_id] + line.amount
                else:
                    credits[line.account_id] = credits[line.account_id] + line.amount

        rows: list[TrialBalanceRow] = []
        for account_id in sorted(debits):
            acct = self._accounts[account_id]
            dr = debits[account_id]
            cr = credits[account_id]
            net = (dr - cr) if acct.is_debit_normal else (cr - dr)
            rows.append(
                TrialBalanceRow(
                    account_id=acct.account_id,
                    account_name=acct.name,
                    account_type=acct.account_type,
                    currency=target,
                    debits=dr,
                    credits=cr,
                    net_balance=net,
                )
            )
        return TrialBalance(as_of=cutoff, currency=target, rows=tuple(rows))

    def net_worth(self, currency: str, *, as_of: date | None = None) -> Money:
        """Return total assets minus total liabilities in ``currency``."""
        target = currency.strip().upper()
        assets = Money.zero(target)
        liabilities = Money.zero(target)
        for account in self._accounts.values():
            if account.currency != target:
                continue
            bal = self.account_balance(account.account_id, as_of=as_of)
            if account.account_type is AccountType.ASSET:
                assets = assets + bal
            elif account.account_type is AccountType.LIABILITY:
                liabilities = liabilities + bal
        return assets - liabilities


__all__ = [
    "EntrySide",
    "JournalEntry",
    "LedgerEngine",
    "LedgerLine",
    "StatementLine",
    "TrialBalance",
    "TrialBalanceRow",
]
