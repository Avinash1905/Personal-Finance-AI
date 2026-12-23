"""Exact Decimal monetary types, ISO 4217 currencies, and FX conversion."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence


@dataclass(frozen=True, slots=True)
class Currency:
    """ISO 4217 currency definition."""

    code: str
    numeric_code: str
    name: str
    symbol: str
    minor_units: int = 2

    def __post_init__(self) -> None:
        if len(self.code) != 3 or not self.code.isalpha() or not self.code.isupper():
            raise ValueError(f"Invalid ISO 4217 currency code: {self.code!r}")
        if self.minor_units < 0 or self.minor_units > 6:
            raise ValueError(f"Invalid minor_units for {self.code}: {self.minor_units}")

    @property
    def quantum(self) -> Decimal:
        """Smallest representable decimal unit (e.g. Decimal('0.01'))."""
        return Decimal(1).scaleb(-self.minor_units)


CURRENCIES: dict[str, Currency] = {
    c.code: c
    for c in (
        Currency("USD", "840", "US Dollar", "$", 2),
        Currency("EUR", "978", "Euro", "€", 2),
        Currency("GBP", "826", "Pound Sterling", "£", 2),
        Currency("INR", "356", "Indian Rupee", "₹", 2),
        Currency("JPY", "392", "Japanese Yen", "¥", 0),
        Currency("CHF", "756", "Swiss Franc", "CHF ", 2),
        Currency("CAD", "124", "Canadian Dollar", "CA$", 2),
        Currency("AUD", "036", "Australian Dollar", "A$", 2),
        Currency("SGD", "702", "Singapore Dollar", "S$", 2),
        Currency("HKD", "344", "Hong Kong Dollar", "HK$", 2),
        Currency("NZD", "554", "New Zealand Dollar", "NZ$", 2),
        Currency("SEK", "752", "Swedish Krona", "kr ", 2),
        Currency("NOK", "578", "Norwegian Krone", "kr ", 2),
        Currency("DKK", "208", "Danish Krone", "kr ", 2),
        Currency("PLN", "985", "Polish Zloty", "zł", 2),
        Currency("BRL", "986", "Brazilian Real", "R$", 2),
        Currency("MXN", "484", "Mexican Peso", "MX$", 2),
        Currency("ZAR", "710", "South African Rand", "R", 2),
        Currency("AED", "784", "UAE Dirham", "AED ", 2),
        Currency("SAR", "682", "Saudi Riyal", "SAR ", 2),
        Currency("CNY", "156", "Chinese Yuan", "¥", 2),
        Currency("KRW", "410", "South Korean Won", "₩", 0),
        Currency("KWD", "414", "Kuwaiti Dinar", "KD ", 3),
        Currency("BHD", "048", "Bahraini Dinar", "BD ", 3),
    )
}


def get_currency(code: str) -> Currency:
    """Resolve an ISO 4217 currency code to a ``Currency`` descriptor."""
    normalized = code.strip().upper()
    if normalized in CURRENCIES:
        return CURRENCIES[normalized]
    raise ValueError(f"Unsupported currency code: {code!r}")


def _to_decimal(value: Decimal | int | str | float) -> Decimal:
    """Coerce numeric inputs into ``Decimal`` (rejecting raw booleans)."""
    if isinstance(value, bool):
        raise TypeError("Boolean cannot be converted to Money amount")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"Non-finite decimal amount: {value!r}")
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        try:
            result = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid decimal string: {value!r}") from exc
        if not result.is_finite():
            raise ValueError(f"Non-finite decimal amount: {value!r}")
        return result
    raise TypeError(f"Unsupported amount type: {type(value).__name__}")


@dataclass(frozen=True, slots=True)
class Money:
    """Immutable monetary value quantized to its currency's minor unit."""

    amount: Decimal
    currency: str = "USD"

    def __post_init__(self) -> None:
        code = self.currency.strip().upper()
        cur = get_currency(code)
        dec = _to_decimal(self.amount).quantize(cur.quantum, rounding=ROUND_HALF_EVEN)
        object.__setattr__(self, "amount", dec)
        object.__setattr__(self, "currency", cur.code)

    @classmethod
    def of(cls, amount: Decimal | int | str | float, currency: str = "USD") -> Money:
        """Create a ``Money`` instance from common scalar representations."""
        return cls(_to_decimal(amount), currency)

    @classmethod
    def zero(cls, currency: str = "USD") -> Money:
        """Return zero in the specified currency."""
        return cls(Decimal("0"), currency)

    @classmethod
    def from_minor_units(cls, minor: int, currency: str = "USD") -> Money:
        """Construct ``Money`` from integer minor units (e.g. cents, paise)."""
        cur = get_currency(currency)
        return cls(Decimal(minor) * cur.quantum, cur.code)

    @property
    def currency_info(self) -> Currency:
        return CURRENCIES[self.currency]

    @property
    def minor_units(self) -> int:
        """Exact integer value in the currency's minor unit."""
        scale = Decimal(10) ** self.currency_info.minor_units
        return int((self.amount * scale).to_integral_value(rounding=ROUND_HALF_EVEN))

    @property
    def is_zero(self) -> bool:
        return self.amount == 0

    @property
    def is_positive(self) -> bool:
        return self.amount > 0

    @property
    def is_negative(self) -> bool:
        return self.amount < 0

    def _check_currency(self, other: Money) -> None:
        if self.currency != other.currency:
            raise ValueError(
                f"Currency mismatch: cannot combine {self.currency} with {other.currency}"
            )

    def __add__(self, other: Money) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        self._check_currency(other)
        return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: Money) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        self._check_currency(other)
        return Money(self.amount - other.amount, self.currency)

    def __neg__(self) -> Money:
        return Money(-self.amount, self.currency)

    def __abs__(self) -> Money:
        return Money(abs(self.amount), self.currency)

    def __mul__(self, factor: Decimal | int | float) -> Money:
        if isinstance(factor, bool) or not isinstance(factor, (Decimal, int, float)):
            return NotImplemented
        return Money(self.amount * _to_decimal(factor), self.currency)

    def __rmul__(self, factor: Decimal | int | float) -> Money:
        return self.__mul__(factor)

    def __truediv__(self, divisor: Decimal | int | float) -> Money:
        if isinstance(divisor, bool) or not isinstance(divisor, (Decimal, int, float)):
            return NotImplemented
        dec = _to_decimal(divisor)
        if dec == 0:
            raise ZeroDivisionError("Cannot divide Money by zero")
        return Money(self.amount / dec, self.currency)

    def __lt__(self, other: Money) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        self._check_currency(other)
        return self.amount < other.amount

    def __le__(self, other: Money) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        self._check_currency(other)
        return self.amount <= other.amount

    def __gt__(self, other: Money) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        self._check_currency(other)
        return self.amount > other.amount

    def __ge__(self, other: Money) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        self._check_currency(other)
        return self.amount >= other.amount

    def allocate(self, ratios: Sequence[int | Decimal]) -> list[Money]:
        """Split this amount proportionally preserving the exact sum.

        Remainder minor units are distributed one-by-one to the earliest slots
        using the standard Fowler money allocation pattern.
        """
        if not ratios:
            raise ValueError("Allocation ratios must not be empty")
        dec_ratios = [_to_decimal(r) for r in ratios]
        if any(r < 0 for r in dec_ratios):
            raise ValueError("Allocation ratios must be non-negative")
        total_weight = sum(dec_ratios, Decimal("0"))
        if total_weight == 0:
            raise ValueError("Allocation ratios must sum to a positive value")

        total_minor = self.minor_units
        sign = -1 if total_minor < 0 else 1
        abs_minor = abs(total_minor)

        shares: list[int] = []
        remainders: list[tuple[Decimal, int]] = []
        for idx, weight in enumerate(dec_ratios):
            exact = (Decimal(abs_minor) * weight) / total_weight
            floored = int(exact)
            shares.append(floored)
            remainders.append((exact - Decimal(floored), idx))

        leftover = abs_minor - sum(shares)
        for _, idx in sorted(remainders, key=lambda pair: (-pair[0], pair[1]))[:leftover]:
            shares[idx] += 1

        return [Money.from_minor_units(sign * unit, self.currency) for unit in shares]

    def split(self, parts: int) -> list[Money]:
        """Split evenly into ``parts`` amounts whose sum equals ``self``."""
        if parts <= 0:
            raise ValueError("parts must be positive")
        return self.allocate([1] * parts)

    def format(self, *, use_symbol: bool = True, show_code: bool = False) -> str:
        """Format money for human-readable output."""
        cur = self.currency_info
        sign = "-" if self.amount < 0 else ""
        abs_amount = abs(self.amount)
        formatted = f"{abs_amount:,.{cur.minor_units}f}"
        prefix = cur.symbol if use_symbol else f"{cur.code} "
        suffix = f" {cur.code}" if (show_code and use_symbol) else ""
        return f"{sign}{prefix}{formatted}{suffix}"

    def to_dict(self) -> dict[str, str]:
        return {"amount": str(self.amount), "currency": self.currency}

    @classmethod
    def from_dict(cls, payload: dict[str, str]) -> Money:
        return cls(_to_decimal(payload["amount"]), payload["currency"])

    def __str__(self) -> str:
        return f"{self.currency} {self.amount}"


