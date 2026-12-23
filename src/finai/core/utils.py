"""Date-period math, business-day scheduling, parsing, and validation helpers."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_WHITESPACE_RE = re.compile(r"\s+")
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")

_YMD_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d", "%Y.%m.%d")
_MDY_FORMATS = ("%m/%d/%Y", "%m-%d-%Y", "%m/%d/%y", "%b %d, %Y", "%b %d %Y", "%B %d, %Y")
_DMY_FORMATS = ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%b-%Y", "%d %b %Y", "%d %B %Y")


@dataclass(frozen=True, slots=True)
class DatePeriod:
    """Closed calendar interval ``[start, end]``."""

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError(f"Period end {self.end} precedes start {self.start}")

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def contains(self, value: date) -> bool:
        return self.start <= value <= self.end

    def overlaps(self, other: DatePeriod) -> bool:
        return self.start <= other.end and other.start <= self.end


def add_months(value: date, months: int) -> date:
    """Shift a date by ``months``, clamping the day to the target month's end."""
    total_months = (value.year * 12 + (value.month - 1)) + months
    year, month_idx = divmod(total_months, 12)
    month = month_idx + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(value.day, last_day))


def month_bounds(value: date) -> DatePeriod:
    """Return the first and last calendar day of ``value``'s month."""
    last_day = calendar.monthrange(value.year, value.month)[1]
    return DatePeriod(date(value.year, value.month, 1), date(value.year, value.month, last_day))


