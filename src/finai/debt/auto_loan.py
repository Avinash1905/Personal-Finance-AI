"""Auto loan EMI calculator, depreciation equity curve, and lease-vs-buy comparison."""

from __future__ import annotations

from dataclasses import dataclass

from finai.debt.amortization import calculate_monthly_payment, generate_fixed_schedule


@dataclass(frozen=True)
class AutoLoanTerms:
    """Parameters for financing a vehicle purchase."""

    vehicle_price: float
    down_payment: float = 0.0
    trade_in_value: float = 0.0
    trade_in_payoff: float = 0.0
    sales_tax_rate: float = 0.07
    title_and_fees: float = 500.0
    cash_rebate: float = 0.0
    annual_rate: float = 0.065
    term_months: int = 60
    first_year_depreciation: float = 0.20
    subsequent_annual_depreciation: float = 0.14
    tax_credit_on_trade_in: bool = True

    def __post_init__(self) -> None:
        if self.vehicle_price <= 0:
            raise ValueError("vehicle_price must be positive")
        if self.term_months <= 0:
            raise ValueError("term_months must be positive")
        if self.annual_rate < 0:
            raise ValueError("annual_rate cannot be negative")


@dataclass(frozen=True)
class LeaseTerms:
    """Parameters for a closed-end vehicle lease."""

    vehicle_price: float
    residual_pct: float
    money_factor: float
    term_months: int = 36
    down_payment: float = 0.0
    acquisition_fee: float = 695.0
    disposition_fee: float = 395.0
    sales_tax_rate: float = 0.07
    annual_miles_limit: int = 12000
    expected_annual_miles: int = 12000
    excess_mile_charge: float = 0.25

    def __post_init__(self) -> None:
        if not 0.0 < self.residual_pct < 1.0:
            raise ValueError("residual_pct must be in (0, 1)")
        if self.money_factor < 0:
            raise ValueError("money_factor cannot be negative")
        if self.term_months <= 0:
            raise ValueError("term_months must be positive")

    @property
    def implied_apr(self) -> float:
        """Convert lease money factor to approximate nominal APR."""
        return self.money_factor * 2400.0 / 100.0


@dataclass(frozen=True)
class EquityPoint:
    """Vehicle market value versus loan payoff balance at a point in time."""

    month: int
    vehicle_value: float
    loan_balance: float
    equity: float
    underwater: bool


@dataclass(frozen=True)
class AutoLoanAnalysis:
    """Complete auto loan cost and equity-curve analysis."""

    amount_financed: float
    sales_tax: float
    monthly_emi: float
    total_interest: float
    total_paid: float
    underwater_months: int
    positive_equity_month: int | None
    equity_curve: tuple[EquityPoint, ...]


@dataclass(frozen=True)
class LeaseVsBuyComparison:
    """Net-cost comparison of leasing vs buying over the lease term."""

    horizon_months: int
    lease_monthly_payment: float
    lease_total_outlay: float
    lease_mileage_penalty: float
    buy_monthly_payment: float
    buy_total_outlay: float
    buy_vehicle_equity_at_end: float
    buy_net_cost: float
    net_savings_buying: float
    better_option: str


def _vehicle_value_at_month(
    purchase_price: float,
    month: int,
    first_year_dep: float,
    annual_dep: float,
) -> float:
    """Piecewise exponential depreciation curve modeling steep Year 1 loss."""
    if month <= 12:
        monthly_factor = (1.0 - first_year_dep) ** (1.0 / 12.0)
        return purchase_price * (monthly_factor ** month)
    year_1_val = purchase_price * (1.0 - first_year_dep)
    monthly_factor = (1.0 - annual_dep) ** (1.0 / 12.0)
    return year_1_val * (monthly_factor ** (month - 12))


