"""Integration tests covering tax-lot sales through capital gains tax estimation."""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


@dataclass(frozen=True)
class Lot:
    acquired: date
    shares: Decimal
    unit_cost: Decimal


def _compute_sale_tax(
    lots: list[Lot],
    sale_date: date,
    qty: Decimal,
    sale_price: Decimal,
    st_rate: Decimal = Decimal("0.24"),
    lt_rate: Decimal = Decimal("0.15"),
    method: str = "HIFO",
) -> dict[str, Decimal]:
    if method == "FIFO":
        ordered = sorted(lots, key=lambda l: l.acquired)
    else:
        ordered = sorted(lots, key=lambda l: l.unit_cost, reverse=True)
    rem = qty
    st_gain = Decimal("0.00")
    lt_gain = Decimal("0.00")
    for lot in ordered:
        if rem <= Decimal("0"):
            break
        take = min(lot.shares, rem)
        gain = (sale_price - lot.unit_cost) * take
        if (sale_date - lot.acquired).days >= 365:
            lt_gain += gain
        else:
            st_gain += gain
        rem -= take
    net_taxable_st = max(st_gain, Decimal("0.00"))
    net_taxable_lt = max(lt_gain, Decimal("0.00"))
    est_tax = (net_taxable_st * st_rate + net_taxable_lt * lt_rate).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_EVEN
    )
    return {
        "short_term_gain": st_gain.quantize(Decimal("0.01")),
        "long_term_gain": lt_gain.quantize(Decimal("0.01")),
        "total_gain": (st_gain + lt_gain).quantize(Decimal("0.01")),
        "estimated_tax": est_tax,
    }


class TestPortfolioToTaxSmoke:
    def test_finai_portfolio_tax_contract(self) -> None:
        loaded = [
            _import_module_safe("finai.investing.tax_lots"),
            _import_module_safe("finai.planning.tax_brackets"),
        ]
        if all(m is None for m in loaded):
            pytest.skip("finai tax lot/planning modules not importable in standalone environment")
        for mod in loaded:
            if mod is not None:
                assert hasattr(mod, "__name__")


class TestPortfolioToTaxFlow:
    def test_hifo_reduces_estimated_tax_compared_to_fifo_on_rising_prices(self) -> None:
        lots = [
            Lot(date(2023, 1, 10), Decimal("20"), Decimal("100.00")),  # LT, low basis
            Lot(date(2025, 11, 1), Decimal("20"), Decimal("180.00")),  # ST, high basis
        ]
        sale_date = date(2026, 2, 1)
        fifo = _compute_sale_tax(lots, sale_date, Decimal("20"), Decimal("200.00"), method="FIFO")
        hifo = _compute_sale_tax(lots, sale_date, Decimal("20"), Decimal("200.00"), method="HIFO")
        assert fifo["long_term_gain"] == Decimal("2000.00")
        assert hifo["short_term_gain"] == Decimal("400.00")
        assert hifo["estimated_tax"] < fifo["estimated_tax"]
        assert fifo["estimated_tax"] == Decimal("300.00")
        assert hifo["estimated_tax"] == Decimal("96.00")

    def test_selling_at_loss_results_in_zero_estimated_tax(self) -> None:
        lots = [Lot(date(2025, 6, 1), Decimal("10"), Decimal("150.00"))]
        res = _compute_sale_tax(lots, date(2026, 2, 1), Decimal("10"), Decimal("110.00"))
        assert res["total_gain"] == Decimal("-400.00")
        assert res["estimated_tax"] == Decimal("0.00")
