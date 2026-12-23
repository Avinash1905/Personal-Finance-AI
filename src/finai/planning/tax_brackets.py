"""Progressive income tax bracket engine for US Federal and India tax regimes.

All monetary calculations use :class:`decimal.Decimal` rounded with
``ROUND_HALF_UP`` to avoid floating-point drift on slab boundaries.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import Sequence

ZERO = Decimal("0")
CENT = Decimal("0.01")
ONE_RUPEE = Decimal("1")


def _d(value: Decimal | int | float | str) -> Decimal:
    """Convert numeric input to a Decimal without binary float artifacts."""
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _round_money(value: Decimal, unit: Decimal = CENT) -> Decimal:
    """Round a Decimal monetary value to the requested unit."""
    return value.quantize(unit, rounding=ROUND_HALF_UP)


class Jurisdiction(str, Enum):
    """Supported tax jurisdictions."""

    US = "US"
    IN = "IN"


class USFilingStatus(str, Enum):
    """US Federal income tax filing statuses."""

    SINGLE = "single"
    MARRIED_JOINT = "married_joint"
    MARRIED_SEPARATE = "married_separate"
    HEAD_OF_HOUSEHOLD = "head_of_household"


class TaxRegime(str, Enum):
    """India personal income tax regimes."""

    IN_NEW = "in_new"
    IN_OLD = "in_old"


@dataclass(frozen=True)
class TaxBracket:
    """A single progressive tax slab."""

    lower: Decimal
    upper: Decimal | None
    rate: Decimal

    def __post_init__(self) -> None:
        if self.lower < ZERO:
            raise ValueError("Bracket lower bound cannot be negative.")
        if self.upper is not None and self.upper <= self.lower:
            raise ValueError("Bracket upper bound must exceed lower bound.")
        if self.rate < ZERO or self.rate > Decimal("1"):
            raise ValueError("Bracket rate must be between 0 and 1.")

    def taxable_width(self, taxable_income: Decimal) -> Decimal:
        """Return the portion of ``taxable_income`` falling within this slab."""
        if taxable_income <= self.lower:
            return ZERO
        ceiling = taxable_income if self.upper is None else min(taxable_income, self.upper)
        return ceiling - self.lower


@dataclass(frozen=True)
class BracketSlice:
    """Tax charged within one progressive bracket slab."""

    lower: Decimal
    upper: Decimal | None
    rate: Decimal
    taxable_amount: Decimal
    tax_amount: Decimal


@dataclass(frozen=True)
class TaxCalculationResult:
    """Detailed breakdown of a progressive income tax computation."""

    jurisdiction: Jurisdiction
    label: str
    currency: str
    gross_income: Decimal
    standard_deduction: Decimal
    extra_deductions: Decimal
    taxable_income: Decimal
    base_tax: Decimal
    rebate: Decimal
    surcharge: Decimal
    cess: Decimal
    total_tax: Decimal
    net_income: Decimal
    effective_rate: Decimal
    marginal_rate: Decimal
    slices: tuple[BracketSlice, ...]


@dataclass(frozen=True)
class RegimeComparison:
    """Comparison between India's Old and New tax regimes."""

    old_regime: TaxCalculationResult
    new_regime: TaxCalculationResult
    recommended: TaxRegime
    annual_savings: Decimal


# US Federal 2025 brackets (illustrative standard IRS inflation-adjusted schedule)
_US_STANDARD_DEDUCTIONS: dict[USFilingStatus, Decimal] = {
    USFilingStatus.SINGLE: Decimal("15000"),
    USFilingStatus.MARRIED_JOINT: Decimal("30000"),
    USFilingStatus.MARRIED_SEPARATE: Decimal("15000"),
    USFilingStatus.HEAD_OF_HOUSEHOLD: Decimal("22500"),
}

