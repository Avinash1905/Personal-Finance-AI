"""Validators for Indian financial identifiers: PAN, IFSC, and UPI VPA.

Checks structural grammar, PAN holder-entity classification codes, IFSC bank
prefix and reserved fifth-zero rule, and masks identifiers for safe logging.
"""

from __future__ import annotations

import re
from typing import Mapping

from finai.validators import ValidationReport

PAN_RE = re.compile(r"^[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z]$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
UPI_RE = re.compile(r"^[a-zA-Z0-9._-]{2,256}@[a-zA-Z]{2,64}$")

PAN_HOLDER_TYPES: Mapping[str, str] = {
    "A": "Association of Persons",
    "B": "Body of Individuals",
    "C": "Company",
    "F": "Firm / LLP",
    "G": "Government",
    "H": "Hindu Undivided Family",
    "L": "Local Authority",
    "J": "Artificial Juridical Person",
    "P": "Individual",
    "T": "Trust",
}

KNOWN_IFSC_PREFIXES: Mapping[str, str] = {
    "HDFC": "HDFC Bank",
    "ICIC": "ICICI Bank",
    "SBIN": "State Bank of India",
    "UTIB": "Axis Bank",
    "KKBK": "Kotak Mahindra Bank",
    "BARB": "Bank of Baroda",
    "PUNB": "Punjab National Bank",
    "CNRB": "Canara Bank",
    "INDB": "IndusInd Bank",
    "YESB": "Yes Bank",
}


def validate_pan(raw_pan: str, *, expected_holder_code: str | None = None) -> ValidationReport:
    """Validate an Indian Permanent Account Number (PAN)."""
    report = ValidationReport(validator="pan_validator")
    if not isinstance(raw_pan, str) or not raw_pan.strip():
        report.add("pan_empty", "PAN must be a non-empty string.", field="pan")
        return report

    pan = raw_pan.strip().upper()
    if len(pan) != 10:
        report.add("pan_wrong_length", f"PAN must be exactly 10 characters, got {len(pan)}.", field="pan")
        return report

    if not PAN_RE.match(pan):
        report.add(
            "pan_invalid_format",
            "PAN must match AAAAA9999A with a valid 4th-letter entity code.",
            field="pan",
        )
        return report

    if expected_holder_code is not None and pan[3] != expected_holder_code.upper():
        report.add(
            "pan_holder_mismatch",
            f"Expected PAN entity code '{expected_holder_code.upper()}', got '{pan[3]}'.",
            field="pan",
        )
    return report


def pan_holder_type(raw_pan: str) -> str:
    """Return the descriptive entity type encoded in a valid PAN."""
    pan = raw_pan.strip().upper()
    if not PAN_RE.match(pan):
        raise ValueError("Invalid PAN format")
    return PAN_HOLDER_TYPES[pan[3]]


def mask_pan(raw_pan: str) -> str:
    """Mask the middle characters of a PAN for privacy-safe logs and UIs."""
    pan = raw_pan.strip().upper()
    if len(pan) != 10:
        return "**********"
    return f"{pan[:2]}****{pan[-4:]}"


def validate_ifsc(raw_ifsc: str) -> ValidationReport:
    """Validate an 11-character Reserve Bank of India IFSC branch code."""
    report = ValidationReport(validator="ifsc_validator")
    if not isinstance(raw_ifsc, str) or not raw_ifsc.strip():
        report.add("ifsc_empty", "IFSC code must be a non-empty string.", field="ifsc")
        return report

    ifsc = raw_ifsc.strip().upper()
    if len(ifsc) != 11:
        report.add("ifsc_wrong_length", f"IFSC must be 11 characters long, got {len(ifsc)}.", field="ifsc")
        return report

    if ifsc[4] != "0":
        report.add("ifsc_missing_reserved_zero", "5th character of IFSC must be '0'.", field="ifsc")
        return report

    if not IFSC_RE.match(ifsc):
        report.add(
            "ifsc_invalid_format",
            "IFSC must consist of 4 bank letters, '0', and 6 alphanumeric branch characters.",
            field="ifsc",
        )
    return report


def identify_ifsc_bank(raw_ifsc: str) -> str | None:
    """Return a known bank name for the IFSC prefix, or None if unrecognized."""
    ifsc = raw_ifsc.strip().upper()
    if len(ifsc) < 4:
        return None
    return KNOWN_IFSC_PREFIXES.get(ifsc[:4])


def validate_upi_id(raw_vpa: str) -> ValidationReport:
    """Validate a Unified Payments Interface (UPI) Virtual Payment Address."""
    report = ValidationReport(validator="upi_validator")
    if not isinstance(raw_vpa, str) or not raw_vpa.strip():
        report.add("upi_empty", "UPI ID must be a non-empty string.", field="upi_id")
        return report

    vpa = raw_vpa.strip()
    if not UPI_RE.match(vpa):
        report.add("upi_invalid_format", "UPI ID must follow '<handle>@<provider>'.", field="upi_id")
    return report
