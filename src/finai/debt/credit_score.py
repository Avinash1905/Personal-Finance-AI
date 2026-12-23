"""Credit utilization calculator and transparent score-factor simulator."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Sequence

MIN_SCORE = 300
MAX_SCORE = 850
SCORE_SPAN = MAX_SCORE - MIN_SCORE

# Standard FICO-like factor weights summing to 1.0
FACTOR_WEIGHTS: dict[str, float] = {
    "payment_history": 0.35,
    "utilization": 0.30,
    "credit_age": 0.15,
    "credit_mix": 0.10,
    "new_credit": 0.10,
}


@dataclass(frozen=True)
class RevolvingAccount:
    """Single revolving credit line (credit card or HELOC)."""

    name: str
    balance: float
    credit_limit: float
    opened_months_ago: int = 24

    def __post_init__(self) -> None:
        if self.balance < 0:
            raise ValueError(f"balance cannot be negative for {self.name}")
        if self.credit_limit < 0:
            raise ValueError(f"credit_limit cannot be negative for {self.name}")
        if self.opened_months_ago < 0:
            raise ValueError(f"opened_months_ago cannot be negative for {self.name}")

    @property
    def utilization(self) -> float:
        """Per-card utilization ratio (returns 1.0 if balance > 0 on zero limit)."""
        if self.credit_limit <= 0:
            return 1.0 if self.balance > 0 else 0.0
        return self.balance / self.credit_limit


@dataclass(frozen=True)
class CreditProfile:
    """Inputs driving the estimated credit score simulation."""

    accounts: tuple[RevolvingAccount, ...]
    on_time_payment_rate: float = 0.99
    derogatory_marks: int = 0
    recent_inquiries_12m: int = 1
    account_types_count: int = 3
    oldest_account_months: int | None = None

    def __post_init__(self) -> None:
        if not 0.0 <= self.on_time_payment_rate <= 1.0:
            raise ValueError("on_time_payment_rate must be between 0 and 1")
        if self.derogatory_marks < 0:
            raise ValueError("derogatory_marks cannot be negative")
        if self.recent_inquiries_12m < 0:
            raise ValueError("recent_inquiries_12m cannot be negative")
        if self.account_types_count < 0:
            raise ValueError("account_types_count cannot be negative")


@dataclass(frozen=True)
class UtilizationBreakdown:
    """Aggregate and per-account revolving credit utilization metrics."""

    total_balance: float
    total_limit: float
    overall_utilization: float
    highest_card_utilization: float
    cards_over_30_pct: tuple[str, ...]
    cards_over_10_pct: tuple[str, ...]
    per_account: dict[str, float]


@dataclass(frozen=True)
class ScoreSimulation:
    """Result of evaluating a credit profile across all scoring factors."""

    estimated_score: int
    tier: str
    utilization: UtilizationBreakdown
    factor_scores: dict[str, float]
    factor_points: dict[str, float]
    recommendations: tuple[str, ...]


def analyze_utilization(accounts: Sequence[RevolvingAccount]) -> UtilizationBreakdown:
    """Compute overall and per-card utilization ratios and threshold breaches."""
    total_bal = sum(a.balance for a in accounts)
    total_lim = sum(a.credit_limit for a in accounts)
    if total_lim <= 0:
        overall = 1.0 if total_bal > 0 else 0.0
    else:
        overall = total_bal / total_lim

    per_acct = {a.name: round(a.utilization, 4) for a in accounts}
    highest = max((a.utilization for a in accounts), default=0.0)
    over_30 = tuple(a.name for a in accounts if a.utilization > 0.30)
    over_10 = tuple(a.name for a in accounts if a.utilization > 0.10)

    return UtilizationBreakdown(
        total_balance=round(total_bal, 2),
        total_limit=round(total_lim, 2),
        overall_utilization=round(overall, 4),
        highest_card_utilization=round(highest, 4),
        cards_over_30_pct=over_30,
        cards_over_10_pct=over_10,
        per_account=per_acct,
    )


def _score_tier(score: int) -> str:
    if score >= 800:
        return "Exceptional"
    if score >= 740:
        return "Very Good"
    if score >= 670:
        return "Good"
    if score >= 580:
        return "Fair"
    return "Poor"


def _utilization_factor(overall: float, highest: float) -> float:
    """Piecewise-smooth utilization quality in [0, 1] blending overall and peak card."""
    blended = 0.75 * min(overall, 1.2) + 0.25 * min(highest, 1.2)
    if blended <= 0.01:
        return 0.98
    if blended <= 0.10:
        return 1.0 - 0.5 * (blended - 0.01)
    if blended <= 0.30:
        return 0.955 - 1.05 * (blended - 0.10)
    if blended <= 0.50:
        return 0.745 - 1.35 * (blended - 0.30)
    if blended <= 0.75:
        return 0.475 - 1.10 * (blended - 0.50)
    return max(0.05, 0.20 - 0.35 * (blended - 0.75))


def _payment_history_factor(on_time_rate: float, derogatory_marks: int) -> float:
    base = max(0.0, (on_time_rate - 0.80) / 0.20)
    penalty = min(0.65, derogatory_marks * 0.18)
    return max(0.0, min(1.0, base * (1.0 - penalty)))


def _credit_age_factor(accounts: Sequence[RevolvingAccount], oldest_override: int | None) -> float:
    if not accounts and oldest_override is None:
        return 0.35
    avg_months = sum(a.opened_months_ago for a in accounts) / len(accounts) if accounts else 0.0
    oldest = oldest_override if oldest_override is not None else max(
        (a.opened_months_ago for a in accounts),
        default=0,
    )
    avg_score = min(1.0, avg_months / 108.0)
    oldest_score = min(1.0, oldest / 180.0)
    return 0.65 * avg_score + 0.35 * oldest_score


def _credit_mix_factor(account_types_count: int) -> float:
    if account_types_count <= 0:
        return 0.0
    if account_types_count == 1:
        return 0.45
    if account_types_count == 2:
        return 0.70
    if account_types_count == 3:
        return 0.90
    return 1.0


def _new_credit_factor(inquiries_12m: int) -> float:
    if inquiries_12m == 0:
        return 1.0
    if inquiries_12m == 1:
        return 0.90
    if inquiries_12m == 2:
        return 0.78
    if inquiries_12m <= 4:
        return max(0.45, 0.78 - 0.12 * (inquiries_12m - 2))
    return max(0.15, 0.45 - 0.06 * (inquiries_12m - 4))


def simulate_credit_score(profile: CreditProfile) -> ScoreSimulation:
    """Estimate credit score, factor breakdown, and prioritized improvement actions."""
    util = analyze_utilization(profile.accounts)
    factors = {
        "payment_history": round(_payment_history_factor(profile.on_time_payment_rate, profile.derogatory_marks), 4),
        "utilization": round(_utilization_factor(util.overall_utilization, util.highest_card_utilization), 4),
        "credit_age": round(_credit_age_factor(profile.accounts, profile.oldest_account_months), 4),
        "credit_mix": round(_credit_mix_factor(profile.account_types_count), 4),
        "new_credit": round(_new_credit_factor(profile.recent_inquiries_12m), 4),
    }

    factor_points = {
        name: round(factors[name] * weight * SCORE_SPAN, 1)
        for name, weight in FACTOR_WEIGHTS.items()
    }
    raw_score = MIN_SCORE + sum(factor_points.values())
    estimated = max(MIN_SCORE, min(MAX_SCORE, round(raw_score)))

    recs: list[str] = []
    if util.overall_utilization > 0.30:
        paydown = paydown_needed_for_target(profile.accounts, 0.30)
        recs.append(f"Pay down ${paydown:,.2f} to bring overall utilization below 30%.")
    elif util.overall_utilization > 0.10:
        paydown = paydown_needed_for_target(profile.accounts, 0.10)
        recs.append(f"Pay down ${paydown:,.2f} to reach optimal under-10% utilization.")
    if util.cards_over_30_pct:
        recs.append(f"Reduce high balance cards over 30%: {', '.join(util.cards_over_30_pct)}.")
    if profile.recent_inquiries_12m >= 3:
        recs.append("Pause new credit applications for 6-12 months to recover inquiry points.")
    if profile.derogatory_marks > 0:
        recs.append("Audit credit reports for inaccurate derogatory marks and maintain 100% on-time payments.")
    if profile.account_types_count < 2:
        recs.append("Consider diversifying credit mix gradually as borrowing needs arise.")

    return ScoreSimulation(
        estimated_score=estimated,
        tier=_score_tier(estimated),
        utilization=util,
        factor_scores=factors,
        factor_points=factor_points,
        recommendations=tuple(recs),
    )


def paydown_needed_for_target(accounts: Sequence[RevolvingAccount], target_utilization: float) -> float:
    """Return total balance reduction required to reach ``target_utilization``."""
    if not 0.0 <= target_utilization <= 1.0:
        raise ValueError("target_utilization must be between 0 and 1")
    total_bal = sum(a.balance for a in accounts)
    total_lim = sum(a.credit_limit for a in accounts)
    return round(max(0.0, total_bal - total_lim * target_utilization), 2)


def simulate_actions(
    profile: CreditProfile,
    paydown_amount: float = 0.0,
    limit_increase: float = 0.0,
    extra_inquiries: int = 0,
) -> dict[str, int | ScoreSimulation]:
    """Model the score delta of paying down balances, raising limits, or adding inquiries.

    Paydowns are applied greedily to the highest-utilization cards first.
    """
    if paydown_amount < 0 or limit_increase < 0:
        raise ValueError("paydown_amount and limit_increase cannot be negative")

    baseline = simulate_credit_score(profile)
    updated_accounts = list(profile.accounts)

    remaining_paydown = paydown_amount
    if remaining_paydown > 0 and updated_accounts:
        order = sorted(range(len(updated_accounts)), key=lambda i: updated_accounts[i].utilization, reverse=True)
        for idx in order:
            if remaining_paydown <= 0:
                break
            acct = updated_accounts[idx]
            reduction = min(acct.balance, remaining_paydown)
            updated_accounts[idx] = replace(acct, balance=acct.balance - reduction)
            remaining_paydown -= reduction

    if limit_increase > 0 and updated_accounts:
        highest_idx = max(range(len(updated_accounts)), key=lambda i: updated_accounts[i].credit_limit)
        acct = updated_accounts[highest_idx]
        updated_accounts[highest_idx] = replace(acct, credit_limit=acct.credit_limit + limit_increase)

    updated_profile = replace(
        profile,
        accounts=tuple(updated_accounts),
        recent_inquiries_12m=max(0, profile.recent_inquiries_12m + extra_inquiries),
    )
    projected = simulate_credit_score(updated_profile)

    return {
        "baseline_score": baseline.estimated_score,
        "projected_score": projected.estimated_score,
        "score_delta": projected.estimated_score - baseline.estimated_score,
        "baseline": baseline,
        "projected": projected,
    }
