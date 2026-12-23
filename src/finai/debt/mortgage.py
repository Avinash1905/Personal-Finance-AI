"""Mortgage PITI breakdown, PMI drop-off tracking, and rent-vs-buy comparison."""

from __future__ import annotations

from dataclasses import dataclass

from finai.debt.amortization import calculate_monthly_payment, generate_fixed_schedule


@dataclass(frozen=True)
class MortgageTerms:
    """Core parameters for a residential mortgage."""

    home_price: float
    down_payment: float
    annual_rate: float
    term_years: int = 30
    annual_property_tax_rate: float = 0.012
    annual_homeowners_insurance: float = 1500.0
    monthly_hoa: float = 0.0
    annual_pmi_rate: float = 0.008
    pmi_cancellation_ltv: float = 0.78

    def __post_init__(self) -> None:
        if self.home_price <= 0:
            raise ValueError("home_price must be positive")
        if not 0 <= self.down_payment <= self.home_price:
            raise ValueError("down_payment must be between 0 and home_price")
        if self.annual_rate < 0:
            raise ValueError("annual_rate cannot be negative")
        if self.term_years <= 0:
            raise ValueError("term_years must be positive")
        if not 0 < self.pmi_cancellation_ltv <= 1.0:
            raise ValueError("pmi_cancellation_ltv must be in (0, 1]")


@dataclass(frozen=True)
class MonthlyMortgageCost:
    """Itemized monthly housing payment including escrow and PMI."""

    principal_and_interest: float
    property_tax: float
    insurance: float
    pmi: float
    hoa: float

    @property
    def total_piti(self) -> float:
        """Total monthly PITI (including HOA if applicable)."""
        return round(self.principal_and_interest + self.property_tax + self.insurance + self.pmi + self.hoa, 2)


@dataclass(frozen=True)
class MortgageSummary:
    """Full mortgage cost and PMI drop-off summary."""

    loan_amount: float
    initial_ltv: float
    initial_monthly: MonthlyMortgageCost
    post_pmi_monthly: MonthlyMortgageCost
    pmi_drop_off_month: int | None
    total_pmi_paid: float
    total_interest_paid: float
    total_tax_insurance_hoa: float
    total_cost_of_ownership: float


@dataclass(frozen=True)
class RentVsBuyInputs:
    """Assumptions for comparing renting versus purchasing a home."""

    mortgage: MortgageTerms
    monthly_rent: float
    horizon_years: int = 10
    annual_rent_growth: float = 0.03
    annual_home_appreciation: float = 0.035
    annual_maintenance_rate: float = 0.01
    annual_investment_return: float = 0.065
    buyer_closing_cost_rate: float = 0.03
    seller_closing_cost_rate: float = 0.06
    monthly_renters_insurance: float = 20.0
    security_deposit_months: float = 1.0

    def __post_init__(self) -> None:
        if self.monthly_rent < 0:
            raise ValueError("monthly_rent cannot be negative")
        if self.horizon_years <= 0:
            raise ValueError("horizon_years must be positive")


@dataclass(frozen=True)
class RentVsBuyResult:
    """Outcome of a rent-versus-buy wealth projection."""

    horizon_years: int
    buyer_net_worth: float
    renter_net_worth: float
    net_advantage_buy: float
    better_option: str
    break_even_year: int | None
    final_home_value: float
    remaining_loan_balance: float
    total_buyer_outflows: float
    total_renter_outflows: float
    yearly_comparison: tuple[dict[str, float | int], ...]


def analyze_mortgage(terms: MortgageTerms) -> MortgageSummary:
    """Calculate PITI breakdown, exact PMI drop-off month, and lifetime costs."""
    loan_amount = terms.home_price - terms.down_payment
    initial_ltv = loan_amount / terms.home_price
    term_months = terms.term_years * 12

    monthly_pi = calculate_monthly_payment(loan_amount, terms.annual_rate, term_months)
    monthly_tax = (terms.home_price * terms.annual_property_tax_rate) / 12.0
    monthly_ins = terms.annual_homeowners_insurance / 12.0
    monthly_pmi = (loan_amount * terms.annual_pmi_rate / 12.0) if initial_ltv > 0.80 else 0.0

    schedule = generate_fixed_schedule(loan_amount, terms.annual_rate, term_months)
    pmi_drop_month: int | None = None
    total_pmi = 0.0

    if monthly_pmi > 0:
        cutoff_balance = terms.home_price * terms.pmi_cancellation_ltv
        for entry in schedule.entries:
            total_pmi += monthly_pmi
            if entry.ending_balance <= cutoff_balance:
                pmi_drop_month = entry.period
                break

    initial_cost = MonthlyMortgageCost(
        principal_and_interest=round(monthly_pi, 2),
        property_tax=round(monthly_tax, 2),
        insurance=round(monthly_ins, 2),
        pmi=round(monthly_pmi, 2),
        hoa=round(terms.monthly_hoa, 2),
    )
    post_pmi_cost = MonthlyMortgageCost(
        principal_and_interest=round(monthly_pi, 2),
        property_tax=round(monthly_tax, 2),
        insurance=round(monthly_ins, 2),
        pmi=0.0,
        hoa=round(terms.monthly_hoa, 2),
    )

    total_escrow_hoa = (monthly_tax + monthly_ins + terms.monthly_hoa) * term_months
    total_cost = terms.down_payment + schedule.total_paid + total_pmi + total_escrow_hoa

    return MortgageSummary(
        loan_amount=round(loan_amount, 2),
        initial_ltv=round(initial_ltv, 4),
        initial_monthly=initial_cost,
        post_pmi_monthly=post_pmi_cost,
        pmi_drop_off_month=pmi_drop_month,
        total_pmi_paid=round(total_pmi, 2),
        total_interest_paid=schedule.total_interest,
        total_tax_insurance_hoa=round(total_escrow_hoa, 2),
        total_cost_of_ownership=round(total_cost, 2),
    )


