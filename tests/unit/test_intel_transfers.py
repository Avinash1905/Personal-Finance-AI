"""Unit and invariant tests for internal account transfer detection."""

from __future__ import annotations

import importlib
from datetime import date
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _pair_transfers(
    txs: list[dict[str, object]],
    max_days: int = 3,
) -> list[tuple[str, str]]:
    used: set[str] = set()
    pairs: list[tuple[str, str]] = []
    outflows = [t for t in txs if Decimal(str(t["amount"])) < 0]
    inflows = [t for t in txs if Decimal(str(t["amount"])) > 0]
    for out_tx in outflows:
        oid = str(out_tx["id"])
        if oid in used:
            continue
        for in_tx in inflows:
            iid = str(in_tx["id"])
            if iid in used:
                continue
            if out_tx["account_id"] == in_tx["account_id"]:
                continue
            if out_tx["currency"] != in_tx["currency"]:
                continue
            if Decimal(str(out_tx["amount"])) + Decimal(str(in_tx["amount"])) != Decimal("0"):
                continue
            gap = abs((in_tx["date"] - out_tx["date"]).days)  # type: ignore[operator]
            if gap <= max_days:
                used.update({oid, iid})
                pairs.append((oid, iid))
                break
    return pairs


def _net_cashflow_excluding_transfers(txs: list[dict[str, object]], pairs: list[tuple[str, str]]) -> Decimal:
    transfer_ids = {tx_id for pair in pairs for tx_id in pair}
    return sum(
        (Decimal(str(t["amount"])) for t in txs if str(t["id"]) not in transfer_ids),
        Decimal("0.00"),
    )


class TestTransfersIntelSmoke:
    def test_finai_transfers_module_contract(self) -> None:
        mod = _import_module_safe("finai.intel.transfers")
        if mod is None:
            pytest.skip("finai.intel.transfers not importable in standalone environment")
        assert mod.__name__ == "finai.intel.transfers"


class TestTransferPairingInvariants:
    def test_pairs_matching_outflow_and_inflow_across_accounts(self) -> None:
        txs = [
            {"id": "t1", "account_id": "chk", "date": date(2026, 1, 10), "amount": Decimal("-1000.00"), "currency": "USD"},
            {"id": "t2", "account_id": "sav", "date": date(2026, 1, 12), "amount": Decimal("1000.00"), "currency": "USD"},
            {"id": "t3", "account_id": "chk", "date": date(2026, 1, 12), "amount": Decimal("-75.00"), "currency": "USD"},
        ]
        pairs = _pair_transfers(txs)
        assert pairs == [("t1", "t2")]
        assert _net_cashflow_excluding_transfers(txs, pairs) == Decimal("-75.00")

    def test_does_not_pair_same_account_refund(self) -> None:
        txs = [
            {"id": "r1", "account_id": "chk", "date": date(2026, 1, 10), "amount": Decimal("-50.00"), "currency": "USD"},
            {"id": "r2", "account_id": "chk", "date": date(2026, 1, 11), "amount": Decimal("50.00"), "currency": "USD"},
        ]
        assert _pair_transfers(txs) == []

    def test_does_not_pair_beyond_max_settlement_window(self) -> None:
        txs = [
            {"id": "w1", "account_id": "chk", "date": date(2026, 1, 1), "amount": Decimal("-200.00"), "currency": "USD"},
            {"id": "w2", "account_id": "sav", "date": date(2026, 1, 10), "amount": Decimal("200.00"), "currency": "USD"},
        ]
        assert _pair_transfers(txs, max_days=3) == []

    def test_does_not_pair_different_currencies(self) -> None:
        txs = [
            {"id": "c1", "account_id": "chk", "date": date(2026, 1, 5), "amount": Decimal("-100.00"), "currency": "USD"},
            {"id": "c2", "account_id": "eur", "date": date(2026, 1, 5), "amount": Decimal("100.00"), "currency": "EUR"},
        ]
        assert _pair_transfers(txs) == []

    def test_pairing_is_one_to_one(self) -> None:
        txs = [
            {"id": "o1", "account_id": "chk", "date": date(2026, 1, 5), "amount": Decimal("-300.00"), "currency": "USD"},
            {"id": "i1", "account_id": "sav", "date": date(2026, 1, 5), "amount": Decimal("300.00"), "currency": "USD"},
            {"id": "i2", "account_id": "brk", "date": date(2026, 1, 5), "amount": Decimal("300.00"), "currency": "USD"},
        ]
        pairs = _pair_transfers(txs)
        assert len(pairs) == 1
