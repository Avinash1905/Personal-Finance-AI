import React from "react";
import type { BudgetStatusReport } from "../types";

export interface BudgetPlannerProps {
  report: BudgetStatusReport | null;
}

const fmt = (amount: number, currency = "USD"): string =>
  new Intl.NumberFormat("en-US", { style: "currency", currency }).format(amount);

export const BudgetPlanner: React.FC<BudgetPlannerProps> = ({ report }) => {
  if (!report) {
    return <p className="empty-state">Budget data is unavailable.</p>;
  }

  return (
    <section aria-label="Budget Planner" className="finai-budget">
      <header className="section-header">
        <h2>Monthly Envelopes ({report.month})</h2>
        <span>
          Remaining: <strong>{fmt(report.total_remaining)}</strong>
        </span>
      </header>

      <div className="envelope-grid">
        {report.envelopes.map((env) => {
          const width = Math.min(100, Math.max(0, env.utilization_pct));
          return (
            <article key={env.category} className={`envelope-card status-${env.status}`}>
              <div className="envelope-top">
                <strong>{env.category}</strong>
                <span>{env.utilization_pct.toFixed(1)}%</span>
              </div>
              <div className="progress-track">
                <div className="progress-fill" style={{ width: `${width}%` }} />
              </div>
              <p className="envelope-meta">
                {fmt(env.spent, env.currency)} spent / {fmt(env.monthly_limit + env.rollover_balance, env.currency)}
                {env.rollover_balance > 0 ? ` (incl. ${fmt(env.rollover_balance, env.currency)} rollover)` : ""}
              </p>
            </article>
          );
        })}
      </div>
    </section>
  );
};
