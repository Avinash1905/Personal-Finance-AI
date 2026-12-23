"""US itemized-vs-standard and India Old-Regime tax deduction optimizer."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Sequence

ZERO = Decimal("0")
CENT = Decimal("0.01")


def _money(value: Decimal | int | float | str) -> Decimal:
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return dec.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class DeductionItemResult:
    """Utilization summary for a single deduction section or category."""

    code: str
    description: str
    claimed: Decimal
    cap: Decimal | None
    eligible: Decimal
    remaining_headroom: Decimal
    estimated_tax_savings_if_maxed: Decimal


@dataclass(frozen=True)
class USDeductionOptimization:
    """Comparison of US standard versus itemized deduction strategies."""

    filing_status: str
    standard_deduction: Decimal
    itemized_total: Decimal
    recommended_strategy: str
    effective_deduction: Decimal
    bunching_gap: Decimal
    breakdown: tuple[DeductionItemResult, ...]
    recommendations: tuple[str, ...]


@dataclass(frozen=True)
class IndiaDeductionOptimization:
    """Chapter VI-A and Section 24(b) optimization report for India."""

    total_eligible: Decimal
    total_additional_headroom: Decimal
    estimated_additional_savings: Decimal
    breakdown: tuple[DeductionItemResult, ...]
    recommendations: tuple[str, ...]


_US_STANDARD: dict[str, Decimal] = {
    "single": Decimal("15000"),
    "married_joint": Decimal("30000"),
    "married_separate": Decimal("15000"),
    "head_of_household": Decimal("22500"),
}


def optimize_us_deductions(
    gross_income: Decimal | int | float,
    *,
    filing_status: str = "single",
    marginal_rate: Decimal | float = Decimal("0.22"),
    state_local_taxes: Decimal | int | float = 0,
    mortgage_interest: Decimal | int | float = 0,
    charitable_cash: Decimal | int | float = 0,
    medical_expenses: Decimal | int | float = 0,
    other_itemized: Decimal | int | float = 0,
) -> USDeductionOptimization:
    """Evaluate US standard vs. itemized deductions with SALT and medical AGI floors."""
    status = filing_status.lower()
    if status not in _US_STANDARD:
        raise ValueError(f"Unsupported US filing status: {filing_status}")

    agi = max(ZERO, _money(gross_income))
    rate = Decimal(str(marginal_rate))
    std = _US_STANDARD[status]

    salt_cap = Decimal("5000") if status == "married_separate" else Decimal("10000")
    salt_raw = max(ZERO, _money(state_local_taxes))
    salt_elig = min(salt_raw, salt_cap)

    mort_elig = max(ZERO, _money(mortgage_interest))

    charity_cap = _money(agi * Decimal("0.60"))
    charity_raw = max(ZERO, _money(charitable_cash))
    charity_elig = min(charity_raw, charity_cap)

    med_floor = _money(agi * Decimal("0.075"))
    med_raw = max(ZERO, _money(medical_expenses))
    med_elig = max(ZERO, med_raw - med_floor)

    other_elig = max(ZERO, _money(other_itemized))

    breakdown = (
        DeductionItemResult(
            code="SALT",
            description="State and local taxes (capped)",
            claimed=salt_raw,
            cap=salt_cap,
            eligible=salt_elig,
            remaining_headroom=max(ZERO, salt_cap - salt_elig),
            estimated_tax_savings_if_maxed=ZERO,
        ),
        DeductionItemResult(
            code="MORTGAGE_INT",
            description="Qualified mortgage interest",
            claimed=mort_elig,
            cap=None,
            eligible=mort_elig,
            remaining_headroom=ZERO,
            estimated_tax_savings_if_maxed=ZERO,
        ),
        DeductionItemResult(
            code="CHARITY",
            description="Cash charitable contributions (60% AGI cap)",
            claimed=charity_raw,
            cap=charity_cap,
            eligible=charity_elig,
            remaining_headroom=max(ZERO, charity_cap - charity_elig),
            estimated_tax_savings_if_maxed=_money(max(ZERO, charity_cap - charity_elig) * rate),
        ),
        DeductionItemResult(
            code="MEDICAL",
            description="Medical expenses above 7.5% AGI floor",
            claimed=med_raw,
            cap=None,
            eligible=med_elig,
            remaining_headroom=ZERO,
            estimated_tax_savings_if_maxed=ZERO,
        ),
        DeductionItemResult(
            code="OTHER",
            description="Other allowable itemized deductions",
            claimed=other_elig,
            cap=None,
            eligible=other_elig,
            remaining_headroom=ZERO,
            estimated_tax_savings_if_maxed=ZERO,
        ),
    )

    itemized = _money(sum((item.eligible for item in breakdown), ZERO))
    strategy = "itemized" if itemized > std else "standard"
    effective = max(std, itemized)
    bunching_gap = max(ZERO, _money(std - itemized))

    recs: list[str] = []
    if strategy == "standard":
        if ZERO < bunching_gap <= Decimal("5000"):
            recs.append(
                f"You are only ${bunching_gap} below the standard deduction; consider bunching two years of charitable gifts into one tax year."
            )
        else:
            recs.append("Claim the standard deduction; current itemized amounts do not exceed the threshold.")
    else:
        recs.append(f"Itemizing saves an extra ${_money((itemized - std) * rate)} vs. the standard deduction.")
    if salt_raw > salt_cap:
        recs.append(f"SALT deduction is capped at ${salt_cap}; ${salt_raw - salt_cap} is non-deductible.")
    if med_raw > ZERO and med_elig == ZERO:
        recs.append(f"Medical expenses did not clear the 7.5% AGI floor (${med_floor}).")

    return USDeductionOptimization(
        filing_status=status,
        standard_deduction=std,
        itemized_total=itemized,
        recommended_strategy=strategy,
        effective_deduction=effective,
        bunching_gap=bunching_gap,
        breakdown=breakdown,
        recommendations=tuple(recs),
    )


def optimize_india_deductions(
    *,
    marginal_rate: Decimal | float = Decimal("0.312"),
    sec_80c: Decimal | int | float = 0,
    sec_80ccd_1b: Decimal | int | float = 0,
    sec_80d_self: Decimal | int | float = 0,
    sec_80d_parents: Decimal | int | float = 0,
    parents_senior: bool = False,
    self_senior: bool = False,
    sec_80e_edu_loan: Decimal | int | float = 0,
    sec_80g_charity: Decimal | int | float = 0,
    sec_24b_home_loan: Decimal | int | float = 0,
) -> IndiaDeductionOptimization:
    """Optimize India Old-Regime tax deductions and highlight unused headroom."""
    rate = Decimal(str(marginal_rate))
    self_80d_cap = Decimal("50000") if self_senior else Decimal("25000")
    parents_80d_cap = Decimal("50000") if parents_senior else Decimal("25000")

    entries: Sequence[tuple[str, str, Decimal, Decimal | None]] = (
        ("80C", "PPF, ELSS, EPF, LIC, tax-saver FD", _money(sec_80c), Decimal("150000")),
        ("80CCD(1B)", "Additional NPS self contribution", _money(sec_80ccd_1b), Decimal("50000")),
        ("80D_SELF", "Health insurance (self & family)", _money(sec_80d_self), self_80d_cap),
        ("80D_PARENTS", "Health insurance (parents)", _money(sec_80d_parents), parents_80d_cap),
        ("80E", "Education loan interest (no cap)", _money(sec_80e_edu_loan), None),
        ("80G", "Eligible charitable donations", _money(sec_80g_charity), None),
        ("24(b)", "Self-occupied home loan interest", _money(sec_24b_home_loan), Decimal("200000")),
    )

    items: list[DeductionItemResult] = []
    recs: list[str] = []
    total_elig = ZERO
    total_headroom = ZERO
    total_potential = ZERO

    for code, desc, raw, cap in entries:
        claimed = max(ZERO, raw)
        eligible = min(claimed, cap) if cap is not None else claimed
        headroom = max(ZERO, cap - eligible) if cap is not None else ZERO
        potential = _money(headroom * rate)
        total_elig += eligible
        total_headroom += headroom
        total_potential += potential
        items.append(
            DeductionItemResult(
                code=code,
                description=desc,
                claimed=claimed,
                cap=cap,
                eligible=eligible,
                remaining_headroom=headroom,
                estimated_tax_savings_if_maxed=potential,
            )
        )
        if headroom > ZERO and code in {"80C", "80CCD(1B)", "80D_SELF", "80D_PARENTS"}:
            recs.append(f"Section {code}: {headroom} INR headroom unused (potential savings ~{potential} INR).")

    if not recs:
        recs.append("All capped Chapter VI-A deductions are fully utilized.")

    return IndiaDeductionOptimization(
        total_eligible=_money(total_elig),
        total_additional_headroom=_money(total_headroom),
        estimated_additional_savings=_money(total_potential),
        breakdown=tuple(items),
        recommendations=tuple(recs),
    )
