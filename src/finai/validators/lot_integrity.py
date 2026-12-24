"""Investment tax-lot integrity and wash-sale risk validator.

Verifies positive quantities, non-negative cost basis, valid acquisition vs.
disposal chronology, oversold positions, and detects potential 30-day wash
sales across realized losses.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Mapping, Sequence

from finai.validators import Severity, ValidationReport

ZERO = Decimal("0")


@dataclass(frozen=True)
class TaxLot:
    """Open or closed tax lot representing an acquired security tranche."""

    lot_id: str
    symbol: str
    acquired_date: date
    quantity: Decimal
    cost_basis_total: Decimal
    sold_date: date | None = None
    sold_quantity: Decimal = ZERO
    proceeds_total: Decimal = ZERO


def validate_tax_lots(
    lots: Sequence[TaxLot],
    *,
    reported_positions: Mapping[str, Decimal] | None = None,
    quantity_tolerance: Decimal = Decimal("0.0001"),
) -> ValidationReport:
    """Validate individual tax lots, chronology, wash sales, and broker totals."""
    report = ValidationReport(validator="lot_integrity")
    seen_ids: set[str] = set()
    open_by_symbol: dict[str, Decimal] = defaultdict(lambda: ZERO)
    losses_by_symbol: dict[str, list[TaxLot]] = defaultdict(list)
    buys_by_symbol: dict[str, list[TaxLot]] = defaultdict(list)

    for lot in lots:
        sym = lot.symbol.strip().upper()
        if not sym:
            report.add("lot_missing_symbol", f"Lot '{lot.lot_id}' has an empty ticker symbol.")
            continue
        if lot.lot_id in seen_ids:
            report.add("lot_duplicate_id", f"Duplicate lot_id '{lot.lot_id}'.", context={"lot_id": lot.lot_id})
        seen_ids.add(lot.lot_id)

        if lot.quantity <= ZERO:
            report.add(
                "lot_non_positive_qty",
                f"Lot '{lot.lot_id}' ({sym}) must have positive quantity, got {lot.quantity}.",
            )
        if lot.cost_basis_total < ZERO:
            report.add(
                "lot_negative_basis",
                f"Lot '{lot.lot_id}' ({sym}) has negative cost basis {lot.cost_basis_total}.",
            )
        if lot.sold_quantity < ZERO:
            report.add(
                "lot_negative_sold_qty",
                f"Lot '{lot.lot_id}' ({sym}) has negative sold_quantity {lot.sold_quantity}.",
            )
        if lot.sold_quantity > lot.quantity + quantity_tolerance:
            report.add(
                "lot_oversold",
                f"Lot '{lot.lot_id}' ({sym}) sold {lot.sold_quantity} shares exceeding {lot.quantity}.",
            )

        if lot.sold_date is not None:
            if lot.sold_date < lot.acquired_date:
                report.add(
                    "lot_invalid_chronology",
                    f"Lot '{lot.lot_id}' sold_date ({lot.sold_date}) precedes acquired_date ({lot.acquired_date}).",
                )
            if lot.sold_quantity <= ZERO:
                report.add(
                    "lot_sold_date_without_qty",
                    f"Lot '{lot.lot_id}' specifies sold_date but sold_quantity is 0.",
                    severity=Severity.WARNING,
                )
            if lot.proceeds_total < lot.cost_basis_total and lot.sold_quantity == lot.quantity:
                losses_by_symbol[sym].append(lot)

        remaining = max(ZERO, lot.quantity - lot.sold_quantity)
        open_by_symbol[sym] += remaining
        buys_by_symbol[sym].append(lot)

    # Detect potential 30-day wash-sale windows (loss sale followed or preceded by replacement buy).
    for sym, loss_lots in losses_by_symbol.items():
        for loss_lot in loss_lots:
            if loss_lot.sold_date is None:
                continue
            for buy_lot in buys_by_symbol[sym]:
                if buy_lot.lot_id == loss_lot.lot_id:
                    continue
                delta_days = abs((buy_lot.acquired_date - loss_lot.sold_date).days)
                if delta_days <= 30:
                    report.add(
                        "lot_potential_wash_sale",
                        (
                            f"Potential wash sale for {sym}: loss lot '{loss_lot.lot_id}' sold "
                            f"{loss_lot.sold_date} within {delta_days} day(s) of lot '{buy_lot.lot_id}'."
                        ),
                        severity=Severity.WARNING,
                        context={"symbol": sym, "loss_lot": loss_lot.lot_id, "replacement_lot": buy_lot.lot_id},
                    )

    if reported_positions is not None:
        all_syms = sorted(set(open_by_symbol.keys()) | {s.upper() for s in reported_positions.keys()})
        for sym in all_syms:
            lot_qty = open_by_symbol.get(sym, ZERO)
            broker_qty = reported_positions.get(sym, reported_positions.get(sym.lower(), ZERO))
            if abs(lot_qty - broker_qty) > quantity_tolerance:
                report.add(
                    "lot_position_mismatch",
                    f"Open lot sum for {sym} ({lot_qty}) differs from broker position ({broker_qty}).",
                    context={"symbol": sym, "lots": str(lot_qty), "broker": str(broker_qty)},
                )

    return report
