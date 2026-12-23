# Security Model

## Data Privacy & PII Redaction

- Outbound advisor prompts pass through `mask_pii()` before reaching any language model backend, replacing SSNs, emails, payment card numbers, and long account numbers with `[REDACTED_*]` placeholders.
- Responses record `masked_entities` count without storing raw secrets.

## HTTP Hardening

- **Rate limiting**: Thread-safe `TokenBucketLimiter` throttles abusive clients with `429 Too Many Requests` and emits standard `X-RateLimit-*` and `Retry-After` headers.
- **Security headers**: Every response includes `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Cache-Control: no-store`, and a restrictive `Permissions-Policy`.
- **CORS**: Explicit allow-list configured via `FINAI_CORS_ORIGINS` (no wildcard credentials).
- **Docs lockdown**: Interactive OpenAPI docs (`/docs`, `/redoc`) are automatically disabled when `FINAI_ENV=production`.

## Auditability & Guardrails

- Advisor interactions are linked via a SHA-256 hash chain (`GENESIS -> h1 -> h2 -> ...`), allowing automated tamper detection.
- Prompt-injection patterns and speculative/guaranteed-return claims trigger explicit warning flags.
- All advisor responses carry a non-licensed informational disclaimer.
