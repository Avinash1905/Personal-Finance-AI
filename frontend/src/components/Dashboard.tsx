import React from "react";
import type { Account, BudgetStatusReport, PortfolioSummary, TrialBalance } from "../types";

export interface DashboardProps {
  accounts: Account[];
  trialBalance: TrialBalance | null;
  budget: BudgetStatusReport | null;
  portfolio: PortfolioSummary | null;
}

const currencyFmt = (value: number, currency = "USD"): string =>
  new Intl.NumberFormat("en-US", { style: "currency", currency }).format(value);

export const Dashboard: React.FC<DashboardProps> = ({
  accounts,
  trialBalance,
  budget,
  portfolio,
}) => {
  const cashBalance = trialBalance?.total_balance ?? 0;
  const netCashflow = trialBalance?.net_cashflow ?? 0;
  const portfolioValue = portfolio?.total_value ?? 0;
  const netWorth = cashBalance + portfolioValue;
  const budgetPct =
    budget && budget.total_limit > 0
      ? Math.min(100, Math.round((budget.total_spent / budget.total_limit) * 100))
      : 0;

  return (
    <section aria-label="Financial Overview" className="finai-dashboard">
      <div className="kpi-grid">
        <article className="kpi-card">
          <h3>Total Net Worth</h3>
          <p className="kpi-value">{currencyFmt(netWorth)}</p>
          <span className="kpi-meta">{accounts.length} linked accounts</span>
        </article>
        <article className="kpi-card">
          <h3>Monthly Cashflow</h3>
          <p className={`kpi-value ${netCashflow >= 0 ? "positive" : "negative"}`}>
            {currencyFmt(netCashflow)}
          </p>
          <span className="kpi-meta">
            In: {currencyFmt(trialBalance?.total_credits ?? 0)} / Out:{" "}
            {currencyFmt(trialBalance?.total_debits ?? 0)}
          </span>
        </article>
        <article className="kpi-card">
          <h3>Investment Portfolio</h3>
          <p className="kpi-value">{currencyFmt(portfolioValue)}</p>
          <span className="kpi-meta">
            Unrealized: {currencyFmt(portfolio?.unrealized_gain ?? 0)} (
            {(portfolio?.return_pct ?? 0).toFixed(2)}%)
          </span>
        </article>
        <article className="kpi-card">
          <h3>Budget Utilization</h3>
          <p className="kpi-value">{budgetPct}%</p>
          <div className="progress-track" role="progressbar" aria-valuenow={budgetPct} aria-valuemin={0} aria-valuemax={100}>
            <div className="progress-fill" style={{ width: `${budgetPct}%` }} />
          </div>
          <span className="kpi-meta">
            {currencyFmt(budget?.total_spent ?? 0)} of {currencyFmt(budget?.total_limit ?? 0)}
          </span>
        </article>
      </div>

      <div className="accounts-section">
        <h3>Accounts</h3>
        {accounts.length === 0 ? (
          <p className="empty-state">No accounts connected yet.</p>
        ) : (
          <ul className="account-list">
            {accounts.map((acct) => (
              <li key={acct.id} className="account-row">
                <div>
                  <strong>{acct.name}</strong>
                  <span className="account-kind">{acct.kind}</span>
                </div>
                <span className="account-balance">{currencyFmt(acct.balance, acct.currency)}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
};
