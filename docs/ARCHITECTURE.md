# Architecture Overview

Personal Finance AI (`finai`) is organized as a layered, local-first financial intelligence platform designed for deterministic accounting accuracy and safe AI-assisted analysis.

## Layers

```text
[ React/TS Frontend ]  <-->  [ FastAPI HTTP Layer ]  <-->  [ CLI / Python SDK ]
                                      |
             +------------------------+------------------------+
             |                        |                        |
   [ Core Ledger & Models ]   [ Analytics & Planning ]   [ AI Advisor & Eval ]
   - Decimal money types      - Envelopes & rollovers    - PII masking
   - Double-entry postings    - Debt & refinance math    - Safety guardrails
   - Multi-format ingestion   - Tax lots, XIRR, risk     - SHA-256 audit chain
   - Dedup & normalization    - Taxes, FIRE, Monte Carlo - Benchmark gate
```

## Design Principles

1. **Exactness over convenience**: Monetary calculations use `Decimal` and explicit rounding (`ROUND_HALF_EVEN`) rather than binary floating point.
2. **Double-entry integrity**: Every journal entry must contain at least two postings where total debits equal total credits.
3. **Optional dependencies with graceful fallbacks**: Core business logic, schemas, and SDK client operate with stdlib Python even when `fastapi`, `pydantic`, or `httpx` are absent.
4. **Defense in depth for AI flows**: Prompts are stripped of PII, checked for injection/speculative phrasing, grounded in ledger citations, and recorded in a hash-chained audit trail.
