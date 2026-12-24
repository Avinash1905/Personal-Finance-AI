-- Personal-Finance-AI (finai) — 001_ledger_schema.sql
-- Double-entry personal finance ledger schema compatible with PostgreSQL 15+.
-- Stores exact monetary values using NUMERIC(19, 4) (never floating point).

BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS households (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            TEXT NOT NULL CHECK (char_length(trim(name)) > 0),
    base_currency   CHAR(3) NOT NULL DEFAULT 'USD' CHECK (base_currency ~ '^[A-Z]{3}$'),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS accounts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    household_id    UUID NOT NULL REFERENCES households(id) ON DELETE RESTRICT,
    code            TEXT NOT NULL,
    name            TEXT NOT NULL CHECK (char_length(trim(name)) > 0),
    account_type    TEXT NOT NULL CHECK (
                        account_type IN ('asset', 'liability', 'equity', 'income', 'expense')
                    ),
    currency        CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    institution     TEXT,
    external_ref    TEXT,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (household_id, code)
);

CREATE TABLE IF NOT EXISTS categories (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    household_id    UUID NOT NULL REFERENCES households(id) ON DELETE CASCADE,
    slug            TEXT NOT NULL CHECK (slug ~ '^[a-z][a-z0-9_/-]{1,48}$'),
    display_name    TEXT NOT NULL,
    parent_id       UUID REFERENCES categories(id) ON DELETE SET NULL,
    is_essential    BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (household_id, slug)
);

CREATE TABLE IF NOT EXISTS journal_entries (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    household_id    UUID NOT NULL REFERENCES households(id) ON DELETE RESTRICT,
    idempotency_key TEXT UNIQUE,
    posted_date     DATE NOT NULL,
    description     TEXT NOT NULL,
    source          TEXT NOT NULL DEFAULT 'manual'
                    CHECK (source IN ('manual', 'bank_sync', 'csv_import', 'ofx_import', 'scheduled')),
    status          TEXT NOT NULL DEFAULT 'posted'
                    CHECK (status IN ('pending', 'posted', 'reconciled', 'reversed', 'void')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS posting_legs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entry_id        UUID NOT NULL REFERENCES journal_entries(id) ON DELETE CASCADE,
    account_id      UUID NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
    category_id     UUID REFERENCES categories(id) ON DELETE SET NULL,
    side            TEXT NOT NULL CHECK (side IN ('debit', 'credit')),
    amount          NUMERIC(19, 4) NOT NULL CHECK (amount > 0),
    currency        CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    merchant        TEXT,
    memo            TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS fx_rates (
    base_currency   CHAR(3) NOT NULL CHECK (base_currency ~ '^[A-Z]{3}$'),
    quote_currency  CHAR(3) NOT NULL CHECK (quote_currency ~ '^[A-Z]{3}$'),
    as_of_date      DATE NOT NULL,
    rate            NUMERIC(19, 8) NOT NULL CHECK (rate > 0),
    provider        TEXT NOT NULL DEFAULT 'manual',
    PRIMARY KEY (base_currency, quote_currency, as_of_date)
);

CREATE TABLE IF NOT EXISTS budgets (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    household_id    UUID NOT NULL REFERENCES households(id) ON DELETE CASCADE,
    category_id     UUID NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    period_month    DATE NOT NULL CHECK (EXTRACT(DAY FROM period_month) = 1),
    monthly_limit   NUMERIC(19, 4) NOT NULL CHECK (monthly_limit >= 0),
    rollover_policy TEXT NOT NULL DEFAULT 'none'
                    CHECK (rollover_policy IN ('none', 'carry_positive', 'carry_both', 'sweep_savings')),
    UNIQUE (household_id, category_id, period_month)
);

CREATE INDEX IF NOT EXISTS idx_accounts_household ON accounts (household_id, is_active);
CREATE INDEX IF NOT EXISTS idx_journal_household_date ON journal_entries (household_id, posted_date DESC);
CREATE INDEX IF NOT EXISTS idx_legs_entry ON posting_legs (entry_id);
CREATE INDEX IF NOT EXISTS idx_legs_account ON posting_legs (account_id);
CREATE INDEX IF NOT EXISTS idx_legs_category ON posting_legs (category_id);

CREATE OR REPLACE VIEW v_account_balances AS
SELECT
    a.id AS account_id,
    a.household_id,
    a.code,
    a.name,
    a.account_type,
    a.currency,
    COALESCE(
        SUM(
            CASE
                WHEN a.account_type IN ('asset', 'expense') THEN
                    CASE WHEN l.side = 'debit' THEN l.amount ELSE -l.amount END
                ELSE
                    CASE WHEN l.side = 'credit' THEN l.amount ELSE -l.amount END
            END
        ),
        0
    )::NUMERIC(19, 4) AS balance
FROM accounts a
LEFT JOIN posting_legs l ON l.account_id = a.id
LEFT JOIN journal_entries j ON j.id = l.entry_id AND j.status NOT IN ('void')
GROUP BY a.id, a.household_id, a.code, a.name, a.account_type, a.currency;

COMMIT;
