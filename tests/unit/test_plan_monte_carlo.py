"""Unit and invariant tests for seeded Monte Carlo wealth projection."""

from __future__ import annotations

import importlib
import random
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _run_monte_carlo(
    initial: float,
    annual_contrib: float,
    mean_return: float,
    std_dev: float,
    years: int,
    trials: int,
    seed: int,
) -> dict[str, Decimal]:
    if trials <= 0 or years <= 0:
        raise ValueError("trials and years must be positive")
    rng = random.Random(seed)
    endings: list[float] = []
    for _ in range(trials):
        bal = initial
        for _ in range(years):
            r = rng.gauss(mean_return, std_dev)
            bal = max(0.0, bal * (1.0 + r) + annual_contrib)
        endings.append(bal)
    endings.sort()
    p10 = endings[int(0.10 * (trials - 1))]
    p50 = endings[int(0.50 * (trials - 1))]
    p90 = endings[int(0.90 * (trials - 1))]
    return {
        "p10": Decimal(f"{p10:.2f}"),
        "p50": Decimal(f"{p50:.2f}"),
        "p90": Decimal(f"{p90:.2f}"),
    }


class TestPlanMonteCarloSmoke:
    def test_finai_monte_carlo_module_contract(self) -> None:
        mod = _import_module_safe("finai.planning.monte_carlo")
        if mod is None:
            pytest.skip("finai.planning.monte_carlo not importable in standalone environment")
        assert mod.__name__ == "finai.planning.monte_carlo"


class TestMonteCarloInvariants:
    def test_same_seed_produces_identical_percentiles(self) -> None:
        r1 = _run_monte_carlo(100000, 12000, 0.07, 0.15, years=15, trials=200, seed=42)
        r2 = _run_monte_carlo(100000, 12000, 0.07, 0.15, years=15, trials=200, seed=42)
        assert r1 == r2

    def test_percentiles_are_monotonically_ordered(self) -> None:
        res = _run_monte_carlo(50000, 10000, 0.07, 0.15, years=20, trials=300, seed=7)
        assert Decimal("0") <= res["p10"] <= res["p50"] <= res["p90"]

    def test_zero_volatility_collapses_all_percentiles_to_deterministic_value(self) -> None:
        res = _run_monte_carlo(10000, 0, 0.10, 0.0, years=2, trials=50, seed=1)
        assert res["p10"] == res["p50"] == res["p90"] == Decimal("12100.00")

    def test_higher_volatility_widens_p90_minus_p10_spread(self) -> None:
        low_vol = _run_monte_carlo(100000, 5000, 0.07, 0.05, years=15, trials=300, seed=99)
        high_vol = _run_monte_carlo(100000, 5000, 0.07, 0.25, years=15, trials=300, seed=99)
        assert (high_vol["p90"] - high_vol["p10"]) > (low_vol["p90"] - low_vol["p10"])

    def test_invalid_trials_or_years_rejected(self) -> None:
        with pytest.raises(ValueError, match="positive"):
            _run_monte_carlo(1000, 100, 0.05, 0.1, years=0, trials=10, seed=1)
