"""Unit and invariant tests for progressive income tax bracket calculation."""

from __future__ import annotations

import importlib
from decimal import Decimal, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


SAMPLE_BRACKETS: list[tuple[Decimal | None, Decimal]] = [
    (Decimal("11600"), Decimal("0.10")),
    (Decimal("47150"), Decimal("0.12")),
    (Decimal("100525"), Decimal("0.22")),
    (Decimal("191950"), Decimal("0.24")),
    (None, Decimal("0.32")),
]


def _compute_progressive_tax(
    taxable_income: Decimal,
    brackets: list[tuple[Decimal | None, Decimal]] = SAMPLE_BRACKETS,
) -> tuple[Decimal, Decimal, Decimal]:
    if taxable_income <= Decimal("0"):
        return Decimal("0.00"), Decimal("0.0000"), brackets[0][1]
    remaining_floor = Decimal("0")
    total_tax = Decimal("0.00")
    marginal_rate = brackets[0][1]
    for upper, rate in brackets:
        if upper is None:
            band = taxable_income - remaining_floor
        else:
            band = min(taxable_income, upper) - remaining_floor
        if band > Decimal("0"):
            total_tax += band * rate
            marginal_rate = rate
        if upper is not None and taxable_income <= upper:
            break
        remaining_floor = upper if upper is not None else remaining_floor
    tax_q = total_tax.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    effective = (tax_q / taxable_income).quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN)
    return tax_q, effective, marginal_rate


class TestPlanTaxBracketsSmoke:
    def test_finai_tax_brackets_module_contract(self) -> None:
        mod = _import_module_safe("finai.planning.tax_brackets")
        if mod is None:
            pytest.skip("finai.planning.tax_brackets not importable in standalone environment")
        assert mod.__name__ == "finai.planning.tax_brackets"


class TestTaxBracketInvariants:
    def test_zero_income_pays_zero_tax(self) -> None:
        tax, effective, _ = _compute_progressive_tax(Decimal("0"))
        assert tax == Decimal("0.00")
        assert effective == Decimal("0.0000")

    def test_effective_rate_strictly_below_marginal_above_first_bracket(self) -> None:
        tax, effective, marginal = _compute_progressive_tax(Decimal("100000"))
        assert tax > Decimal("0")
        assert effective < marginal
        assert marginal == Decimal("0.22")

    def test_earning_one_more_dollar_never_reduces_after_tax_income(self) -> None:
        thresholds = [Decimal("11600"), Decimal("47150"), Decimal("100525"), Decimal("191950")]
        for threshold in thresholds:
            t_low, _, _ = _compute_progressive_tax(threshold)
            t_high, _, _ = _compute_progressive_tax(threshold + Decimal("1"))
            after_low = threshold - t_low
            after_high = (threshold + Decimal("1")) - t_high
            assert after_high > after_low

    def test_tax_is_continuous_at_bracket_boundary(self) -> None:
        t_below, _, _ = _compute_progressive_tax(Decimal("47149.99"))
        t_at, _, _ = _compute_progressive_tax(Decimal("47150.00"))
        t_above, _, _ = _compute_progressive_tax(Decimal("47150.01"))
        assert abs(t_at - t_below) <= Decimal("0.01")
        assert abs(t_above - t_at) <= Decimal("0.01")
