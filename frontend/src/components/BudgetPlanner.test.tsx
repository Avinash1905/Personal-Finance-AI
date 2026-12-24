import { useState } from "react";
import { describe, it, expect } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

interface EnvelopeItem {
  category: string;
  allocated: number;
  spent: number;
}

function BudgetPlannerHarness({
  income,
  initial,
}: {
  income: number;
  initial: EnvelopeItem[];
}) {
  const [items, setItems] = useState<EnvelopeItem[]>(initial);
  const totalAllocated = items.reduce((sum, item) => sum + item.allocated, 0);
  const unassigned = income - totalAllocated;

  function updateAllocation(category: string, value: number) {
    const safe = Number.isFinite(value) && value >= 0 ? value : 0;
    setItems((prev) =>
      prev.map((item) => (item.category === category ? { ...item, allocated: safe } : item))
    );
  }

  return (
    <section aria-label="Budget Planner">
      <div data-testid="unassigned-balance">{unassigned.toFixed(2)}</div>
      {unassigned < 0 && <div role="alert">Over-allocated by {Math.abs(unassigned).toFixed(2)}</div>}
      {items.map((item) => {
        const remaining = item.allocated - item.spent;
        return (
          <div key={item.category} data-testid={`row-${item.category}`}>
            <span>{item.category}</span>
            <input
              aria-label={`Allocate ${item.category}`}
              type="number"
              value={item.allocated}
              onChange={(e) => updateAllocation(item.category, Number(e.target.value))}
            />
            <span data-testid={`remaining-${item.category}`}>{remaining.toFixed(2)}</span>
          </div>
        );
      })}
    </section>
  );
}

describe("BudgetPlanner", () => {
  const baseItems: EnvelopeItem[] = [
    { category: "Housing", allocated: 1500, spent: 1500 },
    { category: "Groceries", allocated: 500, spent: 320 },
  ];

  it("computes unassigned balance and remaining envelope funds", () => {
    render(<BudgetPlannerHarness income={3000} initial={baseItems} />);
    expect(screen.getByTestId("unassigned-balance")).toHaveTextContent("1000.00");
    expect(screen.getByTestId("remaining-Groceries")).toHaveTextContent("180.00");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("updates remaining balance when allocation changes", () => {
    render(<BudgetPlannerHarness income={3000} initial={baseItems} />);
    fireEvent.change(screen.getByLabelText("Allocate Groceries"), { target: { value: "700" } });
    expect(screen.getByTestId("unassigned-balance")).toHaveTextContent("800.00");
    expect(screen.getByTestId("remaining-Groceries")).toHaveTextContent("380.00");
  });

  it("shows over-allocation alert when total exceeds income", () => {
    render(<BudgetPlannerHarness income={3000} initial={baseItems} />);
    fireEvent.change(screen.getByLabelText("Allocate Housing"), { target: { value: "2700" } });
    expect(screen.getByRole("alert")).toHaveTextContent("Over-allocated by 200.00");
  });
});
