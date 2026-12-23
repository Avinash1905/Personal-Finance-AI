"""Tax-lot accounting ledger supporting FIFO, LIFO, HIFO, and average cost."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum

EPSILON = 1e-9
LONG_TERM_DAYS = 365
WASH_SALE_WINDOW_DAYS = 30


class CostBasisMethod(str, Enum):
    """Lot selection method for realized capital gains accounting."""

    FIFO = "fifo"
    LIFO = "lifo"
    HIFO = "hifo"
    AVERAGE_COST = "average_cost"


@dataclass
class TaxLot:
    """Mutable open tax lot representing a single purchase tranche."""

    symbol: str
    acquired_date: date
    quantity: float
    unit_cost: float  # inclusive of allocated buy commission/fees

    def __post_init__(self) -> None:
        if self.quantity < 0:
            raise ValueError("Lot quantity cannot be negative")
        if self.unit_cost < 0:
            raise ValueError("Lot unit_cost cannot be negative")

    @property
    def total_cost(self) -> float:
        """Remaining cost basis in this lot."""
        return self.quantity * self.unit_cost


@dataclass(frozen=True)
class LotDisposal:
    """Realized gain/loss record for a matched portion of a sale."""

    symbol: str
    acquired_date: date
    sold_date: date
    quantity: float
    cost_basis: float
    proceeds: float
    realized_gain: float
    holding_period_days: int
    is_long_term: bool
    wash_sale_risk: bool = False


@dataclass(frozen=True)
class TaxLotSummary:
    """Aggregate realized and unrealized tax-lot status for a portfolio or symbol."""

    short_term_gain: float
    long_term_gain: float
    total_realized_gain: float
    wash_sale_flagged_loss: float
    open_quantity: float
    open_cost_basis: float
    unrealized_gain: float | None = None


class TaxLotLedger:
    """Tracks open tax lots and realized capital gains across multiple symbols."""

    def __init__(self, method: CostBasisMethod = CostBasisMethod.FIFO) -> None:
        self.method = method
        self._lots: dict[str, list[TaxLot]] = {}
        self._disposals: list[LotDisposal] = []
        self._buy_dates: dict[str, list[date]] = {}

    def buy(
        self,
        symbol: str,
        trade_date: date,
        quantity: float,
        price: float,
        fees: float = 0.0,
    ) -> TaxLot:
        """Record a purchase and create a new open tax lot."""
        if quantity <= 0:
            raise ValueError("Buy quantity must be positive")
        if price < 0 or fees < 0:
            raise ValueError("Price and fees cannot be negative")

        sym = symbol.upper()
        effective_unit_cost = (quantity * price + fees) / quantity
        lot = TaxLot(symbol=sym, acquired_date=trade_date, quantity=float(quantity), unit_cost=effective_unit_cost)
        self._lots.setdefault(sym, []).append(lot)
        self._buy_dates.setdefault(sym, []).append(trade_date)
        return lot

    def apply_split(self, symbol: str, ratio: float) -> None:
        """Adjust open lots for a stock split (e.g. ratio=4.0 for a 4-for-1 split)."""
        if ratio <= 0:
            raise ValueError("Split ratio must be positive")
        sym = symbol.upper()
        for lot in self._lots.get(sym, ()):
            lot.quantity *= ratio
            lot.unit_cost /= ratio

    def _has_wash_sale_risk(self, symbol: str, sold_date: date, realized_gain: float) -> bool:
        if realized_gain >= -EPSILON:
            return False
        window_start = sold_date - timedelta(days=WASH_SALE_WINDOW_DAYS)
        window_end = sold_date + timedelta(days=WASH_SALE_WINDOW_DAYS)
        return any(window_start <= d <= window_end for d in self._buy_dates.get(symbol, ()))

    def sell(
        self,
        symbol: str,
        trade_date: date,
        quantity: float,
        price: float,
        fees: float = 0.0,
        method: CostBasisMethod | None = None,
    ) -> list[LotDisposal]:
        """Dispose of shares and record realized short-term/long-term gains.

        Raises:
            ValueError: If insufficient shares are held to cover the sale.
        """
        if quantity <= 0:
            raise ValueError("Sell quantity must be positive")
        if price < 0 or fees < 0:
            raise ValueError("Price and fees cannot be negative")

        sym = symbol.upper()
        open_lots = [l for l in self._lots.get(sym, ()) if l.quantity > EPSILON]
        available = sum(l.quantity for l in open_lots)
        if quantity > available + EPSILON:
            raise ValueError(f"Insufficient shares of {sym}: requested {quantity}, available {available:.6f}")

        chosen_method = method or self.method
        net_unit_proceeds = (quantity * price - fees) / quantity
        disposals: list[LotDisposal] = []
        remaining = float(quantity)

        if chosen_method == CostBasisMethod.AVERAGE_COST:
            total_cost = sum(l.total_cost for l in open_lots)
            avg_unit_cost = total_cost / available if available > EPSILON else 0.0
            # Consume chronologically while valuing cost at pool average.
            ordered = sorted(open_lots, key=lambda l: l.acquired_date)
            for lot in ordered:
                if remaining <= EPSILON:
                    break
                take = min(lot.quantity, remaining)
                cost = take * avg_unit_cost
                proc = take * net_unit_proceeds
                gain = proc - cost
                hold_days = max(0, (trade_date - lot.acquired_date).days)
                disposal = LotDisposal(
                    symbol=sym,
                    acquired_date=lot.acquired_date,
                    sold_date=trade_date,
                    quantity=round(take, 8),
                    cost_basis=round(cost, 2),
                    proceeds=round(proc, 2),
                    realized_gain=round(gain, 2),
                    holding_period_days=hold_days,
                    is_long_term=hold_days > LONG_TERM_DAYS,
                    wash_sale_risk=self._has_wash_sale_risk(sym, trade_date, gain),
                )
                disposals.append(disposal)
                self._disposals.append(disposal)
                lot.quantity -= take
                remaining -= take
        else:
            if chosen_method == CostBasisMethod.FIFO:
                ordered = sorted(open_lots, key=lambda l: l.acquired_date)
            elif chosen_method == CostBasisMethod.LIFO:
                ordered = sorted(open_lots, key=lambda l: l.acquired_date, reverse=True)
            elif chosen_method == CostBasisMethod.HIFO:
                ordered = sorted(open_lots, key=lambda l: (-l.unit_cost, l.acquired_date))
            else:
                raise ValueError(f"Unsupported cost basis method: {chosen_method}")

            for lot in ordered:
                if remaining <= EPSILON:
                    break
                take = min(lot.quantity, remaining)
                cost = take * lot.unit_cost
                proc = take * net_unit_proceeds
                gain = proc - cost
                hold_days = max(0, (trade_date - lot.acquired_date).days)
                disposal = LotDisposal(
                    symbol=sym,
                    acquired_date=lot.acquired_date,
                    sold_date=trade_date,
                    quantity=round(take, 8),
                    cost_basis=round(cost, 2),
                    proceeds=round(proc, 2),
                    realized_gain=round(gain, 2),
                    holding_period_days=hold_days,
                    is_long_term=hold_days > LONG_TERM_DAYS,
                    wash_sale_risk=self._has_wash_sale_risk(sym, trade_date, gain),
                )
                disposals.append(disposal)
                self._disposals.append(disposal)
                lot.quantity -= take
                remaining -= take

        self._lots[sym] = [l for l in open_lots if l.quantity > EPSILON]
        return disposals

    def open_lots(self, symbol: str | None = None) -> list[TaxLot]:
        """Return remaining open tax lots, optionally filtered by symbol."""
        if symbol is not None:
            return [l for l in self._lots.get(symbol.upper(), ()) if l.quantity > EPSILON]
        result: list[TaxLot] = []
        for lots in self._lots.values():
            result.extend(l for l in lots if l.quantity > EPSILON)
        return result

    def disposals(self, symbol: str | None = None) -> list[LotDisposal]:
        """Return realized lot disposals, optionally filtered by symbol."""
        if symbol is None:
            return list(self._disposals)
        sym = symbol.upper()
        return [d for d in self._disposals if d.symbol == sym]

    def summary(
        self,
        symbol: str | None = None,
        market_prices: dict[str, float] | None = None,
    ) -> TaxLotSummary:
        """Compute aggregate realized and open basis metrics."""
        disps = self.disposals(symbol)
        lots = self.open_lots(symbol)

        st_gain = sum(d.realized_gain for d in disps if not d.is_long_term)
        lt_gain = sum(d.realized_gain for d in disps if d.is_long_term)
        wash_loss = sum(abs(d.realized_gain) for d in disps if d.wash_sale_risk)
        open_qty = sum(l.quantity for l in lots)
        open_basis = sum(l.total_cost for l in lots)

        unrealized: float | None = None
        if market_prices is not None:
            mv = sum(l.quantity * market_prices.get(l.symbol, l.unit_cost) for l in lots)
            unrealized = round(mv - open_basis, 2)

        return TaxLotSummary(
            short_term_gain=round(st_gain, 2),
            long_term_gain=round(lt_gain, 2),
            total_realized_gain=round(st_gain + lt_gain, 2),
            wash_sale_flagged_loss=round(wash_loss, 2),
            open_quantity=round(open_qty, 8),
            open_cost_basis=round(open_basis, 2),
            unrealized_gain=unrealized,
        )