_US_BRACKETS_2025: dict[USFilingStatus, tuple[TaxBracket, ...]] = {
    USFilingStatus.SINGLE: (
        TaxBracket(Decimal("0"), Decimal("11925"), Decimal("0.10")),
        TaxBracket(Decimal("11925"), Decimal("48475"), Decimal("0.12")),
        TaxBracket(Decimal("48475"), Decimal("103350"), Decimal("0.22")),
        TaxBracket(Decimal("103350"), Decimal("197300"), Decimal("0.24")),
        TaxBracket(Decimal("197300"), Decimal("250525"), Decimal("0.32")),
        TaxBracket(Decimal("250525"), Decimal("626350"), Decimal("0.35")),
        TaxBracket(Decimal("626350"), None, Decimal("0.37")),
    ),
    USFilingStatus.MARRIED_JOINT: (
        TaxBracket(Decimal("0"), Decimal("23850"), Decimal("0.10")),
        TaxBracket(Decimal("23850"), Decimal("96950"), Decimal("0.12")),
        TaxBracket(Decimal("96950"), Decimal("206700"), Decimal("0.22")),
        TaxBracket(Decimal("206700"), Decimal("394600"), Decimal("0.24")),
        TaxBracket(Decimal("394600"), Decimal("501050"), Decimal("0.32")),
        TaxBracket(Decimal("501050"), Decimal("751600"), Decimal("0.35")),
        TaxBracket(Decimal("751600"), None, Decimal("0.37")),
    ),
    USFilingStatus.MARRIED_SEPARATE: (
        TaxBracket(Decimal("0"), Decimal("11925"), Decimal("0.10")),
        TaxBracket(Decimal("11925"), Decimal("48475"), Decimal("0.12")),
        TaxBracket(Decimal("48475"), Decimal("103350"), Decimal("0.22")),
        TaxBracket(Decimal("103350"), Decimal("197300"), Decimal("0.24")),
        TaxBracket(Decimal("197300"), Decimal("250525"), Decimal("0.32")),
        TaxBracket(Decimal("250525"), Decimal("375800"), Decimal("0.35")),
        TaxBracket(Decimal("375800"), None, Decimal("0.37")),
    ),
    USFilingStatus.HEAD_OF_HOUSEHOLD: (
        TaxBracket(Decimal("0"), Decimal("17000"), Decimal("0.10")),
        TaxBracket(Decimal("17000"), Decimal("64850"), Decimal("0.12")),
        TaxBracket(Decimal("64850"), Decimal("103350"), Decimal("0.22")),
        TaxBracket(Decimal("103350"), Decimal("197300"), Decimal("0.24")),
        TaxBracket(Decimal("197300"), Decimal("250500"), Decimal("0.32")),
        TaxBracket(Decimal("250500"), Decimal("626350"), Decimal("0.35")),
        TaxBracket(Decimal("626350"), None, Decimal("0.37")),
    ),
}

# India FY 2025-26 slabs (in INR)
_IN_NEW_SLABS: tuple[TaxBracket, ...] = (
    TaxBracket(Decimal("0"), Decimal("400000"), Decimal("0.00")),
    TaxBracket(Decimal("400000"), Decimal("800000"), Decimal("0.05")),
    TaxBracket(Decimal("800000"), Decimal("1200000"), Decimal("0.10")),
    TaxBracket(Decimal("1200000"), Decimal("1600000"), Decimal("0.15")),
    TaxBracket(Decimal("1600000"), Decimal("2000000"), Decimal("0.20")),
    TaxBracket(Decimal("2000000"), Decimal("2400000"), Decimal("0.25")),
    TaxBracket(Decimal("2400000"), None, Decimal("0.30")),
)

_IN_OLD_SLABS: tuple[TaxBracket, ...] = (
    TaxBracket(Decimal("0"), Decimal("250000"), Decimal("0.00")),
    TaxBracket(Decimal("250000"), Decimal("500000"), Decimal("0.05")),
    TaxBracket(Decimal("500000"), Decimal("1000000"), Decimal("0.20")),
    TaxBracket(Decimal("1000000"), None, Decimal("0.30")),
)

_IN_STANDARD_DEDUCTIONS: dict[TaxRegime, Decimal] = {
    TaxRegime.IN_NEW: Decimal("75000"),
    TaxRegime.IN_OLD: Decimal("50000"),
}

