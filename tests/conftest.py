"""Shared pytest fixtures for the Personal Finance AI test suite."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Dict, List

import pytest


@pytest.fixture
def sample_accounts() -> List[Dict[str, object]]:
    """Standard household accounts fixture."""
    return [
        {"id": "acct_chk", "name": "Primary Checking", "kind": "checking", "currency": "USD", "balance": Decimal("4500.00")},
        {"id": "acct_sav", "name": "Emergency Savings", "kind": "savings", "currency": "USD", "balance": Decimal("18000.00")},
        {"id": "acct_cc", "name": "Rewards Card", "kind": "credit", "currency": "USD", "balance": Decimal("-620.45")},
        {"id": "acct_brk", "name": "Taxable Brokerage", "kind": "brokerage", "currency": "USD", "balance": Decimal("42500.00")},
    ]


@pytest.fixture
def sample_transactions() -> List[Dict[str, object]]:
    """Deterministic multi-category transaction list."""
    return [
        {"date": date(2025, 3, 1), "merchant": "ACME PAYROLL", "amount": Decimal("5200.00"), "direction": "credit", "category": "income"},
        {"date": date(2025, 3, 2), "merchant": "METRO RENT LLC", "amount": Decimal("2100.00"), "direction": "debit", "category": "housing"},
        {"date": date(2025, 3, 4), "merchant": "WHOLE FOODS #104", "amount": Decimal("142.87"), "direction": "debit", "category": "groceries"},
        {"date": date(2025, 3, 7), "merchant": "CITY ELECTRIC", "amount": Decimal("118.40"), "direction": "debit", "category": "utilities"},
        {"date": date(2025, 3, 10), "merchant": "CORNER BISTRO", "amount": Decimal("64.50"), "direction": "debit", "category": "dining"},
        {"date": date(2025, 3, 14), "merchant": "WHOLE FOODS #104", "amount": Decimal("98.13"), "direction": "debit", "category": "groceries"},
    ]
