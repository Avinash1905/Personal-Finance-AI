# REST API Guide

Base prefix: `/api/v1` (system probes live at `/health` and `/ready`).

## System Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Liveness probe returning version, environment, and UTC timestamp |
| `GET` | `/ready` | Readiness probe checking registered container checks |

## Ledger & Transactions

- `POST /api/v1/accounts` — Create a new account (`checking`, `savings`, `credit`, `brokerage`, `retirement`, `loan`).
- `GET /api/v1/accounts` — List all accounts sorted by name.
- `POST /api/v1/transactions` — Record a transaction and adjust account balance.
- `GET /api/v1/transactions?account_id=...&category=...&limit=100&offset=0` — Query paginated transactions.
- `GET /api/v1/ledger/trial-balance` — Return aggregate debits, credits, net cashflow, and total balance.

## Budgets & Portfolio

- `PUT /api/v1/budgets` — Upsert a monthly envelope budget with optional rollover.
- `GET /api/v1/budgets/status?month=YYYY-MM` — Evaluate spending utilization and warning states.
- `POST /api/v1/budgets/rollover?from_month=YYYY-MM` — Carry forward unused positive balances.
- `GET /api/v1/portfolio/summary` — Portfolio valuation, unrealized P&L, and holding weights.
- `POST /api/v1/portfolio/holdings` — Add or update a ticker position.
- `POST /api/v1/portfolio/rebalance` — Compute drift-threshold buy/sell rebalancing actions.

## AI Advisor

```bash
curl -X POST http://127.0.0.1:8000/api/v1/advisor/query \
  -H "Content-Type: application/json" \
  -d '{"question": "Am I over budget this month?", "include_budget": true, "include_portfolio": true}'
```

Responses include `answer`, `warnings`, `citations`, `masked_entities`, and `audit_hash`.