def analyze_auto_loan(terms: AutoLoanTerms) -> AutoLoanAnalysis:
    """Calculate auto loan EMI, total interest, and monthly equity curve."""
    taxable_amount = max(
        0.0,
        terms.vehicle_price - (terms.trade_in_value if terms.tax_credit_on_trade_in else 0.0),
    )
    sales_tax = taxable_amount * terms.sales_tax_rate
    net_trade = terms.trade_in_value - terms.trade_in_payoff
    financed = max(
        0.0,
        terms.vehicle_price + sales_tax + terms.title_and_fees - terms.down_payment - terms.cash_rebate - net_trade,
    )

    emi = calculate_monthly_payment(financed, terms.annual_rate, terms.term_months)
    schedule = generate_fixed_schedule(financed, terms.annual_rate, terms.term_months)

    equity_curve: list[EquityPoint] = []
    underwater_count = 0
    positive_month: int | None = None

    for entry in schedule.entries:
        val = _vehicle_value_at_month(
            terms.vehicle_price,
            entry.period,
            terms.first_year_depreciation,
            terms.subsequent_annual_depreciation,
        )
        eq = val - entry.ending_balance
        is_uw = eq < -0.01
        if is_uw:
            underwater_count += 1
        elif positive_month is None:
            positive_month = entry.period
        equity_curve.append(
            EquityPoint(
                month=entry.period,
                vehicle_value=round(val, 2),
                loan_balance=entry.ending_balance,
                equity=round(eq, 2),
                underwater=is_uw,
            )
        )

    return AutoLoanAnalysis(
        amount_financed=round(financed, 2),
        sales_tax=round(sales_tax, 2),
        monthly_emi=round(emi, 2),
        total_interest=schedule.total_interest,
        total_paid=round(schedule.total_paid + terms.down_payment, 2),
        underwater_months=underwater_count,
        positive_equity_month=positive_month,
        equity_curve=tuple(equity_curve),
    )


def compare_lease_vs_buy(loan: AutoLoanTerms, lease: LeaseTerms) -> LeaseVsBuyComparison:
    """Compare net economic cost of leasing vs purchasing over the lease duration."""
    horizon = lease.term_months
    residual_value = lease.vehicle_price * lease.residual_pct
    net_cap_cost = max(0.0, lease.vehicle_price + lease.acquisition_fee - lease.down_payment)

    depreciation_fee = (net_cap_cost - residual_value) / horizon
    finance_fee = (net_cap_cost + residual_value) * lease.money_factor
    pre_tax_lease_pmt = depreciation_fee + finance_fee
    lease_monthly = pre_tax_lease_pmt * (1.0 + lease.sales_tax_rate)

    excess_miles = max(0.0, (lease.expected_annual_miles - lease.annual_miles_limit) * (horizon / 12.0))
    mileage_penalty = excess_miles * lease.excess_mile_charge
    lease_total = lease.down_payment + lease_monthly * horizon + lease.disposition_fee + mileage_penalty

    buy_analysis = analyze_auto_loan(loan)
    loan_sched = generate_fixed_schedule(buy_analysis.amount_financed, loan.annual_rate, loan.term_months)
    months_paid = min(horizon, len(loan_sched.entries))
    buy_outlay = loan.down_payment + buy_analysis.monthly_emi * months_paid

    end_balance = loan_sched.entries[horizon - 1].ending_balance if horizon <= len(loan_sched.entries) else 0.0
    end_value = _vehicle_value_at_month(
        loan.vehicle_price,
        horizon,
        loan.first_year_depreciation,
        loan.subsequent_annual_depreciation,
    )
    buy_equity = end_value - end_balance
    buy_net_cost = buy_outlay - buy_equity
    net_savings_buy = lease_total - buy_net_cost

    return LeaseVsBuyComparison(
        horizon_months=horizon,
        lease_monthly_payment=round(lease_monthly, 2),
        lease_total_outlay=round(lease_total, 2),
        lease_mileage_penalty=round(mileage_penalty, 2),
        buy_monthly_payment=buy_analysis.monthly_emi,
        buy_total_outlay=round(buy_outlay, 2),
        buy_vehicle_equity_at_end=round(buy_equity, 2),
        buy_net_cost=round(buy_net_cost, 2),
        net_savings_buying=round(net_savings_buy, 2),
        better_option="buy" if net_savings_buy >= 0 else "lease",
    )
