import React, { useState } from "react";
import { apiClient } from "../api";
import type { AdvisorResponse } from "../types";

interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  meta?: AdvisorResponse;
}

export const AdvisorChat: React.FC = () => {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [sessionId, setSessionId] = useState<string | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || loading) return;

    setMessages((prev) => [...prev, { role: "user", content: trimmed }]);
    setInput("");
    setLoading(true);
    setError(null);

    try {
      const response = await apiClient.askAdvisor(trimmed, sessionId);
      setSessionId(response.session_id);
      setMessages((prev) => [...prev, { role: "assistant", content: response.answer, meta: response }]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Advisor request failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section aria-label="AI Financial Advisor" className="finai-advisor">
      <div className="chat-log">
        {messages.map((msg, idx) => (
          <article key={idx} className={`chat-bubble role-${msg.role}`}>
            <p>{msg.content}</p>
            {msg.meta && msg.meta.warnings.length > 0 && (
              <ul className="advisor-warnings">
                {msg.meta.warnings.map((w, wIdx) => (
                  <li key={wIdx}>{w}</li>
                ))}
              </ul>
            )}
            {msg.meta && msg.meta.masked_entities > 0 && (
              <small className="pii-note">
                Redacted {msg.meta.masked_entities} sensitive entity token(s) before inference.
              </small>
            )}
          </article>
        ))}
        {error && <p className="chat-error">{error}</p>}
      </div>

      <form className="chat-form" onSubmit={handleSubmit}>
        <input
          type="text"
          value={input}
          placeholder="Ask about spending, savings runway, or portfolio drift..."
          onChange={(e) => setInput(e.target.value)}
          disabled={loading}
        />
        <button type="submit" disabled={loading || !input.trim()}>
          {loading ? "Thinking..." : "Ask"}
        </button>
      </form>
    </section>
  );
};
