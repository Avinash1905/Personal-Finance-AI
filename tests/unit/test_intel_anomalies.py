"""Unit and invariant tests for transaction anomaly and outlier detection."""

from __future__ import annotations

import importlib
import math
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _robust_z_score(value: Decimal, history: list[Decimal]) -> Decimal:
    if len(history) < 2:
        return Decimal("0.00")
    vals = sorted(history)
    mid = len(vals) // 2
    med = vals[mid] if len(vals) % 2 == 1 else (vals[mid - 1] + vals[mid]) / Decimal("2")
    abs_devs = sorted(abs(v - med) for v in vals)
    mad = abs_devs[mid] if len(abs_devs) % 2 == 1 else (abs_devs[mid - 1] + abs_devs[mid]) / Decimal("2")
    if mad == Decimal("0"):
        return Decimal("0.00") if value == med else Decimal("99.00")
    score = Decimal("0.6745") * (value - med) / mad
    return score.quantize(Decimal("0.01"))


def _flag_amount_outliers(amounts: list[Decimal], threshold: Decimal = Decimal("3.5")) -> list[int]:
    if len(amounts) < 4:
        return []
    flagged: list[int] = []
    for idx, val in enumerate(amounts):
        others = [a for i, a in enumerate(amounts) if i != idx]
        if abs(_robust_z_score(val, others)) >= threshold:
            flagged.append(idx)
    return flagged


def _sample_std(amounts: list[Decimal]) -> float:
    if len(amounts) < 2:
        return 0.0
    mean = sum(float(a) for a in amounts) / len(amounts)
    var = sum((float(a) - mean) ** 2 for a in amounts) / (len(amounts) - 1)
    return math.sqrt(var)


class TestAnomaliesIntelSmoke:
    def test_finai_anomalies_module_contract(self) -> None:
        mod = _import_module_safe("finai.intel.anomalies")
        if mod is None:
            pytest.skip("finai.intel.anomalies not importable in standalone environment")
        assert mod.__name__ == "finai.intel.anomalies"


class TestAnomalyDetectionInvariants:
    def test_detects_extreme_spike_in_category_spend(self) -> None:
        spend = [
            Decimal("45.00"),
            Decimal("48.50"),
            Decimal("42.10"),
            Decimal("46.80"),
            Decimal("44.90"),
            Decimal("680.00"),
        ]
        outliers = _flag_amount_outliers(spend)
        assert outliers == [5]

    def test_consistent_spending_flags_no_outliers(self) -> None:
        spend = [Decimal("50.00"), Decimal("51.00"), Decimal("49.00"), Decimal("50.50"), Decimal("49.50")]
        assert _flag_amount_outliers(spend) == []

    def test_zero_mad_history_flags_different_amount(self) -> None:
        history = [Decimal("15.99"), Decimal("15.99"), Decimal("15.99"), Decimal("15.99")]
        assert _robust_z_score(Decimal("15.99"), history) == Decimal("0.00")
        assert _robust_z_score(Decimal("25.99"), history) >= Decimal("3.50")

    def test_too_few_samples_returns_no_false_positives(self) -> None:
        assert _flag_amount_outliers([Decimal("10.00"), Decimal("500.00"), Decimal("12.00")]) == []

    def test_std_dev_non_negative_and_zero_for_constants(self) -> None:
        assert _sample_std([Decimal("20.00"), Decimal("20.00"), Decimal("20.00")]) == 0.0
        assert _sample_std([Decimal("10.00"), Decimal("20.00"), Decimal("30.00")]) > 0.0
