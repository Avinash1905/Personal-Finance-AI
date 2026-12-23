"""Dividend tracking, yield-on-cost analytics, and DRIP compounding planner."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Sequence

EPSILON = 1e-9


@dataclass(frozen=True)
class DividendPayment:
    """Historical or declared cash dividend payout."""

    symbol: str
    pay_date: date
    shares_held: float
    dividend_per_share: float
    withholding_tax: float = 0.0
    qualified: bool = True

    @property
    def gross_amount(self) -> float:
        """Gross dividend payment before withholding tax."""
        return self.shares_held * self.dividend_per_share

    @property
    def net_amount(self) -> float:
        """Net cash dividend received after withholding tax."""
        return max(0.0, self.gross_amount - self.withholding_tax)


@dataclass(frozen=True)
class DividendHolding:
    """Dividend-paying security position used for forward yield and DRIP modeling."""

    symbol: str
    shares: float
    avg_cost_per_share: float
    current_price: float
    annual_dividend_per_share: float
    dividend_growth_rate: float = 0.05
    payouts_per_year: int = 4
    pay_months: tuple[int, ...] = (3, 6, 9, 12)
    tax_rate: float = 0.15

    def __post_init__(self) -> None:
        if self.shares < 0 or self.current_price < 0 or self.annual_dividend_per_share < 0:
            raise ValueError("Shares, price, and dividend per share cannot be negative")
        if self.payouts_per_year <= 0:
            raise ValueError("payouts_per_year must be positive")
        if not 0.0 <= self.tax_rate < 1.0:
            raise ValueError("tax_rate must be in [0, 1)")


@dataclass(frozen=True)
class DRIPYear:
    """Single year snapshot inside a DRIP compounding simulation."""

    year: int
    ending_shares: float
    share_price: float
    annual_dividend_per_share: float
    gross_annual_dividend: float
    net_annual_dividend: float
    ending_value: float
    yield_on_original_cost: float


@dataclass(frozen=True)
class DRIPProjection:
    """Multi-year DRIP projection comparing reinvested vs cash-dividend value."""

    symbol: str
    years: int
    starting_value: float
    ending_value_drip: float
    ending_value_no_drip: float
    drip_advantage: float
    final_annual_income: float
    total_dividends_received: float
    total_taxes_paid: float
    final_yield_on_cost: float
    schedule: tuple[DRIPYear, ...]


def forward_yield(annual_dividend_per_share: float, current_price: float) -> float:
    """Return current forward dividend yield as a decimal ratio."""
    if current_price <= EPSILON:
        return 0.0
    return annual_dividend_per_share / current_price


def yield_on_cost(annual_dividend_per_share: float, avg_cost_per_share: float) -> float:
    """Return yield-on-cost relative to the investor's purchase cost basis."""
    if avg_cost_per_share <= EPSILON:
        return 0.0
    return annual_dividend_per_share / avg_cost_per_share


def after_tax_yield(gross_yield: float, tax_rate: float) -> float:
    """Adjust dividend yield for marginal/qualified dividend taxation."""
    if not 0.0 <= tax_rate < 1.0:
        raise ValueError("tax_rate must be in [0, 1)")
    return gross_yield * (1.0 - tax_rate)


def summarize_portfolio_dividends(
    holdings: Sequence[DividendHolding],
) -> dict[str, object]:
    """Compute portfolio dividend income, weighted yield, YoC, and monthly calendar."""
    total_value = sum(h.shares * h.current_price for h in holdings)
    total_cost = sum(h.shares * h.avg_cost_per_share for h in holdings)
    annual_gross = sum(h.shares * h.annual_dividend_per_share for h in holdings)
    annual_net = sum(h.shares * h.annual_dividend_per_share * (1.0 - h.tax_rate) for h in holdings)

    monthly_calendar: dict[int, float] = {m: 0.0 for m in range(1, 13)}
    for h in holdings:
        if not h.pay_months:
            continue
        per_payout = (h.shares * h.annual_dividend_per_share * (1.0 - h.tax_rate)) / len(h.pay_months)
        for m in h.pay_months:
            if 1 <= m <= 12:
                monthly_calendar[m] += per_payout

    return {
        "annual_gross_income": round(annual_gross, 2),
        "annual_net_income": round(annual_net, 2),
        "avg_monthly_net_income": round(annual_net / 12.0, 2),
        "portfolio_yield": round(annual_gross / total_value, 4) if total_value > EPSILON else 0.0,
        "portfolio_after_tax_yield": round(annual_net / total_value, 4) if total_value > EPSILON else 0.0,
        "portfolio_yield_on_cost": round(annual_gross / total_cost, 4) if total_cost > EPSILON else 0.0,
        "monthly_calendar": {m: round(v, 2) for m, v in monthly_calendar.items()},
    }


