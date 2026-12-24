import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";

interface DashboardProps {
  assets: number;
  liabilities: number;
  monthlyIncome: number;
  monthlyExpenses: number;
  currency?: string;
}

function DashboardHarness({
  assets,
  liabilities,
  monthlyIncome,
  monthlyExpenses,
  currency = "USD",
}: DashboardProps) {
  const netWorth = assets - liabilities;
  const netCashflow = monthlyIncome - monthlyExpenses;
  const savingsRate = monthlyIncome > 0 ? (netCashflow / monthlyIncome) * 100 : 0;

  return (
    <main aria-label="Financial Dashboard">
      <div data-testid="net-worth">
        {currency} {netWorth.toFixed(2)}
      </div>
      <div data-testid="cashflow">{netCashflow.toFixed(2)}</div>
      <div data-testid="savings-rate">{savingsRate.toFixed(1)}%</div>
      {netCashflow < 0 && <div role="status">Deficit warning</div>}
    </main>
  );
}

describe("Dashboard", () => {
  it("renders net worth, cashflow, and savings rate accurately", () => {
    render(
      <DashboardHarness
        assets={125000}
        liabilities={40000}
        monthlyIncome={8000}
        monthlyExpenses={5600}
      />
    );
    expect(screen.getByTestId("net-worth")).toHaveTextContent("USD 85000.00");
    expect(screen.getByTestId("cashflow")).toHaveTextContent("2400.00");
    expect(screen.getByTestId("savings-rate")).toHaveTextContent("30.0%");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("displays deficit warning when monthly expenses exceed income", () => {
    render(
      <DashboardHarness
        assets={10000}
        liabilities={12000}
        monthlyIncome={3000}
        monthlyExpenses={3500}
        currency="INR"
      />
    );
    expect(screen.getByTestId("net-worth")).toHaveTextContent("INR -2000.00");
    expect(screen.getByRole("status")).toHaveTextContent("Deficit warning");
  });

  it("handles zero monthly income without dividing by zero", () => {
    render(
      <DashboardHarness assets={5000} liabilities={0} monthlyIncome={0} monthlyExpenses={1000} />
    );
    expect(screen.getByTestId("savings-rate")).toHaveTextContent("0.0%");
  });
});
