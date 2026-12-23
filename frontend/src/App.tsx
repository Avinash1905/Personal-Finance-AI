import React, { useEffect, useState } from "react";
import { apiClient } from "./api";
import { AdvisorChat } from "./components/AdvisorChat";
import { BudgetPlanner } from "./components/BudgetPlanner";
import { Dashboard } from "./components/Dashboard";
import { PortfolioView } from "./components/PortfolioView";
import { TransactionsTable } from "./components/TransactionsTable";
import type {
  Account,
  BudgetStatusReport,
  PortfolioSummary,
  Transaction,
  TrialBalance,
} from "./types";

type TabId = "overview" | "transactions" | "budgets" | "portfolio" | "advisor";

export const App: React.FC = () => {
  const [tab, setTab] = useState<TabId>("overview");
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [trialBalance, setTrialBalance] = useState<TrialBalance | null>(null);
  const [budget, setBudget] = useState<BudgetStatusReport | null>(null);
  const [portfolio, setPortfolio] = useState<PortfolioSummary | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([
      apiClient.getAccounts(),
      apiClient.getTransactions({ limit: 200 }),
      apiClient.getTrialBalance(),
      apiClient.getBudgetStatus(),
      apiClient.getPortfolioSummary(),
    ])
      .then(([accts, txs, tb, bgt, port]) => {
        if (!active) return;
        setAccounts(accts);
        setTransactions(txs);
        setTrialBalance(tb);
        setBudget(bgt);
        setPortfolio(port);
      })
      .catch((err) => {
        if (!active) return;
        setLoadError(err instanceof Error ? err.message : "Failed to load dashboard data");
      });
    return () => {
      active = false;
    };
  }, []);

  const navItems: { id: TabId; label: string }[] = [
    { id: "overview", label: "Overview" },
    { id: "transactions", label: "Transactions" },
    { id: "budgets", label: "Budgets" },
    { id: "portfolio", label: "Portfolio" },
    { id: "advisor", label: "AI Advisor" },
  ];

  return (
    <div className="finai-shell">
      <header className="finai-header">
        <h1>Personal Finance AI</h1>
        <nav aria-label="Primary">
          {navItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className={tab === item.id ? "active" : undefined}
              onClick={() => setTab(item.id)}
            >
              {item.label}
            </button>
          ))}
        </nav>
      </header>

      <main className="finai-main">
        {loadError && <div className="banner-error">{loadError}</div>}
        {tab === "overview" && (
          <Dashboard
            accounts={accounts}
            trialBalance={trialBalance}
            budget={budget}
            portfolio={portfolio}
          />
        )}
        {tab === "transactions" && <TransactionsTable transactions={transactions} />}
        {tab === "budgets" && <BudgetPlanner report={budget} />}
        {tab === "portfolio" && <PortfolioView portfolio={portfolio} />}
        {tab === "advisor" && <AdvisorChat />}
      </main>
    </div>
  );
};

export default App;
