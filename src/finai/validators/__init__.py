"""Domain validation primitives for Personal-Finance-AI (``finai``).

Provides structured ``ValidationIssue`` and ``ValidationReport`` types used
consistently across currency, banking identifier, ledger balance, schema,
budget rule, tax lot, and PII validators.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Iterable


class Severity(str, Enum):
    """Severity levels assigned to validation findings."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class ValidationIssue:
    """Single actionable finding emitted by a validator."""

    code: str
    message: str
    field: str = ""
    severity: Severity = Severity.ERROR
    context: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "field": self.field,
            "severity": self.severity.value,
            "context": dict(self.context),
        }


@dataclass
class ValidationReport:
    """Aggregated outcome across one or more validation checks."""

    validator: str
    issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def errors(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == Severity.ERROR]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == Severity.WARNING]

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0

    def add(
        self,
        code: str,
        message: str,
        *,
        field: str = "",
        severity: Severity = Severity.ERROR,
        context: dict[str, str] | None = None,
    ) -> None:
        self.issues.append(
            ValidationIssue(
                code=code,
                message=message,
                field=field,
                severity=severity,
                context=context or {},
            )
        )

    def merge(self, other: ValidationReport) -> None:
        self.issues.extend(other.issues)

    def to_dict(self) -> dict[str, Any]:
        return {
            "validator": self.validator,
            "is_valid": self.is_valid,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "issues": [issue.to_dict() for issue in self.issues],
        }


def run_validation_suite(
    name: str,
    checks: Iterable[Callable[[], ValidationReport]],
) -> ValidationReport:
    """Execute a sequence of validation callables and combine their reports."""
    combined = ValidationReport(validator=name)
    for check in checks:
        combined.merge(check())
    return combined


__all__ = [
    "Severity",
    "ValidationIssue",
    "ValidationReport",
    "run_validation_suite",
]
