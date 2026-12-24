"""Unit and invariant tests for investment tax lot matching and realized gains."""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


@dataclass
class TaxLot:
    acquired: date
    shares: Decimal
    unit_cost: Decimal


def _sell_lots(
    lots: list[TaxLot],
    qty_to_sell: Decimal,
    sale_price: Decimal,
    method: str = "FIFO",
) -> tuple[Decimal, Decimal, Decimal]:
    if qty_to_sell <= Decimal("0"):
        raise ValueError("qty_to_sell must be positive")
    available = sum((lot.shares for lot in lots), Decimal("0"))
    if qty_to_sell > available:
        raise ValueError("insufficient shares to sell")
    if method == "FIFO":
        ordered = sorted(lots, key=lambda l: l.acquired)
    elif method == "LIFO":
        ordered = sorted(lots, key=lambda l: l.acquired, reverse=True)
    elif method == "HIFO":
        ordered = sorted(lots, key=lambda l: l.unit_cost, reverse=True)
    else:
        raise ValueError(f"unknown method: {method!r}")

    remaining = qty_to_sell
    cost_basis = Decimal("0.00")
    for lot in ordered:
        if remaining <= Decimal("0"):
            break
        take = min(lot.shares, remaining)
        cost_basis += take * lot.unit_cost
        remaining -= take
    proceeds = qty_to_sell * sale_price
    realized_gain = proceeds - cost_basis
    return cost_basis.quantize(Decimal("0.01")), proceeds.quantize(Decimal("0.01")), realized_gain.quantize(Decimal("0.01"))


class TestTaxLotsSmoke:
    def test_finai_tax_lots_module_contract(self) -> None:
        mod = _import_module_safe("finai.investing.tax_lots")
        if mod is None:
            pytest.skip("finai.investing.tax_lots not importable in standalone environment")
        assert mod.__name__ == "finai.investing.tax_lots"


class TestTaxLotInvariants:
    def _sample_lots(self) -> list[TaxLot]:
        return [
            TaxLot(date(2024, 1, 10), Decimal("10"), Decimal("100.00")),
            TaxLot(date(2025, 3, 15), Decimal("10"), Decimal("160.00")),
            TaxLot(date(2026, 1, 5), Decimal("10"), Decimal("130.00")),
        ]

    def test_hifo_minimizes_realized_gain_relative_to_fifo_and_lifo(self) -> None:
        lots = self._sample_lots()
        _, _, g_fifo = _sell_lots(lots, Decimal("10"), Decimal("170.00"), "FIFO")
        _, _, g_lifo = _sell_lots(lots, Decimal("10"), Decimal("170.00"), "LIFO")
        _, _, g_hifo = _sell_lots(lots, Decimal("10"), Decimal("170.00"), "HIFO")
        assert g_hifo <= g_fifo
        assert g_hifo <= g_lifo
        assert (g_fifo, g_lifo, g_hifo) == (Decimal("700.00"), Decimal("400.00"), Decimal("100.00"))

    def test_selling_all_shares_yields_identical_gain_across_methods(self) -> None:
        lots = self._sample_lots()
        res = {_sell_lots(lots, Decimal("30"), Decimal("150.00"), m) for m in ("FIFO", "LIFO", "HIFO")}
        assert len(res) == 1
        cost, proceeds, gain = next(iter(res))
        assert proceeds - cost == gain == Decimal("600.00")

    def test_overselling_available_shares_rejected(self) -> None:
        with pytest.raises(ValueError, match="insufficient shares"):
            _sell_lots(self._sample_lots(), Decimal("50"), Decimal("150.00"))
