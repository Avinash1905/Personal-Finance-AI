import type {
  Account,
  AdvisorResponse,
  BudgetStatusReport,
  PortfolioSummary,
  Transaction,
  TrialBalance,
} from "./types";

const DEFAULT_BASE_URL = "http://127.0.0.1:8000";

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly body?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export class FinAIApiClient {
  private readonly baseUrl: string;
  private readonly apiKey?: string;

  constructor(baseUrl: string = DEFAULT_BASE_URL, apiKey?: string) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.apiKey = apiKey;
  }

  private async request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 10_000);
    const headers: Record<string, string> = {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...(init.headers as Record<string, string> | undefined),
    };
    if (this.apiKey) {
      headers["X-API-Key"] = this.apiKey;
    }

    try {
      const response = await fetch(`${this.baseUrl}${path}`, {
        ...init,
        headers,
        signal: controller.signal,
      });
      const text = await response.text();
      const data = text ? (JSON.parse(text) as unknown) : undefined;
      if (!response.ok) {
        throw new ApiError(`Request failed (${response.status}): ${path}`, response.status, data);
      }
      return data as T;
    } finally {
      window.clearTimeout(timer);
    }
  }

  async getAccounts(): Promise<Account[]> {
    const res = await this.request<{ items: Account[] }>("/api/v1/accounts");
    return res.items;
  }

  async getTransactions(params?: { category?: string; limit?: number }): Promise<Transaction[]> {
    const qs = new URLSearchParams();
    if (params?.category) qs.set("category", params.category);
    if (params?.limit) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    const res = await this.request<{ items: Transaction[] }>(`/api/v1/transactions${suffix}`);
    return res.items;
  }

  getTrialBalance(): Promise<TrialBalance> {
    return this.request<TrialBalance>("/api/v1/ledger/trial-balance");
  }

  getBudgetStatus(month?: string): Promise<BudgetStatusReport> {
    const suffix = month ? `?month=${encodeURIComponent(month)}` : "";
    return this.request<BudgetStatusReport>(`/api/v1/budgets/status${suffix}`);
  }

  getPortfolioSummary(): Promise<PortfolioSummary> {
    return this.request<PortfolioSummary>("/api/v1/portfolio/summary");
  }

  askAdvisor(question: string, sessionId?: string): Promise<AdvisorResponse> {
    return this.request<AdvisorResponse>("/api/v1/advisor/query", {
      method: "POST",
      body: JSON.stringify({
        question,
        session_id: sessionId,
        include_budget: true,
        include_portfolio: true,
      }),
    });
  }
}

export const apiClient = new FinAIApiClient();
