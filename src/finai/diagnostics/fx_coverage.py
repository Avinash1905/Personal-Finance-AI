"""Multi-currency FX rate coverage and staleness diagnostic checker.

Ensures every foreign currency held in accounts or historical transactions has
an up-to-date conversion rate to the household base currency, preventing
silently dropped or mis-scaled net-worth rollups.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Mapping, Sequence

from finai.diagnostics import DiagnosticReport, DiagnosticStatus


@dataclass(frozen=True)
class FxRateEntry:
    """Published exchange rate converting one unit of ``quote`` into ``base``."""

    base_currency: str
    quote_currency: str
    rate: Decimal
    as_of: date


def audit_fx_coverage(
    base_currency: str,
    required_currencies: Sequence[str],
    rates: Mapping[str, FxRateEntry],
    *,
    as_of_date: date | None = None,
    max_age_days: int = 3,
) -> DiagnosticReport:
    """Check presence, positivity, and freshness of FX rates for required currencies."""
    base = base_currency.strip().upper()
    ref_date = as_of_date or date.today()
    report = DiagnosticReport(suite=f"fx_coverage:{base}")

    unique_ccys = sorted({c.strip().upper() for c in required_currencies if c and c.strip()})
    if not unique_ccys:
        report.add("fx_currencies", DiagnosticStatus.OK, "No currencies supplied to check.")
        return report

    for ccy in unique_ccys:
        if ccy == base:
            report.add(f"fx:{ccy}", DiagnosticStatus.OK, f"Base currency {ccy} needs no conversion.")
            continue

        entry = rates.get(ccy)
        if entry is None:
            report.add(
                f"fx:{ccy}",
                DiagnosticStatus.FAIL,
                f"Missing FX rate for {ccy} -> {base}.",
            )
            continue

        if entry.base_currency.upper() != base:
            report.add(
                f"fx:{ccy}",
                DiagnosticStatus.FAIL,
                f"FX entry base mismatch for {ccy}: expected {base}, got {entry.base_currency}.",
            )
            continue

        if entry.rate <= Decimal("0"):
            report.add(
                f"fx:{ccy}",
                DiagnosticStatus.FAIL,
                f"Invalid non-positive FX rate ({entry.rate}) for {ccy} -> {base}.",
            )
            continue

        age_days = (ref_date - entry.as_of).days
        if age_days > max_age_days:
            report.add(
                f"fx:{ccy}",
                DiagnosticStatus.WARN,
                f"FX rate for {ccy} -> {base} is {age_days} day(s) old (limit {max_age_days}).",
                metadata={"rate": str(entry.rate), "as_of": entry.as_of.isoformat()},
            )
        else:
            report.add(
                f"fx:{ccy}",
                DiagnosticStatus.OK,
                f"FX rate {ccy} -> {base} = {entry.rate} (as of {entry.as_of.isoformat()}).",
                metadata={"rate": str(entry.rate), "as_of": entry.as_of.isoformat()},
            )

    return report
