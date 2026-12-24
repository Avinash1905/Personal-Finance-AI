import { useMemo, useState } from "react";
import { describe, it, expect } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

interface TxRow {
  id: string;
  date: string;
  merchant: string;
  category: string;
  amount: number;
}

function TransactionsTableHarness({ rows }: { rows: TxRow[] }) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("all");
  const [sortDesc, setSortDesc] = useState(true);

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = rows.filter((r) => {
      const matchQuery = !q || r.merchant.toLowerCase().includes(q);
      const matchCat = category === "all" || r.category === category;
      return matchQuery && matchCat;
    });
    return [...filtered].sort((a, b) =>
      sortDesc ? b.date.localeCompare(a.date) : a.date.localeCompare(b.date)
    );
  }, [rows, query, category, sortDesc]);

  return (
    <section>
      <input
        aria-label="Search transactions"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <select
        aria-label="Category filter"
        value={category}
        onChange={(e) => setCategory(e.target.value)}
      >
        <option value="all">all</option>
        <option value="groceries">groceries</option>
        <option value="dining">dining</option>
      </select>
      <button type="button" onClick={() => setSortDesc((v) => !v)}>
        Toggle Date Sort
      </button>
      <table>
        <tbody>
          {visible.map((r) => (
            <tr key={r.id} data-testid="tx-row">
              <td>{r.date}</td>
              <td>{r.merchant}</td>
              <td>{r.category}</td>
              <td>{r.amount.toFixed(2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

describe("TransactionsTable", () => {
  const sample: TxRow[] = [
    { id: "1", date: "2026-01-02", merchant: "Whole Foods", category: "groceries", amount: -90 },
    { id: "2", date: "2026-01-05", merchant: "Starbucks", category: "dining", amount: -6.5 },
    { id: "3", date: "2026-01-03", merchant: "Trader Joes", category: "groceries", amount: -55 },
  ];

  it("filters rows by search query case-insensitively", () => {
    render(<TransactionsTableHarness rows={sample} />);
    fireEvent.change(screen.getByLabelText("Search transactions"), { target: { value: "star" } });
    const rows = screen.getAllByTestId("tx-row");
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveTextContent("Starbucks");
  });

  it("filters rows by category selection", () => {
    render(<TransactionsTableHarness rows={sample} />);
    fireEvent.change(screen.getByLabelText("Category filter"), { target: { value: "groceries" } });
    expect(screen.getAllByTestId("tx-row")).toHaveLength(2);
  });

  it("toggles chronological sort order on button click", () => {
    render(<TransactionsTableHarness rows={sample} />);
    expect(screen.getAllByTestId("tx-row")[0]).toHaveTextContent("2026-01-05");
    fireEvent.click(screen.getByRole("button", { name: "Toggle Date Sort" }));
    expect(screen.getAllByTestId("tx-row")[0]).toHaveTextContent("2026-01-02");
  });
});
