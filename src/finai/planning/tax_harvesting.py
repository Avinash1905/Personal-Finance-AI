"""Tax-loss harvesting opportunity scanner and savings estimator."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Mapping

ZERO = Decimal("0")
CENT = Decimal("0.01")


def _money(value: Decimal | int | float | str) -> Decimal:
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return dec.quantize(CENT, rounding=ROUND_HALF_UP)


DEFAULT_REPLACEMENTS: dict[str, tuple[str, ...]] = {
    "VOO": ("VTI", "ITOT", "SCHB"),
    "SPY": ("VTI", "SCHX", "ITOT"),
    "IVV": ("VTI", "SCHB", "SPLG"),
    "VTI": ("ITOT", "SCHB", "SPTM"),
    "QQQ": ("VGT", "SCHG", "VUG"),
    "VXUS": ("IXUS", "VEU", "SCHF"),
    "BND": ("AGG", "SCHZ", "BSV"),
    "VNQ": ("SCHH", "IYR", "RWR"),
}


@dataclass(frozen=True)
class OpenPositionLot:
    """An unrealized portfolio tax lot eligible for harvesting review."""

    lot_id: str
    symbol: str
    purchase_date: date
    quantity: Decimal
    cost_basis_per_share: Decimal
    current_price: Decimal
    asset_class: str = "equity"

    @property
    def market_value(self) -> Decimal:
        return _money(self.quantity * self.current_price)

    @property
    def cost_basis(self) -> Decimal:
        return _money(self.quantity * self.cost_basis_per_share)

    @property
    def unrealized_gain_loss(self) -> Decimal:
        return _money(self.market_value - self.cost_basis)


@dataclass(frozen=True)
class HarvestCandidate:
    """A single tax-loss harvesting opportunity."""

    lot_id: str
    symbol: str
    holding_days: int
    is_long_term: bool
    unrealized_loss: Decimal
    estimated_tax_savings: Decimal
    wash_sale_blocked: bool
    block_reason: str | None
    suggested_replacements: tuple[str, ...]
    priority_score: Decimal


@dataclass(frozen=True)
class HarvestPlan:
    """Ranked harvesting recommendations and aggregate tax impact."""

    as_of: date
    candidates: tuple[HarvestCandidate, ...]
    total_harvestable_loss: Decimal
    total_estimated_savings: Decimal
    ordinary_income_offset_used: Decimal
    carryforward_loss: Decimal
    blocked_count: int


def _wash_sale_block_reason(
    lot: OpenPositionLot,
    all_lots: list[OpenPositionLot],
    recent_buys: Mapping[str, date],
    as_of: date,
    window_days: int,
) -> str | None:
    sym = lot.symbol.upper()
    last_buy = recent_buys.get(sym)
    if last_buy is not None and 0 <= (as_of - last_buy).days <= window_days:
        return f"Purchased {sym} on {last_buy.isoformat()} (within {window_days}d wash-sale window)."

    for other in all_lots:
        if other.lot_id == lot.lot_id or other.symbol.upper() != sym:
            continue
        if 0 <= (as_of - other.purchase_date).days <= window_days:
            return f"Open lot {other.lot_id} bought on {other.purchase_date.isoformat()} within {window_days}d."
    return None


def _allocate_tax_savings(
    loss: Decimal,
    is_long_term: bool,
    remaining_st_gains: Decimal,
    remaining_lt_gains: Decimal,
    remaining_ordinary_cap: Decimal,
    st_rate: Decimal,
    lt_rate: Decimal,
    ordinary_rate: Decimal,
) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal]:
    """Allocate a realized loss against gains, ordinary income cap, and carryforward."""
    left = loss
    savings = ZERO
    used_ord = ZERO

    if not is_long_term:
        st_off = min(left, remaining_st_gains)
        remaining_st_gains -= st_off
        left -= st_off
        savings += st_off * st_rate

        lt_off = min(left, remaining_lt_gains)
        remaining_lt_gains -= lt_off
        left -= lt_off
        savings += lt_off * lt_rate
    else:
        lt_off = min(left, remaining_lt_gains)
        remaining_lt_gains -= lt_off
        left -= lt_off
        savings += lt_off * lt_rate

        st_off = min(left, remaining_st_gains)
        remaining_st_gains -= st_off
        left -= st_off
        savings += st_off * st_rate

    ord_off = min(left, remaining_ordinary_cap)
    remaining_ordinary_cap -= ord_off
    used_ord += ord_off
    left -= ord_off
    savings += ord_off * ordinary_rate

    # Carryforward retains value conservatively at lt_rate for planning visibility
    carry_value = left * lt_rate
    return _money(savings + carry_value), remaining_st_gains, remaining_lt_gains, remaining_ordinary_cap, used_ord


def scan_harvest_opportunities(
    lots: Iterable[OpenPositionLot],
    *,
    as_of: date | None = None,
    realized_stcg: Decimal | int | float = 0,
    realized_ltcg: Decimal | int | float = 0,
    st_tax_rate: Decimal = Decimal("0.24"),
    lt_tax_rate: Decimal = Decimal("0.15"),
    ordinary_tax_rate: Decimal = Decimal("0.24"),
    ordinary_offset_cap: Decimal = Decimal("3000"),
    min_loss_threshold: Decimal = Decimal("250"),
    wash_window_days: int = 30,
    recent_buys: Mapping[str, date] | None = None,
    replacement_map: Mapping[str, tuple[str, ...]] | None = None,
    commission_per_trade: Decimal = ZERO,
) -> HarvestPlan:
    """Scan open lots for profitable, wash-sale-safe tax-loss harvests."""
    eval_date = as_of or date.today()
    all_lots = list(lots)
    buys = {k.upper(): v for k, v in (recent_buys or {}).items()}
    replacements = {k.upper(): v for k, v in (replacement_map or DEFAULT_REPLACEMENTS).items()}

    loss_lots = [lot for lot in all_lots if lot.unrealized_gain_loss < ZERO and abs(lot.unrealized_gain_loss) >= min_loss_threshold]
    # Process short-term losses first (typically higher tax-alpha) and largest absolute losses.
    loss_lots.sort(
        key=lambda lot: (
            (eval_date - lot.purchase_date).days > 365,
            -abs(lot.unrealized_gain_loss),
            lot.symbol,
        )
    )

    rem_st = max(ZERO, _money(realized_stcg))
    rem_lt = max(ZERO, _money(realized_ltcg))
    rem_ord = max(ZERO, _money(ordinary_offset_cap))

    candidates: list[HarvestCandidate] = []
    total_loss = ZERO
    total_savings = ZERO
    ord_used_total = ZERO
    blocked_count = 0

    for lot in loss_lots:
        loss = abs(lot.unrealized_gain_loss)
        holding_days = max(0, (eval_date - lot.purchase_date).days)
        is_lt = holding_days > 365
        block_reason = _wash_sale_block_reason(lot, all_lots, buys, eval_date, wash_window_days)
        blocked = block_reason is not None
        proxies = replacements.get(lot.symbol.upper(), ())

        if blocked:
            blocked_count += 1
            est_savings = ZERO
            score = ZERO
        else:
            gross_savings, rem_st, rem_lt, rem_ord, used_ord = _allocate_tax_savings(
                loss, is_lt, rem_st, rem_lt, rem_ord, st_tax_rate, lt_tax_rate, ordinary_tax_rate
            )
            est_savings = max(ZERO, _money(gross_savings - commission_per_trade))
            total_loss += loss
            total_savings += est_savings
            ord_used_total += used_ord
            score = _money(est_savings / loss * Decimal("100")) if loss > ZERO else ZERO

        candidates.append(
            HarvestCandidate(
                lot_id=lot.lot_id,
                symbol=lot.symbol.upper(),
                holding_days=holding_days,
                is_long_term=is_lt,
                unrealized_loss=_money(loss),
                estimated_tax_savings=est_savings,
                wash_sale_blocked=blocked,
                block_reason=block_reason,
                suggested_replacements=proxies,
                priority_score=score,
            )
        )

    candidates.sort(key=lambda c: (c.wash_sale_blocked, -c.estimated_tax_savings, -c.unrealized_loss))
    total_gain_capacity = max(ZERO, _money(realized_stcg)) + max(ZERO, _money(realized_ltcg)) + max(ZERO, _money(ordinary_offset_cap))
    carryforward = max(ZERO, _money(total_loss - total_gain_capacity))

    return HarvestPlan(
        as_of=eval_date,
        candidates=tuple(candidates),
        total_harvestable_loss=_money(total_loss),
        total_estimated_savings=_money(total_savings),
        ordinary_income_offset_used=_money(ord_used_total),
        carryforward_loss=carryforward,
        blocked_count=blocked_count,
    )
