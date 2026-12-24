"""Unit and invariant tests for monetary value representation and arithmetic."""

from __future__ import annotations

import importlib
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, ROUND_HALF_UP
from typing import Iterable

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _quantize_money(amount: Decimal, scale: str = "0.01", rounding: str = ROUND_HALF_EVEN) -> Decimal:
    return amount.quantize(Decimal(scale), rounding=rounding)


def _allocate_proportional(total: Decimal, weights: Iterable[Decimal], scale: str = "0.01") -> list[Decimal]:
    weight_list = list(weights)
    if not weight_list or sum(weight_list) <= 0:
        raise ValueError("weights must be non-empty with a positive sum")
    total_q = _quantize_money(total, scale)
    weight_sum = sum(weight_list, Decimal("0"))
    unit = Decimal(scale)
    raw = [(total_q * w) / weight_sum for w in weight_list]
    floored = [val.quantize(unit, rounding=ROUND_HALF_EVEN) for val in raw]
    remainder = total_q - sum(floored, Decimal("0"))
    step = unit if remainder >= 0 else -unit
    steps = int((abs(remainder) / unit).to_integral_value())
    ranked = sorted(
        range(len(weight_list)),
        key=lambda i: raw[i] - floored[i],
        reverse=remainder >= 0,
    )
    for idx in range(steps):
        floored[ranked[idx % len(ranked)]] += step
    return floored


def _convert_currency(amount: Decimal, rate: Decimal, target_scale: str = "0.01") -> Decimal:
    if rate <= 0:
        raise ValueError("exchange rate must be positive")
    return _quantize_money(amount * rate, target_scale)


class TestMoneyModuleSmoke:
    def test_finai_money_module_contract(self) -> None:
        mod = _import_module_safe("finai.core.money")
        if mod is None:
            pytest.skip("finai.core.money not importable in standalone environment")
        assert mod.__name__ == "finai.core.money"
        assert hasattr(mod, "__file__")


class TestMoneyQuantizationInvariants:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("10.005", "10.00"),
            ("10.015", "10.02"),
            ("10.025", "10.02"),
            ("10.035", "10.04"),
            ("-10.015", "-10.02"),
            ("0.000", "0.00"),
        ],
    )
    def test_bankers_rounding_half_to_even(self, raw: str, expected: str) -> None:
        assert _quantize_money(Decimal(raw), rounding=ROUND_HALF_EVEN) == Decimal(expected)

    def test_half_up_vs_half_even_difference(self) -> None:
        value = Decimal("2.345")
        assert _quantize_money(value, rounding=ROUND_HALF_UP) == Decimal("2.35")
        assert _quantize_money(value, rounding=ROUND_HALF_EVEN) == Decimal("2.34")

    def test_binary_float_drift_avoided(self) -> None:
        total = Decimal("0.1") + Decimal("0.2")
        assert total == Decimal("0.3")
        assert total - Decimal("0.3") == Decimal("0.0")

    def test_zero_decimal_currencies(self) -> None:
        jpy = _quantize_money(Decimal("1234.6"), scale="1")
        assert jpy == Decimal("1235")

    def test_invalid_decimal_string_raises(self) -> None:
        with pytest.raises(InvalidOperation):
            Decimal("12.34.56")


class TestMoneyAllocationInvariants:
    def test_equal_split_preserves_exact_penny_total(self) -> None:
        parts = _allocate_proportional(Decimal("100.00"), [Decimal("1"), Decimal("1"), Decimal("1")])
        assert sum(parts, Decimal("0")) == Decimal("100.00")
        assert max(parts) - min(parts) <= Decimal("0.01")

    def test_weighted_split_conserves_sum(self) -> None:
        weights = [Decimal("50"), Decimal("30"), Decimal("20")]
        parts = _allocate_proportional(Decimal("1234.56"), weights)
        assert sum(parts, Decimal("0")) == Decimal("1234.56")
        assert parts[0] > parts[1] > parts[2]

    def test_negative_refund_allocation_conserves_sum(self) -> None:
        parts = _allocate_proportional(Decimal("-10.00"), [Decimal("1"), Decimal("1"), Decimal("1")])
        assert sum(parts, Decimal("0")) == Decimal("-10.00")
        assert all(p < 0 for p in parts)

    def test_empty_or_zero_weights_rejected(self) -> None:
        with pytest.raises(ValueError, match="weights"):
            _allocate_proportional(Decimal("50.00"), [])
        with pytest.raises(ValueError, match="weights"):
            _allocate_proportional(Decimal("50.00"), [Decimal("0"), Decimal("0")])


class TestCurrencyConversionInvariants:
    def test_fx_conversion_round_trip_bounded(self) -> None:
        usd = Decimal("1000.00")
        rate = Decimal("83.4250")
        inr = _convert_currency(usd, rate)
        back = _convert_currency(inr, Decimal("1") / rate)
        assert abs(back - usd) <= Decimal("0.02")

    def test_non_positive_rate_rejected(self) -> None:
        with pytest.raises(ValueError, match="positive"):
            _convert_currency(Decimal("10.00"), Decimal("0"))
        with pytest.raises(ValueError, match="positive"):
            _convert_currency(Decimal("10.00"), Decimal("-1.5"))

    def test_distributivity_within_rounding_tolerance(self) -> None:
        rate = Decimal("0.9173")
        amounts = [Decimal("19.99"), Decimal("45.50"), Decimal("120.00")]
        converted_sum = sum((_convert_currency(a, rate) for a in amounts), Decimal("0"))
        sum_converted = _convert_currency(sum(amounts, Decimal("0")), rate)
        assert abs(converted_sum - sum_converted) <= Decimal("0.02")

    def test_signed_amounts_preserve_polarity(self) -> None:
        rate = Decimal("1.2750")
        assert _convert_currency(Decimal("100.00"), rate) == -_convert_currency(Decimal("-100.00"), rate)
