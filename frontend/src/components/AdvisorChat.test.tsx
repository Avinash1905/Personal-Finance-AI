import { useState } from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
}

function AdvisorChatHarness({ onAsk }: { onAsk: (prompt: string) => Promise<string> }) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [pending, setPending] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || pending) return;
    setMessages((prev) => [...prev, { id: `u-${prev.length}`, role: "user", content: trimmed }]);
    setInput("");
    setPending(true);
    try {
      const reply = await onAsk(trimmed);
      setMessages((prev) => [...prev, { id: `a-${prev.length}`, role: "assistant", content: reply }]);
    } finally {
      setPending(false);
    }
  }

  return (
    <section aria-label="AI Financial Advisor">
      <h2>Advisor Chat</h2>
      <ul data-testid="message-list">
        {messages.map((m) => (
          <li key={m.id} data-role={m.role}>
            {m.content}
          </li>
        ))}
      </ul>
      <form onSubmit={handleSubmit}>
        <input
          aria-label="Ask advisor"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about your cashflow..."
        />
        <button type="submit" disabled={pending || !input.trim()}>
          {pending ? "Thinking..." : "Send"}
        </button>
      </form>
    </section>
  );
}

describe("AdvisorChat", () => {
  it("disables submit button when input is empty", () => {
    const onAsk = vi.fn().mockResolvedValue("ok");
    render(<AdvisorChatHarness onAsk={onAsk} />);
    const btn = screen.getByRole("button", { name: "Send" });
    expect(btn).toBeDisabled();
    expect(onAsk).not.toHaveBeenCalled();
  });

  it("submits user prompt and renders assistant response", async () => {
    const onAsk = vi.fn().mockResolvedValue("Your savings rate is 24.5%.");
    render(<AdvisorChatHarness onAsk={onAsk} />);

    fireEvent.change(screen.getByLabelText("Ask advisor"), {
      target: { value: "What is my savings rate?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(screen.getByText("What is my savings rate?")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("Your savings rate is 24.5%.")).toBeInTheDocument();
    });
    expect(onAsk).toHaveBeenCalledWith("What is my savings rate?");
  });

  it("prevents blank whitespace-only submissions", () => {
    const onAsk = vi.fn().mockResolvedValue("ok");
    render(<AdvisorChatHarness onAsk={onAsk} />);
    fireEvent.change(screen.getByLabelText("Ask advisor"), { target: { value: "   " } });
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });
});
