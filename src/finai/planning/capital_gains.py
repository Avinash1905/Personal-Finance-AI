"""Capital gains (STCG/LTCG) calculator and 61-day wash-sale detector."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import Iterable, Sequence

ZERO = Decimal("0")
CENT = Decimal("0.01")


def _money(value: Decimal | int | float | str) -> Decimal:
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return dec.quantize(CENT, rounding=ROUND_HALF_UP)


class CostBasisMethod(str, Enum):
    """Supported tax-lot matching methods."""

    FIFO = "fifo"
    LIFO = "lifo"
    HIFO = "hifo"


class GainTerm(str, Enum):
    """Holding period classification."""

    SHORT_TERM = "STCG"
    LONG_TERM = "LTCG"


@dataclass(frozen=True)
class TaxLot:
    """An acquired security lot."""

    lot_id: str
    symbol: str
    purchase_date: date
    quantity: Decimal
    cost_basis_per_share: Decimal
    asset_class: str = "equity"

    def __post_init__(self) -> None:
        if self.quantity <= ZERO:
            raise ValueError("Lot quantity must be positive.")
        if self.cost_basis_per_share < ZERO:
            raise ValueError("Cost basis per share cannot be negative.")


@dataclass(frozen=True)
class SaleTransaction:
    """A security disposal event."""

    sale_id: str
    symbol: str
    sale_date: date
    quantity: Decimal
    proceeds_per_share: Decimal
    fees: Decimal = ZERO
    asset_class: str = "equity"

    def __post_init__(self) -> None:
        if self.quantity <= ZERO:
            raise ValueError("Sale quantity must be positive.")
        if self.proceeds_per_share < ZERO:
            raise ValueError("Sale price cannot be negative.")
        if self.fees < ZERO:
            raise ValueError("Fees cannot be negative.")


@dataclass(frozen=True)
class RealizedGainLine:
    """A matched portion of a sale against one acquisition lot."""

    sale_id: str
    lot_id: str
    symbol: str
    asset_class: str
    purchase_date: date
    sale_date: date
    holding_days: int
    term: GainTerm
    quantity: Decimal
    proceeds: Decimal
    cost_basis: Decimal
    gain_loss: Decimal
    is_wash_sale: bool = False
    disallowed_loss: Decimal = ZERO
    replacement_lot_id: str | None = None


@dataclass(frozen=True)
class WashSaleMatch:
    """Details of a wash-sale trigger within the +/- 30-day window."""

    sale_id: str
    symbol: str
    sale_date: date
    replacement_lot_id: str
    replacement_date: date
    loss_amount: Decimal
    disallowed_loss: Decimal


@dataclass(frozen=True)
class CapitalGainsSummary:
    """Aggregated realized capital gains report and estimated tax."""

    lines: tuple[RealizedGainLine, ...]
    wash_sales: tuple[WashSaleMatch, ...]
    stcg_net: Decimal
    ltcg_net: Decimal
    total_disallowed_loss: Decimal
    taxable_stcg: Decimal
    taxable_ltcg: Decimal
    estimated_tax: Decimal


def classify_term(purchase_date: date, sale_date: date, *, country: str = "US", asset_class: str = "equity") -> GainTerm:
    """Classify a disposal as STCG or LTCG based on holding period."""
    days = (sale_date - purchase_date).days
    if days < 0:
        raise ValueError("Sale date cannot precede purchase date.")
    if country.upper() == "IN":
        threshold = 365 if asset_class.lower() in {"equity", "listed_equity", "equity_mf"} else 730
    else:
        threshold = 365
    return GainTerm.LONG_TERM if days > threshold else GainTerm.SHORT_TERM


def _sort_lots(lots: list[tuple[TaxLot, Decimal]], method: CostBasisMethod) -> list[tuple[TaxLot, Decimal]]:
    if method == CostBasisMethod.FIFO:
        return sorted(lots, key=lambda item: (item[0].purchase_date, item[0].lot_id))
    if method == CostBasisMethod.LIFO:
        return sorted(lots, key=lambda item: (item[0].purchase_date, item[0].lot_id), reverse=True)
    return sorted(lots, key=lambda item: (-item[0].cost_basis_per_share, item[0].purchase_date, item[0].lot_id))


def detect_wash_sales(
    lines: Sequence[RealizedGainLine],
    lots: Sequence[TaxLot],
    *,
    window_days: int = 30,
) -> tuple[list[RealizedGainLine], list[WashSaleMatch]]:
    """Detect wash sales where substantially identical stock is bought within ``window_days``."""
    lots_by_symbol: dict[str, list[TaxLot]] = defaultdict(list)
    for lot in lots:
        lots_by_symbol[lot.symbol.upper()].append(lot)

    delta = timedelta(days=window_days)
    updated: list[RealizedGainLine] = []
    matches: list[WashSaleMatch] = []

    for line in lines:
        if line.gain_loss >= ZERO:
            updated.append(line)
            continue

        candidates = [
            lot
            for lot in lots_by_symbol.get(line.symbol.upper(), [])
            if lot.lot_id != line.lot_id
            and (line.sale_date - delta) <= lot.purchase_date <= (line.sale_date + delta)
        ]
        if not candidates:
            updated.append(line)
            continue

        candidates.sort(key=lambda l: (abs((l.purchase_date - line.sale_date).days), l.purchase_date))
        replacement = candidates[0]
        disallowed = abs(line.gain_loss)
        updated.append(
            RealizedGainLine(
                sale_id=line.sale_id,
                lot_id=line.lot_id,
                symbol=line.symbol,
                asset_class=line.asset_class,
                purchase_date=line.purchase_date,
                sale_date=line.sale_date,
                holding_days=line.holding_days,
                term=line.term,
                quantity=line.quantity,
                proceeds=line.proceeds,
                cost_basis=line.cost_basis,
                gain_loss=line.gain_loss,
                is_wash_sale=True,
                disallowed_loss=_money(disallowed),
                replacement_lot_id=replacement.lot_id,
            )
        )
        matches.append(
            WashSaleMatch(
                sale_id=line.sale_id,
                symbol=line.symbol,
                sale_date=line.sale_date,
                replacement_lot_id=replacement.lot_id,
                replacement_date=replacement.purchase_date,
                loss_amount=_money(abs(line.gain_loss)),
                disallowed_loss=_money(disallowed),
            )
        )
    return updated, matches


def estimate_capital_gains_tax(
    stcg_net: Decimal,
    ltcg_net: Decimal,
    *,
    country: str = "US",
    us_ordinary_rate: Decimal = Decimal("0.24"),
    us_ltcg_rate: Decimal = Decimal("0.15"),
) -> tuple[Decimal, Decimal, Decimal]:
    """Return ``(taxable_stcg, taxable_ltcg, estimated_tax)`` with loss netting."""
    st = stcg_net
    lt = ltcg_net

    # Net ST/LT losses against opposite bucket first (US/general netting).
    if country.upper() == "IN":
        # India: STCL offsets both STCG and LTCG; LTCL offsets only LTCG.
        if st < ZERO and lt > ZERO:
            offset = min(abs(st), lt)
            st += offset
            lt -= offset
        taxable_st = max(ZERO, st)
        taxable_lt = max(ZERO, lt - Decimal("125000")) if lt > ZERO else ZERO
        tax = taxable_st * Decimal("0.20") + taxable_lt * Decimal("0.125")
        return _money(taxable_st), _money(taxable_lt), _money(tax)

    if st < ZERO and lt > ZERO:
        offset = min(abs(st), lt)
        st += offset
        lt -= offset
    elif lt < ZERO and st > ZERO:
        offset = min(abs(lt), st)
        lt += offset
        st -= offset

    taxable_st = max(ZERO, st)
    taxable_lt = max(ZERO, lt)
    tax = taxable_st * us_ordinary_rate + taxable_lt * us_ltcg_rate
    return _money(taxable_st), _money(taxable_lt), _money(tax)


def calculate_realized_gains(
    lots: Iterable[TaxLot],
    sales: Iterable[SaleTransaction],
    *,
    method: CostBasisMethod = CostBasisMethod.FIFO,
    country: str = "US",
    apply_wash_sale_rule: bool = True,
    us_ordinary_rate: Decimal = Decimal("0.24"),
    us_ltcg_rate: Decimal = Decimal("0.15"),
) -> CapitalGainsSummary:
    """Match sales against tax lots and produce a realized gains tax summary."""
    all_lots = list(lots)
    open_by_symbol: dict[str, list[tuple[TaxLot, Decimal]]] = defaultdict(list)
    for lot in all_lots:
        open_by_symbol[lot.symbol.upper()].append((lot, lot.quantity))

    sorted_sales = sorted(sales, key=lambda s: (s.sale_date, s.sale_id))
    raw_lines: list[RealizedGainLine] = []

    for sale in sorted_sales:
        sym = sale.symbol.upper()
        remaining = sale.quantity
        fee_per_share = sale.fees / sale.quantity if sale.quantity > ZERO else ZERO
        available = [
            item for item in _sort_lots(open_by_symbol[sym], method)
            if item[0].purchase_date <= sale.sale_date and item[1] > ZERO
        ]
        updated_map: dict[str, Decimal] = {lot.lot_id: qty for lot, qty in open_by_symbol[sym]}

        for lot, lot_qty in available:
            if remaining <= ZERO:
                break
            used = min(remaining, lot_qty)
            updated_map[lot.lot_id] = lot_qty - used
            remaining -= used

            proceeds = _money(used * (sale.proceeds_per_share - fee_per_share))
            cost = _money(used * lot.cost_basis_per_share)
            gain_loss = _money(proceeds - cost)
            term = classify_term(lot.purchase_date, sale.sale_date, country=country, asset_class=sale.asset_class)
            raw_lines.append(
                RealizedGainLine(
                    sale_id=sale.sale_id,
                    lot_id=lot.lot_id,
                    symbol=sym,
                    asset_class=sale.asset_class,
                    purchase_date=lot.purchase_date,
                    sale_date=sale.sale_date,
                    holding_days=(sale.sale_date - lot.purchase_date).days,
                    term=term,
                    quantity=used,
                    proceeds=proceeds,
                    cost_basis=cost,
                    gain_loss=gain_loss,
                )
            )

        if remaining > ZERO:
            raise ValueError(f"Insufficient open lots for {sym} on {sale.sale_date}; short {remaining} shares.")

        open_by_symbol[sym] = [(lot, updated_map[lot.lot_id]) for lot, _ in open_by_symbol[sym] if updated_map[lot.lot_id] > ZERO]

    if apply_wash_sale_rule and country.upper() == "US":
        final_lines, wash_matches = detect_wash_sales(raw_lines, all_lots)
    else:
        final_lines, wash_matches = raw_lines, []

    stcg_net = ZERO
    ltcg_net = ZERO
    total_disallowed = ZERO
    for line in final_lines:
        adjusted_gain = line.gain_loss + line.disallowed_loss
        total_disallowed += line.disallowed_loss
        if line.term == GainTerm.SHORT_TERM:
            stcg_net += adjusted_gain
        else:
            ltcg_net += adjusted_gain

    taxable_st, taxable_lt, est_tax = estimate_capital_gains_tax(
        _money(stcg_net),
        _money(ltcg_net),
        country=country,
        us_ordinary_rate=us_ordinary_rate,
        us_ltcg_rate=us_ltcg_rate,
    )
    return CapitalGainsSummary(
        lines=tuple(final_lines),
        wash_sales=tuple(wash_matches),
        stcg_net=_money(stcg_net),
        ltcg_net=_money(ltcg_net),
        total_disallowed_loss=_money(total_disallowed),
        taxable_stcg=taxable_st,
        taxable_ltcg=taxable_lt,
        estimated_tax=est_tax,
    )
