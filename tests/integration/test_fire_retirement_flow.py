"""Integration tests for Financial Independence (FIRE) retirement projections.

Verifies FI number calculation, safe withdrawal rates, inflation-adjusted
accumulation curves, Coast-FIRE thresholds, and sequence-of-returns stress
scenarios using deterministic Decimal modeling.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import unittest

CENT = Decimal("0.01")
ONE = Decimal("1.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class FireProfile:
    """Household parameters governing retirement accumulation."""

    current_age: int
    target_retirement_age: int
    current_portfolio: Decimal
    annual_contribution: Decimal
    annual_expenses: Decimal
    expected_nominal_return: Decimal
    inflation_rate: Decimal
    safe_withdrawal_rate: Decimal = Decimal("0.04")


@dataclass(frozen=True)
class YearProjection:
    """One simulated year along the path toward financial independence."""

    age: int
    starting_balance: Decimal
    contribution: Decimal
    real_growth: Decimal
    ending_balance: Decimal
    reached_fi: bool


def calculate_fi_number(annual_expenses: Decimal, swr: Decimal) -> Decimal:
    """Return the invested nest egg required to sustain expenses."""
    if swr <= Decimal("0") or swr >= Decimal("1"):
        raise ValueError("Safe withdrawal rate must lie between 0 and 1")
    return _q2(annual_expenses / swr)


def real_return_rate(nominal_return: Decimal, inflation_rate: Decimal) -> Decimal:
    """Compute Fisher-adjusted real annual return."""
    return (ONE + nominal_return) / (ONE + inflation_rate) - ONE


def project_accumulation(profile: FireProfile, horizon_years: int = 40) -> list[YearProjection]:
    """Project real (inflation-adjusted) portfolio value year by year."""
    fi_target = calculate_fi_number(profile.annual_expenses, profile.safe_withdrawal_rate)
    r_real = real_return_rate(profile.expected_nominal_return, profile.inflation_rate)
    balance = _q2(profile.current_portfolio)
    timeline: list[YearProjection] = []

    for year in range(horizon_years):
        age = profile.current_age + year + 1
        growth = _q2(balance * r_real)
        end_balance = _q2(balance + growth + profile.annual_contribution)
        timeline.append(
            YearProjection(
                age=age,
                starting_balance=balance,
                contribution=_q2(profile.annual_contribution),
                real_growth=growth,
                ending_balance=end_balance,
                reached_fi=end_balance >= fi_target,
            )
        )
        balance = end_balance
    return timeline


def calculate_coast_fi_target(
    fi_number: Decimal,
    years_to_retire: int,
    real_return: Decimal,
) -> Decimal:
    """Return today's balance that compounds to FI without new contributions."""
    if years_to_retire < 0:
        raise ValueError("years_to_retire must be non-negative")
    discount = (ONE + real_return) ** years_to_retire
    return _q2(fi_number / discount)


def simulate_drawdown_survival(
    starting_portfolio: Decimal,
    annual_withdrawal: Decimal,
    annual_returns: list[Decimal],
) -> tuple[bool, Decimal]:
    """Test whether a retired portfolio survives a given sequence of real returns."""
    balance = _q2(starting_portfolio)
    for ret in annual_returns:
        balance = _q2(balance - annual_withdrawal)
        if balance < Decimal("0.00"):
            return False, Decimal("0.00")
        balance = _q2(balance * (ONE + ret))
    return True, balance


class TestFireRetirementFlow(unittest.TestCase):
    """End-to-end assertions for FIRE planning calculations."""

    def setUp(self) -> None:
        self.profile = FireProfile(
            current_age=31,
            target_retirement_age=52,
            current_portfolio=Decimal("180000.00"),
            annual_contribution=Decimal("42000.00"),
            annual_expenses=Decimal("60000.00"),
            expected_nominal_return=Decimal("0.075"),
            inflation_rate=Decimal("0.025"),
            safe_withdrawal_rate=Decimal("0.04"),
        )

    def test_fi_number_matches_25x_rule(self) -> None:
        target = calculate_fi_number(self.profile.annual_expenses, Decimal("0.04"))
        self.assertEqual(target, Decimal("1500000.00"))

    def test_conservative_swr_raises_required_target(self) -> None:
        standard = calculate_fi_number(Decimal("60000.00"), Decimal("0.04"))
        conservative = calculate_fi_number(Decimal("60000.00"), Decimal("0.0325"))
        self.assertGreater(conservative, standard)

    def test_accumulation_reaches_fi_within_horizon(self) -> None:
        curve = project_accumulation(self.profile, horizon_years=30)
        first_fi = next((p for p in curve if p.reached_fi), None)
        self.assertIsNotNone(first_fi)
        assert first_fi is not None
        self.assertLessEqual(first_fi.age, 55)

    def test_higher_savings_rate_accelerates_fi_age(self) -> None:
        base_curve = project_accumulation(self.profile, horizon_years=30)
        boosted = FireProfile(**{**self.profile.__dict__, "annual_contribution": Decimal("62000.00")})
        boost_curve = project_accumulation(boosted, horizon_years=30)
        base_age = next(p.age for p in base_curve if p.reached_fi)
        boost_age = next(p.age for p in boost_curve if p.reached_fi)
        self.assertLess(boost_age, base_age)

    def test_coast_fi_compounds_to_target(self) -> None:
        fi_num = calculate_fi_number(self.profile.annual_expenses, self.profile.safe_withdrawal_rate)
        r_real = real_return_rate(self.profile.expected_nominal_return, self.profile.inflation_rate)
        coast = calculate_coast_fi_target(fi_num, 20, r_real)
        self.assertLess(coast, fi_num)
        projected = _q2(coast * ((ONE + r_real) ** 20))
        self.assertLess(abs(projected - fi_num), Decimal("25.00"))

    def test_sequence_of_returns_risk_early_crash_vs_late_crash(self) -> None:
        early_crash = [Decimal("-0.25"), Decimal("-0.15"), Decimal("0.04")] + [Decimal("0.06")] * 27
        late_crash = [Decimal("0.06")] * 27 + [Decimal("0.04"), Decimal("-0.15"), Decimal("-0.25")]
        early_ok, early_end = simulate_drawdown_survival(Decimal("1200000.00"), Decimal("52000.00"), early_crash)
        late_ok, late_end = simulate_drawdown_survival(Decimal("1200000.00"), Decimal("52000.00"), late_crash)
        self.assertTrue(late_ok)
        self.assertGreater(late_end, early_end)
        self.assertIsInstance(early_ok, bool)


if __name__ == "__main__":
    unittest.main()