def project_drip(
    holding: DividendHolding,
    years: int = 10,
    annual_price_growth: float = 0.05,
    annual_contribution: float = 0.0,
    reinvest: bool = True,
) -> DRIPProjection:
    """Simulate multi-year dividend compounding with optional DRIP and contributions."""
    if years <= 0:
        raise ValueError("years must be positive")
    if annual_contribution < 0:
        raise ValueError("annual_contribution cannot be negative")

    shares_drip = float(holding.shares)
    shares_no_drip = float(holding.shares)
    cash_divs_no_drip = 0.0
    total_contributed = holding.shares * holding.avg_cost_per_share
    price = float(holding.current_price)
    dps = float(holding.annual_dividend_per_share)
    starting_val = shares_drip * price

    total_divs = 0.0
    total_tax = 0.0
    schedule: list[DRIPYear] = []

    p_per_yr = holding.payouts_per_year
    period_price_factor = (1.0 + annual_price_growth) ** (1.0 / p_per_yr)

    for yr in range(1, years + 1):
        if yr > 1:
            dps *= (1.0 + holding.dividend_growth_rate)
        yr_gross = 0.0
        yr_net = 0.0

        for _ in range(p_per_yr):
            price *= period_price_factor
            if annual_contribution > 0 and price > EPSILON:
                contrib = annual_contribution / p_per_yr
                shares_drip += contrib / price
                shares_no_drip += contrib / price
                total_contributed += contrib

            per_share_div = dps / p_per_yr
            gross_div = shares_drip * per_share_div
            tax = gross_div * holding.tax_rate
            net_div = gross_div - tax
            yr_gross += gross_div
            yr_net += net_div

            if reinvest and price > EPSILON:
                shares_drip += net_div / price

            # Track non-DRIP comparator accumulating uninvested after-tax cash dividends.
            cash_divs_no_drip += shares_no_drip * per_share_div * (1.0 - holding.tax_rate)

        total_divs += yr_gross
        total_tax += yr_gross - yr_net
        end_val = shares_drip * price
        yoc = (yr_gross / total_contributed) if total_contributed > EPSILON else 0.0

        schedule.append(
            DRIPYear(
                year=yr,
                ending_shares=round(shares_drip, 4),
                share_price=round(price, 2),
                annual_dividend_per_share=round(dps, 4),
                gross_annual_dividend=round(yr_gross, 2),
                net_annual_dividend=round(yr_net, 2),
                ending_value=round(end_val, 2),
                yield_on_original_cost=round(yoc, 4),
            )
        )

    end_drip_val = shares_drip * price
    end_no_drip_val = shares_no_drip * price + cash_divs_no_drip
    final_yoc = schedule[-1].yield_on_original_cost if schedule else 0.0

    return DRIPProjection(
        symbol=holding.symbol,
        years=years,
        starting_value=round(starting_val, 2),
        ending_value_drip=round(end_drip_val, 2),
        ending_value_no_drip=round(end_no_drip_val, 2),
        drip_advantage=round(end_drip_val - end_no_drip_val, 2),
        final_annual_income=schedule[-1].net_annual_dividend if schedule else 0.0,
        total_dividends_received=round(total_divs, 2),
        total_taxes_paid=round(total_tax, 2),
        final_yield_on_cost=final_yoc,
        schedule=tuple(schedule),
    )


def dividend_snowball_target_shares(
    target_monthly_income: float,
    annual_dividend_per_share: float,
    tax_rate: float = 0.15,
) -> float:
    """Return shares needed to generate ``target_monthly_income`` after tax."""
    if target_monthly_income <= 0 or annual_dividend_per_share <= EPSILON:
        return 0.0
    net_dps = annual_dividend_per_share * (1.0 - tax_rate)
    return round((target_monthly_income * 12.0) / net_dps, 4)
