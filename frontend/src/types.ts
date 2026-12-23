export type AccountKind =
  | "checking"
  | "savings"
  | "credit"
  | "brokerage"
  | "retirement"
  | "loan";

export type TransactionDirection = "debit" | "credit";

export interface Account {
  id: string;
  name: string;
  kind: AccountKind;
  currency: string;
  balance: number;
  institution?: string | null;
  updated_at: string;
}

export interface Transaction {
  id: string;
  account_id: string;
  merchant: string;
  amount: number;
  direction: TransactionDirection;
  currency: string;
  category: string;
  posted_at: string;
  confidence: number;
  is_anomaly: boolean;
  notes: string;
  tags: string[];
}

export interface TrialBalance {
  total_debits: number;
  total_credits: number;
  net_cashflow: number;
  total_balance: number;
  account_count: number;
  transaction_count: number;
}

export interface BudgetEnvelopeStatus {
  category: string;
  monthly_limit: number;
  rollover_balance: number;
  spent: number;
  remaining: number;
  utilization_pct: number;
  status: "on_track" | "warning" | "exceeded";
  currency: string;
}

export interface BudgetStatusReport {
  month: string;
  envelopes: BudgetEnvelopeStatus[];
  total_limit: number;
  total_spent: number;
  total_remaining: number;
}

export interface Holding {
  symbol: string;
  asset_class: string;
  quantity: number;
  avg_cost: number;
  market_price: number;
  market_value: number;
  unrealized_gain: number;
  weight_pct: number;
}

export interface PortfolioSummary {
  total_value: number;
  cost_basis: number;
  unrealized_gain: number;
  return_pct: number;
  holdings: Holding[];
}

export interface AdvisorCitation {
  source: string;
  snippet: string;
  confidence: number;
}

export interface AdvisorResponse {
  session_id: string;
  answer: string;
  warnings: string[];
  citations: AdvisorCitation[];
  masked_entities: number;
  audit_hash: string;
}
