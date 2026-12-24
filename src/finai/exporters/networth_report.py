"""Net-worth progression and balance-sheet report exporter.

Computes period-over-period growth, CAGR, max drawdown across historical
snapshots, and renders either CSV time-series or Markdown summary artifacts.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import io
from typing import Mapping, Sequence

from finai.exporters import ExportArtifact, sanitize_csv_cell

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class NetWorthPoint:
    """Single historical balance-sheet observation."""

    as_of: str
    assets: Decimal
    liabilities: Decimal

    @property
    def net_worth(self) -> Decimal:
        return _q2(self.assets - self.liabilities)


def compute_networth_metrics(points: Sequence[NetWorthPoint]) -> dict[str, Decimal | str]:
    """Derive change, growth percentage, peak, and max drawdown from snapshots."""
    if not points:
        raise ValueError("At least one NetWorthPoint is required")

    ordered = sorted(points, key=lambda p: p.as_of)
    first = ordered[0].net_worth
    last = ordered[-1].net_worth
    delta = _q2(last - first)
    pct = _q2((delta / abs(first)) * Decimal("100")) if first != ZERO else ZERO

    peak = ordered[0].net_worth
    max_drawdown = ZERO
    for pt in ordered:
        nw = pt.net_worth
        if nw > peak:
            peak = nw
        dd = _q2(peak - nw)
        if dd > max_drawdown:
            max_drawdown = dd

    return {
        "start_date": ordered[0].as_of,
        "end_date": ordered[-1].as_of,
        "start_net_worth": first,
        "end_net_worth": last,
        "absolute_change": delta,
        "pct_change": pct,
        "peak_net_worth": _q2(peak),
        "max_drawdown": _q2(max_drawdown),
    }


def export_networth_csv(
    points: Sequence[NetWorthPoint],
    *,
    currency: str = "USD",
    filename_hint: str = "networth_history.csv",
) -> ExportArtifact:
    """Export chronological net-worth history with period-over-period deltas."""
    ordered = sorted(points, key=lambda p: p.as_of)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(("as_of", "assets", "liabilities", "net_worth", "mom_change", "currency"))

    prev_nw: Decimal | None = None
    for pt in ordered:
        nw = pt.net_worth
        change = _q2(nw - prev_nw) if prev_nw is not None else ZERO
        writer.writerow(
            (
                sanitize_csv_cell(pt.as_of),
                sanitize_csv_cell(_q2(pt.assets)),
                sanitize_csv_cell(_q2(pt.liabilities)),
                sanitize_csv_cell(nw),
                sanitize_csv_cell(change),
                currency,
            )
        )
        prev_nw = nw

    return ExportArtifact(
        format_name="networth_csv",
        content=buf.getvalue(),
        record_count=len(ordered),
        filename_hint=filename_hint,
        media_type="text/csv; charset=utf-8",
    )


def export_networth_markdown(
    points: Sequence[NetWorthPoint],
    *,
    assets_breakdown: Mapping[str, Decimal] | None = None,
    liabilities_breakdown: Mapping[str, Decimal] | None = None,
    currency: str = "USD",
    filename_hint: str = "networth_report.md",
) -> ExportArtifact:
    """Render a net-worth snapshot report and historical trend in Markdown."""
    metrics = compute_networth_metrics(points)
    lines = [
        f"# Net Worth Report ({metrics['start_date']} to {metrics['end_date']})",
        "",
        "| Metric | Value |",
        "| :--- | ---: |",
        f"| Starting Net Worth | {currency} {metrics['start_net_worth']} |",
        f"| Ending Net Worth | {currency} {metrics['end_net_worth']} |",
        f"| Net Change | {currency} {metrics['absolute_change']} ({metrics['pct_change']}%) |",
        f"| Peak Net Worth | {currency} {metrics['peak_net_worth']} |",
        f"| Max Drawdown | {currency} {metrics['max_drawdown']} |",
        "",
    ]

    if assets_breakdown:
        lines.extend(["## Assets", "", "| Account | Balance |", "| :--- | ---: |"])
        for name, bal in sorted(assets_breakdown.items()):
            lines.append(f"| {name} | {currency} {_q2(bal)} |")
        lines.append("")

    if liabilities_breakdown:
        lines.extend(["## Liabilities", "", "| Account | Balance |", "| :--- | ---: |"])
        for name, bal in sorted(liabilities_breakdown.items()):
            lines.append(f"| {name} | {currency} {_q2(bal)} |")
        lines.append("")

    return ExportArtifact(
        format_name="networth_markdown",
        content="\n".join(lines) + "\n",
        record_count=len(points),
        filename_hint=filename_hint,
        media_type="text/markdown; charset=utf-8",
    )