_IN_HEALTH_ED_CESS = Decimal("0.04")


def get_us_schedule(status: USFilingStatus) -> tuple[Decimal, tuple[TaxBracket, ...]]:
    """Return ``(standard_deduction, brackets)`` for a US filing status."""
    return _US_STANDARD_DEDUCTIONS[status], _US_BRACKETS_2025[status]


def get_india_schedule(regime: TaxRegime) -> tuple[Decimal, tuple[TaxBracket, ...]]:
    """Return ``(standard_deduction, brackets)`` for an India tax regime."""
    return _IN_STANDARD_DEDUCTIONS[regime], (_IN_NEW_SLABS if regime == TaxRegime.IN_NEW else _IN_OLD_SLABS)


def _apply_brackets(
    taxable_income: Decimal,
    brackets: Sequence[TaxBracket],
    unit: Decimal,
) -> tuple[Decimal, Decimal, tuple[BracketSlice, ...]]:
    slices: list[BracketSlice] = []
    total = ZERO
    marginal = ZERO
    for bracket in brackets:
        amount = bracket.taxable_width(taxable_income)
        if amount <= ZERO:
            continue
        slab_tax = _round_money(amount * bracket.rate, unit)
        total += slab_tax
        marginal = bracket.rate
        slices.append(
            BracketSlice(
                lower=bracket.lower,
                upper=bracket.upper,
                rate=bracket.rate,
                taxable_amount=_round_money(amount, unit),
                tax_amount=slab_tax,
            )
        )
    return total, marginal, tuple(slices)


def _compute_india_surcharge(taxable_income: Decimal, tax_after_rebate: Decimal, regime: TaxRegime) -> Decimal:
    """Compute India income-tax surcharge rate with regime-specific top cap."""
    if tax_after_rebate <= ZERO or taxable_income <= Decimal("5000000"):
        return ZERO
    if taxable_income <= Decimal("10000000"):
        rate = Decimal("0.10")
    elif taxable_income <= Decimal("20000000"):
        rate = Decimal("0.15")
    elif taxable_income <= Decimal("50000000") or regime == TaxRegime.IN_NEW:
        rate = Decimal("0.25")
    else:
        rate = Decimal("0.37")
    return _round_money(tax_after_rebate * rate, ONE_RUPEE)


def _compute_india_rebate(taxable_income: Decimal, base_tax: Decimal, regime: TaxRegime) -> Decimal:
    """Compute Section 87A rebate for eligible resident taxpayers."""
    if regime == TaxRegime.IN_NEW:
        if taxable_income <= Decimal("1200000"):
            return min(base_tax, Decimal("60000"))
        # Marginal relief: tax cannot exceed income above 12,00,000
        excess = taxable_income - Decimal("1200000")
        if base_tax > excess:
            return base_tax - excess
        return ZERO
    if taxable_income <= Decimal("500000"):
        return min(base_tax, Decimal("12500"))
    return ZERO


