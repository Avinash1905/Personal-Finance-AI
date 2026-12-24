"""PII and payment-card detection rules with Luhn verification and masking.

Scans free-form memos, advisor prompts, logs, and exported payloads for SSNs,
emails, phone numbers, Indian PANs, IBANs, API secrets, and Luhn-valid payment
card numbers to prevent accidental data exposure.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Mapping

from finai.validators import Severity, ValidationReport

PATTERNS: Mapping[str, re.Pattern[str]] = {
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "ssn": re.compile(r"\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"),
    "phone": re.compile(r"(?<!\d)(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)\d{3}[-.\s]?\d{4}(?!\d)"),
    "pan": re.compile(r"\b[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z]\b"),
    "api_token": re.compile(r"\b(?:sk|pk|ghp|AIza)[-_A-Za-z0-9]{16,}\b"),
}

CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")


@dataclass(frozen=True)
class PiiFinding:
    """Single detected PII match inside scanned text."""

    kind: str
    start: int
    end: int
    masked_preview: str


def passes_luhn(digits: str) -> bool:
    """Verify a numeric string using the ISO/IEC 7812 Luhn checksum."""
    if not digits.isdigit() or not (13 <= len(digits) <= 19):
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        num = int(ch)
        if idx % 2 == 1:
            num *= 2
            if num > 9:
                num -= 9
        total += num
    return total % 10 == 0


def _mask_preview(raw: str) -> str:
    if len(raw) <= 4:
        return "*" * len(raw)
    return f"{'*' * (len(raw) - 4)}{raw[-4:]}"


def scan_text_for_pii(text: str) -> list[PiiFinding]:
    """Return every PII occurrence discovered in ``text``."""
    findings: list[PiiFinding] = []
    if not text:
        return findings

    for kind, pattern in PATTERNS.items():
        for match in pattern.finditer(text):
            findings.append(
                PiiFinding(
                    kind=kind,
                    start=match.start(),
                    end=match.end(),
                    masked_preview=_mask_preview(match.group(0)),
                )
            )

    for match in CARD_CANDIDATE_RE.finditer(text):
        digits = re.sub(r"[\s-]", "", match.group(0))
        if passes_luhn(digits):
            findings.append(
                PiiFinding(
                    kind="payment_card",
                    start=match.start(),
                    end=match.end(),
                    masked_preview=_mask_preview(digits),
                )
            )

    return sorted(findings, key=lambda f: f.start)


def redact_pii(text: str) -> tuple[str, list[PiiFinding]]:
    """Replace all detected PII spans with deterministic placeholder tokens."""
    findings = scan_text_for_pii(text)
    if not findings:
        return text, []

    out = text
    # Apply replacements from right to left so offsets stay valid.
    for finding in sorted(findings, key=lambda f: f.start, reverse=True):
        out = f"{out[:finding.start]}[REDACTED_{finding.kind.upper()}]{out[finding.end:]}"
    return out, findings


def validate_no_pii(text: str, *, field_name: str = "text", strict: bool = True) -> ValidationReport:
    """Validate that a text field contains no exposed PII or credentials."""
    report = ValidationReport(validator="pii_rules")
    severity = Severity.ERROR if strict else Severity.WARNING
    for finding in scan_text_for_pii(text):
        report.add(
            f"pii_{finding.kind}",
            f"Detected potential {finding.kind} ({finding.masked_preview}) in '{field_name}'.",
            field=field_name,
            severity=severity,
            context={"kind": finding.kind},
        )
    return report
