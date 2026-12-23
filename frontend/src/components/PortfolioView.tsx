import React from "react";
import type { PortfolioSummary } from "../types";

export interface PortfolioViewProps {
  portfolio: PortfolioSummary | null;
}

const money = (v: number): string =>
  new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(v);

export const PortfolioView: React.FC<PortfolioViewProps> = ({ portfolio }) => {
  if (!portfolio) {
    return <p className="empty-state">Portfolio summary is unavailable.</p>;
  }

  return (
    <section aria-label="Portfolio Holdings" className="finai-portfolio">
      <header className="section-header">
        <h2>Portfolio ({money(portfolio.total_value)})</h2>
        <span className={portfolio.unrealized_gain >= 0 ? "positive" : "negative"}>
          Unrealized P&amp;L: {money(portfolio.unrealized_gain)} ({portfolio.return_pct.toFixed(2)}%)
        </span>
      </header>

      <table className="portfolio-table">
        <thead>
          <tr>
            <th>Symbol</th>
            <th>Class</th>
            <th className="num">Shares</th>
            <th className="num">Avg Cost</th>
            <th className="num">Price</th>
            <th className="num">Value</th>
            <th className="num">Weight</th>
          </tr>
        </thead>
        <tbody>
          {portfolio.holdings.map((h) => (
            <tr key={h.symbol}>
              <td>
                <strong>{h.symbol}</strong>
              </td>
              <td>{h.asset_class}</td>
              <td className="num">{h.quantity.toFixed(3)}</td>
              <td className="num">{money(h.avg_cost)}</td>
              <td className="num">{money(h.market_price)}</td>
              <td className="num">{money(h.market_value)}</td>
              <td className="num">{h.weight_pct.toFixed(1)}%</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
};
