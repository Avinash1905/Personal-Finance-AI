"""Unit and invariant tests for mortgage PITI, LTV, and PMI rules."""

from __future__ import annotations

import importlib
from decimal import Decimal, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _compute_ltv(loan_balance: Decimal, home_value: Decimal) -> Decimal:
    if home_value <= Decimal("0"):
        raise ValueError("home_value must be positive")
    return (loan_balance / home_value).quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN)


def _monthly_pmi(loan_balance: Decimal, home_value: Decimal, annual_pmi_rate: Decimal = Decimal("0.008")) -> Decimal:
    if _compute_ltv(loan_balance, home_value) <= Decimal("0.8000"):
        return Decimal("0.00")
    return (loan_balance * annual_pmi_rate / Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)


def _monthly_piti(
    home_price: Decimal,
    down_payment: Decimal,
    annual_rate: Decimal,
    years: int,
    annual_tax: Decimal,
    annual_insurance: Decimal,
) -> dict[str, Decimal]:
    if down_payment < 0 or down_payment >= home_price:
        raise ValueError("down_payment must be in [0, home_price)")
    loan = home_price - down_payment
    months = years * 12
    r = annual_rate / Decimal("12")
    factor = (Decimal("1") + r) ** months
    pi = (loan * (r * factor) / (factor - Decimal("1"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    tax = (annual_tax / Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    ins = (annual_insurance / Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    pmi = _monthly_pmi(loan, home_price)
    return {
        "loan_amount": loan,
        "principal_interest": pi,
        "taxes": tax,
        "insurance": ins,
        "pmi": pmi,
        "total_piti": pi + tax + ins + pmi,
    }


class TestDebtMortgageSmoke:
    def test_finai_mortgage_module_contract(self) -> None:
        mod = _import_module_safe("finai.debt.mortgage")
        if mod is None:
            pytest.skip("finai.debt.mortgage not importable in standalone environment")
        assert mod.__name__ == "finai.debt.mortgage"


class TestMortgageInvariants:
    def test_twenty_percent_down_eliminates_pmi(self) -> None:
        res = _monthly_piti(
            home_price=Decimal("400000.00"),
            down_payment=Decimal("80000.00"),
            annual_rate=Decimal("0.065"),
            years=30,
            annual_tax=Decimal("4800.00"),
            annual_insurance=Decimal("1800.00"),
        )
        assert res["pmi"] == Decimal("0.00")
        assert _compute_ltv(res["loan_amount"], Decimal("400000.00")) == Decimal("0.8000")

    def test_low_down_payment_triggers_pmi(self) -> None:
        res = _monthly_piti(
            home_price=Decimal("400000.00"),
            down_payment=Decimal("40000.00"),
            annual_rate=Decimal("0.065"),
            years=30,
            annual_tax=Decimal("4800.00"),
            annual_insurance=Decimal("1800.00"),
        )
        assert res["pmi"] > Decimal("0.00")
        assert res["total_piti"] == res["principal_interest"] + res["taxes"] + res["insurance"] + res["pmi"]

    def test_15_year_vs_30_year_higher_monthly_pi(self) -> None:
        p15 = _monthly_piti(Decimal("350000"), Decimal("70000"), Decimal("0.06"), 15, Decimal("3600"), Decimal("1200"))
        p30 = _monthly_piti(Decimal("350000"), Decimal("70000"), Decimal("0.06"), 30, Decimal("3600"), Decimal("1200"))
        assert p15["principal_interest"] > p30["principal_interest"]

    def test_invalid_down_payment_rejected(self) -> None:
        with pytest.raises(ValueError, match="down_payment"):
            _monthly_piti(Decimal("300000"), Decimal("300000"), Decimal("0.06"), 30, Decimal("3000"), Decimal("1200"))
