"""Safe Withdrawal Rate (SWR) and Guyton-Klinger dynamic guardrails planner."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Sequence


class WithdrawalAction(str, Enum):
    """Guardrail action applied to a retirement year's spending."""

    INITIAL = "initial"
    INFLATION_ADJUSTED = "inflation_adjusted"
    INFLATION_SKIPPED = "inflation_skipped"
    CAPITAL_PRESERVATION_CUT = "capital_preservation_cut"
    PROSPERITY_RAISE = "prosperity_raise"
    FLOOR_PROTECTED = "floor_protected"
    DEPLETED = "depleted"


@dataclass(frozen=True)
class GuardrailsConfig:
    """Configuration for Guyton-Klinger dynamic withdrawal guardrails."""

    initial_portfolio: float
    initial_swr: float = 0.045
    upper_guardrail_ratio: float = 1.20  # cut if current_rate > initial_swr * 1.20
    lower_guardrail_ratio: float = 0.80  # raise if current_rate < initial_swr * 0.80
    adjustment_pct: float = 0.10
    spending_floor: float | None = None
    spending_ceiling: float | None = None
    years_remaining_freeze: int = 15

    def __post_init__(self) -> None:
        if self.initial_portfolio <= 0:
            raise ValueError("Initial portfolio must be positive.")
        if not (0 < self.initial_swr < 0.2):
            raise ValueError("Initial SWR must be between 0 and 0.2.")
        if self.upper_guardrail_ratio <= 1.0 or not (0 < self.lower_guardrail_ratio < 1.0):
            raise ValueError("Upper guardrail must exceed 1.0 and lower must be between 0 and 1.0.")


@dataclass(frozen=True)
class YearlyWithdrawalStep:
    """Output row describing one year of dynamic retirement withdrawals."""

    year: int
    starting_portfolio: float
    market_return: float
    inflation_rate: float
    withdrawal: float
    effective_rate: float
    action: WithdrawalAction
    ending_portfolio: float


@dataclass(frozen=True)
class WithdrawalPlanSummary:
    """Aggregate metrics for a dynamic withdrawal simulation."""

    initial_withdrawal: float
    ending_portfolio: float
    total_withdrawn: float
    average_withdrawal: float
    min_withdrawal: float
    max_withdrawal: float
    cuts_triggered: int
    raises_triggered: int
    depleted: bool
    schedule: tuple[YearlyWithdrawalStep, ...]


def step_guyton_klinger(
    *,
    config: GuardrailsConfig,
    previous_withdrawal: float,
    current_portfolio: float,
    previous_return: float,
    inflation_rate: float,
    years_remaining: int,
) -> tuple[float, WithdrawalAction]:
    """Compute the next year's withdrawal and guardrail decision."""
    if current_portfolio <= 0.0:
        return 0.0, WithdrawalAction.DEPLETED

    # Step 1: Portfolio Management Rule — skip inflation if prior year return < 0
    # and current withdrawal rate already exceeds initial SWR.
    prior_rate = previous_withdrawal / current_portfolio
    if previous_return < 0.0 and prior_rate > config.initial_swr:
        candidate = previous_withdrawal
        action = WithdrawalAction.INFLATION_SKIPPED
    else:
        candidate = previous_withdrawal * (1.0 + inflation_rate)
        action = WithdrawalAction.INFLATION_ADJUSTED

    current_rate = candidate / current_portfolio
    upper_trigger = config.initial_swr * config.upper_guardrail_ratio
    lower_trigger = config.initial_swr * config.lower_guardrail_ratio

    # Step 2: Capital Preservation Rule (skipped inside final legacy window)
    if current_rate > upper_trigger and years_remaining > config.years_remaining_freeze:
        candidate *= 1.0 - config.adjustment_pct
        action = WithdrawalAction.CAPITAL_PRESERVATION_CUT
    # Step 3: Prosperity Rule
    elif current_rate < lower_trigger:
        candidate *= 1.0 + config.adjustment_pct
        action = WithdrawalAction.PROSPERITY_RAISE

    # Optional hard floor / ceiling bounds
    if config.spending_floor is not None and candidate < config.spending_floor:
        candidate = config.spending_floor
        action = WithdrawalAction.FLOOR_PROTECTED
    if config.spending_ceiling is not None and candidate > config.spending_ceiling:
        candidate = config.spending_ceiling

    if candidate >= current_portfolio:
        return current_portfolio, WithdrawalAction.DEPLETED
    return round(candidate, 2), action


