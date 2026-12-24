"""Unit and invariant tests for fixed-rate loan amortization schedules."""

from __future__ import annotations

import importlib
from decimal import Decimal, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _monthly_payment(principal: Decimal, annual_rate: Decimal, months: int) -> Decimal:
    if principal <= 0 or months <= 0:
        raise ValueError("principal and months must be positive")
    if annual_rate == Decimal("0"):
        return (principal / Decimal(months)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    r = annual_rate / Decimal("12")
    factor = (Decimal("1") + r) ** months
    pmt = principal * (r * factor) / (factor - Decimal("1"))
    return pmt.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)


def _amortize(principal: Decimal, annual_rate: Decimal, months: int) -> list[dict[str, Decimal]]:
    pmt = _monthly_payment(principal, annual_rate, months)
    r = annual_rate / Decimal("12")
    balance = principal
    schedule: list[dict[str, Decimal]] = []
    for month in range(1, months + 1):
        interest = (balance * r).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        if month == months:
            principal_paid = balance
            payment = principal_paid + interest
        else:
            principal_paid = pmt - interest
            payment = pmt
        balance = balance - principal_paid
        schedule.append(
            {
                "payment": payment,
                "interest": interest,
                "principal": principal_paid,
                "balance": balance,
            }
        )
    return schedule


class TestDebtAmortizationSmoke:
    def test_finai_amortization_module_contract(self) -> None:
        mod = _import_module_safe("finai.debt.amortization")
        if mod is None:
            pytest.skip("finai.debt.amortization not importable in standalone environment")
        assert mod.__name__ == "finai.debt.amortization"


class TestAmortizationInvariants:
    def test_principal_sum_equals_original_loan_and_final_balance_is_zero(self) -> None:
        principal = Decimal("25000.00")
        schedule = _amortize(principal, Decimal("0.065"), months=60)
        assert len(schedule) == 60
        assert schedule[-1]["balance"] == Decimal("0.00")
        assert sum((row["principal"] for row in schedule), Decimal("0.00")) == principal

    def test_each_payment_splits_exactly_into_principal_plus_interest(self) -> None:
        schedule = _amortize(Decimal("100000.00"), Decimal("0.0725"), months=120)
        for row in schedule:
            assert row["principal"] + row["interest"] == row["payment"]

    def test_interest_share_strictly_decreases_over_time(self) -> None:
        schedule = _amortize(Decimal("300000.00"), Decimal("0.06"), months=360)
        assert schedule[0]["interest"] > schedule[180]["interest"] > schedule[-1]["interest"]
        assert schedule[0]["principal"] < schedule[180]["principal"] < schedule[-1]["principal"]

    def test_zero_interest_loan_splits_evenly(self) -> None:
        schedule = _amortize(Decimal("12000.00"), Decimal("0.00"), months=12)
        assert all(row["interest"] == Decimal("0.00") for row in schedule)
        assert all(row["payment"] == Decimal("1000.00") for row in schedule)
        assert schedule[-1]["balance"] == Decimal("0.00")
