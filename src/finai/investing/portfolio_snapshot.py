"""Multi-currency portfolio valuation, FX exposure, and snapshot reporting."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Mapping

from finai.investing.base import Portfolio

EPSILON = 1e-9


class FXRates:
    """In-memory FX spot table supporting direct, inverse, and pivot conversion.

    Rates are stored as units of ``quote`` per 1 unit of ``base`` (e.g.
    ``("EUR", "USD"): 1.08`` means 1 EUR = 1.08 USD).
    """

    def __init__(self, rates: Mapping[tuple[str, str], float] | None = None, pivot: str = "USD") -> None:
        self.pivot = pivot.upper()
        self._rates: dict[tuple[str, str], float] = {}
        for (src, dst), rate in (rates or {}).items():
            self.set_rate(src, dst, rate)

    def set_rate(self, src: str, dst: str, rate: float) -> None:
        """Store a spot conversion rate ``1 src = rate dst``."""
        if rate <= 0:
            raise ValueError("FX rate must be positive")
        s, d = src.upper(), dst.upper()
        if s == d:
            return
        self._rates[(s, d)] = float(rate)

    def get_rate(self, src: str, dst: str) -> float:
        """Resolve spot conversion rate from ``src`` to ``dst``."""
        s, d = src.upper(), dst.upper()
        if s == d:
            return 1.0
        if (s, d) in self._rates:
            return self._rates[(s, d)]
        if (d, s) in self._rates:
            return 1.0 / self._rates[(d, s)]

        # Attempt one-hop triangulation through pivot currency.
        if s != self.pivot and d != self.pivot:
            to_pivot = self._direct_or_inverse(s, self.pivot)
            from_pivot = self._direct_or_inverse(self.pivot, d)
            if to_pivot is not None and from_pivot is not None:
                return to_pivot * from_pivot

        raise KeyError(f"Missing FX rate for pair {s}/{d}")

    def _direct_or_inverse(self, src: str, dst: str) -> float | None:
        if (src, dst) in self._rates:
            return self._rates[(src, dst)]
        if (dst, src) in self._rates:
            return 1.0 / self._rates[(dst, src)]
        return None

    def convert(self, amount: float, src: str, dst: str) -> float:
        """Convert ``amount`` from ``src`` currency to ``dst`` currency."""
        return amount * self.get_rate(src, dst)


@dataclass(frozen=True)
class ValuedPosition:
    """Holding translated into the portfolio's reporting currency."""

    symbol: str
    name: str
    asset_class: str
    local_currency: str
    quantity: float
    local_market_price: float
    local_market_value: float
    fx_rate_to_base: float
    base_market_value: float
    base_cost_basis: float
    base_unrealized_gain: float
    weight: float


