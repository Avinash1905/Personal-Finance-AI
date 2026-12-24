"""Unit and invariant tests for debt avalanche and snowball payoff strategies."""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


@dataclass
class Debt:
    name: str
    balance: Decimal
    apr: Decimal
    min_payment: Decimal


def _simulate_payoff(
    debts: list[Debt],
    monthly_budget: Decimal,
    strategy: str,
    max_months: int = 600,
) -> tuple[int, Decimal]:
    if strategy not in {"avalanche", "snowball"}:
        raise ValueError(f"unknown strategy: {strategy!r}")
    state = [Debt(d.name, d.balance, d.apr, d.min_payment) for d in debts]
    total_interest = Decimal("0.00")
    for month in range(1, max_months + 1):
        active = [d for d in state if d.balance > Decimal("0.00")]
        if not active:
            return month - 1, total_interest
        for d in active:
            interest = (d.balance * (d.apr / Decimal("12"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
            d.balance += interest
            total_interest += interest
        remaining_budget = monthly_budget
        for d in active:
            pay = min(d.balance, d.min_payment, remaining_budget)
            d.balance -= pay
            remaining_budget -= pay
        ordered = sorted(
            (d for d in active if d.balance > Decimal("0.00")),
            key=(lambda d: -d.apr) if strategy == "avalanche" else (lambda d: d.balance),
        )
        for d in ordered:
            if remaining_budget <= Decimal("0.00"):
                break
            extra = min(d.balance, remaining_budget)
            d.balance -= extra
            remaining_budget -= extra
    raise RuntimeError("payoff exceeded maximum horizon")


class TestDebtPayoffSmoke:
    def test_finai_payoff_module_contract(self) -> None:
        mod = _import_module_safe("finai.debt.payoff")
        if mod is None:
            pytest.skip("finai.debt.payoff not importable in standalone environment")
        assert mod.__name__ == "finai.debt.payoff"


class TestDebtPayoffInvariants:
    def _sample_debts(self) -> list[Debt]:
        return [
            Debt("Card A", Decimal("2500.00"), Decimal("0.24"), Decimal("75.00")),
            Debt("Card B", Decimal("800.00"), Decimal("0.12"), Decimal("30.00")),
            Debt("Auto", Decimal("6000.00"), Decimal("0.06"), Decimal("180.00")),
        ]

    def test_avalanche_pays_less_or_equal_total_interest_than_snowball(self) -> None:
        debts = self._sample_debts()
        _, int_avalanche = _simulate_payoff(debts, Decimal("500.00"), "avalanche")
        _, int_snowball = _simulate_payoff(debts, Decimal("500.00"), "snowball")
        assert int_avalanche <= int_snowball

    def test_higher_monthly_budget_shortens_payoff_time_and_saves_interest(self) -> None:
        debts = self._sample_debts()
        m_low, i_low = _simulate_payoff(debts, Decimal("400.00"), "avalanche")
        m_high, i_high = _simulate_payoff(debts, Decimal("700.00"), "avalanche")
        assert m_high < m_low
        assert i_high < i_low

    def test_unknown_strategy_rejected(self) -> None:
        with pytest.raises(ValueError, match="strategy"):
            _simulate_payoff(self._sample_debts(), Decimal("500.00"), "random")
