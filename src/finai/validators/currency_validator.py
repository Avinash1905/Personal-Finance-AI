"""ISO-4217 currency code and fixed-precision monetary amount validation.

Guards ingestion pipelines against unsupported currency codes, floating-point
artifacts, NaN/Infinity Decimals, and minor-unit scale violations (e.g.
fractional yen or missing decimals on USD/INR/EUR values).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Mapping

from finai.validators import Severity, ValidationReport

ISO_4217_MINOR_UNITS: Mapping[str, int] = {
    "USD": 2,
    "EUR": 2,
    "GBP": 2,
    "INR": 2,
    "CAD": 2,
    "AUD": 2,
    "SGD": 2,
    "CHF": 2,
    "CNY": 2,
    "HKD": 2,
    "NZD": 2,
    "SEK": 2,
    "NOK": 2,
    "DKK": 2,
    "BRL": 2,
    "MXN": 2,
    "ZAR": 2,
    "AED": 2,
    "SAR": 2,
    "JPY": 0,
    "KRW": 0,
    "VND": 0,
    "CLP": 0,
    "BHD": 3,
    "KWD": 3,
    "OMR": 3,
}


@dataclass(frozen=True)
class MoneyValue:
    """Validated immutable currency amount paired with its ISO-4217 code."""

    amount: Decimal
    currency: str

    def format(self) -> str:
        minor = ISO_4217_MINOR_UNITS.get(self.currency, 2)
        return f"{self.currency} {self.amount:.{minor}f}"


def is_supported_currency(code: str) -> bool:
    """Return True if ``code`` is a recognized ISO-4217 code."""
    return isinstance(code, str) and code.strip().upper() in ISO_4217_MINOR_UNITS


def minor_unit_scale(code: str) -> int:
    """Return expected decimal places for the specified currency."""
    normalized = code.strip().upper()
    if normalized not in ISO_4217_MINOR_UNITS:
        raise ValueError(f"Unsupported currency code: {code!r}")
    return ISO_4217_MINOR_UNITS[normalized]


def validate_currency_amount(
    raw_amount: Decimal | str | int,
    currency: str,
    *,
    allow_negative: bool = True,
    allow_zero: bool = True,
    strict_scale: bool = True,
    max_abs_amount: Decimal = Decimal("1000000000"),
) -> ValidationReport:
    """Validate currency code, numeric sanity, sign, bounds, and decimal scale."""
    report = ValidationReport(validator="currency_validator")

    if not isinstance(currency, str) or not currency.strip():
        report.add("currency_missing", "Currency code must be a non-empty string.", field="currency")
        return report

    code = currency.strip().upper()
    if code not in ISO_4217_MINOR_UNITS:
        report.add(
            "currency_unsupported",
            f"Currency code '{currency}' is not in the supported ISO-4217 table.",
            field="currency",
        )
        return report

    if isinstance(raw_amount, float):
        report.add(
            "amount_float_forbidden",
            "Binary float amounts are forbidden; supply Decimal, str, or int.",
            field="amount",
        )
        return report

    try:
        amt = raw_amount if isinstance(raw_amount, Decimal) else Decimal(str(raw_amount).strip())
    except (InvalidOperation, ValueError):
        report.add("amount_unparseable", f"Unable to parse amount: {raw_amount!r}.", field="amount")
        return report

    if not amt.is_finite():
        report.add("amount_non_finite", "Amount must be finite (no NaN or Infinity).", field="amount")
        return report

    if not allow_negative and amt < Decimal("0"):
        report.add("amount_negative", f"Negative amount {amt} is not allowed.", field="amount")

    if not allow_zero and amt == Decimal("0"):
        report.add("amount_zero", "Zero amount is not allowed.", field="amount")

    if abs(amt) > max_abs_amount:
        report.add(
            "amount_out_of_bounds",
            f"Absolute amount {abs(amt)} exceeds limit {max_abs_amount}.",
            field="amount",
        )

    expected_scale = ISO_4217_MINOR_UNITS[code]
    exponent = amt.as_tuple().exponent
    actual_scale = -exponent if isinstance(exponent, int) and exponent < 0 else 0
    if actual_scale > expected_scale:
        severity = Severity.ERROR if strict_scale else Severity.WARNING
        report.add(
            "amount_excess_precision",
            f"Currency {code} allows at most {expected_scale} decimal place(s), got {actual_scale}.",
            field="amount",
            severity=severity,
        )

    return report


def normalize_money(raw_amount: Decimal | str | int, currency: str) -> MoneyValue:
    """Validate and quantize a monetary input to its currency minor unit."""
    report = validate_currency_amount(raw_amount, currency, strict_scale=False)
    if not report.is_valid:
        raise ValueError("; ".join(err.message for err in report.errors))
    code = currency.strip().upper()
    scale = ISO_4217_MINOR_UNITS[code]
    quant = Decimal("1") if scale == 0 else Decimal(f"1e-{scale}")
    amt = (raw_amount if isinstance(raw_amount, Decimal) else Decimal(str(raw_amount))).quantize(
        quant, rounding=ROUND_HALF_UP
    )
    return MoneyValue(amount=amt, currency=code)
