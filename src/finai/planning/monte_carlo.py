"""Seeded Monte Carlo retirement accumulation and drawdown simulator."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass


@dataclass(frozen=True)
class MonteCarloConfig:
    """Parameters governing a seeded Monte Carlo retirement simulation."""

    initial_portfolio: float
    years_to_retirement: int
    years_in_retirement: int
    annual_contribution: float
    annual_withdrawal: float
    expected_return: float = 0.075
    return_volatility: float = 0.14
    inflation_rate: float = 0.025
    annual_fee_drag: float = 0.001
    num_trials: int = 1000
    seed: int = 42
    use_real_dollars: bool = True

    def __post_init__(self) -> None:
        if self.initial_portfolio < 0:
            raise ValueError("Initial portfolio cannot be negative.")
        if self.years_to_retirement < 0 or self.years_in_retirement <= 0:
            raise ValueError("Invalid simulation horizon.")
        if self.return_volatility < 0:
            raise ValueError("Return volatility cannot be negative.")
        if self.num_trials < 10:
            raise ValueError("Run at least 10 Monte Carlo trials.")


@dataclass(frozen=True)
class YearlyPercentileBand:
    """Cross-trial portfolio value percentiles for a single simulation year."""

    year: int
    phase: str
    p10: float
    p25: float
    p50: float
    p75: float
    p90: float
    survival_rate: float


@dataclass(frozen=True)
class MonteCarloResult:
    """Summary outputs from a seeded Monte Carlo simulation."""

    seed: int
    num_trials: int
    total_years: int
    success_rate: float
    median_terminal_balance: float
    p10_terminal_balance: float
    p90_terminal_balance: float
    median_retirement_start_balance: float
    earliest_depletion_year: int | None
    median_depletion_year_among_failures: float | None
    bands: tuple[YearlyPercentileBand, ...]


def _percentile(sorted_values: list[float], pct: float) -> float:
    """Linearly interpolated percentile on a pre-sorted non-empty list."""
    n = len(sorted_values)
    if n == 1:
        return sorted_values[0]
    pos = (pct / 100.0) * (n - 1)
    lo = int(math.floor(pos))
    hi = min(n - 1, lo + 1)
    frac = pos - lo
    return sorted_values[lo] + frac * (sorted_values[hi] - sorted_values[lo])


def _sample_annual_return(rng: random.Random, mean: float, vol: float) -> float:
    """Sample a log-normal annual return preserving target mean and volatility."""
    if vol == 0.0:
        return mean
    gross = 1.0 + mean
    if gross <= 0.0:
        return -0.99
    variance_term = math.log(1.0 + (vol * vol) / (gross * gross))
    mu = math.log(gross) - 0.5 * variance_term
    sigma = math.sqrt(variance_term)
    return math.exp(rng.gauss(mu, sigma)) - 1.0


def run_monte_carlo(config: MonteCarloConfig) -> MonteCarloResult:
    """Execute ``config.num_trials`` seeded retirement paths and summarize quantiles."""
    rng = random.Random(config.seed)
    total_years = config.years_to_retirement + config.years_in_retirement
    effective_mean = (
        (1.0 + config.expected_return) / (1.0 + config.inflation_rate) - 1.0
        if config.use_real_dollars
        else config.expected_return
    ) - config.annual_fee_drag

    # Store per-year balances across trials for percentile extraction.
    yearly_balances: list[list[float]] = [[] for _ in range(total_years)]
    retirement_start_balances: list[float] = []
    terminal_balances: list[float] = []
    failure_years: list[int] = []
    successes = 0

    for _ in range(config.num_trials):
        balance = config.initial_portfolio
        depleted_year: int | None = None
        inflation_factor = 1.0

        for yr in range(1, total_years + 1):
            is_ret = yr > config.years_to_retirement
            if not config.use_real_dollars and yr > 1:
                inflation_factor *= 1.0 + config.inflation_rate

            ann_ret = _sample_annual_return(rng, effective_mean, config.return_volatility)
            if not is_ret:
                balance = max(0.0, balance * (1.0 + ann_ret) + config.annual_contribution * inflation_factor)
                if yr == config.years_to_retirement:
                    retirement_start_balances.append(balance)
            else:
                if config.years_to_retirement == 0 and yr == 1:
                    retirement_start_balances.append(balance)
                withdrawal = config.annual_withdrawal * inflation_factor
                # Withdraw mid-year approximation via end-of-year cashflow after return
                if balance <= 0.0:
                    balance = 0.0
                else:
                    balance = balance * (1.0 + ann_ret) - withdrawal
                    if balance <= 0.0:
                        balance = 0.0
                        if depleted_year is None:
                            depleted_year = yr

            yearly_balances[yr - 1].append(balance)

        terminal_balances.append(balance)
        if depleted_year is None and balance > 0.0:
            successes += 1
        elif depleted_year is not None:
            failure_years.append(depleted_year)

    bands: list[YearlyPercentileBand] = []
    for idx, values in enumerate(yearly_balances):
        year = idx + 1
        sorted_vals = sorted(values)
        alive = sum(1 for v in sorted_vals if v > 0.0)
        bands.append(
            YearlyPercentileBand(
                year=year,
                phase="accumulation" if year <= config.years_to_retirement else "retirement",
                p10=round(_percentile(sorted_vals, 10), 2),
                p25=round(_percentile(sorted_vals, 25), 2),
                p50=round(_percentile(sorted_vals, 50), 2),
                p75=round(_percentile(sorted_vals, 75), 2),
                p90=round(_percentile(sorted_vals, 90), 2),
                survival_rate=round(alive / config.num_trials, 4),
            )
        )

    term_sorted = sorted(terminal_balances)
    ret_start_sorted = sorted(retirement_start_balances) if retirement_start_balances else [config.initial_portfolio]
    fail_sorted = sorted(failure_years)

    return MonteCarloResult(
        seed=config.seed,
        num_trials=config.num_trials,
        total_years=total_years,
        success_rate=round(successes / config.num_trials, 4),
        median_terminal_balance=round(_percentile(term_sorted, 50), 2),
        p10_terminal_balance=round(_percentile(term_sorted, 10), 2),
        p90_terminal_balance=round(_percentile(term_sorted, 90), 2),
        median_retirement_start_balance=round(_percentile(ret_start_sorted, 50), 2),
        earliest_depletion_year=fail_sorted[0] if fail_sorted else None,
        median_depletion_year_among_failures=(
            round(_percentile([float(y) for y in fail_sorted], 50), 1) if fail_sorted else None
        ),
        bands=tuple(bands),
    )


def solve_safe_withdrawal_for_target(
    config: MonteCarloConfig,
    *,
    target_success_rate: float = 0.90,
    iterations: int = 16,
) -> float:
    """Binary-search the maximum annual withdrawal achieving ``target_success_rate``."""
    low = 0.0
    high = max(config.annual_withdrawal * 3.0, config.initial_portfolio * 0.15)
    best = 0.0
    for _ in range(iterations):
        mid = 0.5 * (low + high)
        trial_cfg = MonteCarloConfig(
            initial_portfolio=config.initial_portfolio,
            years_to_retirement=config.years_to_retirement,
            years_in_retirement=config.years_in_retirement,
            annual_contribution=config.annual_contribution,
            annual_withdrawal=mid,
            expected_return=config.expected_return,
            return_volatility=config.return_volatility,
            inflation_rate=config.inflation_rate,
            annual_fee_drag=config.annual_fee_drag,
            num_trials=config.num_trials,
            seed=config.seed,
            use_real_dollars=config.use_real_dollars,
        )
        res = run_monte_carlo(trial_cfg)
        if res.success_rate >= target_success_rate:
            best = mid
            low = mid
        else:
            high = mid
    return round(best, 2)
