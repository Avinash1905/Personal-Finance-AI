"""Tax season preparation recipe for aggregating deductions and documents.

Buckets tax-relevant ledger items, compares itemized deductions against the
configured standard deduction, estimates realized capital gains, and tracks
required form collection status (W-2, 1099-INT, 1099-DIV, 1099-B, Form 16).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Mapping, Sequence

CENT = Decimal("0.01")
ZERO = Decimal("0.00")

DEDUCTIBLE_CATEGORIES = frozenset(
    {
        "charity",
        "mortgage_interest",
        "state_local_tax",
        "medical",
        "retirement_pretax",
        "hsa",
        "education_interest",
    }
)


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class TaxLedgerItem:
    """Single income, deduction, or withholding record for a tax year."""

    item_id: str
    tax_year: int
    category: str
    amount: Decimal
    document_ref: str = ""
    notes: str = ""


@dataclass(frozen=True)
class CapitalGainLot:
    """Closed investment lot contributing to realized gains or losses."""

    symbol: str
    cost_basis: Decimal
    proceeds: Decimal
    holding_days: int

    @property
    def gain(self) -> Decimal:
        return _q2(self.proceeds - self.cost_basis)

    @property
    def is_long_term(self) -> bool:
        return self.holding_days > 365


@dataclass
class TaxPrepPackage:
    """Organized package prepared for tax filing or accountant review."""

    tax_year: int
    gross_income: Decimal
    tax_withheld: Decimal
    deductions_by_category: dict[str, Decimal] = field(default_factory=dict)
    total_itemized_deductions: Decimal = ZERO
    standard_deduction: Decimal = ZERO
    recommended_deduction_mode: str = "standard"
    short_term_capital_gains: Decimal = ZERO
    long_term_capital_gains: Decimal = ZERO
    missing_documents: list[str] = field(default_factory=list)
    unreferenced_items: list[str] = field(default_factory=list)
    checklist: list[str] = field(default_factory=list)


def prepare_tax_season(
    tax_year: int,
    items: Sequence[TaxLedgerItem],
    expected_documents: Sequence[str],
    received_documents: Sequence[str],
    standard_deduction: Decimal = Decimal("14600.00"),
    closed_lots: Sequence[CapitalGainLot] = (),
    salt_cap: Decimal | None = Decimal("10000.00"),
) -> TaxPrepPackage:
    """Compile year-end tax totals, deduction choice, and missing forms."""
    year_items = [item for item in items if item.tax_year == tax_year]
    gross_income = ZERO
    withheld = ZERO
    deductions: dict[str, Decimal] = defaultdict(lambda: ZERO)
    unreferenced: list[str] = []

    for item in year_items:
        cat = item.category.lower().strip()
        amt = _q2(item.amount)
        if cat == "income":
            gross_income += amt
        elif cat == "withholding":
            withheld += abs(amt)
        elif cat in DEDUCTIBLE_CATEGORIES:
            deductions[cat] += abs(amt)
            if not item.document_ref.strip():
                unreferenced.append(item.item_id)

    if salt_cap is not None and "state_local_tax" in deductions:
        deductions["state_local_tax"] = min(deductions["state_local_tax"], _q2(salt_cap))

    itemized_total = _q2(sum(deductions.values(), ZERO))
    std_q = _q2(standard_deduction)
    mode = "itemized" if itemized_total > std_q else "standard"

    st_gains = _q2(sum((lot.gain for lot in closed_lots if not lot.is_long_term), ZERO))
    lt_gains = _q2(sum((lot.gain for lot in closed_lots if lot.is_long_term), ZERO))

    received_set = {doc.upper().strip() for doc in received_documents}
    missing_docs = sorted(
        doc for doc in expected_documents if doc.upper().strip() not in received_set
    )

    checklist: list[str] = []
    if missing_docs:
        checklist.append(f"Collect missing tax form(s): {', '.join(missing_docs)}.")
    if unreferenced:
        checklist.append(f"Attach receipts/refs for {len(unreferenced)} deduction item(s).")
    if st_gains < ZERO or lt_gains < ZERO:
        checklist.append("Verify capital loss carryover eligibility from prior tax year.")
    checklist.append(f"Use {mode} deduction strategy (itemized={itemized_total}, standard={std_q}).")

    return TaxPrepPackage(
        tax_year=tax_year,
        gross_income=_q2(gross_income),
        tax_withheld=_q2(withheld),
        deductions_by_category={k: _q2(v) for k, v in sorted(deductions.items())},
        total_itemized_deductions=itemized_total,
        standard_deduction=std_q,
        recommended_deduction_mode=mode,
        short_term_capital_gains=st_gains,
        long_term_capital_gains=lt_gains,
        missing_documents=missing_docs,
        unreferenced_items=unreferenced,
        checklist=checklist,
    )
