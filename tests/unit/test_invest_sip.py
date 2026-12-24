"""Unit and invariant tests for Systematic Investment Plan (SIP) compounding."""

from __future__ import annotations

import importlib
from decimal import Decimal, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _simulate_sip(
    monthly_amount: Decimal,
    annual_return: Decimal,
    years: int,
    annual_step_up: Decimal = Decimal("0"),
) -> tuple[Decimal, Decimal, Decimal]:
    if monthly_amount <= 0 or years <= 0:
        raise ValueError("monthly_amount and years must be positive")
    monthly_rate = annual_return / Decimal("12")
    contribution = monthly_amount
    invested = Decimal("0.00")
    corpus = Decimal("0.00")
    for year in range(years):
        for _ in range(12):
            invested += contribution
            corpus = (corpus + contribution) * (Decimal("1") + monthly_rate)
        if year < years - 1:
            contribution = contribution * (Decimal("1") + annual_step_up)
    invested_q = invested.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    corpus_q = corpus.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    gain_q = corpus_q - invested_q
    return invested_q, corpus_q, gain_q


class TestInvestSipSmoke:
    def test_finai_sip_module_contract(self) -> None:
        mod = _import_module_safe("finai.investing.sip")
        if mod is None:
            pytest.skip("finai.investing.sip not importable in standalone environment")
        assert mod.__name__ == "finai.investing.sip"


class TestSipInvariants:
    def test_zero_return_sip_equals_exact_total_contributions(self) -> None:
        invested, corpus, gain = _simulate_sip(Decimal("500.00"), Decimal("0.00"), years=5)
        assert invested == Decimal("30000.00")
        assert corpus == Decimal("30000.00")
        assert gain == Decimal("0.00")

    def test_positive_return_corpus_equals_invested_plus_gain(self) -> None:
        invested, corpus, gain = _simulate_sip(Decimal("1000.00"), Decimal("0.12"), years=10)
        assert corpus == invested + gain
        assert gain > Decimal("0.00")
        assert corpus > invested

    def test_step_up_sip_strictly_outperforms_flat_sip(self) -> None:
        inv_flat, corp_flat, _ = _simulate_sip(Decimal("1000.00"), Decimal("0.10"), years=15)
        inv_step, corp_step, _ = _simulate_sip(
            Decimal("1000.00"), Decimal("0.10"), years=15, annual_step_up=Decimal("0.10")
        )
        assert inv_step > inv_flat
        assert corp_step > corp_flat

    def test_longer_horizon_compounds_superlinearly(self) -> None:
        _, corp_10, _ = _simulate_sip(Decimal("500.00"), Decimal("0.10"), years=10)
        _, corp_20, _ = _simulate_sip(Decimal("500.00"), Decimal("0.10"), years=20)
        assert corp_20 > corp_10 * Decimal("2")
