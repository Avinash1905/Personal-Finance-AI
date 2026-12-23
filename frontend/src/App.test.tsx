/** Component tests for the Personal Finance AI App shell. */

import React from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import App from "./App";

vi.mock("./api", () => ({
  apiClient: {
    getAccounts: vi.fn().mockResolvedValue([]),
    getTransactions: vi.fn().mockResolvedValue([]),
    getTrialBalance: vi.fn().mockResolvedValue(null),
    getBudgetStatus: vi.fn().mockResolvedValue(null),
    getPortfolioSummary: vi.fn().mockResolvedValue(null),
  },
}));

describe("App", () => {
  it("renders title and all primary navigation buttons", async () => {
    render(<App />);
    expect(screen.getByRole("heading", { name: /Personal Finance AI/i })).toBeTruthy();
    expect(screen.getByRole("navigation", { name: /^Primary$/i })).toBeTruthy();

    for (const label of ["Overview", "Transactions", "Budgets", "Portfolio", "AI Advisor"]) {
      expect(screen.getByRole("button", { name: label })).toBeTruthy();
    }

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Overview" }).className).toContain("active");
    });
  });

  it("switches active class when navigating between tabs", async () => {
    render(<App />);

    const txBtn = screen.getByRole("button", { name: "Transactions" });
    fireEvent.click(txBtn);
    expect(txBtn.className).toContain("active");

    const budgetsBtn = screen.getByRole("button", { name: "Budgets" });
    fireEvent.click(budgetsBtn);
    expect(budgetsBtn.className).toContain("active");
    expect(txBtn.className).not.toContain("active");

    const advisorBtn = screen.getByRole("button", { name: "AI Advisor" });
    fireEvent.click(advisorBtn);
    await waitFor(() => {
      expect(advisorBtn.className).toContain("active");
    });
  });
});
