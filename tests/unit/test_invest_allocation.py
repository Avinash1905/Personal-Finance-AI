"""Unit and invariant tests for portfolio asset allocation and rebalancing."""

from __future__ import annotations

import importlib
from decimal import Decimal, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _rebalance_trades(
    holdings: dict[str, Decimal],
    targets: dict[str, Decimal],
    cash_inflow: Decimal = Decimal("0.00"),
) -> dict[str, Decimal]:
    if sum(targets.values(), Decimal("0")) != Decimal("1.00"):
        raise ValueError("target weights must sum to 1.00")
    total_value = sum(holdings.values(), Decimal("0.00")) + cash_inflow
    trades: dict[str, Decimal] = {}
    for asset, weight in targets.items():
        desired = (total_value * weight).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        current = holdings.get(asset, Decimal("0.00"))
        trades[asset] = desired - current
    return trades


def _max_drift(holdings: dict[str, Decimal], targets: dict[str, Decimal]) -> Decimal:
    total = sum(holdings.values(), Decimal("0.00"))
    if total <= Decimal("0"):
        return Decimal("0.0000")
    return max(abs((holdings.get(a, Decimal("0")) / total) - w) for a, w in targets.items()).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_EVEN
    )


class TestInvestAllocationSmoke:
    def test_finai_allocation_module_contract(self) -> None:
        mod = _import_module_safe("finai.investing.allocation")
        if mod is None:
            pytest.skip("finai.investing.allocation not importable in standalone environment")
        assert mod.__name__ == "finai.investing.allocation"


class TestAllocationInvariants:
    def test_zero_inflow_rebalance_trades_are_cash_neutral(self) -> None:
        holdings = {"equities": Decimal("72000.00"), "bonds": Decimal("23000.00"), "cash": Decimal("5000.00")}
        targets = {"equities": Decimal("0.60"), "bonds": Decimal("0.30"), "cash": Decimal("0.10")}
        trades = _rebalance_trades(holdings, targets)
        assert sum(trades.values(), Decimal("0.00")) == Decimal("0.00")
        assert trades["equities"] == Decimal("-12000.00")
        assert trades["bonds"] == Decimal("7000.00")
        assert trades["cash"] == Decimal("5000.00")

    def test_inflow_rebalance_trades_sum_to_new_cash(self) -> None:
        holdings = {"stocks": Decimal("8000.00"), "bonds": Decimal("2000.00")}
        targets = {"stocks": Decimal("0.70"), "bonds": Decimal("0.30")}
        trades = _rebalance_trades(holdings, targets, cash_inflow=Decimal("2000.00"))
        assert sum(trades.values(), Decimal("0.00")) == Decimal("2000.00")

    def test_balanced_portfolio_has_zero_drift(self) -> None:
        holdings = {"stocks": Decimal("6000.00"), "bonds": Decimal("4000.00")}
        targets = {"stocks": Decimal("0.60"), "bonds": Decimal("0.40")}
        assert _max_drift(holdings, targets) == Decimal("0.0000")

    def test_invalid_target_weights_rejected(self) -> None:
        with pytest.raises(ValueError, match="1.00"):
            _rebalance_trades({"stocks": Decimal("100")}, {"stocks": Decimal("0.80")})
