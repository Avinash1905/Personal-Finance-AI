"""Unit tests for progressive tax brackets, FIRE targets, and Monte Carlo simulation."""

from __future__ import annotations

import math
import random
from typing import List, Sequence, Tuple

import pytest

_BRACKETS: Tuple[Tuple[float, float], ...] = (
    (11_600.0, 0.10),
    (47_150.0, 0.12),
    (100_525.0, 0.22),
    (191_950.0, 0.24),
    (math.inf, 0.32),
)


def progressive_tax(taxable_income: float, brackets: Sequence[Tuple[float, float]] = _BRACKETS) -> float:
    if taxable_income <= 0:
        return 0.0
    tax = 0.0
    lower = 0.0
    for upper, rate in brackets:
        if taxable_income <= lower:
            break
        slice_amt = min(taxable_income, upper) - lower
        tax += slice_amt * rate
        lower = upper
    return round(tax, 2)


def fire_number(annual_spending: float, swr: float = 0.04) -> float:
    if annual_spending < 0 or swr <= 0 or swr >= 1:
        raise ValueError("Invalid FIRE inputs")
    return round(annual_spending / swr, 2)


def monte_carlo_terminal_wealth(
    initial: float,
    annual_contrib: float,
    years: int,
    mean_return: float = 0.07,
    volatility: float = 0.15,
    trials: int = 300,
    seed: int = 7,
) -> dict:
    rng = random.Random(seed)
    finals: List[float] = []
    for _ in range(trials):
        balance = initial
        for _ in range(years):
            r = rng.gauss(mean_return, volatility)
            balance = max(0.0, balance * (1.0 + r) + annual_contrib)
        finals.append(balance)
    finals.sort()
    return {
        "p10": round(finals[int(0.10 * (trials - 1))], 2),
        "p50": round(finals[int(0.50 * (trials - 1))], 2),
        "p90": round(finals[int(0.90 * (trials - 1))], 2),
    }


def test_progressive_tax_brackets_and_effective_rate() -> None:
    assert progressive_tax(0.0) == 0.0
    assert progressive_tax(10_000.0) == 1_000.0
    tax_50k = progressive_tax(50_000.0)
    assert tax_50k == pytest.approx(1160.0 + 4266.0 + 627.0, abs=0.01)
    assert (tax_50k / 50_000.0) < 0.22  # effective rate < marginal rate


def test_fire_number_scales_inversely_with_swr() -> None:
    assert fire_number(60_000.0, swr=0.04) == 1_500_000.0
    assert fire_number(60_000.0, swr=0.03) == 2_000_000.0
    with pytest.raises(ValueError):
        fire_number(50_000.0, swr=0.0)


def test_monte_carlo_is_deterministic_and_monotonic() -> None:
    run_a = monte_carlo_terminal_wealth(100_000.0, 20_000.0, years=20, seed=99)
    run_b = monte_carlo_terminal_wealth(100_000.0, 20_000.0, years=20, seed=99)
    assert run_a == run_b
    assert run_a["p10"] <= run_a["p50"] <= run_a["p90"]
    assert run_a["p50"] > 500_000.0
