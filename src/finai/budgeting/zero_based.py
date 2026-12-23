"""Zero-based budget (ZBB) priority waterfall allocator and validator."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Mapping, Sequence

from .base import (
    BudgetAllocationError,
    BudgetEngine,
    BudgetLineItem,
    BudgetPeriod,
    BudgetPlan,
    BudgetValidationResult,
    CategoryType,
    quantize_money,
)

_TYPE_RANK: dict[CategoryType, int] = {
    CategoryType.ESSENTIAL: 1,
    CategoryType.DEBT: 2,
    CategoryType.SAVINGS: 3,
    CategoryType.DISCRETIONARY: 4,
    CategoryType.INCOME: 5,
}


@dataclass(frozen=True)
class AllocationRequest:
    """Requested category funding rule for waterfall zero-based auto-allocation."""

    category: str
    requested_amount: Decimal
    category_type: CategoryType = CategoryType.DISCRETIONARY
    priority: int = 50  # lower number = higher priority
    minimum_amount: Decimal = Decimal("0.00")


@dataclass(frozen=True)
class TrimSuggestion:
    """Recommended reduction to eliminate a zero-based budget deficit."""

    category: str
    current_amount: Decimal
    suggested_reduction: Decimal
    proposed_amount: Decimal


class ZeroBasedBudgetEngine(BudgetEngine):
    """Allocate every cent of income so unassigned balance equals exactly zero."""

    def __init__(self, overflow_category: str = "Savings Buffer") -> None:
        self.overflow_category = overflow_category

    def build_plan(
        self,
        period: BudgetPeriod,
        expected_income: Decimal,
        lines: Sequence[BudgetLineItem],
    ) -> BudgetPlan:
        """Build a zero-based ``BudgetPlan`` preserving provided line items."""
        income = quantize_money(expected_income)
        if income < 0:
            raise BudgetAllocationError("expected_income cannot be negative")
        normalized = tuple(
            BudgetLineItem(
                category=item.category,
                allocated=quantize_money(item.allocated),
                category_type=item.category_type,
                priority=item.priority,
                notes=item.notes,
            )
            for item in lines
        )
        return BudgetPlan(
            name="Zero-Based Budget",
            period=period,
            expected_income=income,
            lines=normalized,
        )

    def auto_allocate(
        self,
        period: BudgetPeriod,
        expected_income: Decimal,
        requests: Sequence[AllocationRequest],
        assign_overflow: bool = True,
    ) -> BudgetPlan:
        """Fund requests in two passes (minimums then targets) by type and priority."""
        income = quantize_money(expected_income)
        if income < 0:
            raise BudgetAllocationError("expected_income cannot be negative")

        ordered = sorted(
            requests,
            key=lambda r: (_TYPE_RANK.get(r.category_type, 9), r.priority, r.category),
        )
        remaining = income
        funded: dict[str, Decimal] = {r.category: Decimal("0.00") for r in ordered}

        # Pass 1: fund essential minimums.
        for req in ordered:
            need = quantize_money(max(Decimal("0.00"), min(req.minimum_amount, req.requested_amount)))
            if need <= 0 or remaining <= 0:
                continue
            grant = min(need, remaining)
            funded[req.category] += grant
            remaining = quantize_money(remaining - grant)

        # Pass 2: fund remaining requested amounts.
        for req in ordered:
            need = quantize_money(max(Decimal("0.00"), req.requested_amount - funded[req.category]))
            if need <= 0 or remaining <= 0:
                continue
            grant = min(need, remaining)
            funded[req.category] += grant
            remaining = quantize_money(remaining - grant)

        lines = [
            BudgetLineItem(
                category=req.category,
                allocated=quantize_money(funded[req.category]),
                category_type=req.category_type,
                priority=req.priority,
            )
            for req in ordered
        ]

        if assign_overflow and remaining > 0:
            existing_idx = next(
                (i for i, line in enumerate(lines) if line.category == self.overflow_category),
                None,
            )
            if existing_idx is not None:
                prev = lines[existing_idx]
                lines[existing_idx] = BudgetLineItem(
                    category=prev.category,
                    allocated=quantize_money(prev.allocated + remaining),
                    category_type=prev.category_type,
                    priority=prev.priority,
                    notes="Includes unallocated surplus sweep",
                )
            else:
                lines.append(
                    BudgetLineItem(
                        category=self.overflow_category,
                        allocated=remaining,
                        category_type=CategoryType.SAVINGS,
                        priority=99,
                        notes="Auto-assigned zero-based surplus",
                    )
                )

        return BudgetPlan(
            name="Zero-Based Budget",
            period=period,
            expected_income=income,
            lines=tuple(lines),
        )

    def validate(self, plan: BudgetPlan) -> BudgetValidationResult:
        """Verify zero-based invariants: uniqueness, non-negativity, zero unassigned."""
        errors: list[str] = []
        warnings: list[str] = []
        seen: set[str] = set()
        for line in plan.lines:
            key = line.category.strip().lower()
            if key in seen:
                errors.append(f"Duplicate budget category: {line.category}")
            seen.add(key)
            if line.allocated < 0:
                errors.append(f"Negative allocation in {line.category}: {line.allocated}")
            if line.allocated == 0:
                warnings.append(f"Category '{line.category}' is funded at $0.00")

        unassigned = plan.unassigned
        if unassigned > 0:
            errors.append(f"Budget is under-assigned by {unassigned}; every dollar must be assigned.")
        elif unassigned < 0:
            errors.append(f"Budget is over-assigned by {abs(unassigned)}.")

        return BudgetValidationResult(
            is_valid=len(errors) == 0,
            errors=tuple(errors),
            warnings=tuple(warnings),
            unassigned_amount=unassigned,
        )

    @staticmethod
    def reallocate(
        plan: BudgetPlan,
        from_category: str,
        to_category: str,
        amount: Decimal,
    ) -> BudgetPlan:
        """Move funds between two categories preserving total allocation."""
        move = quantize_money(amount)
        if move <= 0:
            raise BudgetAllocationError("Reallocation amount must be positive")
        items = list(plan.lines)
        by_name = {item.category: i for i, item in enumerate(items)}
        if from_category not in by_name:
            raise BudgetAllocationError(f"Unknown source category: {from_category}")
        if to_category not in by_name:
            raise BudgetAllocationError(f"Unknown destination category: {to_category}")

        src = items[by_name[from_category]]
        dst = items[by_name[to_category]]
        if src.allocated < move:
            raise BudgetAllocationError(
                f"Insufficient funds in {from_category}: has {src.allocated}, needs {move}"
            )
        items[by_name[from_category]] = BudgetLineItem(
            src.category, quantize_money(src.allocated - move), src.category_type, src.priority, src.notes
        )
        items[by_name[to_category]] = BudgetLineItem(
            dst.category, quantize_money(dst.allocated + move), dst.category_type, dst.priority, dst.notes
        )
        return BudgetPlan(
            name=plan.name,
            period=plan.period,
            expected_income=plan.expected_income,
            lines=tuple(items),
            currency=plan.currency,
            metadata=plan.metadata,
        )

    @staticmethod
    def suggest_trims(
        plan: BudgetPlan,
        protected_minimums: Mapping[str, Decimal] | None = None,
    ) -> list[TrimSuggestion]:
        """Suggest reductions from lowest-priority categories to eliminate a deficit."""
        deficit = quantize_money(plan.total_allocated - plan.expected_income)
        if deficit <= 0:
            return []
        mins = protected_minimums or {}
        candidates = sorted(
            plan.lines,
            key=lambda l: (-_TYPE_RANK.get(l.category_type, 0), -l.priority, -l.allocated),
        )
        suggestions: list[TrimSuggestion] = []
        for line in candidates:
            if deficit <= 0:
                break
            floor = quantize_money(mins.get(line.category, Decimal("0.00")))
            trimmable = quantize_money(max(Decimal("0.00"), line.allocated - floor))
            if trimmable <= 0:
                continue
            cut = min(trimmable, deficit)
            suggestions.append(
                TrimSuggestion(
                    category=line.category,
                    current_amount=line.allocated,
                    suggested_reduction=cut,
                    proposed_amount=quantize_money(line.allocated - cut),
                )
            )
            deficit = quantize_money(deficit - cut)
        return suggestions
