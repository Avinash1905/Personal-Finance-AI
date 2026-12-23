"""Shared budget schemas, period arithmetic, and abstract budget engine contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import Mapping, Sequence

_CENT = Decimal("0.01")


class BudgetAllocationError(ValueError):
    """Raised when a budget plan violates allocation or period invariants."""


class BudgetPeriodKind(str, Enum):
    """Supported budget cycle lengths."""

    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    SEMIMONTHLY = "semimonthly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUAL = "annual"


class CategoryType(str, Enum):
    """High-level functional grouping for budget categories."""

    ESSENTIAL = "essential"
    DISCRETIONARY = "discretionary"
    SAVINGS = "savings"
    DEBT = "debt"
    INCOME = "income"


def quantize_money(value: Decimal | int | str) -> Decimal:
    """Quantize a numeric value to two decimal places using ROUND_HALF_UP."""
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return dec.quantize(_CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class BudgetPeriod:
    """Closed calendar interval [start_date, end_date] for a budgeting cycle."""

    kind: BudgetPeriodKind
    start_date: date
    end_date: date
    label: str = ""

    def __post_init__(self) -> None:
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")

    @property
    def total_days(self) -> int:
        return (self.end_date - self.start_date).days + 1

    def contains(self, target: date) -> bool:
        """Return True if ``target`` falls inside this budget period."""
        return self.start_date <= target <= self.end_date

    def elapsed_days(self, as_of: date) -> int:
        """Count elapsed days inside this period as of ``as_of``."""
        if as_of < self.start_date:
            return 0
        if as_of >= self.end_date:
            return self.total_days
        return (as_of - self.start_date).days + 1

    def remaining_days(self, as_of: date) -> int:
        """Count days remaining including ``as_of`` when inside the period."""
        if as_of > self.end_date:
            return 0
        if as_of < self.start_date:
            return self.total_days
        return (self.end_date - as_of).days + 1

    def elapsed_fraction(self, as_of: date) -> float:
        """Return the fraction of this period elapsed as of ``as_of`` in [0, 1]."""
        return round(self.elapsed_days(as_of) / self.total_days, 6)

    def next_period(self) -> "BudgetPeriod":
        """Construct the immediately following period of the same kind."""
        next_start = self.end_date + timedelta(days=1)
        if self.kind == BudgetPeriodKind.MONTHLY:
            return BudgetPeriod.for_month(next_start.year, next_start.month)
        if self.kind == BudgetPeriodKind.QUARTERLY:
            return BudgetPeriod.for_quarter(next_start.year, ((next_start.month - 1) // 3) + 1)
        if self.kind == BudgetPeriodKind.ANNUAL:
            return BudgetPeriod.for_year(next_start.year)
        if self.kind == BudgetPeriodKind.SEMIMONTHLY:
            last = calendar.monthrange(next_start.year, next_start.month)[1]
            if next_start.day == 1:
                return BudgetPeriod(self.kind, next_start, date(next_start.year, next_start.month, 15))
            return BudgetPeriod(self.kind, next_start, date(next_start.year, next_start.month, last))
        return BudgetPeriod(
            kind=self.kind,
            start_date=next_start,
            end_date=next_start + timedelta(days=self.total_days - 1),
        )

    @classmethod
    def for_month(cls, year: int, month: int) -> "BudgetPeriod":
        last = calendar.monthrange(year, month)[1]
        return cls(
            kind=BudgetPeriodKind.MONTHLY,
            start_date=date(year, month, 1),
            end_date=date(year, month, last),
            label=f"{year:04d}-{month:02d}",
        )

    @classmethod
    def for_quarter(cls, year: int, quarter: int) -> "BudgetPeriod":
        if quarter not in (1, 2, 3, 4):
            raise ValueError("quarter must be between 1 and 4")
        start_m = (quarter - 1) * 3 + 1
        end_m = start_m + 2
        last = calendar.monthrange(year, end_m)[1]
        return cls(
            kind=BudgetPeriodKind.QUARTERLY,
            start_date=date(year, start_m, 1),
            end_date=date(year, end_m, last),
            label=f"{year:04d}-Q{quarter}",
        )

    @classmethod
    def for_year(cls, year: int) -> "BudgetPeriod":
        return cls(
            kind=BudgetPeriodKind.ANNUAL,
            start_date=date(year, 1, 1),
            end_date=date(year, 12, 31),
            label=f"{year:04d}",
        )


@dataclass(frozen=True)
class BudgetLineItem:
    """Target allocation for a single budget category."""

    category: str
    allocated: Decimal
    category_type: CategoryType = CategoryType.DISCRETIONARY
    priority: int = 50
    notes: str = ""

    def __post_init__(self) -> None:
        if self.allocated < 0:
            raise BudgetAllocationError(f"Negative allocation for {self.category}: {self.allocated}")


@dataclass(frozen=True)
class BudgetPlan:
    """Immutable budget plan produced by any ``BudgetEngine`` implementation."""

    name: str
    period: BudgetPeriod
    expected_income: Decimal
    lines: tuple[BudgetLineItem, ...]
    currency: str = "USD"
    metadata: Mapping[str, str] = field(default_factory=dict)

    @property
    def total_allocated(self) -> Decimal:
        return quantize_money(sum((line.allocated for line in self.lines), Decimal("0.00")))

    @property
    def unassigned(self) -> Decimal:
        return quantize_money(self.expected_income - self.total_allocated)

    def allocation_map(self) -> dict[str, Decimal]:
        """Return category-to-allocated mapping."""
        return {line.category: quantize_money(line.allocated) for line in self.lines}


@dataclass(frozen=True)
class BudgetValidationResult:
    """Outcome of validating a ``BudgetPlan`` against engine rules."""

    is_valid: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    unassigned_amount: Decimal = Decimal("0.00")


def prorate_amount(
    monthly_amount: Decimal,
    target_kind: BudgetPeriodKind,
) -> Decimal:
    """Convert a monthly currency amount to another budget period cadence."""
    annual = monthly_amount * Decimal("12")
    divisors: dict[BudgetPeriodKind, Decimal] = {
        BudgetPeriodKind.WEEKLY: Decimal("52"),
        BudgetPeriodKind.BIWEEKLY: Decimal("26"),
        BudgetPeriodKind.SEMIMONTHLY: Decimal("24"),
        BudgetPeriodKind.MONTHLY: Decimal("12"),
        BudgetPeriodKind.QUARTERLY: Decimal("4"),
        BudgetPeriodKind.ANNUAL: Decimal("1"),
    }
    return quantize_money(annual / divisors[target_kind])


class BudgetEngine(ABC):
    """Abstract base interface implemented by concrete budgeting strategies."""

    @abstractmethod
    def build_plan(
        self,
        period: BudgetPeriod,
        expected_income: Decimal,
        lines: Sequence[BudgetLineItem],
    ) -> BudgetPlan:
        """Construct a budget plan for the given period and income."""

    @abstractmethod
    def validate(self, plan: BudgetPlan) -> BudgetValidationResult:
        """Validate a budget plan and return errors and warnings."""
