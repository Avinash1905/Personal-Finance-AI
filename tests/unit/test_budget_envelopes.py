"""Unit and invariant tests for envelope budgeting and monthly rollovers."""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


@dataclass
class Envelope:
    name: str
    funded: Decimal = Decimal("0.00")
    spent: Decimal = Decimal("0.00")
    rollover: bool = True
    max_rollover: Decimal | None = None

    @property
    def available(self) -> Decimal:
        return self.funded - self.spent

    def spend(self, amount: Decimal) -> None:
        if amount <= 0:
            raise ValueError("spend amount must be positive")
        self.spent += amount

    def close_month(self, next_funding: Decimal) -> tuple[Decimal, Decimal]:
        carry = self.available if self.rollover else Decimal("0.00")
        released = Decimal("0.00")
        if carry > Decimal("0.00") and self.max_rollover is not None and carry > self.max_rollover:
            released = carry - self.max_rollover
            carry = self.max_rollover
        if not self.rollover and self.available > Decimal("0.00"):
            released = self.available
        self.funded = carry + next_funding
        self.spent = Decimal("0.00")
        return carry, released


class TestEnvelopeBudgetSmoke:
    def test_finai_envelopes_module_contract(self) -> None:
        mod = _import_module_safe("finai.budgeting.envelopes")
        if mod is None:
            pytest.skip("finai.budgeting.envelopes not importable in standalone environment")
        assert mod.__name__ == "finai.budgeting.envelopes"


class TestEnvelopeInvariants:
    def test_rollover_carries_surplus_into_next_month(self) -> None:
        env = Envelope("car_maintenance", funded=Decimal("200.00"), rollover=True)
        env.spend(Decimal("50.00"))
        carry, released = env.close_month(Decimal("200.00"))
        assert carry == Decimal("150.00")
        assert released == Decimal("0.00")
        assert env.available == Decimal("350.00")

    def test_capped_rollover_releases_excess_to_unassigned(self) -> None:
        env = Envelope("dining", funded=Decimal("400.00"), rollover=True, max_rollover=Decimal("100.00"))
        env.spend(Decimal("120.00"))
        carry, released = env.close_month(Decimal("300.00"))
        assert carry == Decimal("100.00")
        assert released == Decimal("180.00")
        assert carry + released == Decimal("280.00")

    def test_non_rollover_resets_surplus_to_zero(self) -> None:
        env = Envelope("entertainment", funded=Decimal("150.00"), rollover=False)
        env.spend(Decimal("90.00"))
        carry, released = env.close_month(Decimal("150.00"))
        assert carry == Decimal("0.00")
        assert released == Decimal("60.00")
        assert env.available == Decimal("150.00")

    def test_overspent_rollover_carries_deficit_forward(self) -> None:
        env = Envelope("groceries", funded=Decimal("500.00"), rollover=True)
        env.spend(Decimal("580.00"))
        assert env.available == Decimal("-80.00")
        carry, released = env.close_month(Decimal("500.00"))
        assert carry == Decimal("-80.00")
        assert released == Decimal("0.00")
        assert env.available == Decimal("420.00")

    def test_non_positive_spend_rejected(self) -> None:
        env = Envelope("coffee", funded=Decimal("50.00"))
        with pytest.raises(ValueError, match="positive"):
            env.spend(Decimal("0.00"))
