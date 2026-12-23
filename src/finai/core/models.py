"""Core personal finance domain models with Decimal monetary precision."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import uuid4

from finai.core.money import Money


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


def _utc_now() -> datetime:
    return datetime.now(tz=UTC)


class AccountType(StrEnum):
    """High-level accounting classification for an account."""

    ASSET = "asset"
    LIABILITY = "liability"
    EQUITY = "equity"
    INCOME = "income"
    EXPENSE = "expense"


class AccountSubtype(StrEnum):
    """User-facing subtype for personal finance accounts."""

    CHECKING = "checking"
    SAVINGS = "savings"
    CASH = "cash"
    CREDIT_CARD = "credit_card"
    LOAN = "loan"
    MORTGAGE = "mortgage"
    BROKERAGE = "brokerage"
    RETIREMENT = "retirement"
    CRYPTO = "crypto"
    WALLET = "wallet"
    GENERAL = "general"


class TransactionDirection(StrEnum):
    """Cash-flow direction relative to the owning account."""

    DEBIT = "debit"
    CREDIT = "credit"


class TransactionStatus(StrEnum):
    """Settlement lifecycle state for a transaction."""

    PENDING = "pending"
    POSTED = "posted"
    RECONCILED = "reconciled"
    VOID = "void"


class BudgetPeriod(StrEnum):
    """Recurring interval for a budget envelope."""

    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    YEARLY = "yearly"


class AssetClass(StrEnum):
    """Portfolio holding asset class."""

    EQUITY = "equity"
    ETF = "etf"
    MUTUAL_FUND = "mutual_fund"
    BOND = "bond"
    CASH = "cash"
    COMMODITY = "commodity"
    CRYPTO = "crypto"
    REAL_ESTATE = "real_estate"
    OTHER = "other"


class GoalPriority(StrEnum):
    """Relative urgency of a savings or debt-payoff goal."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class GoalStatus(StrEnum):
    """Progress status for a financial goal."""

    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


@dataclass(slots=True)
class MerchantInfo:
    """Normalized merchant metadata attached to a transaction."""

    raw_name: str
    display_name: str
    mcc: str | None = None
    city: str | None = None
    country: str | None = None
    website: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "raw_name": self.raw_name,
            "display_name": self.display_name,
            "mcc": self.mcc,
            "city": self.city,
            "country": self.country,
            "website": self.website,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> MerchantInfo:
        return cls(
            raw_name=payload["raw_name"],
            display_name=payload["display_name"],
            mcc=payload.get("mcc"),
            city=payload.get("city"),
            country=payload.get("country"),
            website=payload.get("website"),
        )


