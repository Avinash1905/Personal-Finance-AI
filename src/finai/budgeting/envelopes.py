"""Envelope budgeting engine with configurable end-of-period rollover policies."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Mapping, Sequence

from .base import BudgetAllocationError, quantize_money


class RolloverPolicy(str, Enum):
    """Behavior applied to an envelope's closing balance at period end."""

    NONE = "none"
    FULL = "full"
    CAPPED = "capped"
    CARRY_DEFICIT = "carry_deficit"
    SWEEP_TO_SAVINGS = "sweep_to_savings"


@dataclass(frozen=True)
class EnvelopeConfig:
    """Static definition and rollover rule for a single budget envelope."""

    name: str
    policy: RolloverPolicy = RolloverPolicy.FULL
    rollover_cap: Decimal | None = None
    sweep_target: str | None = None
    default_monthly_funding: Decimal = Decimal("0.00")

    def __post_init__(self) -> None:
        if self.policy == RolloverPolicy.CAPPED and self.rollover_cap is None:
            raise ValueError(f"Envelope '{self.name}' uses CAPPED policy without rollover_cap")
        if self.rollover_cap is not None and self.rollover_cap < 0:
            raise ValueError("rollover_cap must be non-negative")
        if self.policy == RolloverPolicy.SWEEP_TO_SAVINGS and not self.sweep_target:
            raise ValueError(f"Envelope '{self.name}' uses SWEEP_TO_SAVINGS without sweep_target")


@dataclass(frozen=True)
class EnvelopeState:
    """Point-in-time balance sheet for a single envelope."""

    name: str
    carried_in: Decimal
    assigned: Decimal
    activity: Decimal  # negative for spending, positive for refunds

    @property
    def available(self) -> Decimal:
        """Compute current available funds in the envelope."""
        return quantize_money(self.carried_in + self.assigned + self.activity)

    @property
    def is_overspent(self) -> bool:
        return self.available < 0


@dataclass(frozen=True)
class EnvelopeTransition:
    """Audit record produced when closing a period and rolling balances forward."""

    name: str
    closing_available: Decimal
    rolled_forward: Decimal
    swept_amount: Decimal
    swept_to: str | None
    expired_amount: Decimal


