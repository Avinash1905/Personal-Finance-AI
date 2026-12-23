# Personal Finance AI

A modular, privacy-first personal finance intelligence platform combining double-entry ledger accounting, bank statement ingestion, ML transaction categorization, cash-flow budgeting, debt payoff optimization, portfolio analytics, tax/retirement planning, and a guarded AI financial copilot.

## Architecture Overview

```text
Bank & Statement Ingestion -> Normalization & Dedup -> Categorization & Anomaly AI
    -> Double-Entry Ledger -> Budgets / Debt / Portfolio / Tax / Retirement Engines
    -> Guarded AI Financial Copilot -> FastAPI & CLI -> Web Console -> Eval & Infra
```

## Module Layout

| Package / Directory | Responsibility |
| --- | --- |
| `src/finai/core/` | Config, `Decimal` money/currency, domain models, double-entry ledger, telemetry, cache, utils |
| `src/finai/ingestion/` | CSV, OFX/QFX, QIF, MT940, CAMT.053, Plaid/aggregator, UPI/SMS & receipt parsers, dedup |
| `src/finai/intelligence/` | Categorization, merchant normalization, recurring/subscriptions, transfers, anomalies, forecasts |
| `src/finai/budgeting/` | Zero-based & envelope budgets, 50/30/20, rollovers, bill calendar, safe-to-spend, runway |
| `src/finai/debt/` | Loan amortization, avalanche/snowball payoff, credit utilization, refinance & EMI calculators |
| `src/finai/investing/` | Tax lots (FIFO/LIFO/avg), XIRR/TWR/CAGR, rebalancing, risk metrics, dividends, SIP/DCA, alpha |
| `src/finai/planning/` | Tax brackets, capital gains, tax-loss harvesting, retirement accounts, FIRE/Monte Carlo, net worth |
| `src/finai/advisor/` | Prompt registry, tool-calling AI copilot, NL spend Q&A, insights, health score, guardrails |
| `src/finai/security/` | Account/PII masking, envelope encryption helpers, audit chain, consent & retention |
| `src/finai/api/` | FastAPI app factory, middleware, schemas, ledger/budget/portfolio/advisor routes, SDK & CLI |
| `src/finai/eval/` | Categorization accuracy, forecast MAE/MAPE, advisor faithfulness & benchmark harness |
| `frontend/src/` | TypeScript types, API client, React hooks, dashboard/transactions/budget/portfolio/copilot UI |
| `tests/` | Unit test suites across core, ingestion, intelligence, budgeting, debt, investing, planning & AI |
| `infra/` | Dockerfile, Compose, Kubernetes, Helm values & GitHub Actions CI |
| `docs/` | Architecture, API reference, security & privacy model, deployment guide & ADR |

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## Disclaimer

This software provides educational analytics and personal finance tooling only; it does not constitute regulated financial, tax, or investment advice.

## License

MIT