def calculate_tax(
    gross_income: Decimal | int | float | str,
    *,
    jurisdiction: Jurisdiction = Jurisdiction.US,
    filing_status: USFilingStatus = USFilingStatus.SINGLE,
    regime: TaxRegime = TaxRegime.IN_NEW,
    extra_deductions: Decimal | int | float | str = 0,
    salaried: bool = True,
) -> TaxCalculationResult:
    """Calculate progressive income tax for US Federal or India regimes."""
    gross = _d(gross_income)
    deductions = _d(extra_deductions)
    if gross < ZERO:
        raise ValueError("Gross income cannot be negative.")
    if deductions < ZERO:
        raise ValueError("Extra deductions cannot be negative.")

    if jurisdiction == Jurisdiction.US:
        std_deduction, brackets = get_us_schedule(filing_status)
        effective_std = std_deduction
        taxable = max(ZERO, gross - max(effective_std, deductions))
        # Treat deductions beyond std deduction as itemized delta for reporting clarity
        reported_std = effective_std if deductions <= effective_std else ZERO
        reported_extra = ZERO if deductions <= effective_std else deductions
        base_tax, marginal, slices = _apply_brackets(taxable, brackets, CENT)
        rebate = ZERO
        surcharge = ZERO
        cess = ZERO
        total_tax = _round_money(base_tax, CENT)
        currency = "USD"
        label = f"US Federal 2025 ({filing_status.value})"
        net_income = _round_money(gross - total_tax, CENT)
    else:
        std_deduction, brackets = get_india_schedule(regime)
        reported_std = std_deduction if salaried else ZERO
        reported_extra = deductions if regime == TaxRegime.IN_OLD else ZERO
        taxable = max(ZERO, gross - reported_std - reported_extra)
        base_tax, marginal, slices = _apply_brackets(taxable, brackets, ONE_RUPEE)
        rebate = _round_money(_compute_india_rebate(taxable, base_tax, regime), ONE_RUPEE)
        tax_after_rebate = max(ZERO, base_tax - rebate)
        surcharge = _compute_india_surcharge(taxable, tax_after_rebate, regime)
        cess = _round_money((tax_after_rebate + surcharge) * _IN_HEALTH_ED_CESS, ONE_RUPEE)
        total_tax = _round_money(tax_after_rebate + surcharge + cess, ONE_RUPEE)
        currency = "INR"
        label = f"India FY25-26 ({regime.value})"
        net_income = _round_money(gross - total_tax, ONE_RUPEE)

    effective_rate = (total_tax / gross).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP) if gross > ZERO else ZERO
    return TaxCalculationResult(
        jurisdiction=jurisdiction,
        label=label,
        currency=currency,
        gross_income=gross,
        standard_deduction=reported_std,
        extra_deductions=reported_extra,
        taxable_income=taxable,
        base_tax=base_tax,
        rebate=rebate,
        surcharge=surcharge,
        cess=cess,
        total_tax=total_tax,
        net_income=net_income,
        effective_rate=effective_rate,
        marginal_rate=marginal,
        slices=slices,
    )


def compare_india_regimes(
    gross_income: Decimal | int | float | str,
    *,
    old_regime_deductions: Decimal | int | float | str = 0,
    salaried: bool = True,
) -> RegimeComparison:
    """Compare India Old vs. New regime liability and identify the cheaper option."""
    old_res = calculate_tax(
        gross_income,
        jurisdiction=Jurisdiction.IN,
        regime=TaxRegime.IN_OLD,
        extra_deductions=old_regime_deductions,
        salaried=salaried,
    )
    new_res = calculate_tax(
        gross_income,
        jurisdiction=Jurisdiction.IN,
        regime=TaxRegime.IN_NEW,
        salaried=salaried,
    )
    if old_res.total_tax < new_res.total_tax:
        recommended = TaxRegime.IN_OLD
        savings = new_res.total_tax - old_res.total_tax
    else:
        recommended = TaxRegime.IN_NEW
        savings = old_res.total_tax - new_res.total_tax
    return RegimeComparison(
        old_regime=old_res,
        new_regime=new_res,
        recommended=recommended,
        annual_savings=savings,
    )


def estimate_marginal_savings(
    gross_income: Decimal | int | float | str,
    deduction_amount: Decimal | int | float | str,
    *,
    jurisdiction: Jurisdiction = Jurisdiction.US,
    filing_status: USFilingStatus = USFilingStatus.SINGLE,
    regime: TaxRegime = TaxRegime.IN_OLD,
    base_deductions: Decimal | int | float | str = 0,
) -> Decimal:
    """Return tax saved by claiming ``deduction_amount`` on top of ``base_deductions``."""
    before = calculate_tax(
        gross_income,
        jurisdiction=jurisdiction,
        filing_status=filing_status,
        regime=regime,
        extra_deductions=base_deductions,
    )
    after = calculate_tax(
        gross_income,
        jurisdiction=jurisdiction,
        filing_status=filing_status,
        regime=regime,
        extra_deductions=_d(base_deductions) + _d(deduction_amount),
    )
    return max(ZERO, before.total_tax - after.total_tax)
