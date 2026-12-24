"""End-to-end integration tests for debt payoff planning workflows.

Validates avalanche vs. snowball payoff schedules, extra-payment rollovers,
promotional APR expirations, rounding invariants, and total-interest savings
using exact Decimal currency arithmetic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
import unittest

CENT = Decimal("0.01")
TWELVE = Decimal("12")
ZERO = Decimal("0.00")


def _round_money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class DebtAccount:
    """Represents a single revolving or installment liability."""

    account_id: str
    name: str
    balance: Decimal
    annual_rate: Decimal
    minimum_payment: Decimal
    promo_rate: Decimal | None = None
    promo_months: int = 0


@dataclass
class MonthlyStep:
    """Snapshot of one amortization period across all debts."""

    month: int
    total_payment: Decimal
    total_interest: Decimal
    total_principal: Decimal
    remaining_balance: Decimal
    closed_accounts: list[str] = field(default_factory=list)


@dataclass
class PayoffSchedule:
    """Complete result produced by simulating a debt payoff strategy."""

    strategy: str
    months_to_free: int
    total_interest_paid: Decimal
    total_amount_paid: Decimal
    steps: list[MonthlyStep]


def simulate_payoff(
    accounts: list[DebtAccount],
    monthly_budget: Decimal,
    strategy: str = "avalanche",
    max_months: int = 600,
) -> PayoffSchedule:
    """Simulate month-by-month debt elimination with payment rollover."""
    if strategy not in {"avalanche", "snowball"}:
        raise ValueError(f"Unsupported strategy: {strategy}")

    balances = {a.account_id: _round_money(a.balance) for a in accounts}
    by_id = {a.account_id: a for a in accounts}
    total_min = sum((a.minimum_payment for a in accounts), ZERO)
    if monthly_budget < total_min:
        raise ValueError("Monthly budget must cover combined minimum payments")

    steps: list[MonthlyStep] = []
    total_interest = ZERO
    total_paid = ZERO

    for month in range(1, max_months + 1):
        active = [aid for aid, bal in balances.items() if bal > ZERO]
        if not active:
            break

        interest_this_month = ZERO
        paid_this_month = ZERO
        principal_this_month = ZERO
        closed: list[str] = []

        # Accrue monthly interest respecting any active promotional APR.
        for aid in active:
            acct = by_id[aid]
            apr = (
                acct.promo_rate
                if acct.promo_rate is not None and month <= acct.promo_months
                else acct.annual_rate
            )
            accrued = _round_money(balances[aid] * apr / TWELVE)
            balances[aid] += accrued
            interest_this_month += accrued

        remaining_budget = _round_money(monthly_budget)

        # Pay minimums across every active account first.
        for aid in active:
            acct = by_id[aid]
            due = min(balances[aid], acct.minimum_payment, remaining_budget)
            due = _round_money(due)
            balances[aid] -= due
            remaining_budget -= due
            paid_this_month += due
            if balances[aid] == ZERO:
                closed.append(aid)

        # Direct leftover cash according to the selected ordering strategy.
        sort_key = (
            (lambda aid: (-by_id[aid].annual_rate, balances[aid], aid))
            if strategy == "avalanche"
            else (lambda aid: (balances[aid], -by_id[aid].annual_rate, aid))
        )
        for aid in sorted(active, key=sort_key):
            if remaining_budget <= ZERO:
                break
            if balances[aid] <= ZERO:
                continue
            extra = min(balances[aid], remaining_budget)
            extra = _round_money(extra)
            balances[aid] -= extra
            remaining_budget -= extra
            paid_this_month += extra
            if balances[aid] == ZERO and aid not in closed:
                closed.append(aid)

        principal_this_month = _round_money(paid_this_month - interest_this_month)
        total_interest += interest_this_month
        total_paid += paid_this_month
        remaining_total = sum(balances.values(), ZERO)

        steps.append(
            MonthlyStep(
                month=month,
                total_payment=_round_money(paid_this_month),
                total_interest=_round_money(interest_this_month),
                total_principal=principal_this_month,
                remaining_balance=_round_money(remaining_total),
                closed_accounts=closed,
            )
        )

    return PayoffSchedule(
        strategy=strategy,
        months_to_free=len(steps),
        total_interest_paid=_round_money(total_interest),
        total_amount_paid=_round_money(total_paid),
        steps=steps,
    )


class TestDebtPayoffFlow(unittest.TestCase):
    """Integration suite covering multi-account debt payoff invariants."""

    def setUp(self) -> None:
        self.accounts = [
            DebtAccount("cc_high", "Rewards Card", Decimal("6500.00"), Decimal("0.2499"), Decimal("195.00")),
            DebtAccount("auto", "Auto Loan", Decimal("14200.00"), Decimal("0.0649"), Decimal("320.00")),
            DebtAccount("store", "Store Card", Decimal("1200.00"), Decimal("0.1899"), Decimal("45.00")),
            DebtAccount("student", "Student Loan", Decimal("9800.00"), Decimal("0.0480"), Decimal("140.00")),
        ]
        self.budget = Decimal("1250.00")

    def test_avalanche_saves_interest_over_snowball(self) -> None:
        avalanche = simulate_payoff(self.accounts, self.budget, strategy="avalanche")
        snowball = simulate_payoff(self.accounts, self.budget, strategy="snowball")
        self.assertLessEqual(avalanche.total_interest_paid, snowball.total_interest_paid)
        self.assertEqual(avalanche.steps[-1].remaining_balance, ZERO)
        self.assertEqual(snowball.steps[-1].remaining_balance, ZERO)

    def test_principal_plus_interest_reconciles_to_total_paid(self) -> None:
        initial = sum((a.balance for a in self.accounts), ZERO)
        schedule = simulate_payoff(self.accounts, self.budget, strategy="avalanche")
        self.assertEqual(
            _round_money(initial + schedule.total_interest_paid),
            schedule.total_amount_paid,
        )

    def test_extra_payment_accelerates_payoff(self) -> None:
        baseline = simulate_payoff(self.accounts, Decimal("850.00"), strategy="avalanche")
        accelerated = simulate_payoff(self.accounts, Decimal("1450.00"), strategy="avalanche")
        self.assertLess(accelerated.months_to_free, baseline.months_to_free)
        self.assertLess(accelerated.total_interest_paid, baseline.total_interest_paid)

    def test_promotional_apr_window_reduces_interest(self) -> None:
        promo_accounts = [
            DebtAccount(
                "promo_cc",
                "Balance Transfer Card",
                Decimal("5000.00"),
                Decimal("0.2299"),
                Decimal("150.00"),
                promo_rate=Decimal("0.0000"),
                promo_months=6,
            )
        ]
        regular_accounts = [
            DebtAccount("reg_cc", "Regular Card", Decimal("5000.00"), Decimal("0.2299"), Decimal("150.00"))
        ]
        promo = simulate_payoff(promo_accounts, Decimal("500.00"))
        regular = simulate_payoff(regular_accounts, Decimal("500.00"))
        self.assertLess(promo.total_interest_paid, regular.total_interest_paid)

    def test_underfunded_budget_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            simulate_payoff(self.accounts, Decimal("500.00"))

    def test_unsupported_strategy_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            simulate_payoff(self.accounts, self.budget, strategy="random")


if __name__ == "__main__":
    unittest.main()
