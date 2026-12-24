-- Personal-Finance-AI (finai) — 002_audit_triggers.sql
-- Enforces double-entry balance invariants at commit time, maintains
-- updated_at timestamps, and records tamper-evident hash-chained audit logs.

BEGIN;

CREATE TABLE IF NOT EXISTS audit_log (
    seq             BIGSERIAL PRIMARY KEY,
    table_name      TEXT NOT NULL,
    operation       TEXT NOT NULL CHECK (operation IN ('INSERT', 'UPDATE', 'DELETE')),
    record_id       UUID,
    actor           TEXT NOT NULL DEFAULT current_user,
    changed_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    old_data        JSONB,
    new_data        JSONB,
    prev_hash       CHAR(64) NOT NULL,
    entry_hash      CHAR(64) NOT NULL
);

CREATE OR REPLACE FUNCTION finai_prevent_audit_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only; % operations are forbidden', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audit_no_update_delete ON audit_log;
CREATE TRIGGER trg_audit_no_update_delete
BEFORE UPDATE OR DELETE ON audit_log
FOR EACH ROW EXECUTE FUNCTION finai_prevent_audit_mutation();

CREATE OR REPLACE FUNCTION finai_set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_accounts_updated_at ON accounts;
CREATE TRIGGER trg_accounts_updated_at
BEFORE UPDATE ON accounts
FOR EACH ROW EXECUTE FUNCTION finai_set_updated_at();

DROP TRIGGER IF EXISTS trg_journal_updated_at ON journal_entries;
CREATE TRIGGER trg_journal_updated_at
BEFORE UPDATE ON journal_entries
FOR EACH ROW EXECUTE FUNCTION finai_set_updated_at();

CREATE OR REPLACE FUNCTION finai_append_audit_row()
RETURNS TRIGGER AS $$
DECLARE
    v_prev_hash CHAR(64);
    v_payload   TEXT;
    v_new_hash  CHAR(64);
    v_record_id UUID;
    v_old_json  JSONB;
    v_new_json  JSONB;
BEGIN
    SELECT entry_hash INTO v_prev_hash
    FROM audit_log
    ORDER BY seq DESC
    LIMIT 1;

    IF v_prev_hash IS NULL THEN
        v_prev_hash := repeat('0', 64);
    END IF;

    IF TG_OP = 'DELETE' THEN
        v_record_id := OLD.id;
        v_old_json := to_jsonb(OLD);
        v_new_json := NULL;
    ELSIF TG_OP = 'INSERT' THEN
        v_record_id := NEW.id;
        v_old_json := NULL;
        v_new_json := to_jsonb(NEW);
    ELSE
        v_record_id := NEW.id;
        v_old_json := to_jsonb(OLD);
        v_new_json := to_jsonb(NEW);
    END IF;

    v_payload := concat_ws(
        '|',
        TG_TABLE_NAME,
        TG_OP,
        COALESCE(v_record_id::TEXT, ''),
        v_prev_hash,
        COALESCE(v_new_json::TEXT, v_old_json::TEXT, '')
    );
    v_new_hash := encode(digest(v_payload, 'sha256'), 'hex');

    INSERT INTO audit_log (table_name, operation, record_id, old_data, new_data, prev_hash, entry_hash)
    VALUES (TG_TABLE_NAME, TG_OP, v_record_id, v_old_json, v_new_json, v_prev_hash, v_new_hash);

    RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audit_accounts ON accounts;
CREATE TRIGGER trg_audit_accounts
AFTER INSERT OR UPDATE OR DELETE ON accounts
FOR EACH ROW EXECUTE FUNCTION finai_append_audit_row();

DROP TRIGGER IF EXISTS trg_audit_journal ON journal_entries;
CREATE TRIGGER trg_audit_journal
AFTER INSERT OR UPDATE OR DELETE ON journal_entries
FOR EACH ROW EXECUTE FUNCTION finai_append_audit_row();

DROP TRIGGER IF EXISTS trg_audit_posting_legs ON posting_legs;
CREATE TRIGGER trg_audit_posting_legs
AFTER INSERT OR UPDATE OR DELETE ON posting_legs
FOR EACH ROW EXECUTE FUNCTION finai_append_audit_row();

CREATE OR REPLACE FUNCTION finai_assert_entry_balanced()
RETURNS TRIGGER AS $$
DECLARE
    v_entry_id UUID;
    v_mismatch RECORD;
BEGIN
    v_entry_id := COALESCE(NEW.entry_id, OLD.entry_id);
    FOR v_mismatch IN
        SELECT
            currency,
            SUM(CASE WHEN side = 'debit' THEN amount ELSE 0 END) AS debits,
            SUM(CASE WHEN side = 'credit' THEN amount ELSE 0 END) AS credits
        FROM posting_legs
        WHERE entry_id = v_entry_id
        GROUP BY currency
        HAVING SUM(CASE WHEN side = 'debit' THEN amount ELSE -amount END) <> 0
    LOOP
        RAISE EXCEPTION
            'Unbalanced journal entry % in currency % (debits=%, credits=%)',
            v_entry_id, v_mismatch.currency, v_mismatch.debits, v_mismatch.credits;
    END LOOP;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_check_entry_balanced ON posting_legs;
CREATE CONSTRAINT TRIGGER trg_check_entry_balanced
AFTER INSERT OR UPDATE OR DELETE ON posting_legs
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION finai_assert_entry_balanced();

COMMIT;