@dataclass(slots=True)
class Account:
    """Financial account tracked by the double-entry ledger."""

    name: str
    account_type: AccountType
    currency: str = "USD"
    subtype: AccountSubtype = AccountSubtype.GENERAL
    account_id: str = field(default_factory=lambda: _new_id("acct"))
    institution: str | None = None
    masked_number: str | None = None
    iban: str | None = None
    opening_balance: Money | None = None
    credit_limit: Money | None = None
    is_active: bool = True
    created_at: datetime = field(default_factory=_utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.currency = self.currency.strip().upper()
        if not self.name.strip():
            raise ValueError("Account name must not be empty")
        if self.opening_balance is None:
            self.opening_balance = Money.zero(self.currency)
        elif self.opening_balance.currency != self.currency:
            raise ValueError("opening_balance currency must match account currency")

    @property
    def is_debit_normal(self) -> bool:
        """Assets and expenses increase with debits; others increase with credits."""
        return self.account_type in {AccountType.ASSET, AccountType.EXPENSE}

    def to_dict(self) -> dict[str, Any]:
        return {
            "account_id": self.account_id,
            "name": self.name,
            "account_type": self.account_type.value,
            "subtype": self.subtype.value,
            "currency": self.currency,
            "institution": self.institution,
            "masked_number": self.masked_number,
            "iban": self.iban,
            "opening_balance": self.opening_balance.to_dict() if self.opening_balance else None,
            "credit_limit": self.credit_limit.to_dict() if self.credit_limit else None,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat(),
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> Account:
        return cls(
            account_id=payload["account_id"],
            name=payload["name"],
            account_type=AccountType(payload["account_type"]),
            subtype=AccountSubtype(payload.get("subtype", AccountSubtype.GENERAL.value)),
            currency=payload.get("currency", "USD"),
            institution=payload.get("institution"),
            masked_number=payload.get("masked_number"),
            iban=payload.get("iban"),
            opening_balance=(
                Money.from_dict(payload["opening_balance"])
                if payload.get("opening_balance")
                else None
            ),
            credit_limit=(
                Money.from_dict(payload["credit_limit"]) if payload.get("credit_limit") else None
            ),
            is_active=bool(payload.get("is_active", True)),
            created_at=(
                datetime.fromisoformat(payload["created_at"])
                if payload.get("created_at")
                else _utc_now()
            ),
            metadata=dict(payload.get("metadata") or {}),
        )


@dataclass(slots=True)
class SplitLine:
    """Category allocation within a split transaction."""

    amount: Money
    category: str
    memo: str = ""
    tags: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "amount": self.amount.to_dict(),
            "category": self.category,
            "memo": self.memo,
            "tags": list(self.tags),
        }


@dataclass(slots=True)
class Transaction:
    """Canonical ingested or manually recorded financial transaction."""

    account_id: str
    posted_date: date
    amount: Money
    direction: TransactionDirection
    description: str
    transaction_id: str = field(default_factory=lambda: _new_id("txn"))
    value_date: date | None = None
    status: TransactionStatus = TransactionStatus.POSTED
    external_id: str | None = None
    reference: str | None = None
    merchant: str | None = None
    merchant_info: MerchantInfo | None = None
    category: str | None = None
    subcategory: str | None = None
    memo: str = ""
    tags: tuple[str, ...] = ()
    splits: tuple[SplitLine, ...] = ()
    balance_after: Money | None = None
    source: str = "manual"
    raw_payload: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.amount.is_negative:
            self.amount = abs(self.amount)
        if self.value_date is None:
            self.value_date = self.posted_date
        if not self.merchant and self.merchant_info is not None:
            self.merchant = self.merchant_info.display_name

    @property
    def signed_amount(self) -> Money:
        """Return positive for credit inflows and negative for debit outflows."""
        if self.direction is TransactionDirection.DEBIT:
            return -self.amount
        return self.amount

    @property
    def currency(self) -> str:
        return self.amount.currency

    def to_dict(self) -> dict[str, Any]:
        return {
            "transaction_id": self.transaction_id,
            "account_id": self.account_id,
            "posted_date": self.posted_date.isoformat(),
            "value_date": self.value_date.isoformat() if self.value_date else None,
            "amount": self.amount.to_dict(),
            "direction": self.direction.value,
            "status": self.status.value,
            "description": self.description,
            "external_id": self.external_id,
            "reference": self.reference,
            "merchant": self.merchant,
            "merchant_info": self.merchant_info.to_dict() if self.merchant_info else None,
            "category": self.category,
            "subcategory": self.subcategory,
            "memo": self.memo,
            "tags": list(self.tags),
            "splits": [s.to_dict() for s in self.splits],
            "balance_after": self.balance_after.to_dict() if self.balance_after else None,
            "source": self.source,
            "raw_payload": dict(self.raw_payload),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> Transaction:
        return cls(
            transaction_id=payload["transaction_id"],
            account_id=payload["account_id"],
            posted_date=date.fromisoformat(payload["posted_date"]),
            value_date=date.fromisoformat(payload["value_date"]) if payload.get("value_date") else None,
            amount=Money.from_dict(payload["amount"]),
            direction=TransactionDirection(payload["direction"]),
            status=TransactionStatus(payload.get("status", TransactionStatus.POSTED.value)),
            description=payload["description"],
            external_id=payload.get("external_id"),
            reference=payload.get("reference"),
            merchant=payload.get("merchant"),
            merchant_info=(
                MerchantInfo.from_dict(payload["merchant_info"])
                if payload.get("merchant_info")
                else None
            ),
            category=payload.get("category"),
            subcategory=payload.get("subcategory"),
            memo=payload.get("memo", ""),
            tags=tuple(payload.get("tags") or ()),
            balance_after=(
                Money.from_dict(payload["balance_after"]) if payload.get("balance_after") else None
            ),
            source=payload.get("source", "manual"),
            raw_payload=dict(payload.get("raw_payload") or {}),
        )


@dataclass(slots=True)
class BudgetCategory:
    """Spending limit envelope for a single budget category."""

    category: str
    limit: Money
    spent: Money | None = None
    rollover: bool = False
    alert_threshold: Decimal = Decimal("0.80")

    def __post_init__(self) -> None:
        if self.spent is None:
            self.spent = Money.zero(self.limit.currency)

    @property
    def remaining(self) -> Money:
        assert self.spent is not None
        return self.limit - self.spent

    @property
    def utilization(self) -> Decimal:
        assert self.spent is not None
        if self.limit.is_zero:
            return Decimal("0")
        return (self.spent.amount / self.limit.amount).quantize(Decimal("0.0001"))

    @property
    def is_over_budget(self) -> bool:
        assert self.spent is not None
        return self.spent > self.limit

    @property
    def is_alert_triggered(self) -> bool:
        return self.utilization >= self.alert_threshold


@dataclass(slots=True)
class Budget:
    """Aggregate budget spanning one or more categories for a period."""

    name: str
    currency: str
    period: BudgetPeriod = BudgetPeriod.MONTHLY
    start_date: date = field(default_factory=date.today)
    budget_id: str = field(default_factory=lambda: _new_id("bgt"))
    categories: list[BudgetCategory] = field(default_factory=list)

    @property
    def total_limit(self) -> Money:
        total = Money.zero(self.currency)
        for item in self.categories:
            total = total + item.limit
        return total

    @property
    def total_spent(self) -> Money:
        total = Money.zero(self.currency)
        for item in self.categories:
            total = total + (item.spent or Money.zero(self.currency))
        return total

    @property
    def total_remaining(self) -> Money:
        return self.total_limit - self.total_spent


@dataclass(slots=True)
class Holding:
    """Investment position held within a brokerage or retirement account."""

    account_id: str
    symbol: str
    name: str
    quantity: Decimal
    average_cost: Money
    market_price: Money | None = None
    asset_class: AssetClass = AssetClass.EQUITY
    holding_id: str = field(default_factory=lambda: _new_id("hld"))
    as_of: date | None = None

    @property
    def cost_basis(self) -> Money:
        return Money(self.average_cost.amount * self.quantity, self.average_cost.currency)

    @property
    def market_value(self) -> Money:
        price = self.market_price or self.average_cost
        return Money(price.amount * self.quantity, price.currency)

    @property
    def unrealized_gain(self) -> Money:
        return self.market_value - self.cost_basis

    @property
    def unrealized_return_pct(self) -> Decimal:
        basis = self.cost_basis.amount
        if basis == 0:
            return Decimal("0")
        return ((self.unrealized_gain.amount / basis) * Decimal("100")).quantize(Decimal("0.01"))


@dataclass(slots=True)
class Goal:
    """Savings, emergency fund, or debt payoff target."""

    name: str
    target_amount: Money
    current_amount: Money | None = None
    target_date: date | None = None
    priority: GoalPriority = GoalPriority.MEDIUM
    status: GoalStatus = GoalStatus.ACTIVE
    linked_account_id: str | None = None
    goal_id: str = field(default_factory=lambda: _new_id("gol"))

    def __post_init__(self) -> None:
        if self.current_amount is None:
            self.current_amount = Money.zero(self.target_amount.currency)

    @property
    def remaining_amount(self) -> Money:
        assert self.current_amount is not None
        diff = self.target_amount - self.current_amount
        return diff if diff.is_positive else Money.zero(self.target_amount.currency)

    @property
    def progress_pct(self) -> Decimal:
        assert self.current_amount is not None
        if self.target_amount.is_zero:
            return Decimal("100.00")
        pct = (self.current_amount.amount / self.target_amount.amount) * Decimal("100")
        return min(pct, Decimal("100")).quantize(Decimal("0.01"))


__all__ = [
    "Account",
    "AccountSubtype",
    "AccountType",
    "AssetClass",
    "Budget",
    "BudgetCategory",
    "BudgetPeriod",
    "Goal",
    "GoalPriority",
    "GoalStatus",
    "Holding",
    "MerchantInfo",
    "SplitLine",
    "Transaction",
    "TransactionDirection",
    "TransactionStatus",
]
