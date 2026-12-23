"""Core domain models for securities, positions, transactions, and portfolios."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Mapping

EPSILON = 1e-9


class AssetClass(str, Enum):
    """Standard high-level asset classes for portfolio allocation."""

    EQUITY = "equity"
    FIXED_INCOME = "fixed_income"
    CASH = "cash"
    REAL_ESTATE = "real_estate"
    COMMODITY = "commodity"
    CRYPTO = "crypto"
    ALTERNATIVE = "alternative"


class TradeSide(str, Enum):
    """Direction of an investment transaction."""

    BUY = "buy"
    SELL = "sell"
    DIVIDEND = "dividend"
    SPLIT = "split"
    FEE = "fee"


@dataclass(frozen=True)
class Security:
    """Metadata describing a tradable financial instrument."""

    symbol: str
    name: str
    asset_class: AssetClass = AssetClass.EQUITY
    currency: str = "USD"
    sector: str | None = None
    region: str = "US"
    expense_ratio: float = 0.0

    def __post_init__(self) -> None:
        if not self.symbol.strip():
            raise ValueError("Security symbol cannot be empty")
        if len(self.currency) != 3:
            raise ValueError("currency must be a 3-letter ISO code")
        if self.expense_ratio < 0:
            raise ValueError("expense_ratio cannot be negative")


@dataclass(frozen=True)
class Transaction:
    """Immutable ledger entry for a security trade or corporate action."""

    symbol: str
    trade_date: date
    side: TradeSide
    quantity: float
    price: float
    fees: float = 0.0
    currency: str = "USD"
    notes: str = ""

    def __post_init__(self) -> None:
        if not self.symbol.strip():
            raise ValueError("Transaction symbol cannot be empty")
        if self.quantity < 0:
            raise ValueError("Transaction quantity cannot be negative")
        if self.price < 0:
            raise ValueError("Transaction price cannot be negative")
        if self.fees < 0:
            raise ValueError("Transaction fees cannot be negative")

    @property
    def gross_amount(self) -> float:
        """Gross notional value before transaction fees."""
        return self.quantity * self.price

    @property
    def net_cash_impact(self) -> float:
        """Signed cash impact on the portfolio cash account."""
        if self.side == TradeSide.BUY:
            return -(self.gross_amount + self.fees)
        if self.side == TradeSide.SELL:
            return self.gross_amount - self.fees
        if self.side == TradeSide.DIVIDEND:
            return self.gross_amount - self.fees
        if self.side == TradeSide.FEE:
            return -abs(self.gross_amount + self.fees)
        return 0.0


@dataclass(frozen=True)
class Position:
    """Current holding snapshot for a single security."""

    security: Security
    quantity: float
    avg_cost_basis: float
    market_price: float

    def __post_init__(self) -> None:
        if self.quantity < 0:
            raise ValueError("Position quantity cannot be negative")
        if self.avg_cost_basis < 0:
            raise ValueError("avg_cost_basis cannot be negative")
        if self.market_price < 0:
            raise ValueError("market_price cannot be negative")

    @property
    def cost_basis_total(self) -> float:
        """Total book cost of the position."""
        return self.quantity * self.avg_cost_basis

    @property
    def market_value(self) -> float:
        """Current mark-to-market value."""
        return self.quantity * self.market_price

    @property
    def unrealized_gain(self) -> float:
        """Dollar unrealized profit or loss."""
        return self.market_value - self.cost_basis_total

    @property
    def unrealized_gain_pct(self) -> float:
        """Percentage unrealized return over cost basis."""
        if self.cost_basis_total <= EPSILON:
            return 0.0
        return self.unrealized_gain / self.cost_basis_total


@dataclass(frozen=True)
class Portfolio:
    """Immutable collection of positions and uninvested cash."""

    name: str
    positions: tuple[Position, ...] = ()
    cash: float = 0.0
    base_currency: str = "USD"
    metadata: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        symbols = [p.security.symbol for p in self.positions]
        if len(symbols) != len(set(symbols)):
            raise ValueError("Portfolio positions must have unique symbols")

    @property
    def invested_value(self) -> float:
        """Total market value across non-cash holdings."""
        return sum(p.market_value for p in self.positions)

    @property
    def total_cost_basis(self) -> float:
        """Total book cost basis across all holdings."""
        return sum(p.cost_basis_total for p in self.positions)

    @property
    def total_value(self) -> float:
        """Combined market value of holdings plus uninvested cash."""
        return self.invested_value + self.cash

    @property
    def total_unrealized_gain(self) -> float:
        """Aggregate unrealized P&L across all positions."""
        return self.invested_value - self.total_cost_basis

    @property
    def weighted_expense_ratio(self) -> float:
        """Value-weighted average fund expense ratio across invested holdings."""
        inv = self.invested_value
        if inv <= EPSILON:
            return 0.0
        return sum(p.market_value * p.security.expense_ratio for p in self.positions) / inv

    def get_position(self, symbol: str) -> Position | None:
        """Look up a holding by ticker symbol (case-insensitive)."""
        target = symbol.upper()
        for pos in self.positions:
            if pos.security.symbol.upper() == target:
                return pos
        return None

    def weights_by_symbol(self) -> dict[str, float]:
        """Return portfolio weights keyed by ticker symbol (plus ``CASH``)."""
        total = self.total_value
        if total <= EPSILON:
            return {}
        weights = {p.security.symbol: p.market_value / total for p in self.positions}
        if abs(self.cash) > EPSILON:
            weights["CASH"] = self.cash / total
        return weights

    def weights_by_asset_class(self) -> dict[AssetClass, float]:
        """Return portfolio weights aggregated by asset class."""
        total = self.total_value
        if total <= EPSILON:
            return {}
        totals: dict[AssetClass, float] = {}
        for pos in self.positions:
            ac = pos.security.asset_class
            totals[ac] = totals.get(ac, 0.0) + pos.market_value
        if abs(self.cash) > EPSILON:
            totals[AssetClass.CASH] = totals.get(AssetClass.CASH, 0.0) + self.cash
        return {ac: val / total for ac, val in totals.items()}
