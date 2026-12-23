"""Split transaction allocation and shared expense settle-up solver."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from enum import Enum
from typing import Mapping, Sequence

_CENT = Decimal("0.01")


class SplitMode(str, Enum):
    """Supported methods for allocating a shared expense across participants."""

    EQUAL = "equal"
    EXACT = "exact"
    PERCENTAGE = "percentage"
    SHARES = "shares"


@dataclass(frozen=True)
class SplitAllocation:
    """Computed currency share owed by a single participant."""

    participant: str
    amount: Decimal


@dataclass(frozen=True)
class SharedExpense:
    """Shared purchase paid by one participant and split among others."""

    expense_id: str
    payer: str
    total_amount: Decimal
    allocations: tuple[SplitAllocation, ...]
    category: str = "Shared"
    description: str = ""

    def share_for(self, participant: str) -> Decimal:
        """Return the share owed by ``participant``, or zero if absent."""
        for alloc in self.allocations:
            if alloc.participant == participant:
                return alloc.amount
        return Decimal("0.00")


@dataclass(frozen=True)
class SettlementTransfer:
    """Recommended reimbursement transfer from debtor to creditor."""

    from_participant: str
    to_participant: str
    amount: Decimal


def _q(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _largest_remainder_allocate(
    total: Decimal,
    weights: Sequence[tuple[str, Decimal]],
) -> tuple[SplitAllocation, ...]:
    """Allocate ``total`` proportionally with exact cent conservation."""
    total_q = _q(total)
    weight_sum = sum((w for _, w in weights), Decimal("0"))
    if weight_sum <= 0:
        raise ValueError("weights must sum to a positive value")

    raw_shares: list[tuple[str, Decimal, Decimal]] = []
    allocated_floor = Decimal("0.00")
    for name, weight in weights:
        exact = (total_q * weight) / weight_sum
        floored = exact.quantize(_CENT, rounding=ROUND_DOWN)
        remainder = exact - floored
        raw_shares.append((name, floored, remainder))
        allocated_floor += floored

    residual_cents = int(((total_q - allocated_floor) / _CENT).to_integral_value())
    # Assign extra pennies to the largest fractional remainders deterministically.
    order = sorted(range(len(raw_shares)), key=lambda i: (-raw_shares[i][2], raw_shares[i][0]))
    adjusted = [Decimal(s[1]) for s in raw_shares]
    for idx in order[:residual_cents]:
        adjusted[idx] += _CENT

    return tuple(
        SplitAllocation(participant=raw_shares[i][0], amount=_q(adjusted[i]))
        for i in range(len(raw_shares))
    )


class SplitEngine:
    """Create penny-exact shared expense splits and compute optimal settlements."""

    def split_expense(
        self,
        expense_id: str,
        payer: str,
        total_amount: Decimal,
        mode: SplitMode,
        participants: Sequence[str] | None = None,
        values: Mapping[str, Decimal] | None = None,
        category: str = "Shared",
        description: str = "",
    ) -> SharedExpense:
        """Build a validated ``SharedExpense`` whose allocations sum to ``total_amount``."""
        total = _q(total_amount)
        if total <= 0:
            raise ValueError("total_amount must be positive")

        if mode == SplitMode.EQUAL:
            names = list(participants or (values.keys() if values else ()))
            if not names:
                raise ValueError("participants must be non-empty for equal split")
            weights = [(name, Decimal("1")) for name in names]
            allocs = _largest_remainder_allocate(total, weights)
        elif mode == SplitMode.EXACT:
            if not values:
                raise ValueError("values required for exact split")
            allocs = tuple(SplitAllocation(k, _q(v)) for k, v in values.items())
            if sum((a.amount for a in allocs), Decimal("0.00")) != total:
                raise ValueError("exact split allocations must sum strictly to total_amount")
            if any(a.amount < 0 for a in allocs):
                raise ValueError("exact split amounts must be non-negative")
        elif mode == SplitMode.PERCENTAGE:
            if not values:
                raise ValueError("values required for percentage split")
            pct_sum = sum(values.values(), Decimal("0"))
            if abs(pct_sum - Decimal("100")) > Decimal("0.01"):
                raise ValueError(f"percentages must sum to 100, got {pct_sum}")
            allocs = _largest_remainder_allocate(total, list(values.items()))
        elif mode == SplitMode.SHARES:
            if not values:
                raise ValueError("values required for shares split")
            if any(v < 0 for v in values.values()):
                raise ValueError("share weights must be non-negative")
            allocs = _largest_remainder_allocate(total, list(values.items()))
        else:
            raise ValueError(f"unsupported split mode: {mode}")

        return SharedExpense(
            expense_id=expense_id,
            payer=payer,
            total_amount=total,
            allocations=allocs,
            category=category,
            description=description,
        )

    def split_with_tax_and_tip(
        self,
        expense_id: str,
        payer: str,
        item_subtotals: Mapping[str, Decimal],
        tax: Decimal = Decimal("0.00"),
        tip: Decimal = Decimal("0.00"),
        category: str = "Dining",
        description: str = "",
    ) -> SharedExpense:
        """Split an itemized bill allocating tax and tip proportionally to subtotals."""
        if not item_subtotals:
            raise ValueError("item_subtotals must be non-empty")
        subtotal_sum = sum(item_subtotals.values(), Decimal("0.00"))
        if subtotal_sum <= 0:
            raise ValueError("subtotal sum must be positive")
        extras = _q(tax) + _q(tip)
        extra_allocs = {
            a.participant: a.amount
            for a in _largest_remainder_allocate(extras, list(item_subtotals.items()))
        } if extras > 0 else {k: Decimal("0.00") for k in item_subtotals}

        combined = tuple(
            SplitAllocation(name, _q(base + extra_allocs[name]))
            for name, base in item_subtotals.items()
        )
        total = _q(sum((a.amount for a in combined), Decimal("0.00")))
        return SharedExpense(
            expense_id=expense_id,
            payer=payer,
            total_amount=total,
            allocations=combined,
            category=category,
            description=description,
        )

    @staticmethod
    def compute_balances(expenses: Sequence[SharedExpense]) -> dict[str, Decimal]:
        """Return net balance per participant (+ owed to them, - they owe)."""
        balances: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        for exp in expenses:
            balances[exp.payer] += exp.total_amount
            for alloc in exp.allocations:
                balances[alloc.participant] -= alloc.amount
        return {name: _q(bal) for name, bal in sorted(balances.items())}

    @staticmethod
    def simplify_settlements(balances: Mapping[str, Decimal]) -> list[SettlementTransfer]:
        """Compute a compact greedy set of transfers that settles all balances."""
        creditors = sorted(
            ((name, _q(amt)) for name, amt in balances.items() if _q(amt) > 0),
            key=lambda x: (-x[1], x[0]),
        )
        debtors = sorted(
            ((name, _q(-amt)) for name, amt in balances.items() if _q(amt) < 0),
            key=lambda x: (-x[1], x[0]),
        )

        transfers: list[SettlementTransfer] = []
        i = j = 0
        while i < len(debtors) and j < len(creditors):
            debtor, owed = debtors[i]
            creditor, due = creditors[j]
            amount = min(owed, due)
            if amount > 0:
                transfers.append(SettlementTransfer(debtor, creditor, _q(amount)))
            rem_owed = _q(owed - amount)
            rem_due = _q(due - amount)
            if rem_owed == 0:
                i += 1
            else:
                debtors[i] = (debtor, rem_owed)
            if rem_due == 0:
                j += 1
            else:
                creditors[j] = (creditor, rem_due)
        return transfers

    @staticmethod
    def personal_net_spend(
        expenses: Sequence[SharedExpense],
        participant: str,
    ) -> dict[str, Decimal]:
        """Return true personal spend by category for ``participant``."""
        totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        for exp in expenses:
            share = exp.share_for(participant)
            if share > 0:
                totals[exp.category] += share
        return {k: _q(v) for k, v in totals.items()}
