"""Net-worth tracker, period attribution bridge, and milestone engine."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Sequence

ZERO = Decimal("0")
CENT = Decimal("0.01")

DEFAULT_MILESTONES: tuple[Decimal, ...] = (
    Decimal("10000"),
    Decimal("25000"),
    Decimal("50000"),
    Decimal("100000"),
    Decimal("250000"),
    Decimal("500000"),
    Decimal("1000000"),
    Decimal("2500000"),
    Decimal("5000000"),
)


def _money(value: Decimal | int | float | str) -> Decimal:
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return dec.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class BalanceItem:
    """Single asset or liability entry on a balance sheet snapshot."""

    account_id: str
    name: str
    category: str
    value: Decimal
    is_liability: bool = False
    is_liquid: bool = True

    def __post_init__(self) -> None:
        if self.value < ZERO:
            raise ValueError("Balance item value must be non-negative.")


@dataclass(frozen=True)
class NetWorthSnapshot:
    """Computed balance sheet snapshot at a point in time."""

    as_of: date
    total_assets: Decimal
    total_liabilities: Decimal
    liquid_assets: Decimal
    net_worth: Decimal
    liquid_net_worth: Decimal
    debt_to_asset_ratio: Decimal
    assets_by_category: dict[str, Decimal]
    liabilities_by_category: dict[str, Decimal]


@dataclass(frozen=True)
class NetWorthAttribution:
    """Decomposition of net-worth change between two snapshots."""

    start_date: date
    end_date: date
    start_net_worth: Decimal
    end_net_worth: Decimal
    total_change: Decimal
    pct_change: Decimal | None
    asset_change: Decimal
    debt_paydown_contribution: Decimal
    net_contributions: Decimal
    implied_market_growth: Decimal
    category_deltas: dict[str, Decimal]


@dataclass(frozen=True)
class MilestoneStatus:
    """Progress against a wealth milestone threshold."""

    target: Decimal
    achieved: bool
    progress_pct: Decimal
    remaining: Decimal
    achieved_on: date | None = None


def build_snapshot(as_of: date, items: Iterable[BalanceItem]) -> NetWorthSnapshot:
    """Aggregate asset and liability items into a :class:`NetWorthSnapshot`."""
    total_assets = ZERO
    total_liabilities = ZERO
    liquid_assets = ZERO
    assets_cat: dict[str, Decimal] = defaultdict(lambda: ZERO)
    liab_cat: dict[str, Decimal] = defaultdict(lambda: ZERO)

    for item in items:
        val = _money(item.value)
        if item.is_liability:
            total_liabilities += val
            liab_cat[item.category] += val
        else:
            total_assets += val
            assets_cat[item.category] += val
            if item.is_liquid:
                liquid_assets += val

    net_worth = _money(total_assets - total_liabilities)
    liquid_nw = _money(liquid_assets - total_liabilities)
    debt_ratio = (
        (total_liabilities / total_assets).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        if total_assets > ZERO
        else ZERO
    )

    return NetWorthSnapshot(
        as_of=as_of,
        total_assets=_money(total_assets),
        total_liabilities=_money(total_liabilities),
        liquid_assets=_money(liquid_assets),
        net_worth=net_worth,
        liquid_net_worth=liquid_nw,
        debt_to_asset_ratio=debt_ratio,
        assets_by_category={k: _money(v) for k, v in sorted(assets_cat.items())},
        liabilities_by_category={k: _money(v) for k, v in sorted(liab_cat.items())},
    )


def attribute_change(
    start: NetWorthSnapshot,
    end: NetWorthSnapshot,
    *,
    net_contributions: Decimal | int | float = 0,
) -> NetWorthAttribution:
    """Decompose net-worth delta into contributions, debt paydown, and market growth."""
    if end.as_of < start.as_of:
        raise ValueError("End snapshot date cannot precede start snapshot date.")

    contrib = _money(net_contributions)
    total_change = _money(end.net_worth - start.net_worth)
    asset_change = _money(end.total_assets - start.total_assets)
    # Reduction in liabilities increases net worth positively.
    debt_paydown = _money(start.total_liabilities - end.total_liabilities)
    implied_growth = _money(asset_change - contrib)

    pct_change: Decimal | None = None
    if start.net_worth != ZERO:
        pct_change = ((total_change / abs(start.net_worth)) * Decimal("100")).quantize(
            CENT, rounding=ROUND_HALF_UP
        )

    categories = set(start.assets_by_category) | set(end.assets_by_category)
    cat_deltas = {
        cat: _money(end.assets_by_category.get(cat, ZERO) - start.assets_by_category.get(cat, ZERO))
        for cat in sorted(categories)
    }

    return NetWorthAttribution(
        start_date=start.as_of,
        end_date=end.as_of,
        start_net_worth=start.net_worth,
        end_net_worth=end.net_worth,
        total_change=total_change,
        pct_change=pct_change,
        asset_change=asset_change,
        debt_paydown_contribution=debt_paydown,
        net_contributions=contrib,
        implied_market_growth=implied_growth,
        category_deltas=cat_deltas,
    )


def compute_cagr(history: Sequence[NetWorthSnapshot]) -> float | None:
    """Compute annualized net-worth CAGR from first to latest positive snapshot."""
    if len(history) < 2:
        return None
    ordered = sorted(history, key=lambda s: s.as_of)
    first, last = ordered[0], ordered[-1]
    days = (last.as_of - first.as_of).days
    if days <= 0 or first.net_worth <= ZERO or last.net_worth <= ZERO:
        return None
    years = days / 365.25
    ratio = float(last.net_worth / first.net_worth)
    return round(ratio ** (1.0 / years) - 1.0, 4)


def evaluate_milestones(
    history: Sequence[NetWorthSnapshot],
    *,
    milestones: Sequence[Decimal] = DEFAULT_MILESTONES,
) -> list[MilestoneStatus]:
    """Evaluate milestone achievement dates and progress against the latest snapshot."""
    if not history:
        return []
    ordered = sorted(history, key=lambda s: s.as_of)
    current = ordered[-1].net_worth
    results: list[MilestoneStatus] = []

    for raw_target in milestones:
        target = _money(raw_target)
        achieved_on: date | None = None
        for snap in ordered:
            if snap.net_worth >= target:
                achieved_on = snap.as_of
                break
        achieved = current >= target
        progress = Decimal("100.00") if achieved else max(
            ZERO, min(Decimal("99.99"), (current / target * Decimal("100")).quantize(CENT, rounding=ROUND_HALF_UP))
        )
        results.append(
            MilestoneStatus(
                target=target,
                achieved=achieved,
                progress_pct=progress,
                remaining=max(ZERO, _money(target - current)),
                achieved_on=achieved_on,
            )
        )
    return results
