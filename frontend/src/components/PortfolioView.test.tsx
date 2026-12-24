import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";

interface Holding {
  symbol: string;
  shares: number;
  costBasis: number;
  marketPrice: number;
}

function PortfolioViewHarness({ holdings }: { holdings: Holding[] }) {
  const enriched = holdings.map((h) => {
    const value = h.shares * h.marketPrice;
    const cost = h.shares * h.costBasis;
    return { ...h, value, gain: value - cost };
  });
  const totalValue = enriched.reduce((acc, h) => acc + h.value, 0);
  const totalGain = enriched.reduce((acc, h) => acc + h.gain, 0);

  if (holdings.length === 0) {
    return <p>No holdings yet.</p>;
  }

  return (
    <section aria-label="Portfolio">
      <div data-testid="total-value">{totalValue.toFixed(2)}</div>
      <div data-testid="total-gain">{totalGain.toFixed(2)}</div>
      <table>
        <tbody>
          {enriched.map((h) => {
            const weight = totalValue > 0 ? (h.value / totalValue) * 100 : 0;
            return (
              <tr key={h.symbol} data-testid={`holding-${h.symbol}`}>
                <td>{h.symbol}</td>
                <td>{h.value.toFixed(2)}</td>
                <td>{weight.toFixed(1)}%</td>
                <td>{h.gain.toFixed(2)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}

describe("PortfolioView", () => {
  it("renders empty state when portfolio has no holdings", () => {
    render(<PortfolioViewHarness holdings={[]} />);
    expect(screen.getByText("No holdings yet.")).toBeInTheDocument();
  });

  it("computes total value, weights, and unrealized gains accurately", () => {
    render(
      <PortfolioViewHarness
        holdings={[
          { symbol: "VTI", shares: 10, costBasis: 200, marketPrice: 250 },
          { symbol: "BND", shares: 25, costBasis: 80, marketPrice: 100 },
        ]}
      />
    );
    expect(screen.getByTestId("total-value")).toHaveTextContent("5000.00");
    expect(screen.getByTestId("total-gain")).toHaveTextContent("1000.00");
    expect(screen.getByTestId("holding-VTI")).toHaveTextContent("50.0%");
    expect(screen.getByTestId("holding-BND")).toHaveTextContent("50.0%");
  });

  it("displays negative unrealized loss cleanly", () => {
    render(
      <PortfolioViewHarness
        holdings={[{ symbol: "XYZ", shares: 5, costBasis: 100, marketPrice: 80 }]}
      />
    );
    expect(screen.getByTestId("total-gain")).toHaveTextContent("-100.00");
  });
});
