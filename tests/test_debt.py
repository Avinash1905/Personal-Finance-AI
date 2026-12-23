"""Unit tests for loan amortization, avalanche/snowball payoff, and refinance math."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Dict, List

import pytest


@dataclass(frozen=True)
class Debt:
    name: str
    balance: float
    apr: float
    min_payment: float


def monthly_payment(principal: float, apr: float, months: int) -> float:
    if months <= 0:
        raise ValueError("months must be positive")
    if apr == 0:
        return round(principal / months, 2)
    r = apr / 12.0
    pmt = principal * (r * (1.0 + r) ** months) / ((1.0 + r) ** months - 1.0)
    return round(pmt, 2)


def simulate_payoff(debts: List[Debt], extra_monthly: float, strategy: str = "avalanche") -> Dict[str, float]:
    balances = {d.name: d.balance for d in debts}
    total_interest = 0.0
    months = 0

    while any(b > 0.01 for b in balances.values()) and months < 600:
        months += 1
        budget = extra_monthly
        for d in debts:
            bal = balances[d.name]
            if bal <= 0.01:
                continue
            interest = bal * (d.apr / 12.0)
            total_interest += interest
            pay = min(bal + interest, d.min_payment)
            balances[d.name] = max(0.0, bal + interest - pay)
            if pay < d.min_payment:
                budget += d.min_payment - pay

        active = [d for d in debts if balances[d.name] > 0.01]
        active.sort(key=(lambda d: (-d.apr, balances[d.name])) if strategy == "avalanche" else (lambda d: balances[d.name]))
        for d in active:
            if budget <= 0:
                break
            applied = min(balances[d.name], budget)
            balances[d.name] -= applied
            budget -= applied

    return {"months": float(months), "total_interest": round(total_interest, 2)}


def refinance_breakeven_months(closing_costs: float, current_payment: float, new_payment: float) -> float:
    monthly_savings = current_payment - new_payment
    if monthly_savings <= 0:
        return math.inf
    return round(closing_costs / monthly_savings, 2)


def test_amortization_payment_zeroes_balance() -> None:
    principal = 300_000.0
    apr = 0.06
    months = 360
    pmt = monthly_payment(principal, apr, months)
    assert pmt == pytest.approx(1798.65, abs=0.05)

    balance = principal
    for _ in range(months):
        balance = balance * (1.0 + apr / 12.0) - pmt
    assert abs(balance) < 5.0


def test_avalanche_beats_or_ties_snowball_on_interest() -> None:
    debts = [
        Debt("Card A", 3500.0, 0.24, 110.0),
        Debt("Auto Loan", 12000.0, 0.05, 250.0),
        Debt("Card B", 1200.0, 0.14, 40.0),
    ]
    avalanche = simulate_payoff(debts, extra_monthly=300.0, strategy="avalanche")
    snowball = simulate_payoff(debts, extra_monthly=300.0, strategy="snowball")
    assert avalanche["total_interest"] <= snowball["total_interest"]


def test_refinance_breakeven_calculation() -> None:
    assert refinance_breakeven_months(4800.0, 2200.0, 1960.0) == 20.0
    assert math.isinf(refinance_breakeven_months(2000.0, 1500.0, 1550.0))