def sum_money(values: Iterable[Money], currency: str | None = None) -> Money:
    """Sum an iterable of ``Money`` objects in the same currency."""
    iterator = iter(values)
    first = next(iterator, None)
    if first is None:
        if currency is None:
            raise ValueError("currency is required when summing an empty iterable")
        return Money.zero(currency)
    target = currency.upper() if currency else first.currency
    total = Money.zero(target)
    for item in (first, *iterator):
        total = total + item
    return total


@dataclass(frozen=True, slots=True)
class FXRate:
    """Directional foreign exchange quote (1 base = rate quote)."""

    base: str
    quote: str
    rate: Decimal
    as_of: date | None = None
    source: str = "manual"

    def __post_init__(self) -> None:
        base_code = get_currency(self.base).code
        quote_code = get_currency(self.quote).code
        dec_rate = _to_decimal(self.rate)
        if dec_rate <= 0:
            raise ValueError(f"FX rate must be positive, got {dec_rate}")
        object.__setattr__(self, "base", base_code)
        object.__setattr__(self, "quote", quote_code)
        object.__setattr__(self, "rate", dec_rate)

    def invert(self) -> FXRate:
        return FXRate(
            base=self.quote,
            quote=self.base,
            rate=Decimal("1") / self.rate,
            as_of=self.as_of,
            source=self.source,
        )


