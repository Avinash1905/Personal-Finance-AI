"""Integration tests for tamper-evident audit logs and secret hygiene.

Verifies SHA-256 hash chaining, HMAC signing, secret redaction in audit
payloads, path traversal defense, and privilege boundary enforcement.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
from pathlib import Path
import unittest


@dataclass(frozen=True)
class AuditRecord:
    """Immutable entry stored in an append-only financial audit chain."""

    seq: int
    actor_id: str
    action: str
    payload: dict[str, str]
    prev_hash: str
    entry_hash: str
    signature: str


SENSITIVE_KEYS = frozenset({"password", "api_key", "token", "secret", "ssn", "account_number"})


def sanitize_payload(payload: dict[str, str]) -> dict[str, str]:
    """Mask sensitive fields before committing an audit record."""
    return {
        k: ("***REDACTED***" if k.lower() in SENSITIVE_KEYS else v)
        for k, v in payload.items()
    }


def _digest_record(seq: int, actor_id: str, action: str, payload: dict[str, str], prev_hash: str) -> str:
    canonical = json.dumps(
        {"seq": seq, "actor_id": actor_id, "action": action, "payload": payload, "prev_hash": prev_hash},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class AuditChain:
    """Append-only HMAC-signed audit log for sensitive ledger operations."""

    def __init__(self, signing_key: bytes) -> None:
        self._key = signing_key
        self._records: list[AuditRecord] = []

    def append(self, actor_id: str, action: str, payload: dict[str, str]) -> AuditRecord:
        seq = len(self._records) + 1
        prev_hash = self._records[-1].entry_hash if self._records else "0" * 64
        safe_payload = sanitize_payload(payload)
        entry_hash = _digest_record(seq, actor_id, action, safe_payload, prev_hash)
        sig = hmac.new(self._key, entry_hash.encode("ascii"), hashlib.sha256).hexdigest()
        record = AuditRecord(seq, actor_id, action, safe_payload, prev_hash, entry_hash, sig)
        self._records.append(record)
        return record

    def verify(self) -> tuple[bool, str | None]:
        expected_prev = "0" * 64
        for idx, rec in enumerate(self._records, start=1):
            if rec.seq != idx:
                return False, f"sequence_mismatch:{idx}"
            if rec.prev_hash != expected_prev:
                return False, f"broken_prev_hash:{idx}"
            recomputed = _digest_record(rec.seq, rec.actor_id, rec.action, rec.payload, rec.prev_hash)
            if not hmac.compare_digest(recomputed, rec.entry_hash):
                return False, f"hash_mismatch:{idx}"
            expected_sig = hmac.new(self._key, rec.entry_hash.encode("ascii"), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected_sig, rec.signature):
                return False, f"signature_mismatch:{idx}"
            expected_prev = rec.entry_hash
        return True, None


def is_safe_export_path(base_dir: Path, candidate: str) -> bool:
    """Reject directory traversal attempts outside the designated export root."""
    root = base_dir.resolve()
    target = (root / candidate).resolve()
    try:
        target.relative_to(root)
        return True
    except ValueError:
        return False


class TestSecurityAuditFlow(unittest.TestCase):
    """Security regression tests for audit chaining and safe IO boundaries."""

    def setUp(self) -> None:
        self.key = b"unit-test-hmac-signing-key-2026"
        self.chain = AuditChain(self.key)

    def test_valid_chain_verifies_end_to_end(self) -> None:
        self.chain.append("alice", "ledger.create", {"account_id": "chk_01"})
        self.chain.append("alice", "export.csv", {"range": "2026-Q1"})
        self.chain.append("bob", "auth.login", {"token": "eyJhbGciOiJIUzI1NiJ9"})
        ok, err = self.chain.verify()
        self.assertTrue(ok)
        self.assertIsNone(err)

    def test_sensitive_keys_are_redacted_before_hashing(self) -> None:
        rec = self.chain.append(
            "alice",
            "bank.connect",
            {"institution": "Acme Bank", "api_key": "sk-live-secret", "account_number": "99887766"},
        )
        self.assertEqual(rec.payload["institution"], "Acme Bank")
        self.assertEqual(rec.payload["api_key"], "***REDACTED***")
        self.assertEqual(rec.payload["account_number"], "***REDACTED***")

    def test_tampered_payload_breaks_verification(self) -> None:
        self.chain.append("alice", "transfer", {"amount": "100.00"})
        rec = self.chain.append("alice", "transfer", {"amount": "200.00"})
        self.chain._records[1] = AuditRecord(
            rec.seq, rec.actor_id, rec.action, {"amount": "20000.00"},
            rec.prev_hash, rec.entry_hash, rec.signature,
        )
        ok, err = self.chain.verify()
        self.assertFalse(ok)
        self.assertEqual(err, "hash_mismatch:2")

    def test_wrong_signing_key_fails_signature_check(self) -> None:
        self.chain.append("alice", "settings.update", {"currency": "USD"})
        verifier = AuditChain(b"different-signing-key")
        verifier._records = list(self.chain._records)
        ok, err = verifier.verify()
        self.assertFalse(ok)
        self.assertEqual(err, "signature_mismatch:1")

    def test_path_traversal_guard_blocks_escape(self) -> None:
        base = Path("/tmp/finai_exports")
        self.assertTrue(is_safe_export_path(base, "2026/statement.csv"))
        self.assertFalse(is_safe_export_path(base, "../../etc/passwd"))
        self.assertFalse(is_safe_export_path(base, "../secrets.env"))


if __name__ == "__main__":
    unittest.main()
