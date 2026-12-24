"""System, ledger, and privacy diagnostics for Personal-Finance-AI (``finai``).

Provides uniform diagnostic finding envelopes, health status aggregation, and
text/JSON formatting helpers shared across all diagnostic probes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class DiagnosticStatus(str, Enum):
    """Overall status reported by a diagnostic check."""

    OK = "ok"
    WARN = "warn"
    FAIL = "fail"


@dataclass(frozen=True)
class DiagnosticFinding:
    """Single observation returned by a diagnostic probe."""

    check: str
    status: DiagnosticStatus
    summary: str
    detail: str = ""
    metadata: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "check": self.check,
            "status": self.status.value,
            "summary": self.summary,
            "detail": self.detail,
            "metadata": dict(self.metadata),
        }


@dataclass
class DiagnosticReport:
    """Aggregate report compiled across multiple diagnostic checks."""

    suite: str
    findings: list[DiagnosticFinding] = field(default_factory=list)
    generated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    @property
    def overall_status(self) -> DiagnosticStatus:
        statuses = {f.status for f in self.findings}
        if DiagnosticStatus.FAIL in statuses:
            return DiagnosticStatus.FAIL
        if DiagnosticStatus.WARN in statuses:
            return DiagnosticStatus.WARN
        return DiagnosticStatus.OK

    def add(
        self,
        check: str,
        status: DiagnosticStatus,
        summary: str,
        detail: str = "",
        metadata: dict[str, str] | None = None,
    ) -> None:
        self.findings.append(
            DiagnosticFinding(
                check=check,
                status=status,
                summary=summary,
                detail=detail,
                metadata=metadata or {},
            )
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "suite": self.suite,
            "overall_status": self.overall_status.value,
            "generated_at": self.generated_at,
            "findings": [f.to_dict() for f in self.findings],
        }

    def format_text(self) -> str:
        """Render a concise human-readable diagnostics summary."""
        lines = [f"[{self.overall_status.value.upper()}] Diagnostic Suite: {self.suite}"]
        for item in self.findings:
            lines.append(f"  - [{item.status.value.upper():4s}] {item.check}: {item.summary}")
            if item.detail:
                lines.append(f"           {item.detail}")
        return "\n".join(lines)


__all__ = [
    "DiagnosticFinding",
    "DiagnosticReport",
    "DiagnosticStatus",
]