@dataclass(frozen=True)
class PortfolioSnapshot:
    """Point-in-time multi-currency portfolio valuation and concentration report."""

    portfolio_name: str
    as_of: str
    base_currency: str
    total_value: float
    invested_value: float
    cash_value: float
    total_cost_basis: float
    total_unrealized_gain: float
    total_unrealized_gain_pct: float
    asset_class_exposure: dict[str, float]
    currency_exposure: dict[str, float]
    region_exposure: dict[str, float]
    herfindahl_index: float  # sum of squared position weights (0 to 1)
    top_holding_weight: float
    weighted_expense_ratio: float
    positions: tuple[ValuedPosition, ...]

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable representation of the snapshot."""
        return {
            "portfolio_name": self.portfolio_name,
            "as_of": self.as_of,
            "base_currency": self.base_currency,
            "total_value": self.total_value,
            "invested_value": self.invested_value,
            "cash_value": self.cash_value,
            "total_cost_basis": self.total_cost_basis,
            "total_unrealized_gain": self.total_unrealized_gain,
            "total_unrealized_gain_pct": self.total_unrealized_gain_pct,
            "asset_class_exposure": dict(self.asset_class_exposure),
            "currency_exposure": dict(self.currency_exposure),
            "region_exposure": dict(self.region_exposure),
            "herfindahl_index": self.herfindahl_index,
            "top_holding_weight": self.top_holding_weight,
            "weighted_expense_ratio": self.weighted_expense_ratio,
            "positions": [
                {
                    "symbol": p.symbol,
                    "asset_class": p.asset_class,
                    "local_currency": p.local_currency,
                    "quantity": p.quantity,
                    "base_market_value": p.base_market_value,
                    "base_unrealized_gain": p.base_unrealized_gain,
                    "weight": p.weight,
                }
                for p in self.positions
            ],
        }


def build_portfolio_snapshot(
    portfolio: Portfolio,
    fx_rates: FXRates | None = None,
    base_currency: str | None = None,
    cash_by_currency: Mapping[str, float] | None = None,
    as_of: datetime | None = None,
) -> PortfolioSnapshot:
    """Value a multi-currency portfolio into ``base_currency`` and compute exposures."""
    rates = fx_rates or FXRates()
    target_ccy = (base_currency or portfolio.base_currency).upper()
    timestamp = (as_of or datetime.now(timezone.utc)).isoformat()

    raw_positions: list[tuple[ValuedPosition, str]] = []
    invested_base = 0.0
    cost_base = 0.0
    weighted_er_num = 0.0

    for pos in portfolio.positions:
        local_ccy = pos.security.currency.upper()
        fx = rates.get_rate(local_ccy, target_ccy)
        local_mv = pos.market_value
        base_mv = local_mv * fx
        base_cb = pos.cost_basis_total * fx
        invested_base += base_mv
        cost_base += base_cb
        weighted_er_num += base_mv * pos.security.expense_ratio
        raw_positions.append(
            (
                ValuedPosition(
                    symbol=pos.security.symbol,
                    name=pos.security.name,
                    asset_class=pos.security.asset_class.value,
                    local_currency=local_ccy,
                    quantity=pos.quantity,
                    local_market_price=round(pos.market_price, 4),
                    local_market_value=round(local_mv, 2),
                    fx_rate_to_base=round(fx, 6),
                    base_market_value=round(base_mv, 2),
                    base_cost_basis=round(base_cb, 2),
                    base_unrealized_gain=round(base_mv - base_cb, 2),
                    weight=0.0,
                ),
                pos.security.region,
            )
        )

    cash_breakdown: dict[str, float] = {}
    if cash_by_currency is not None:
        cash_base = 0.0
        for ccy, amt in cash_by_currency.items():
            c_up = ccy.upper()
            converted = amt * rates.get_rate(c_up, target_ccy)
            cash_base += converted
            cash_breakdown[c_up] = cash_breakdown.get(c_up, 0.0) + converted
    else:
        cash_base = portfolio.cash * rates.get_rate(portfolio.base_currency, target_ccy)
        if abs(cash_base) > EPSILON:
            cash_breakdown[portfolio.base_currency.upper()] = cash_base

    total_base = invested_base + cash_base
    ac_vals: dict[str, float] = {}
    ccy_vals: dict[str, float] = dict(cash_breakdown)
    reg_vals: dict[str, float] = {}
    valued_positions: list[ValuedPosition] = []

    for vp, region in raw_positions:
        w = (vp.base_market_value / total_base) if total_base > EPSILON else 0.0
        valued_positions.append(
            ValuedPosition(
                symbol=vp.symbol,
                name=vp.name,
                asset_class=vp.asset_class,
                local_currency=vp.local_currency,
                quantity=vp.quantity,
                local_market_price=vp.local_market_price,
                local_market_value=vp.local_market_value,
                fx_rate_to_base=vp.fx_rate_to_base,
                base_market_value=vp.base_market_value,
                base_cost_basis=vp.base_cost_basis,
                base_unrealized_gain=vp.base_unrealized_gain,
                weight=round(w, 6),
            )
        )
        ac_vals[vp.asset_class] = ac_vals.get(vp.asset_class, 0.0) + vp.base_market_value
        ccy_vals[vp.local_currency] = ccy_vals.get(vp.local_currency, 0.0) + vp.base_market_value
        reg_vals[region] = reg_vals.get(region, 0.0) + vp.base_market_value

    if abs(cash_base) > EPSILON:
        ac_vals["cash"] = ac_vals.get("cash", 0.0) + cash_base

    valued_positions.sort(key=lambda p: p.base_market_value, reverse=True)
    hhi = sum(p.weight * p.weight for p in valued_positions)
    top_w = valued_positions[0].weight if valued_positions else 0.0
    total_gain = invested_base - cost_base
    gain_pct = (total_gain / cost_base) if cost_base > EPSILON else 0.0
    weighted_er = (weighted_er_num / invested_base) if invested_base > EPSILON else 0.0

    def _to_weights(bucket: Mapping[str, float]) -> dict[str, float]:
        if total_base <= EPSILON:
            return {}
        return {k: round(v / total_base, 4) for k, v in sorted(bucket.items(), key=lambda kv: -kv[1])}

    return PortfolioSnapshot(
        portfolio_name=portfolio.name,
        as_of=timestamp,
        base_currency=target_ccy,
        total_value=round(total_base, 2),
        invested_value=round(invested_base, 2),
        cash_value=round(cash_base, 2),
        total_cost_basis=round(cost_base, 2),
        total_unrealized_gain=round(total_gain, 2),
        total_unrealized_gain_pct=round(gain_pct, 4),
        asset_class_exposure=_to_weights(ac_vals),
        currency_exposure=_to_weights(ccy_vals),
        region_exposure=_to_weights(reg_vals),
        herfindahl_index=round(hhi, 4),
        top_holding_weight=round(top_w, 4),
        weighted_expense_ratio=round(weighted_er, 5),
        positions=tuple(valued_positions),
    )


def diff_snapshots(before: PortfolioSnapshot, after: PortfolioSnapshot) -> dict[str, float]:
    """Summarize total value change and return between two snapshots."""
    if before.base_currency != after.base_currency:
        raise ValueError("Cannot diff snapshots with different base currencies")
    value_delta = after.total_value - before.total_value
    pct_change = (value_delta / before.total_value) if before.total_value > EPSILON else 0.0
    return {
        "value_before": before.total_value,
        "value_after": after.total_value,
        "value_delta": round(value_delta, 2),
        "return_pct": round(pct_change, 4),
        "gain_delta": round(after.total_unrealized_gain - before.total_unrealized_gain, 2),
    }


def currency_sensitivity(snapshot: PortfolioSnapshot, currency: str, shock_pct: float = 0.05) -> float:
    """Estimate base-currency P&L impact of a ``shock_pct`` FX move in ``currency``."""
    exposure = snapshot.currency_exposure.get(currency.upper(), 0.0)
    return round(snapshot.total_value * exposure * shock_pct, 2)