@dataclass(slots=True)
class FXRateTable:
    """Lookup table supporting direct, inverse, and pivot-currency conversion."""

    pivot: str = "USD"
    _rates: dict[tuple[str, str], FXRate] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.pivot = get_currency(self.pivot).code

    def add_rate(self, rate: FXRate) -> None:
        self._rates[(rate.base, rate.quote)] = rate

    def set_rate(
        self,
        base: str,
        quote: str,
        rate: Decimal | str | float,
        *,
        as_of: date | None = None,
        source: str = "manual",
    ) -> FXRate:
        fx = FXRate(base=base, quote=quote, rate=_to_decimal(rate), as_of=as_of, source=source)
        self.add_rate(fx)
        return fx

    def get_rate(self, base: str, quote: str) -> FXRate:
        """Resolve an exchange rate directly, via inverse, or through ``pivot``."""
        src = get_currency(base).code
        dst = get_currency(quote).code
        if src == dst:
            return FXRate(src, dst, Decimal("1"), source="identity")
        if (src, dst) in self._rates:
            return self._rates[(src, dst)]
        if (dst, src) in self._rates:
            return self._rates[(dst, src)].invert()
        if src != self.pivot and dst != self.pivot:
            try:
                to_pivot = self.get_rate(src, self.pivot)
                from_pivot = self.get_rate(self.pivot, dst)
                return FXRate(
                    src,
                    dst,
                    to_pivot.rate * from_pivot.rate,
                    as_of=min(d for d in (to_pivot.as_of, from_pivot.as_of) if d is not None)
                    if (to_pivot.as_of and from_pivot.as_of)
                    else (to_pivot.as_of or from_pivot.as_of),
                    source=f"pivot:{self.pivot}",
                )
            except KeyError:
                pass
        raise KeyError(f"No FX rate available for {src}->{dst}")

    def convert(self, money: Money, target_currency: str) -> Money:
        """Convert ``money`` into ``target_currency`` with banker's rounding."""
        dst = get_currency(target_currency).code
        if money.currency == dst:
            return money
        fx = self.get_rate(money.currency, dst)
        return Money(money.amount * fx.rate, dst)


__all__ = [
    "CURRENCIES",
    "Currency",
    "FXRate",
    "FXRateTable",
    "Money",
    "get_currency",
    "sum_money",
]
