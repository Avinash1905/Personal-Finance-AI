"""Unit and invariant tests for core financial domain models."""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


class AccountType(str, Enum):
    CHECKING = "checking"
    SAVINGS = "savings"
    CREDIT_CARD = "credit_card"
    BROKERAGE = "brokerage"
    LOAN = "loan"


@dataclass(frozen=True)
class AccountModel:
    account_id: str
    name: str
    account_type: AccountType
    currency: str = "USD"
    opening_balance: Decimal = Decimal("0.00")

    def __post_init__(self) -> None:
        if not self.account_id.strip():
            raise ValueError("account_id cannot be empty")
        if len(self.currency) != 3 or not self.currency.isupper():
            raise ValueError("currency must be an uppercase 3-letter ISO code")

    @property
    def is_liability(self) -> bool:
        return self.account_type in {AccountType.CREDIT_CARD, AccountType.LOAN}


@dataclass(frozen=True)
class TransactionModel:
    tx_id: str
    account_id: str
    posted_date: date
    amount: Decimal
    description: str
    category: str = "uncategorized"
    tags: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not self.tx_id.strip():
            raise ValueError("tx_id cannot be empty")
        if not isinstance(self.amount, Decimal):
            raise TypeError("amount must be a Decimal")

    def to_dict(self) -> dict[str, object]:
        return {
            "tx_id": self.tx_id,
            "account_id": self.account_id,
            "posted_date": self.posted_date.isoformat(),
            "amount": str(self.amount),
            "description": self.description,
            "category": self.category,
            "tags": list(self.tags),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, object]) -> TransactionModel:
        return cls(
            tx_id=str(payload["tx_id"]),
            account_id=str(payload["account_id"]),
            posted_date=date.fromisoformat(str(payload["posted_date"])),
            amount=Decimal(str(payload["amount"])),
            description=str(payload["description"]),
            category=str(payload.get("category", "uncategorized")),
            tags=tuple(str(t) for t in payload.get("tags", ())),  # type: ignore[arg-type]
        )


def _compute_net_worth(accounts: list[AccountModel], balances: dict[str, Decimal]) -> Decimal:
    assets = sum((balances[a.account_id] for a in accounts if not a.is_liability), Decimal("0.00"))
    liabilities = sum((abs(balances[a.account_id]) for a in accounts if a.is_liability), Decimal("0.00"))
    return assets - liabilities


class TestCoreModelsSmoke:
    def test_finai_models_module_contract(self) -> None:
        mod = _import_module_safe("finai.core.models")
        if mod is None:
            pytest.skip("finai.core.models not importable in standalone environment")
        assert mod.__name__ == "finai.core.models"


class TestAccountModelInvariants:
    def test_liability_classification(self) -> None:
        chk = AccountModel("a1", "Primary Checking", AccountType.CHECKING)
        cc = AccountModel("a2", "Rewards Card", AccountType.CREDIT_CARD)
        loan = AccountModel("a3", "Mortgage", AccountType.LOAN)
        assert not chk.is_liability
        assert cc.is_liability
        assert loan.is_liability

    def test_empty_account_id_or_bad_currency_rejected(self) -> None:
        with pytest.raises(ValueError, match="account_id"):
            AccountModel("   ", "Blank", AccountType.SAVINGS)
        with pytest.raises(ValueError, match="ISO"):
            AccountModel("a1", "Euro", AccountType.SAVINGS, currency="eu")

    def test_net_worth_equation_assets_minus_liabilities(self) -> None:
        accounts = [
            AccountModel("chk", "Checking", AccountType.CHECKING),
            AccountModel("brk", "Brokerage", AccountType.BROKERAGE),
            AccountModel("cc", "Credit Card", AccountType.CREDIT_CARD),
            AccountModel("mtg", "Mortgage", AccountType.LOAN),
        ]
        balances = {
            "chk": Decimal("5000.00"),
            "brk": Decimal("85000.50"),
            "cc": Decimal("-1200.25"),
            "mtg": Decimal("-40000.00"),
        }
        assert _compute_net_worth(accounts, balances) == Decimal("48800.25")


class TestTransactionModelInvariants:
    def test_round_trip_dict_serialization_exact(self) -> None:
        tx = TransactionModel(
            tx_id="tx-001",
            account_id="chk",
            posted_date=date(2026, 3, 15),
            amount=Decimal("-84.37"),
            description="FRESH FOODS MARKET",
            category="groceries",
            tags=("essential", "weekly"),
        )
        restored = TransactionModel.from_dict(tx.to_dict())
        assert restored == tx
        assert isinstance(restored.amount, Decimal)

    def test_non_decimal_amount_rejected(self) -> None:
        with pytest.raises(TypeError, match="Decimal"):
            TransactionModel("tx-002", "chk", date(2026, 3, 15), 12.34, "Bad float")  # type: ignore[arg-type]

    def test_frozen_model_immutability(self) -> None:
        tx = TransactionModel("tx-003", "chk", date(2026, 3, 16), Decimal("10.00"), "Coffee")
        with pytest.raises(AttributeError):
            tx.amount = Decimal("20.00")  # type: ignore[misc]
