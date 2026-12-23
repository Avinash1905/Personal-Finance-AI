"""Emergency fund runway, burn-rate, and liquidity-haircut calculator."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import math
from typing import Sequence

from .base import quantize_money


@dataclass(frozen=True)
class ExpenseItem:
    """Monthly recurring expense classified as essential or discretionary."""

    category: str
    monthly_amount: Decimal
    is_essential: bool = True

    def __post_init__(self) -> None:
        if self.monthly_amount < 0:
            raise ValueError(f"Expense amount for '{self.category}' must be non-negative")


@dataclass(frozen=True)
class ReserveAccount:
    """Asset account counted toward emergency liquidity with an optional haircut."""

    name: str
    balance: Decimal
    liquidity_factor: float = 1.0  # e.g. 1.0 HYSA/checking, 0.85 taxable brokerage
    annual_apy: float = 0.0

    def __post_init__(self) -> None:
        if self.balance < 0:
            raise ValueError(f"Balance for '{self.name}' must be non-negative")
        if not (0.0 <= self.liquidity_factor <= 1.0):
            raise ValueError("liquidity_factor must be within [0, 1]")


@dataclass(frozen=True)
class RunwayScenario:
    """Projected emergency runway under a specific monthly burn assumption."""

    name: str
    gross_monthly_burn: Decimal
    monthly_offset_income: Decimal
    net_monthly_burn: Decimal
    months_of_runway: float | None  # None indicates indefinite sustainability
    days_of_runway: int | None


@dataclass(frozen=True)
class TargetTierGap:
    """Gap and funding time to reach a target emergency-fund multiple."""

    target_months: int
    target_amount: Decimal
    shortfall: Decimal
    is_funded: bool
    months_to_fund: int | None


@dataclass(frozen=True)
class EmergencyFundReport:
    """Comprehensive emergency-fund liquidity and resilience report."""

    total_nominal_reserves: Decimal
    effective_liquid_reserves: Decimal
    essential_monthly_burn: Decimal
    discretionary_monthly_burn: Decimal
    total_monthly_burn: Decimal
    weighted_apy: float
    scenarios: tuple[RunwayScenario, ...]
    target_gaps: tuple[TargetTierGap, ...]
    health_rating: str  # "critical", "vulnerable", "adequate", "strong"


def _months_runway(reserves: Decimal, net_burn: Decimal) -> tuple[float | None, int | None]:
    if net_burn <= 0:
        return None, None
    months = float(reserves / net_burn)
    return round(months, 2), int(round(months * 30.4375))


def _months_to_target(
    present: float,
    target: float,
    monthly_contrib: float,
    annual_apy: float,
    max_months: int = 240,
) -> int | None:
    if present >= target:
        return 0
    r = (1.0 + annual_apy) ** (1.0 / 12.0) - 1.0 if annual_apy > 0 else 0.0
    if monthly_contrib <= 0 and r == 0.0:
        return None
    bal = present
    for m in range(1, max_months + 1):
        bal = bal * (1.0 + r) + monthly_contrib
        if bal >= target:
            return m
    return None


def _rate_health(essential_months: float | None) -> str:
    if essential_months is None or essential_months >= 6.0:
        return "strong"
    if essential_months >= 3.0:
        return "adequate"
    if essential_months >= 1.5:
        return "vulnerable"
    return "critical"


class EmergencyFundCalculator:
    """Assess liquid emergency reserves, burn rates, and stress-test runways."""

    def __init__(self, target_tiers: Sequence[int] = (3, 6, 9, 12)) -> None:
        self.target_tiers = tuple(sorted(set(t for t in target_tiers if t > 0)))

    def analyze(
        self,
        accounts: Sequence[ReserveAccount],
        expenses: Sequence[ExpenseItem],
        monthly_contribution: Decimal = Decimal("0.00"),
        monthly_unemployment_offset: Decimal = Decimal("0.00"),
        monthly_cobra_extra: Decimal = Decimal("0.00"),
        discretionary_cut_pct: float = 0.5,
    ) -> EmergencyFundReport:
        """Produce burn-rate scenarios and target-tier funding gaps."""
        nominal = quantize_money(sum((a.balance for a in accounts), Decimal("0.00")))
        effective = quantize_money(
            sum(
                (a.balance * Decimal(str(a.liquidity_factor)) for a in accounts),
                Decimal("0.00"),
            )
        )
        weighted_apy = (
            sum(float(a.balance) * a.liquidity_factor * a.annual_apy for a in accounts) / float(effective)
            if effective > 0
            else 0.0
        )

        essential = quantize_money(
            sum((e.monthly_amount for e in expenses if e.is_essential), Decimal("0.00"))
        )
        discretionary = quantize_money(
            sum((e.monthly_amount for e in expenses if not e.is_essential), Decimal("0.00"))
        )
        total_burn = quantize_money(essential + discretionary)

        # Scenario 1: full current lifestyle burn.
        base_m, base_d = _months_runway(effective, total_burn)
        baseline = RunwayScenario(
            name="baseline_full_burn",
            gross_monthly_burn=total_burn,
            monthly_offset_income=Decimal("0.00"),
            net_monthly_burn=total_burn,
            months_of_runway=base_m,
            days_of_runway=base_d,
        )

        # Scenario 2: trimmed lifestyle (essentials + partial discretionary).
        keep_factor = Decimal(str(max(0.0, min(1.0, 1.0 - discretionary_cut_pct))))
        trimmed_burn = quantize_money(essential + discretionary * keep_factor)
        trim_m, trim_d = _months_runway(effective, trimmed_burn)
        trimmed = RunwayScenario(
            name="lean_cut_discretionary",
            gross_monthly_burn=trimmed_burn,
            monthly_offset_income=Decimal("0.00"),
            net_monthly_burn=trimmed_burn,
            months_of_runway=trim_m,
            days_of_runway=trim_d,
        )

        # Scenario 3: austere essentials only.
        aus_m, aus_d = _months_runway(effective, essential)
        austere = RunwayScenario(
            name="austere_essentials_only",
            gross_monthly_burn=essential,
            monthly_offset_income=Decimal("0.00"),
            net_monthly_burn=essential,
            months_of_runway=aus_m,
            days_of_runway=aus_d,
        )

        # Scenario 4: job loss with COBRA healthcare cost and unemployment benefits.
        job_loss_gross = quantize_money(essential + max(Decimal("0.00"), monthly_cobra_extra))
        offset = quantize_money(max(Decimal("0.00"), monthly_unemployment_offset))
        job_loss_net = quantize_money(max(Decimal("0.00"), job_loss_gross - offset))
        jl_m, jl_d = _months_runway(effective, job_loss_net)
        job_loss = RunwayScenario(
            name="job_loss_with_offsets",
            gross_monthly_burn=job_loss_gross,
            monthly_offset_income=offset,
            net_monthly_burn=job_loss_net,
            months_of_runway=jl_m,
            days_of_runway=jl_d,
        )

        gaps: list[TargetTierGap] = []
        for months in self.target_tiers:
            target_amt = quantize_money(essential * Decimal(months))
            shortfall = quantize_money(max(Decimal("0.00"), target_amt - effective))
            eta = _months_to_target(
                float(effective),
                float(target_amt),
                float(max(Decimal("0.00"), monthly_contribution)),
                weighted_apy,
            )
            gaps.append(
                TargetTierGap(
                    target_months=months,
                    target_amount=target_amt,
                    shortfall=shortfall,
                    is_funded=shortfall == 0,
                    months_to_fund=eta,
                )
            )

        return EmergencyFundReport(
            total_nominal_reserves=nominal,
            effective_liquid_reserves=effective,
            essential_monthly_burn=essential,
            discretionary_monthly_burn=discretionary,
            total_monthly_burn=total_burn,
            weighted_apy=round(weighted_apy, 4),
            scenarios=(baseline, trimmed, austere, job_loss),
            target_gaps=tuple(gaps),
            health_rating=_rate_health(aus_m),
        )
