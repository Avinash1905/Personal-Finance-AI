"""Accountant-ready tax summary and Schedule-D capital-gains CSV exporter.

Produces structured CSV tables covering income/deduction rollups and closed
investment lots split into short-term vs. long-term holding periods.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import io
from typing import Mapping, Sequence

from finai.exporters import ExportArtifact, sanitize_csv_cell

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class RealizedLotRow:
    """Closed investment lot exported in a capital-gains tax CSV."""

    symbol: str
    acquired_date: date
    sold_date: date
    quantity: Decimal
    cost_basis: Decimal
    proceeds: Decimal
    wash_sale_adjustment: Decimal = ZERO

    @property
    def holding_days(self) -> int:
        return (self.sold_date - self.acquired_date).days

    @property
    def term(self) -> str:
        return "LONG" if self.holding_days > 365 else "SHORT"

    @property
    def gain_or_loss(self) -> Decimal:
        return _q2(self.proceeds - self.cost_basis + self.wash_sale_adjustment)


def export_tax_summary_csv(
    tax_year: int,
    income_buckets: Mapping[str, Decimal],
    deduction_buckets: Mapping[str, Decimal],
    withholding_total: Decimal,
    *,
    currency: str = "USD",
    filename_hint: str | None = None,
) -> ExportArtifact:
    """Export annual income, deductions, and withholdings into one accountant CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(("tax_year", "section", "category", "amount", "currency"))

    inc_total = ZERO
    for cat, amt in sorted(income_buckets.items()):
        q_amt = _q2(amt)
        inc_total += q_amt
        writer.writerow((tax_year, "INCOME", sanitize_csv_cell(cat), sanitize_csv_cell(q_amt), currency))

    ded_total = ZERO
    for cat, amt in sorted(deduction_buckets.items()):
        q_amt = _q2(amt)
        ded_total += q_amt
        writer.writerow((tax_year, "DEDUCTION", sanitize_csv_cell(cat), sanitize_csv_cell(q_amt), currency))

    writer.writerow((tax_year, "WITHHOLDING", "total_tax_withheld", sanitize_csv_cell(_q2(withholding_total)), currency))
    writer.writerow((tax_year, "SUMMARY", "total_income", sanitize_csv_cell(_q2(inc_total)), currency))
    writer.writerow((tax_year, "SUMMARY", "total_deductions", sanitize_csv_cell(_q2(ded_total)), currency))
    writer.writerow((tax_year, "SUMMARY", "estimated_taxable_income", sanitize_csv_cell(_q2(max(ZERO, inc_total - ded_total))), currency))

    count = len(income_buckets) + len(deduction_buckets) + 1
    return ExportArtifact(
        format_name="tax_summary_csv",
        content=buf.getvalue(),
        record_count=count,
        filename_hint=filename_hint or f"tax_summary_{tax_year}.csv",
        media_type="text/csv; charset=utf-8",
    )


def export_capital_gains_csv(
    tax_year: int,
    lots: Sequence[RealizedLotRow],
    *,
    filename_hint: str | None = None,
) -> ExportArtifact:
    """Export realized capital gains/losses in a Form-8949-friendly layout."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        (
            "symbol",
            "term",
            "acquired_date",
            "sold_date",
            "holding_days",
            "quantity",
            "cost_basis",
            "proceeds",
            "wash_sale_adj",
            "gain_or_loss",
        )
    )

    short_net = ZERO
    long_net = ZERO
    ordered = sorted(lots, key=lambda r: (r.term, r.sold_date, r.symbol))
    for lot in ordered:
        gl = lot.gain_or_loss
        if lot.term == "SHORT":
            short_net += gl
        else:
            long_net += gl
        writer.writerow(
            (
                sanitize_csv_cell(lot.symbol.upper()),
                lot.term,
                lot.acquired_date.isoformat(),
                lot.sold_date.isoformat(),
                lot.holding_days,
                str(lot.quantity),
                sanitize_csv_cell(_q2(lot.cost_basis)),
                sanitize_csv_cell(_q2(lot.proceeds)),
                sanitize_csv_cell(_q2(lot.wash_sale_adjustment)),
                sanitize_csv_cell(gl),
            )
        )

    writer.writerow(("NET_SHORT_TERM", "SHORT", "", "", "", "", "", "", "", sanitize_csv_cell(_q2(short_net))))
    writer.writerow(("NET_LONG_TERM", "LONG", "", "", "", "", "", "", "", sanitize_csv_cell(_q2(long_net))))
    writer.writerow(("NET_TOTAL", "ALL", "", "", "", "", "", "", "", sanitize_csv_cell(_q2(short_net + long_net))))

    return ExportArtifact(
        format_name="capital_gains_csv",
        content=buf.getvalue(),
        record_count=len(ordered),
        filename_hint=filename_hint or f"capital_gains_{tax_year}.csv",
        media_type="text/csv; charset=utf-8",
    )
