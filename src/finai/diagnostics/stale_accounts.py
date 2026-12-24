"""Stale account feed and balance-freshness diagnostic probe.

Identifies connected bank, card, brokerage, or manual accounts whose last
successful sync timestamp has aged past configurable SLA thresholds.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Sequence

from finai.diagnostics import DiagnosticReport, DiagnosticStatus


@dataclass(frozen=True)
class AccountSyncState:
    """Sync telemetry record for a single tracked financial account."""

    account_id: str
    institution: str
    account_type: str
    last_synced_at: datetime | None
    last_error: str = ""
    manual_entry: bool = False


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def audit_stale_accounts(
    accounts: Sequence[AccountSyncState],
    *,
    now: datetime | None = None,
    warn_after_hours: int = 48,
    fail_after_hours: int = 168,
    manual_warn_days: int = 30,
) -> DiagnosticReport:
    """Evaluate sync freshness for every active account and emit findings."""
    ref = _ensure_utc(now or datetime.now(timezone.utc))
    report = DiagnosticReport(suite="stale_accounts")

    if not accounts:
        report.add(
            "accounts_present",
            DiagnosticStatus.WARN,
            "No accounts provided for freshness audit.",
        )
        return report

    for acct in sorted(accounts, key=lambda a: a.account_id):
        check_id = f"sync:{acct.account_id}"
        if acct.last_synced_at is None:
            report.add(
                check_id,
                DiagnosticStatus.FAIL,
                f"{acct.institution} ({acct.account_id}) has never synced.",
                detail=acct.last_error,
            )
            continue

        age = ref - _ensure_utc(acct.last_synced_at)
        age_hours = max(0.0, age.total_seconds() / 3600.0)
        age_days = age_hours / 24.0

        if acct.manual_entry:
            status = (
                DiagnosticStatus.WARN if age_days >= manual_warn_days else DiagnosticStatus.OK
            )
            summary = f"Manual account last updated {age_days:.1f} day(s) ago."
        elif acct.last_error:
            status = DiagnosticStatus.FAIL if age_hours >= warn_after_hours else DiagnosticStatus.WARN
            summary = f"Sync error on {acct.institution}; last good sync {age_hours:.1f}h ago."
        elif age_hours >= fail_after_hours:
            status = DiagnosticStatus.FAIL
            summary = f"Account stale: {age_days:.1f} day(s) since last sync."
        elif age_hours >= warn_after_hours:
            status = DiagnosticStatus.WARN
            summary = f"Account lagging: {age_hours:.1f}h since last sync."
        else:
            status = DiagnosticStatus.OK
            summary = f"Fresh ({age_hours:.1f}h old)."

        report.add(
            check_id,
            status,
            summary,
            detail=acct.last_error,
            metadata={
                "institution": acct.institution,
                "account_type": acct.account_type,
                "age_hours": f"{age_hours:.1f}",
            },
        )

    return report
