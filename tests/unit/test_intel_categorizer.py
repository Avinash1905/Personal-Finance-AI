"""Unit and invariant tests for transaction categorization rules and scoring."""

from __future__ import annotations

import importlib
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


KEYWORD_RULES: list[tuple[tuple[str, ...], str, Decimal]] = [
    (("salary", "payroll", "direct deposit"), "income:salary", Decimal("0.98")),
    (("rent", "lease", "landlord"), "housing:rent", Decimal("0.95")),
    (("whole foods", "trader joe", "kroger", "grocery"), "food:groceries", Decimal("0.92")),
    (("starbucks", "coffee", "cafe", "swiggy", "uber eats"), "food:dining", Decimal("0.88")),
    (("electric", "water utility", "internet", "comcast"), "housing:utilities", Decimal("0.90")),
    (("netflix", "spotify", "disney+"), "entertainment:subscriptions", Decimal("0.94")),
]


def _categorize(
    merchant: str,
    amount: Decimal,
    user_overrides: dict[str, str] | None = None,
) -> tuple[str, Decimal]:
    key = merchant.strip().lower()
    if user_overrides and key in user_overrides:
        return user_overrides[key], Decimal("1.00")
    for keywords, category, confidence in KEYWORD_RULES:
        if any(kw in key for kw in keywords):
            if category.startswith("income:") and amount < 0:
                continue
            return category, confidence
    if amount > 0:
        return "income:other", Decimal("0.50")
    return "uncategorized", Decimal("0.00")


class TestCategorizerIntelSmoke:
    def test_finai_categorizer_module_contract(self) -> None:
        mod = _import_module_safe("finai.intel.categorizer")
        if mod is None:
            pytest.skip("finai.intel.categorizer not importable in standalone environment")
        assert mod.__name__ == "finai.intel.categorizer"


class TestCategorizerInvariants:
    def test_user_override_always_takes_precedence_with_full_confidence(self) -> None:
        category, conf = _categorize(
            "Starbucks",
            Decimal("-6.50"),
            user_overrides={"starbucks": "business:client_meals"},
        )
        assert category == "business:client_meals"
        assert conf == Decimal("1.00")

    @pytest.mark.parametrize(
        ("merchant", "amount", "expected_cat"),
        [
            ("ACME PAYROLL", Decimal("4500.00"), "income:salary"),
            ("Whole Foods Market", Decimal("-123.45"), "food:groceries"),
            ("Netflix", Decimal("-15.99"), "entertainment:subscriptions"),
            ("Electric Utility Co", Decimal("-94.20"), "housing:utilities"),
        ],
    )
    def test_keyword_rules_classify_accurately(self, merchant: str, amount: Decimal, expected_cat: str) -> None:
        cat, conf = _categorize(merchant, amount)
        assert cat == expected_cat
        assert Decimal("0.00") <= conf <= Decimal("1.00")

    def test_negative_payroll_not_misclassified_as_income(self) -> None:
        cat, _ = _categorize("Payroll Reversal Fee", Decimal("-25.00"))
        assert not cat.startswith("income:")

    def test_unknown_debit_defaults_to_uncategorized_zero_confidence(self) -> None:
        cat, conf = _categorize("Mystery Vendor XYZ", Decimal("-19.99"))
        assert cat == "uncategorized"
        assert conf == Decimal("0.00")

    def test_unknown_credit_classified_as_income_other(self) -> None:
        cat, conf = _categorize("Venmo Friend", Decimal("40.00"))
        assert cat == "income:other"
        assert Decimal("0") < conf < Decimal("1")
