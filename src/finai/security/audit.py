"""Tamper-evident hash-chained audit log and GDPR export/purge utilities."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping

GENESIS_HASH = "0" * 64


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical_json(data: Mapping[str, Any]) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _compute_entry_hash(
    *,
    seq: int,
    event_id: str,
    timestamp: str,
    actor_id: str,
    action: str,
    resource: str,
    details: Mapping[str, Any],
    prev_hash: str,
) -> str:
    material = _canonical_json(
        {
            "seq": seq,
            "event_id": event_id,
            "timestamp": timestamp,
            "actor_id": actor_id,
            "action": action,
            "resource": resource,
            "details": dict(details),
            "prev_hash": prev_hash,
        }
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class AuditEvent:
    """Single immutable record in a SHA-256 hash-chained audit log."""

    seq: int
    event_id: str
    timestamp: str
    actor_id: str
    action: str
    resource: str
    details: dict[str, Any]
    prev_hash: str
    entry_hash: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "event_id": self.event_id,
            "timestamp": self.timestamp,
            "actor_id": self.actor_id,
            "action": self.action,
            "resource": self.resource,
            "details": self.details,
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
        }


@dataclass(frozen=True)
class AuditVerificationResult:
    """Integrity verification outcome across an audit log sequence."""

    valid: bool
    checked_count: int
    broken_at_seq: int | None = None
    reason: str | None = None


@dataclass
class HashChainedAuditLog:
    """Append-only in-memory audit log linked by SHA-256 previous-record hashes."""

    _events: list[AuditEvent] = field(default_factory=list)

    def append(
        self,
        *,
        actor_id: str,
        action: str,
        resource: str,
        details: Mapping[str, Any] | None = None,
        timestamp: str | None = None,
    ) -> AuditEvent:
        seq = len(self._events) + 1
        prev_hash = self._events[-1].entry_hash if self._events else GENESIS_HASH
        ts = timestamp or _utc_now_iso()
        event_id = str(uuid.uuid4())
        payload = dict(details or {})
        entry_hash = _compute_entry_hash(
            seq=seq,
            event_id=event_id,
            timestamp=ts,
            actor_id=actor_id,
            action=action,
            resource=resource,
            details=payload,
            prev_hash=prev_hash,
        )
        event = AuditEvent(
            seq=seq,
            event_id=event_id,
            timestamp=ts,
            actor_id=actor_id,
            action=action,
            resource=resource,
            details=payload,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
        )
        self._events.append(event)
        return event

    @property
    def events(self) -> tuple[AuditEvent, ...]:
        return tuple(self._events)

    def events_for_actor(self, actor_id: str) -> list[AuditEvent]:
        return [e for e in self._events if e.actor_id == actor_id]

    def verify(self) -> AuditVerificationResult:
        """Recompute hashes from genesis to detect any mutation, drop, or reorder."""
        expected_prev = GENESIS_HASH
        for idx, ev in enumerate(self._events, start=1):
            if ev.seq != idx:
                return AuditVerificationResult(
                    valid=False,
                    checked_count=idx - 1,
                    broken_at_seq=ev.seq,
                    reason=f"Sequence gap or reorder: expected {idx}, got {ev.seq}.",
                )
            if ev.prev_hash != expected_prev:
                return AuditVerificationResult(
                    valid=False,
                    checked_count=idx - 1,
                    broken_at_seq=ev.seq,
                    reason="Previous hash mismatch (chain link broken).",
                )
            recomputed = _compute_entry_hash(
                seq=ev.seq,
                event_id=ev.event_id,
                timestamp=ev.timestamp,
                actor_id=ev.actor_id,
                action=ev.action,
                resource=ev.resource,
                details=ev.details,
                prev_hash=ev.prev_hash,
            )
            if recomputed != ev.entry_hash:
                return AuditVerificationResult(
                    valid=False,
                    checked_count=idx - 1,
                    broken_at_seq=ev.seq,
                    reason="Entry hash mismatch (record content tampered).",
                )
            expected_prev = ev.entry_hash

        return AuditVerificationResult(valid=True, checked_count=len(self._events))


@dataclass(frozen=True)
class GDPRPurgeReceipt:
    """Verifiable receipt issued after executing a GDPR Article 17 erasure request."""

    request_id: str
    user_id_hash: str
    executed_at: str
    purged_counts: dict[str, int]
    total_purged: int
    audit_event_hash: str


def _pseudonymize_user_id(user_id: str) -> str:
    return hashlib.sha256(f"gdpr-user:{user_id}".encode("utf-8")).hexdigest()[:16]


def export_user_bundle(
    user_id: str,
    stores: Mapping[str, list[dict[str, Any]]],
    *,
    audit_log: HashChainedAuditLog | None = None,
    user_key: str = "user_id",
) -> dict[str, Any]:
    """Export all records owned by ``user_id`` in a portable JSON-serializable bundle."""
    exported_stores: dict[str, list[dict[str, Any]]] = {}
    record_counts: dict[str, int] = {}

    for store_name, records in sorted(stores.items()):
        matched = [dict(r) for r in records if str(r.get(user_key)) == user_id]
        exported_stores[store_name] = matched
        record_counts[store_name] = len(matched)

    audit_records = [e.to_dict() for e in audit_log.events_for_actor(user_id)] if audit_log else []
    bundle: dict[str, Any] = {
        "schema_version": "1.0",
        "exported_at": _utc_now_iso(),
        "user_id": user_id,
        "record_counts": record_counts,
        "data": exported_stores,
        "audit_events": audit_records,
    }
    digest = hashlib.sha256(_canonical_json(bundle).encode("utf-8")).hexdigest()
    bundle["integrity_sha256"] = digest

    if audit_log is not None:
        audit_log.append(
            actor_id=user_id,
            action="gdpr.export",
            resource=f"user:{_pseudonymize_user_id(user_id)}",
            details={"counts": record_counts, "bundle_sha256": digest},
        )
    return bundle


def purge_user_records(
    user_id: str,
    stores: dict[str, list[dict[str, Any]]],
    *,
    audit_log: HashChainedAuditLog | None = None,
    user_key: str = "user_id",
) -> GDPRPurgeReceipt:
    """Delete all user records from mutable stores and log a pseudonymized erasure receipt."""
    request_id = str(uuid.uuid4())
    user_hash = _pseudonymize_user_id(user_id)
    purged_counts: dict[str, int] = {}
    total_purged = 0

    for store_name in sorted(stores.keys()):
        before = stores[store_name]
        kept = [r for r in before if str(r.get(user_key)) != user_id]
        removed = len(before) - len(kept)
        stores[store_name] = kept
        purged_counts[store_name] = removed
        total_purged += removed

    event_hash = ""
    if audit_log is not None:
        ev = audit_log.append(
            actor_id=f"pseudonym:{user_hash}",
            action="gdpr.purge",
            resource=f"user:{user_hash}",
            details={"request_id": request_id, "purged_counts": purged_counts},
        )
        event_hash = ev.entry_hash

    return GDPRPurgeReceipt(
        request_id=request_id,
        user_id_hash=user_hash,
        executed_at=_utc_now_iso(),
        purged_counts=purged_counts,
        total_purged=total_purged,
        audit_event_hash=event_hash,
    )
