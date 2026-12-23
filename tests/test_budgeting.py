"""Unit tests for envelope budgets, rollover carry-forward, and cash runway."""

from __future__ import annotations

from dataclasses import dataclass
import math

import pytest


@dataclass
class Envelope:
    category: str
    monthly_limit: float
    rollover_balance: float = 0.0
    rollover_enabled: bool = False
    max_rollover: float = 500.0

    def evaluate(self, spent: float) -> dict:
        available = self.monthly_limit + (self.rollover_balance if self.rollover_enabled else 0.0)
        remaining = round(available - spent, 2)
        util = round((spent / available) * 100.0, 2) if available > 0 else 0.0
        status = "exceeded" if spent > available else ("warning" if util >= 80.0 else "on_track")
        return {"available": round(available, 2), "remaining": remaining, "utilization_pct": util, "status": status}

    def close_month(self, spent: float) -> float:
        if not self.rollover_enabled:
            self.rollover_balance = 0.0
            return 0.0
        leftover = max(0.0, self.evaluate(spent)["remaining"])
        self.rollover_balance = round(min(leftover, self.max_rollover), 2)
        return self.rollover_balance


def compute_runway_months(liquid_cash: float, monthly_burn: float) -> float:
    if liquid_cash < 0:
        raise ValueError("liquid_cash cannot be negative")
    if monthly_burn <= 0:
        return math.inf
    return round(liquid_cash / monthly_burn, 2)


def test_envelope_warning_and_exceeded_thresholds() -> None:
    env = Envelope("dining", monthly_limit=400.0)
    assert env.evaluate(250.0)["status"] == "on_track"
    assert env.evaluate(320.0)["status"] == "warning"
    assert env.evaluate(425.0)["status"] == "exceeded"


def test_rollover_carries_forward_and_respects_cap() -> None:
    env = Envelope("travel", monthly_limit=300.0, rollover_enabled=True, max_rollover=400.0)
    assert env.close_month(100.0) == 200.0
    assert env.evaluate(50.0)["available"] == 500.0
    assert env.close_month(50.0) == 400.0  # capped at max_rollover


def test_rollover_disabled_resets_to_zero() -> None:
    env = Envelope("groceries", monthly_limit=600.0, rollover_balance=50.0, rollover_enabled=False)
    assert env.close_month(400.0) == 0.0
    assert env.rollover_balance == 0.0


def test_emergency_fund_runway() -> None:
    assert compute_runway_months(18000.0, 3000.0) == 6.0
    assert math.isinf(compute_runway_months(5000.0, 0.0))
    with pytest.raises(ValueError):
        compute_runway_months(-100.0, 2000.0)