def quarter_bounds(value: date) -> DatePeriod:
    """Return the calendar quarter containing ``value``."""
    quarter_start_month = ((value.month - 1) // 3) * 3 + 1
    start = date(value.year, quarter_start_month, 1)
    end_month = quarter_start_month + 2
    end = date(value.year, end_month, calendar.monthrange(value.year, end_month)[1])
    return DatePeriod(start, end)


def period_bounds(value: date, granularity: str = "monthly") -> DatePeriod:
    """Compute inclusive period bounds for weekly, monthly, quarterly, or yearly."""
    gran = granularity.strip().lower()
    if gran == "weekly":
        start = value - timedelta(days=value.weekday())
        return DatePeriod(start, start + timedelta(days=6))
    if gran == "monthly":
        return month_bounds(value)
    if gran == "quarterly":
        return quarter_bounds(value)
    if gran == "yearly":
        return DatePeriod(date(value.year, 1, 1), date(value.year, 12, 31))
    raise ValueError(f"Unsupported granularity: {granularity!r}")


def iter_periods(start: date, end: date, granularity: str = "monthly") -> Iterator[DatePeriod]:
    """Yield consecutive ``DatePeriod`` blocks covering ``[start, end]``."""
    if end < start:
        return
    current = period_bounds(start, granularity)
    while current.start <= end:
        yield current
        current = period_bounds(current.end + timedelta(days=1), granularity)


def is_weekend(value: date) -> bool:
    return value.weekday() >= 5


def is_business_day(value: date, holidays: Iterable[date] | None = None) -> bool:
    if is_weekend(value):
        return False
    return not (holidays and value in set(holidays))


def next_business_day(value: date, holidays: Iterable[date] | None = None) -> date:
    holiday_set = set(holidays) if holidays else set()
    candidate = value
    while candidate.weekday() >= 5 or candidate in holiday_set:
        candidate += timedelta(days=1)
    return candidate


def prev_business_day(value: date, holidays: Iterable[date] | None = None) -> date:
    holiday_set = set(holidays) if holidays else set()
    candidate = value
    while candidate.weekday() >= 5 or candidate in holiday_set:
        candidate -= timedelta(days=1)
    return candidate


def business_days_between(
    start: date,
    end: date,
    holidays: Iterable[date] | None = None,
) -> int:
    """Count business days strictly after ``start`` up to and including ``end``."""
    if end < start:
        return -business_days_between(end, start, holidays=holidays)
    holiday_set = set(holidays) if holidays else set()
    count = 0
    cursor = start + timedelta(days=1)
    while cursor <= end:
        if cursor.weekday() < 5 and cursor not in holiday_set:
            count += 1
        cursor += timedelta(days=1)
    return count


def validate_currency_code(code: str) -> bool:
    return bool(_CURRENCY_RE.match(code.strip().upper()))


def validate_email(email: str) -> bool:
    return bool(_EMAIL_RE.match(email.strip()))


def validate_iban(iban: str) -> bool:
    """Validate an IBAN using the ISO 13616 MOD-97-10 checksum."""
    cleaned = re.sub(r"\s+", "", iban).upper()
    if len(cleaned) < 15 or len(cleaned) > 34:
        return False
    if not (cleaned[:2].isalpha() and cleaned[2:4].isdigit() and cleaned[4:].isalnum()):
        return False
    rearranged = cleaned[4:] + cleaned[:4]
    expanded = "".join(str(ord(ch) - 55) if ch.isalpha() else ch for ch in rearranged)
    remainder = 0
    for digit in expanded:
        remainder = (remainder * 10 + int(digit)) % 97
    return remainder == 1


def mask_account_number(value: str, *, visible_tail: int = 4) -> str:
    """Mask all but the trailing digits of an account or card number."""
    compact = re.sub(r"\s+", "", value)
    if len(compact) <= visible_tail:
        return "*" * len(compact)
    return f"{'*' * (len(compact) - visible_tail)}{compact[-visible_tail:]}"


def normalize_whitespace(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def slugify(text: str) -> str:
    lowered = text.strip().lower()
    return _SLUG_RE.sub("-", lowered).strip("-")


def parse_flexible_date(raw: str, *, date_order: str = "MDY") -> date:
    """Parse common bank-statement date strings using ``date_order`` preference."""
    from datetime import datetime

    cleaned = normalize_whitespace(raw)
    if not cleaned:
        raise ValueError("Date string is empty")
    # Strip trailing time component if ISO-like
    if "T" in cleaned:
        cleaned = cleaned.split("T", 1)[0]
    elif re.match(r"^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}", cleaned):
        cleaned = cleaned.split(" ", 1)[0]

    order = date_order.upper()
    if order == "DMY":
        formats = (*_YMD_FORMATS, *_DMY_FORMATS, *_MDY_FORMATS)
    elif order == "YMD":
        formats = (*_YMD_FORMATS, *_MDY_FORMATS, *_DMY_FORMATS)
    else:
        formats = (*_YMD_FORMATS, *_MDY_FORMATS, *_DMY_FORMATS)

    for fmt in formats:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized date format: {raw!r}")


def safe_decimal(raw: str | Decimal | int | float, *, default: Decimal | None = None) -> Decimal:
    """Parse localized currency strings (parentheses, symbols, EU/US separators)."""
    if isinstance(raw, Decimal):
        return raw
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return Decimal(str(raw))
    if not isinstance(raw, str):
        if default is not None:
            return default
        raise ValueError(f"Cannot parse decimal from {type(raw).__name__}")

    cleaned = raw.strip()
    if not cleaned:
        if default is not None:
            return default
        raise ValueError("Empty decimal string")

    negative = False
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative = True
        cleaned = cleaned[1:-1].strip()
    if cleaned.endswith(("CR", "Cr")):
        cleaned = cleaned[:-2].strip()
    elif cleaned.endswith(("DR", "Dr")):
        negative = True
        cleaned = cleaned[:-2].strip()

    cleaned = re.sub(r"[^\d,.\-+]", "", cleaned)
    if cleaned.startswith("-"):
        negative = True
        cleaned = cleaned[1:]
    elif cleaned.startswith("+"):
        cleaned = cleaned[1:]

    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts) == 2 and len(parts[1]) in {1, 2}:
            cleaned = f"{parts[0]}.{parts[1]}"
        else:
            cleaned = cleaned.replace(",", "")

    try:
        value = Decimal(cleaned)
    except InvalidOperation as exc:
        if default is not None:
            return default
        raise ValueError(f"Invalid decimal string: {raw!r}") from exc
    return -value if negative else value


__all__ = [
    "DatePeriod",
    "add_months",
    "business_days_between",
    "is_business_day",
    "is_weekend",
    "iter_periods",
    "mask_account_number",
    "month_bounds",
    "next_business_day",
    "normalize_whitespace",
    "parse_flexible_date",
    "period_bounds",
    "prev_business_day",
    "quarter_bounds",
    "safe_decimal",
    "slugify",
    "validate_currency_code",
    "validate_email",
    "validate_iban",
]
