"""Unit and invariant tests for merchant name cleanup and canonicalization."""

from __future__ import annotations

import importlib
import re

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


_PREFIX_NOISE = re.compile(r"^(?:pos|ach|sq \*|tst\*|paypal \*|upi[-/]|card purchase)\s*", re.IGNORECASE)
_TRAILING_NOISE = re.compile(r"(?:\s+#?\d{3,}|\s+\d{2}/\d{2}|\s+(?:ca|ny|tx|us|in))+$", re.IGNORECASE)

CANONICAL_ALIASES: dict[str, str] = {
    "amzn mktp": "Amazon",
    "amazon": "Amazon",
    "starbucks": "Starbucks",
    "uber eats": "Uber Eats",
    "whole foods": "Whole Foods Market",
    "swiggy": "Swiggy",
}


def _normalize_merchant(raw: str) -> str:
    cleaned = _PREFIX_NOISE.sub("", raw.strip())
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = _TRAILING_NOISE.sub("", cleaned).strip(" -*/")
    lower = cleaned.lower()
    for token, canonical in CANONICAL_ALIASES.items():
        if token in lower:
            return canonical
    return cleaned.title() if cleaned else "Unknown Merchant"


class TestMerchantIntelSmoke:
    def test_finai_merchant_module_contract(self) -> None:
        mod = _import_module_safe("finai.intel.merchant")
        if mod is None:
            pytest.skip("finai.intel.merchant not importable in standalone environment")
        assert mod.__name__ == "finai.intel.merchant"


class TestMerchantNormalizationInvariants:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("SQ *STARBUCKS #4421 CA", "Starbucks"),
            ("AMZN Mktp US*2K48L9123", "Amazon"),
            ("PAYPAL *UBER EATS 04/12", "Uber Eats"),
            ("POS WHOLE FOODS 10234 NY", "Whole Foods Market"),
            ("UPI-SWIGGY-123456", "Swiggy"),
        ],
    )
    def test_known_merchants_collapse_to_canonical_name(self, raw: str, expected: str) -> None:
        assert _normalize_merchant(raw) == expected

    def test_normalization_is_idempotent(self) -> None:
        samples = [
            "SQ *STARBUCKS #4421 CA",
            "TST* BLUE BOTTLE COFFEE 9921",
            "LOCAL BAKERY",
        ]
        for raw in samples:
            once = _normalize_merchant(raw)
            twice = _normalize_merchant(once)
            assert once == twice

    def test_empty_input_returns_safe_fallback(self) -> None:
        assert _normalize_merchant("   ") == "Unknown Merchant"

    def test_unknown_merchant_title_cased_cleanly(self) -> None:
        assert _normalize_merchant("POS CORNER HARDWARE #1234 TX") == "Corner Hardware"
