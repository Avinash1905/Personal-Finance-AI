import React, { useMemo, useState } from "react";
import type { Transaction } from "../types";

export interface TransactionsTableProps {
  transactions: Transaction[];
}

export const TransactionsTable: React.FC<TransactionsTableProps> = ({ transactions }) => {
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [anomaliesOnly, setAnomaliesOnly] = useState(false);

  const categories = useMemo(() => {
    const unique = new Set(transactions.map((t) => t.category));
    return ["all", ...Array.from(unique).sort()];
  }, [transactions]);

  const filtered = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return transactions.filter((tx) => {
      if (categoryFilter !== "all" && tx.category !== categoryFilter) return false;
      if (anomaliesOnly && !tx.is_anomaly) return false;
      if (needle && !tx.merchant.toLowerCase().includes(needle) && !tx.notes.toLowerCase().includes(needle)) {
        return false;
      }
      return true;
    });
  }, [transactions, search, categoryFilter, anomaliesOnly]);

  return (
    <section aria-label="Transactions Ledger" className="finai-transactions">
      <div className="toolbar">
        <input
          type="search"
          placeholder="Search merchant or notes..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select value={categoryFilter} onChange={(e) => setCategoryFilter(e.target.value)}>
          {categories.map((cat) => (
            <option key={cat} value={cat}>
              {cat === "all" ? "All Categories" : cat}
            </option>
          ))}
        </select>
        <label className="checkbox-inline">
          <input
            type="checkbox"
            checked={anomaliesOnly}
            onChange={(e) => setAnomaliesOnly(e.target.checked)}
          />
          Anomalies only
        </label>
      </div>

      <table className="ledger-table">
        <thead>
          <tr>
            <th>Date</th>
            <th>Merchant</th>
            <th>Category</th>
            <th>Status</th>
            <th className="num">Amount</th>
          </tr>
        </thead>
        <tbody>
          {filtered.length === 0 ? (
            <tr>
              <td colSpan={5} className="empty-state">
                No matching transactions.
              </td>
            </tr>
          ) : (
            filtered.map((tx) => (
              <tr key={tx.id} className={tx.is_anomaly ? "row-anomaly" : undefined}>
                <td>{tx.posted_at}</td>
                <td>{tx.merchant}</td>
                <td>
                  <span className="pill">{tx.category}</span>
                </td>
                <td>{tx.is_anomaly ? <span className="badge-warn">Anomaly</span> : "Verified"}</td>
                <td className={`num ${tx.direction === "credit" ? "positive" : "negative"}`}>
                  {tx.direction === "debit" ? "-" : "+"}
                  {new Intl.NumberFormat("en-US", {
                    style: "currency",
                    currency: tx.currency,
                  }).format(tx.amount)}
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </section>
  );
};
