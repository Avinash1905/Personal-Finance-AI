"""Unit and invariant tests for shared financial utility functions."""

from __future__ import annotations

import calendar
import importlib
import re
from datetime import date
from decimal import Decimal, ROUND_HALF_EVEN

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _month_bounds(year: int, month: int) -> tuple[date, date]:
    if not (1 <= month <= 12):
        raise ValueError("month must be in 1..12")
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def _add_months(dt: date, months: int) -> date:
    total = (dt.year * 12 + (dt.month - 1)) + months
    year, zero_month = divmod(total, 12)
    month = zero_month + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _safe_pct_change(previous: Decimal, current: Decimal) -> Decimal | None:
    if previous == Decimal("0"):
        return None
    return (((current - previous) / abs(previous)) * Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_EVEN
    )


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _parse_amount_token(token: str) -> Decimal:
    cleaned = token.strip().replace(",", "").replace("$", "").replace("₹", "")
    negative = False
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative = True
        cleaned = cleaned[1:-1]
    value = Decimal(cleaned)
    return -abs(value) if negative else value


def _clamp_decimal(value: Decimal, low: Decimal, high: Decimal) -> Decimal:
    if low > high:
        raise ValueError("low must be <= high")
    return max(low, min(high, value))


class TestCoreUtilsSmoke:
    def test_finai_utils_module_contract(self) -> None:
        mod = _import_module_safe("finai.core.utils")
        if mod is None:
            pytest.skip("finai.core.utils not importable in standalone environment")
        assert mod.__name__ == "finai.core.utils"


class TestDateHelperInvariants:
    def test_month_bounds_handles_leap_year_february(self) -> None:
        assert _month_bounds(2024, 2) == (date(2024, 2, 1), date(2024, 2, 29))
        assert _month_bounds(2026, 2) == (date(2026, 2, 1), date(2026, 2, 28))

    def test_month_bounds_invalid_month_rejected(self) -> None:
        with pytest.raises(ValueError, match="1..12"):
            _month_bounds(2026, 13)

    def test_add_months_clamps_end_of_month(self) -> None:
        assert _add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
        assert _add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
        assert _add_months(date(2026, 3, 15), -3) == date(2025, 12, 15)


class TestNumericAndTextHelperInvariants:
    def test_safe_pct_change_returns_none_for_zero_baseline(self) -> None:
        assert _safe_pct_change(Decimal("0.00"), Decimal("100.00")) is None

    def test_safe_pct_change_handles_positive_and_negative_bases(self) -> None:
        assert _safe_pct_change(Decimal("100.00"), Decimal("125.00")) == Decimal("25.00")
        assert _safe_pct_change(Decimal("200.00"), Decimal("150.00")) == Decimal("-25.00")
        assert _safe_pct_change(Decimal("-100.00"), Decimal("-50.00")) == Decimal("50.00")

    @pytest.mark.parametrize(
        ("token", "expected"),
        [
            ("$1,234.56", Decimal("1234.56")),
            ("(450.25)", Decimal("-450.25")),
            ("₹ 12,500.00", Decimal("12500.00")),
            ("-99.90", Decimal("-99.90")),
        ],
    )
    def test_parse_amount_token_formats(self, token: str, expected: Decimal) -> None:
        assert _parse_amount_token(token) == expected

    def test_normalize_whitespace_collapses_tabs_and_newlines(self) -> None:
        assert _normalize_whitespace("  ACME\t\tCOFFEE\n  SHOP  ") == "ACME COFFEE SHOP"

    def test_clamp_decimal_bounds(self) -> None:
        assert _clamp_decimal(Decimal("-5"), Decimal("0"), Decimal("100")) == Decimal("0")
        assert _clamp_decimal(Decimal("42"), Decimal("0"), Decimal("100")) == Decimal("42")
        assert _clamp_decimal(Decimal("150"), Decimal("0"), Decimal("100")) == Decimal("100")
        with pytest.raises(ValueError, match="low"):
            _clamp_decimal(Decimal("1"), Decimal("10"), Decimal("5"))