class EnvelopeEngine:
    """Manage envelope funding, spending, transfers, and period rollovers."""

    def __init__(self, configs: Sequence[EnvelopeConfig]) -> None:
        self._configs: dict[str, EnvelopeConfig] = {c.name: c for c in configs}
        self._states: dict[str, EnvelopeState] = {
            c.name: EnvelopeState(
                name=c.name,
                carried_in=Decimal("0.00"),
                assigned=Decimal("0.00"),
                activity=Decimal("0.00"),
            )
            for c in configs
        }

    def state(self, name: str) -> EnvelopeState:
        """Return the current state of envelope ``name``."""
        if name not in self._states:
            raise BudgetAllocationError(f"Unknown envelope: {name}")
        return self._states[name]

    def all_states(self) -> tuple[EnvelopeState, ...]:
        """Return immutable snapshots of all configured envelopes."""
        return tuple(self._states.values())

    def total_available(self) -> Decimal:
        """Sum available balances across every envelope."""
        return quantize_money(sum((s.available for s in self._states.values()), Decimal("0.00")))

    def overspent_envelopes(self) -> list[EnvelopeState]:
        """Return all envelopes with a negative available balance."""
        return [s for s in self._states.values() if s.is_overspent]

    def fund(self, name: str, amount: Decimal) -> EnvelopeState:
        """Add (or remove) assigned funding for envelope ``name``."""
        cur = self.state(name)
        new_assigned = quantize_money(cur.assigned + quantize_money(amount))
        updated = EnvelopeState(cur.name, cur.carried_in, new_assigned, cur.activity)
        self._states[name] = updated
        return updated

    def fund_defaults(self) -> dict[str, EnvelopeState]:
        """Apply each envelope's configured default monthly funding."""
        for name, cfg in self._configs.items():
            if cfg.default_monthly_funding != 0:
                self.fund(name, cfg.default_monthly_funding)
        return dict(self._states)

    def record_activity(self, name: str, amount: Decimal) -> EnvelopeState:
        """Record spending (negative) or refund (positive) against an envelope."""
        cur = self.state(name)
        new_activity = quantize_money(cur.activity + quantize_money(amount))
        updated = EnvelopeState(cur.name, cur.carried_in, cur.assigned, new_activity)
        self._states[name] = updated
        return updated

    def transfer(self, from_name: str, to_name: str, amount: Decimal) -> tuple[EnvelopeState, EnvelopeState]:
        """Cover overspending or rebalance by moving assigned dollars between envelopes."""
        move = quantize_money(amount)
        if move <= 0:
            raise BudgetAllocationError("Transfer amount must be positive")
        src = self.state(from_name)
        dst = self.state(to_name)
        if src.available < move:
            raise BudgetAllocationError(
                f"Envelope '{from_name}' has only {src.available} available (cannot transfer {move})"
            )
        new_src = EnvelopeState(src.name, src.carried_in, quantize_money(src.assigned - move), src.activity)
        new_dst = EnvelopeState(dst.name, dst.carried_in, quantize_money(dst.assigned + move), dst.activity)
        self._states[from_name] = new_src
        self._states[to_name] = new_dst
        return new_src, new_dst

    def rollover_period(self, next_funding: Mapping[str, Decimal] | None = None) -> list[EnvelopeTransition]:
        """Close the current period, apply rollover policies, and seed the next period."""
        funding = next_funding or {}
        next_carry: dict[str, Decimal] = {name: Decimal("0.00") for name in self._configs}
        sweeps_incoming: dict[str, Decimal] = {name: Decimal("0.00") for name in self._configs}
        transitions: list[EnvelopeTransition] = []

        for name, cfg in self._configs.items():
            closing = self._states[name].available
            rolled = Decimal("0.00")
            swept = Decimal("0.00")
            swept_to: str | None = None
            expired = Decimal("0.00")

            if cfg.policy == RolloverPolicy.NONE:
                expired = closing if closing > 0 else Decimal("0.00")
            elif cfg.policy == RolloverPolicy.FULL:
                rolled = closing if closing > 0 else Decimal("0.00")
            elif cfg.policy == RolloverPolicy.CARRY_DEFICIT:
                rolled = closing
            elif cfg.policy == RolloverPolicy.CAPPED:
                cap = quantize_money(cfg.rollover_cap or Decimal("0.00"))
                if closing > 0:
                    rolled = min(closing, cap)
                    expired = quantize_money(closing - rolled)
            elif cfg.policy == RolloverPolicy.SWEEP_TO_SAVINGS:
                if closing > 0 and cfg.sweep_target:
                    if cfg.sweep_target not in self._configs:
                        raise BudgetAllocationError(
                            f"Unknown sweep_target '{cfg.sweep_target}' for envelope '{name}'"
                        )
                    swept = closing
                    swept_to = cfg.sweep_target
                    sweeps_incoming[cfg.sweep_target] = quantize_money(
                        sweeps_incoming[cfg.sweep_target] + swept
                    )

            next_carry[name] = quantize_money(next_carry[name] + rolled)
            transitions.append(
                EnvelopeTransition(
                    name=name,
                    closing_available=closing,
                    rolled_forward=quantize_money(rolled),
                    swept_amount=quantize_money(swept),
                    swept_to=swept_to,
                    expired_amount=quantize_money(expired),
                )
            )

        for name in self._configs:
            carry = quantize_money(next_carry[name] + sweeps_incoming[name])
            assigned = quantize_money(funding.get(name, Decimal("0.00")))
            self._states[name] = EnvelopeState(
                name=name,
                carried_in=carry,
                assigned=assigned,
                activity=Decimal("0.00"),
            )

        return transitions
