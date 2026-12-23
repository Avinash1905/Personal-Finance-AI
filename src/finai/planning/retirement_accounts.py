"""US retirement account (401k, IRA, Roth, HSA) contribution waterfall optimizer."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0")
CENT = Decimal("0.01")


def _money(value: Decimal | int | float | str) -> Decimal:
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return dec.quantize(CENT, rounding=ROUND_HALF_UP)


# 2025 IRS annual contribution limits
LIMIT_401K_BASE = Decimal("23500")
LIMIT_401K_CATCHUP_50 = Decimal("7500")
LIMIT_401K_SUPER_CATCHUP_60_63 = Decimal("11250")
LIMIT_IRA_BASE = Decimal("7000")
LIMIT_IRA_CATCHUP_50 = Decimal("1000")
LIMIT_HSA_SELF = Decimal("4300")
LIMIT_HSA_FAMILY = Decimal("8550")
LIMIT_HSA_CATCHUP_55 = Decimal("1000")


@dataclass(frozen=True)
class ContributionLimits:
    """Personalized IRS annual contribution limits based on age and plan coverage."""

    k401_limit: Decimal
    ira_limit: Decimal
    hsa_limit: Decimal
    roth_ira_eligible_limit: Decimal


@dataclass(frozen=True)
class ContributionStep:
    """One prioritized step in the annual retirement contribution waterfall."""

    account: str
    tax_treatment: str
    recommended_amount: Decimal
    employer_match_captured: Decimal
    annual_limit: Decimal | None
    per_paycheck_amount: Decimal
    rationale: str


@dataclass(frozen=True)
class RetirementOptimizationPlan:
    """Complete annual allocation across tax-advantaged and taxable accounts."""

    limits: ContributionLimits
    steps: tuple[ContributionStep, ...]
    total_employee_contributed: Decimal
    total_employer_match: Decimal
    estimated_tax_saved_now: Decimal
    overflow_taxable: Decimal
    preferred_401k_type: str
    preferred_ira_type: str


def compute_roth_ira_limit(
    base_limit: Decimal,
    magi: Decimal,
    *,
    filing_status: str = "single",
) -> Decimal:
    """Calculate Roth IRA direct contribution limit after MAGI phase-out."""
    status = filing_status.lower()
    if status == "married_joint":
        start, end = Decimal("236000"), Decimal("246000")
    elif status == "married_separate":
        start, end = Decimal("0"), Decimal("10000")
    else:
        start, end = Decimal("150000"), Decimal("165000")

    if magi <= start:
        return base_limit
    if magi >= end:
        return ZERO
    ratio = (end - magi) / (end - start)
    # IRS rounds partial Roth limit up to nearest $10 (minimum $200 if positive).
    raw = base_limit * ratio
    rounded = (raw / Decimal("10")).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * Decimal("10")
    return max(Decimal("200"), rounded)


def compute_limits(
    age: int,
    magi: Decimal | int | float,
    *,
    filing_status: str = "single",
    has_hdhp: bool = True,
    family_hdhp: bool = False,
) -> ContributionLimits:
    """Determine 2025 annual IRS contribution ceilings for a saver."""
    if age < 0 or age > 120:
        raise ValueError("Age must be between 0 and 120.")

    if 60 <= age <= 63:
        k401 = LIMIT_401K_BASE + LIMIT_401K_SUPER_CATCHUP_60_63
    elif age >= 50:
        k401 = LIMIT_401K_BASE + LIMIT_401K_CATCHUP_50
    else:
        k401 = LIMIT_401K_BASE

    ira = LIMIT_IRA_BASE + (LIMIT_IRA_CATCHUP_50 if age >= 50 else ZERO)
    if has_hdhp:
        hsa = (LIMIT_HSA_FAMILY if family_hdhp else LIMIT_HSA_SELF) + (LIMIT_HSA_CATCHUP_55 if age >= 55 else ZERO)
    else:
        hsa = ZERO

    roth_limit = compute_roth_ira_limit(ira, _money(magi), filing_status=filing_status)
    return ContributionLimits(
        k401_limit=k401,
        ira_limit=ira,
        hsa_limit=hsa,
        roth_ira_eligible_limit=roth_limit,
    )


def optimize_retirement_contributions(
    annual_salary: Decimal | int | float,
    annual_savings_budget: Decimal | int | float,
    *,
    age: int = 32,
    filing_status: str = "single",
    current_marginal_rate: Decimal | float = Decimal("0.22"),
    expected_retirement_rate: Decimal | float = Decimal("0.15"),
    has_401k: bool = True,
    employer_match_pct: Decimal | float = Decimal("0.50"),
    employer_match_cap_pct_of_salary: Decimal | float = Decimal("0.06"),
    has_hdhp: bool = True,
    family_hdhp: bool = False,
    paychecks_per_year: int = 26,
    already_contributed_401k: Decimal | int | float = 0,
    already_contributed_ira: Decimal | int | float = 0,
    already_contributed_hsa: Decimal | int | float = 0,
) -> RetirementOptimizationPlan:
    """Allocate a saver's budget following the standard tax-efficiency waterfall:
    1. 401(k) up to full employer match
    2. HSA max (triple tax-advantaged)
    3. IRA max (Roth if eligible and expected rate >= current rate, else Traditional/Backdoor)
    4. Remaining 401(k) up to IRS cap
    5. Taxable brokerage overflow
    """
    salary = max(ZERO, _money(annual_salary))
    remaining_budget = max(ZERO, _money(annual_savings_budget))
    cur_rate = Decimal(str(current_marginal_rate))
    ret_rate = Decimal(str(expected_retirement_rate))
    paychecks = max(1, paychecks_per_year)

    limits = compute_limits(age, salary, filing_status=filing_status, has_hdhp=has_hdhp, family_hdhp=family_hdhp)

    # Bracket arbitrage heuristic: prefer Roth when retirement rate >= current rate (or close at <= 12%).
    prefer_roth = ret_rate >= cur_rate or cur_rate <= Decimal("0.12")
    pref_401k = "Roth 401(k)" if prefer_roth else "Traditional 401(k)"
    pref_ira = "Roth IRA" if (limits.roth_ira_eligible_limit > ZERO or prefer_roth) else "Traditional IRA"

    rem_401k = max(ZERO, limits.k401_limit - _money(already_contributed_401k)) if has_401k else ZERO
    rem_ira = max(ZERO, limits.ira_limit - _money(already_contributed_ira))
    rem_hsa = max(ZERO, limits.hsa_limit - _money(already_contributed_hsa))

    steps: list[ContributionStep] = []
    total_match = ZERO
    tax_saved_now = ZERO
    total_emp = ZERO

    # Step 1: Employer 401(k) match
    if has_401k and rem_401k > ZERO and Decimal(str(employer_match_cap_pct_of_salary)) > ZERO:
        match_target = min(rem_401k, _money(salary * Decimal(str(employer_match_cap_pct_of_salary))))
        contrib = min(remaining_budget, match_target)
        match_captured = _money(contrib * Decimal(str(employer_match_pct)))
        remaining_budget -= contrib
        rem_401k -= contrib
        total_emp += contrib
        total_match += match_captured
        if not prefer_roth:
            tax_saved_now += contrib * cur_rate
        steps.append(
            ContributionStep(
                account=f"{pref_401k} (Match Tier)",
                tax_treatment="pre-tax" if not prefer_roth else "roth",
                recommended_amount=_money(contrib),
                employer_match_captured=match_captured,
                annual_limit=limits.k401_limit,
                per_paycheck_amount=_money(contrib / paychecks),
                rationale="Capture 100% of employer matching dollars (guaranteed immediate return).",
            )
        )

    # Step 2: HSA
    if rem_hsa > ZERO and remaining_budget > ZERO:
        contrib = min(remaining_budget, rem_hsa)
        remaining_budget -= contrib
        rem_hsa -= contrib
        total_emp += contrib
        tax_saved_now += contrib * cur_rate
        steps.append(
            ContributionStep(
                account="HSA",
                tax_treatment="triple-tax-advantaged",
                recommended_amount=_money(contrib),
                employer_match_captured=ZERO,
                annual_limit=limits.hsa_limit,
                per_paycheck_amount=_money(contrib / paychecks),
                rationale="Pre-tax in, tax-free growth, tax-free qualified medical withdrawals.",
            )
        )

    # Step 3: IRA
    if rem_ira > ZERO and remaining_budget > ZERO:
        contrib = min(remaining_budget, rem_ira)
        remaining_budget -= contrib
        rem_ira -= contrib
        total_emp += contrib
        if pref_ira == "Traditional IRA":
            tax_saved_now += contrib * cur_rate
        rationale = (
            "Direct Roth IRA contribution for tax-free compounding."
            if limits.roth_ira_eligible_limit >= contrib
            else "Above MAGI phase-out: fund Traditional IRA (consider backdoor Roth if no pre-tax IRA balance)."
        )
        steps.append(
            ContributionStep(
                account=pref_ira,
                tax_treatment="roth" if "Roth" in pref_ira else "pre-tax",
                recommended_amount=_money(contrib),
                employer_match_captured=ZERO,
                annual_limit=limits.ira_limit,
                per_paycheck_amount=_money(contrib / paychecks),
                rationale=rationale,
            )
        )

    # Step 4: Fill remaining 401(k)
    if has_401k and rem_401k > ZERO and remaining_budget > ZERO:
        contrib = min(remaining_budget, rem_401k)
        remaining_budget -= contrib
        rem_401k -= contrib
        total_emp += contrib
        if not prefer_roth:
            tax_saved_now += contrib * cur_rate
        steps.append(
            ContributionStep(
                account=f"{pref_401k} (Maximization)",
                tax_treatment="pre-tax" if not prefer_roth else "roth",
                recommended_amount=_money(contrib),
                employer_match_captured=ZERO,
                annual_limit=limits.k401_limit,
                per_paycheck_amount=_money(contrib / paychecks),
                rationale="Max out remaining IRS 401(k) elective deferral space.",
            )
        )

    # Step 5: Taxable brokerage overflow
    overflow = _money(remaining_budget)
    if overflow > ZERO:
        steps.append(
            ContributionStep(
                account="Taxable Brokerage",
                tax_treatment="taxable",
                recommended_amount=overflow,
                employer_match_captured=ZERO,
                annual_limit=None,
                per_paycheck_amount=_money(overflow / paychecks),
                rationale="Invest surplus in low-turnover broad index ETFs after exhausting tax-advantaged limits.",
            )
        )

    return RetirementOptimizationPlan(
        limits=limits,
        steps=tuple(steps),
        total_employee_contributed=_money(total_emp),
        total_employer_match=_money(total_match),
        estimated_tax_saved_now=_money(tax_saved_now),
        overflow_taxable=overflow,
        preferred_401k_type=pref_401k,
        preferred_ira_type=pref_ira,
    )
