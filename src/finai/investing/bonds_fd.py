"""Bond pricing, yield-to-maturity, duration, convexity, and FD/CD ladder builder."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping

EPSILON = 1e-10


@dataclass(frozen=True)
class BondSpec:
    """Plain-vanilla fixed-coupon bond specification."""

    face_value: float
    coupon_rate: float
    years_to_maturity: float
    payments_per_year: int = 2

    def __post_init__(self) -> None:
        if self.face_value <= 0:
            raise ValueError("face_value must be positive")
        if self.coupon_rate < 0:
            raise ValueError("coupon_rate cannot be negative")
        if self.years_to_maturity <= 0:
            raise ValueError("years_to_maturity must be positive")
        if self.payments_per_year <= 0:
            raise ValueError("payments_per_year must be positive")


@dataclass(frozen=True)
class BondMetrics:
    """Valuation and interest-rate sensitivity summary for a bond."""

    price: float
    current_yield: float
    yield_to_maturity: float
    macaulay_duration: float
    modified_duration: float
    convexity: float
    dv01: float  # dollar value of a 1 basis-point yield move
    price_if_yield_up_100bp: float
    price_if_yield_down_100bp: float


@dataclass(frozen=True)
class DepositRung:
    """Single rung inside a CD / Fixed-Deposit (FD) maturity ladder."""

    rung_index: int
    term_months: int
    principal: float
    annual_rate: float
    maturity_value: float
    interest_earned: float
    effective_annual_yield: float


@dataclass(frozen=True)
class LadderPlan:
    """Summary of an equally or custom-weighted FD/CD maturity ladder."""

    total_principal: float
    total_maturity_value: float
    total_interest_earned: float
    weighted_average_rate: float
    average_maturity_months: float
    rungs: tuple[DepositRung, ...]


def _bond_cash_flows(bond: BondSpec) -> list[tuple[float, float]]:
    """Return list of ``(time_in_years, cash_flow)`` tuples."""
    n = max(1, round(bond.years_to_maturity * bond.payments_per_year))
    coupon = bond.face_value * bond.coupon_rate / bond.payments_per_year
    flows: list[tuple[float, float]] = []
    for k in range(1, n + 1):
        t = k / bond.payments_per_year
        cf = coupon + (bond.face_value if k == n else 0.0)
        flows.append((t, cf))
    return flows


def bond_price(bond: BondSpec, ytm: float) -> float:
    """Present value of a bond discounted at nominal annual ``ytm``."""
    m = bond.payments_per_year
    r = ytm / m
    if r <= -1.0:
        raise ValueError("Periodic yield must be > -1.0")
    total = 0.0
    for t, cf in _bond_cash_flows(bond):
        k = t * m
        total += cf / math.pow(1.0 + r, k)
    return total


def yield_to_maturity(
    bond: BondSpec,
    market_price: float,
    tol: float = 1e-8,
    max_iter: int = 120,
) -> float:
    """Solve for bond YTM given ``market_price`` via safeguarded bisection."""
    if market_price <= 0:
        raise ValueError("market_price must be positive")
    low, high = -0.20, 1.00
    while bond_price(bond, high) > market_price and high < 10.0:
        high *= 2.0

    for _ in range(max_iter):
        mid = 0.5 * (low + high)
        price_mid = bond_price(bond, mid)
        if abs(price_mid - market_price) < tol or (high - low) * 0.5 < tol:
            return mid
        if price_mid > market_price:
            low = mid
        else:
            high = mid
    return 0.5 * (low + high)


def macaulay_duration(bond: BondSpec, ytm: float) -> float:
    """Macaulay duration in years."""
    m = bond.payments_per_year
    r = ytm / m
    p = bond_price(bond, ytm)
    if p <= EPSILON:
        return 0.0
    weighted = 0.0
    for t, cf in _bond_cash_flows(bond):
        pv = cf / math.pow(1.0 + r, t * m)
        weighted += t * pv
    return weighted / p


def modified_duration(bond: BondSpec, ytm: float) -> float:
    """Modified duration measuring approximate % price change per unit yield change."""
    mac = macaulay_duration(bond, ytm)
    return mac / (1.0 + ytm / bond.payments_per_year)


def convexity(bond: BondSpec, ytm: float) -> float:
    """Annualized bond convexity (second-order yield sensitivity)."""
    m = bond.payments_per_year
    r = ytm / m
    p = bond_price(bond, ytm)
    if p <= EPSILON:
        return 0.0
    denom = p * math.pow(1.0 + r, 2) * (m * m)
    total = 0.0
    for t, cf in _bond_cash_flows(bond):
        k = t * m
        pv_factor = math.pow(1.0 + r, k)
        total += cf * k * (k + 1.0) / pv_factor
    return total / denom


def analyze_bond(bond: BondSpec, market_price: float | None = None, ytm: float | None = None) -> BondMetrics:
    """Compute complete pricing, yield, duration, convexity, and shock metrics."""
    if market_price is None and ytm is None:
        raise ValueError("Provide either market_price or ytm")
    if ytm is None:
        assert market_price is not None
        solved_ytm = yield_to_maturity(bond, market_price)
        price = market_price
    else:
        solved_ytm = ytm
        price = bond_price(bond, ytm) if market_price is None else market_price

    mac_d = macaulay_duration(bond, solved_ytm)
    mod_d = mac_d / (1.0 + solved_ytm / bond.payments_per_year)
    conv = convexity(bond, solved_ytm)
    dv01 = mod_d * price * 0.0001
    curr_yield = (bond.face_value * bond.coupon_rate) / price if price > EPSILON else 0.0

    # Taylor expansion with duration + convexity check vs exact repricing.
    p_up = bond_price(bond, solved_ytm + 0.01)
    p_dn = bond_price(bond, max(-0.5, solved_ytm - 0.01))

    return BondMetrics(
        price=round(price, 2),
        current_yield=round(curr_yield, 4),
        yield_to_maturity=round(solved_ytm, 5),
        macaulay_duration=round(mac_d, 4),
        modified_duration=round(mod_d, 4),
        convexity=round(conv, 4),
        dv01=round(dv01, 4),
        price_if_yield_up_100bp=round(p_up, 2),
        price_if_yield_down_100bp=round(p_dn, 2),
    )


def fd_maturity_value(
    principal: float,
    annual_rate: float,
    term_months: int,
    compounds_per_year: int = 4,
) -> float:
    """Calculate maturity value of a fixed deposit / CD with periodic compounding."""
    if principal < 0 or annual_rate < 0 or term_months < 0:
        raise ValueError("Principal, rate, and term cannot be negative")
    if compounds_per_year <= 0:
        raise ValueError("compounds_per_year must be positive")
    years = term_months / 12.0
    return principal * math.pow(1.0 + annual_rate / compounds_per_year, compounds_per_year * years)


def build_cd_ladder(
    total_principal: float,
    rates_by_term_months: Mapping[int, float],
    compounds_per_year: int = 4,
    weights_by_term_months: Mapping[int, float] | None = None,
) -> LadderPlan:
    """Build an FD/CD maturity ladder across multiple tenors.

    Defaults to equal allocation across all provided maturities when
    ``weights_by_term_months`` is omitted.
    """
    if total_principal <= 0:
        raise ValueError("total_principal must be positive")
    if not rates_by_term_months:
        raise ValueError("rates_by_term_months cannot be empty")

    terms = sorted(rates_by_term_months.keys())
    if weights_by_term_months is None:
        norm_weights = {t: 1.0 / len(terms) for t in terms}
    else:
        w_sum = sum(weights_by_term_months.get(t, 0.0) for t in terms)
        if w_sum <= EPSILON:
            raise ValueError("Ladder weights must sum to a positive number")
        norm_weights = {t: max(0.0, weights_by_term_months.get(t, 0.0)) / w_sum for t in terms}

    rungs: list[DepositRung] = []
    tot_mat = 0.0
    weighted_rate = 0.0
    avg_term = 0.0

    for idx, term_m in enumerate(terms, start=1):
        rate = rates_by_term_months[term_m]
        p = total_principal * norm_weights[term_m]
        mat = fd_maturity_value(p, rate, term_m, compounds_per_year)
        interest = mat - p
        apy = math.pow(1.0 + rate / compounds_per_year, compounds_per_year) - 1.0
        tot_mat += mat
        weighted_rate += rate * norm_weights[term_m]
        avg_term += term_m * norm_weights[term_m]
        rungs.append(
            DepositRung(
                rung_index=idx,
                term_months=term_m,
                principal=round(p, 2),
                annual_rate=rate,
                maturity_value=round(mat, 2),
                interest_earned=round(interest, 2),
                effective_annual_yield=round(apy, 5),
            )
        )

    return LadderPlan(
        total_principal=round(total_principal, 2),
        total_maturity_value=round(tot_mat, 2),
        total_interest_earned=round(tot_mat - total_principal, 2),
        weighted_average_rate=round(weighted_rate, 5),
        average_maturity_months=round(avg_term, 2),
        rungs=tuple(rungs),
    )