def compare_rent_vs_buy(inputs: RentVsBuyInputs) -> RentVsBuyResult:
    """Compare net wealth of buying vs renting and investing the cash-flow difference.

    The renter invests the upfront down payment plus buyer closing costs (minus
    security deposit), and each month invests any savings relative to ownership costs
    (or draws down if renting becomes more expensive).
    """
    m = inputs.mortgage
    loan_amount = m.home_price - m.down_payment
    term_months = m.term_years * 12
    total_months = inputs.horizon_years * 12

    schedule = generate_fixed_schedule(loan_amount, m.annual_rate, term_months)
    monthly_pi = calculate_monthly_payment(loan_amount, m.annual_rate, term_months)
    monthly_inv_rate = inputs.annual_investment_return / 12.0
    pmi_monthly = (loan_amount * m.annual_pmi_rate / 12.0) if (loan_amount / m.home_price) > 0.80 else 0.0
    pmi_cutoff_bal = m.home_price * m.pmi_cancellation_ltv

    buyer_closing = m.home_price * inputs.buyer_closing_cost_rate
    security_deposit = inputs.monthly_rent * inputs.security_deposit_months
    renter_portfolio = m.down_payment + buyer_closing - security_deposit
    buyer_outflows = m.down_payment + buyer_closing
    renter_outflows = security_deposit

    home_value = m.home_price
    current_rent = inputs.monthly_rent
    pmi_active = pmi_monthly > 0
    break_even_year: int | None = None
    yearly_rows: list[dict[str, float | int]] = []
    remaining_bal = loan_amount

    for month in range(1, total_months + 1):
        home_value *= (1.0 + inputs.annual_home_appreciation / 12.0)
        if month > 1 and (month - 1) % 12 == 0:
            current_rent *= (1.0 + inputs.annual_rent_growth)

        tax_m = home_value * m.annual_property_tax_rate / 12.0
        ins_m = m.annual_homeowners_insurance / 12.0
        maint_m = home_value * inputs.annual_maintenance_rate / 12.0
        pi_m = monthly_pi if month <= len(schedule.entries) else 0.0
        if month <= len(schedule.entries):
            remaining_bal = schedule.entries[month - 1].ending_balance
        else:
            remaining_bal = 0.0

        pmi_m = pmi_monthly if pmi_active else 0.0
        if pmi_active and remaining_bal <= pmi_cutoff_bal:
            pmi_active = False

        buyer_monthly = pi_m + tax_m + ins_m + maint_m + m.monthly_hoa + pmi_m
        renter_monthly = current_rent + inputs.monthly_renters_insurance

        buyer_outflows += buyer_monthly
        renter_outflows += renter_monthly

        # Renter compounds portfolio and invests monthly cash-flow difference.
        renter_portfolio = renter_portfolio * (1.0 + monthly_inv_rate) + (buyer_monthly - renter_monthly)

        if month % 12 == 0:
            year = month // 12
            selling_costs = home_value * inputs.seller_closing_cost_rate
            buyer_nw = home_value - selling_costs - remaining_bal
            renter_nw = renter_portfolio + security_deposit
            if break_even_year is None and buyer_nw >= renter_nw:
                break_even_year = year
            yearly_rows.append(
                {
                    "year": year,
                    "home_value": round(home_value, 2),
                    "remaining_balance": round(remaining_bal, 2),
                    "buyer_net_worth": round(buyer_nw, 2),
                    "renter_net_worth": round(renter_nw, 2),
                    "buy_advantage": round(buyer_nw - renter_nw, 2),
                }
            )

    final_sell_costs = home_value * inputs.seller_closing_cost_rate
    final_buyer_nw = home_value - final_sell_costs - remaining_bal
    final_renter_nw = renter_portfolio + security_deposit
    advantage = final_buyer_nw - final_renter_nw

    return RentVsBuyResult(
        horizon_years=inputs.horizon_years,
        buyer_net_worth=round(final_buyer_nw, 2),
        renter_net_worth=round(final_renter_nw, 2),
        net_advantage_buy=round(advantage, 2),
        better_option="buy" if advantage >= 0 else "rent",
        break_even_year=break_even_year,
        final_home_value=round(home_value, 2),
        remaining_loan_balance=round(remaining_bal, 2),
        total_buyer_outflows=round(buyer_outflows, 2),
        total_renter_outflows=round(renter_outflows, 2),
        yearly_comparison=tuple(yearly_rows),
    )
