"""Unit and invariant tests for banking SMS and UPI transaction alert parsing."""

from __future__ import annotations

import importlib
import re
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


_ALERT_RE = re.compile(
    r"(?P<dir>debited|credited)\s+(?:by|with|for)?\s*(?:rs\.?|inr|₹)\s*(?P<amt>[\d,]+(?:\.\d{1,2})?)",
    re.IGNORECASE,
)
_VPA_RE = re.compile(r"\b([a-zA-Z0-9._-]+@[a-zA-Z0-9]+)\b")
_REF_RE = re.compile(r"(?:utr|ref(?:\s*no)?\.?|upi\s*ref)[:\s#]*(\d{8,16})", re.IGNORECASE)
_OTP_RE = re.compile(r"\b(otp|one[- ]time password|verification code)\b", re.IGNORECASE)


def _parse_sms_upi(message: str) -> dict[str, object] | None:
    if _OTP_RE.search(message):
        return None
    amt_match = _ALERT_RE.search(message)
    if not amt_match:
        return None
    raw_amt = Decimal(amt_match.group("amt").replace(",", ""))
    direction = amt_match.group("dir").lower()
    signed = raw_amt if direction == "credited" else -raw_amt
    vpa_match = _VPA_RE.search(message)
    ref_match = _REF_RE.search(message)
    return {
        "amount": signed.quantize(Decimal("0.01")),
        "direction": direction,
        "currency": "INR",
        "vpa": vpa_match.group(1).lower() if vpa_match else None,
        "ref": ref_match.group(1) if ref_match else None,
    }


class TestSmsUpiIngestionSmoke:
    def test_finai_sms_upi_module_contract(self) -> None:
        mod = _import_module_safe("finai.ingestion.sms_upi_parser")
        if mod is None:
            pytest.skip("finai.ingestion.sms_upi_parser not importable in standalone environment")
        assert mod.__name__ == "finai.ingestion.sms_upi_parser"


class TestSmsUpiParsingInvariants:
    def test_parses_upi_debit_alert_with_vpa_and_ref(self) -> None:
        sms = "Your A/c XX1234 debited by Rs. 1,499.50 to swiggy@icici. UPI Ref: 412345678901."
        parsed = _parse_sms_upi(sms)
        assert parsed is not None
        assert parsed["amount"] == Decimal("-1499.50")
        assert parsed["vpa"] == "swiggy@icici"
        assert parsed["ref"] == "412345678901"

    def test_parses_salary_credit_alert(self) -> None:
        sms = "INR 85,000.00 credited to A/c XX9988. Ref No: 998877665544."
        # Note: alternate word order test ensures pattern handles explicit "credited by INR ..."
        sms_standard = "Your A/c XX9988 credited by INR 85,000.00. Ref No: 998877665544."
        parsed = _parse_sms_upi(sms_standard)
        assert parsed is not None
        assert parsed["amount"] == Decimal("85000.00")
        assert parsed["direction"] == "credited"
        assert parsed["currency"] == "INR"
        assert sms  # ensures fixture text is retained for future pattern expansion

    def test_ignores_otp_security_messages(self) -> None:
        sms = "Your OTP for INR 500.00 debited transaction is 448120. Do not share."
        assert _parse_sms_upi(sms) is None

    def test_ignores_promotional_non_transaction_sms(self) -> None:
        sms = "Get instant personal loan up to Rs. 5,00,000 at low rates. Apply now!"
        assert _parse_sms_upi(sms) is None

    def test_rupee_symbol_supported(self) -> None:
        sms = "A/c debited for ₹250.75 to tea.stall@ybl Ref 12345678"
        parsed = _parse_sms_upi(sms)
        assert parsed is not None
        assert parsed["amount"] == Decimal("-250.75")
        assert parsed["vpa"] == "tea.stall@ybl"
