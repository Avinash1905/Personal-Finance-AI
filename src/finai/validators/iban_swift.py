"""IBAN (ISO 13616) and SWIFT/BIC (ISO 9362) validation utilities.

Implements country-specific IBAN length verification, exact mod-97 checksum
validation without integer overflow issues, and SWIFT/BIC structural checks.
"""

from __future__ import annotations

import re
from typing import Mapping

from finai.validators import ValidationReport

SWIFT_RE = re.compile(r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?$")
IBAN_BASIC_RE = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$")

IBAN_LENGTHS: Mapping[str, int] = {
    "AT": 20, "BE": 16, "CH": 21, "CZ": 24, "DE": 22, "DK": 18,
    "ES": 24, "FI": 18, "FR": 27, "GB": 22, "GR": 27, "HU": 28,
    "IE": 22, "IS": 26, "IT": 27, "LI": 21, "LU": 20, "NL": 18,
    "NO": 15, "PL": 28, "PT": 25, "RO": 24, "SE": 24, "SI": 19,
    "SK": 24, "AE": 23, "SA": 24, "IL": 23, "BR": 29, "TR": 26,
}


def normalize_identifier(value: str) -> str:
    """Strip whitespace and hyphens and uppercase a banking identifier."""
    return re.sub(r"[\s-]+", "", value).upper()


def _iban_mod97(rearranged: str) -> int:
    """Compute ISO 7064 mod-97 iteratively to avoid huge integers."""
    remainder = 0
    for ch in rearranged:
        if ch.isdigit():
            remainder = (remainder * 10 + int(ch)) % 97
        elif "A" <= ch <= "Z":
            num = ord(ch) - 55  # A=10 .. Z=35
            remainder = (remainder * 100 + num) % 97
        else:
            raise ValueError(f"Illegal character in IBAN: {ch!r}")
    return remainder


def compute_iban_check_digits(country_code: str, bban: str) -> str:
    """Compute the two ISO-13616 check digits for a country code and BBAN."""
    cc = country_code.strip().upper()
    clean_bban = normalize_identifier(bban)
    rem = _iban_mod97(f"{clean_bban}{cc}00")
    return f"{98 - rem:02d}"


def validate_iban(raw_iban: str) -> ValidationReport:
    """Validate structure, country length, and mod-97 checksum of an IBAN."""
    report = ValidationReport(validator="iban_validator")
    if not isinstance(raw_iban, str) or not raw_iban.strip():
        report.add("iban_empty", "IBAN must be a non-empty string.", field="iban")
        return report

    iban = normalize_identifier(raw_iban)
    if not IBAN_BASIC_RE.match(iban):
        report.add(
            "iban_invalid_format",
            "IBAN must start with 2 letters, 2 check digits, and 11-30 alphanumeric characters.",
            field="iban",
        )
        return report

    country = iban[:2]
    expected_len = IBAN_LENGTHS.get(country)
    if expected_len is not None and len(iban) != expected_len:
        report.add(
            "iban_wrong_length",
            f"IBAN for country '{country}' must be {expected_len} characters, got {len(iban)}.",
            field="iban",
        )
        return report

    rearranged = iban[4:] + iban[:4]
    try:
        checksum = _iban_mod97(rearranged)
    except ValueError as exc:
        report.add("iban_illegal_char", str(exc), field="iban")
        return report

    if checksum != 1:
        report.add(
            "iban_bad_checksum",
            f"IBAN failed ISO-7064 mod-97 checksum (remainder={checksum}, expected=1).",
            field="iban",
        )
    return report


def validate_swift(raw_bic: str) -> ValidationReport:
    """Validate an 8- or 11-character ISO-9362 SWIFT/BIC identifier."""
    report = ValidationReport(validator="swift_validator")
    if not isinstance(raw_bic, str) or not raw_bic.strip():
        report.add("swift_empty", "SWIFT/BIC code must be a non-empty string.", field="swift")
        return report

    bic = normalize_identifier(raw_bic)
    if len(bic) not in (8, 11):
        report.add(
            "swift_wrong_length",
            f"SWIFT/BIC must be 8 or 11 characters long, got {len(bic)}.",
            field="swift",
        )
        return report

    if not SWIFT_RE.match(bic):
        report.add(
            "swift_invalid_format",
            "SWIFT/BIC must match 4 bank letters, 2 country letters, 2 location chars, optional 3 branch chars.",
            field="swift",
        )
    return report


def format_iban_groups(raw_iban: str) -> str:
    """Format a normalized IBAN into human-readable groups of 4 characters."""
    clean = normalize_identifier(raw_iban)
    return " ".join(clean[i : i + 4] for i in range(0, len(clean), 4))