def simulate_guardrails(
    config: GuardrailsConfig,
    annual_returns: Sequence[float],
    annual_inflation: Sequence[float] | float = 0.025,
) -> WithdrawalPlanSummary:
    """Run a multi-year Guyton-Klinger withdrawal schedule across a return sequence."""
    horizon = len(annual_returns)
    if horizon == 0:
        raise ValueError("Provide at least one annual return.")

    if isinstance(annual_inflation, (int, float)):
        inflations = [float(annual_inflation)] * horizon
    else:
        if len(annual_inflation) != horizon:
            raise ValueError("Inflation sequence length must match annual_returns.")
        inflations = [float(x) for x in annual_inflation]

    portfolio = float(config.initial_portfolio)
    initial_w = round(portfolio * config.initial_swr, 2)
    prev_w = initial_w
    prev_ret = 0.0

    steps: list[YearlyWithdrawalStep] = []
    cuts = 0
    raises = 0
    depleted = False

    for idx, ret in enumerate(annual_returns):
        year = idx + 1
        infl = inflations[idx]
        years_rem = horizon - idx

        if portfolio <= 0.0:
            depleted = True
            steps.append(
                YearlyWithdrawalStep(
                    year=year,
                    starting_portfolio=0.0,
                    market_return=ret,
                    inflation_rate=infl,
                    withdrawal=0.0,
                    effective_rate=0.0,
                    action=WithdrawalAction.DEPLETED,
                    ending_portfolio=0.0,
                )
            )
            continue

        if year == 1:
            withdrawal = min(initial_w, portfolio)
            action = WithdrawalAction.INITIAL
        else:
            withdrawal, action = step_guyton_klinger(
                config=config,
                previous_withdrawal=prev_w,
                current_portfolio=portfolio,
                previous_return=prev_ret,
                inflation_rate=infl,
                years_remaining=years_rem,
            )

        if action == WithdrawalAction.CAPITAL_PRESERVATION_CUT:
            cuts += 1
        elif action == WithdrawalAction.PROSPERITY_RAISE:
            raises += 1

        eff_rate = withdrawal / portfolio if portfolio > 0 else 0.0
        post_withdrawal = max(0.0, portfolio - withdrawal)
        ending = max(0.0, post_withdrawal * (1.0 + ret))
        if ending <= 0.0 or action == WithdrawalAction.DEPLETED:
            depleted = True

        steps.append(
            YearlyWithdrawalStep(
                year=year,
                starting_portfolio=round(portfolio, 2),
                market_return=round(ret, 4),
                inflation_rate=round(infl, 4),
                withdrawal=round(withdrawal, 2),
                effective_rate=round(eff_rate, 4),
                action=action,
                ending_portfolio=round(ending, 2),
            )
        )
        prev_w = withdrawal
        prev_ret = ret
        portfolio = ending

    withdrawals = [s.withdrawal for s in steps]
    return WithdrawalPlanSummary(
        initial_withdrawal=initial_w,
        ending_portfolio=round(portfolio, 2),
        total_withdrawn=round(sum(withdrawals), 2),
        average_withdrawal=round(sum(withdrawals) / len(withdrawals), 2),
        min_withdrawal=round(min(withdrawals), 2),
        max_withdrawal=round(max(withdrawals), 2),
        cuts_triggered=cuts,
        raises_triggered=raises,
        depleted=depleted,
        schedule=tuple(steps),
    )


def constant_dollar_schedule(
    initial_portfolio: float,
    swr: float,
    annual_returns: Sequence[float],
    inflation_rate: float = 0.025,
) -> list[YearlyWithdrawalStep]:
    """Classic Trinity-study baseline: fixed real withdrawal indexed to inflation."""
    portfolio = float(initial_portfolio)
    withdrawal = round(portfolio * swr, 2)
    out: list[YearlyWithdrawalStep] = []
    for idx, ret in enumerate(annual_returns, start=1):
        if idx > 1:
            withdrawal = round(withdrawal * (1.0 + inflation_rate), 2)
        if portfolio <= 0.0:
            out.append(YearlyWithdrawalStep(idx, 0.0, ret, inflation_rate, 0.0, 0.0, WithdrawalAction.DEPLETED, 0.0))
            continue
        actual_w = min(withdrawal, portfolio)
        action = WithdrawalAction.INITIAL if idx == 1 else WithdrawalAction.INFLATION_ADJUSTED
        if actual_w >= portfolio:
            action = WithdrawalAction.DEPLETED
        end = max(0.0, (portfolio - actual_w) * (1.0 + ret))
        out.append(
            YearlyWithdrawalStep(
                year=idx,
                starting_portfolio=round(portfolio, 2),
                market_return=round(ret, 4),
                inflation_rate=inflation_rate,
                withdrawal=round(actual_w, 2),
                effective_rate=round(actual_w / portfolio, 4),
                action=action,
                ending_portfolio=round(end, 2),
            )
        )
        portfolio = end
    return out
