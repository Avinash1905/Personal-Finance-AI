"""Formula-injection-safe CSV exporter for transactions and ledger summaries.

Formats ``Decimal`` amounts without float conversion, enforces deterministic
column ordering, supports optional UTF-8 BOM for Excel compatibility, and
computes SHA-256 checksums via ``ExportArtifact``.
"""

from __future__ import annotations

import csv
from decimal import Decimal
import io
from typing import Any, Mapping, Sequence

from finai.exporters import ExportArtifact, sanitize_csv_cell

DEFAULT_COLUMNS: tuple[str, ...] = (
    "transaction_id",
    "posted_date",
    "account_id",
    "merchant",
    "category",
    "amount",
    "currency",
    "status",
    "memo",
)


def export_transactions_csv(
    rows: Sequence[Mapping[str, Any]],
    *,
    columns: Sequence[str] = DEFAULT_COLUMNS,
    delimiter: str = ",",
    include_bom: bool = False,
    filename_hint: str = "transactions.csv",
    neutralize_formulas: bool = True,
) -> ExportArtifact:
    """Serialize transaction dictionaries to a spreadsheet-safe CSV artifact."""
    if not columns:
        raise ValueError("columns must contain at least one header")

    buf = io.StringIO()
    if include_bom:
        buf.write("\ufeff")

    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(columns)

    for row in rows:
        formatted: list[str] = []
        for col in columns:
            val = row.get(col, "")
            if neutralize_formulas:
                formatted.append(sanitize_csv_cell(val))
            elif isinstance(val, Decimal):
                formatted.append(f"{val:.2f}")
            elif val is None:
                formatted.append("")
            else:
                formatted.append(str(val))
        writer.writerow(formatted)

    return ExportArtifact(
        format_name="csv",
        content=buf.getvalue(),
        record_count=len(rows),
        filename_hint=filename_hint,
        media_type="text/csv; charset=utf-8",
    )


def export_category_totals_csv(
    totals: Mapping[str, Decimal],
    currency: str = "USD",
    *,
    sort_by_amount: bool = True,
    filename_hint: str = "category_totals.csv",
) -> ExportArtifact:
    """Export aggregated category spending totals to CSV."""
    items = list(totals.items())
    if sort_by_amount:
        items.sort(key=lambda kv: (-abs(kv[1]), kv[0]))
    else:
        items.sort(key=lambda kv: kv[0])

    total_sum = sum((amt for _, amt in items), Decimal("0.00"))
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(("category", "amount", "currency", "share_pct"))

    for category, amount in items:
        share = (
            (abs(amount) / abs(total_sum) * Decimal("100")).quantize(Decimal("0.01"))
            if total_sum != Decimal("0")
            else Decimal("0.00")
        )
        writer.writerow(
            (
                sanitize_csv_cell(category),
                sanitize_csv_cell(amount),
                sanitize_csv_cell(currency),
                sanitize_csv_cell(share),
            )
        )

    writer.writerow(("TOTAL", sanitize_csv_cell(total_sum), sanitize_csv_cell(currency), "100.00"))

    return ExportArtifact(
        format_name="csv_category_totals",
        content=buf.getvalue(),
        record_count=len(items),
        filename_hint=filename_hint,
        media_type="text/csv; charset=utf-8",
    )
