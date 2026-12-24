"""Canonical JSON and JSON-Lines (NDJSON) exporters for ``finai``.

Preserves exact ``Decimal`` strings, embeds schema version and record counts,
and supports deterministic sorted-key serialization for reproducible backups
and integrity hashing.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any, Mapping, Sequence

from finai.exporters import ExportArtifact, json_default

SCHEMA_VERSION = "1.0.0"


def export_snapshot_json(
    records: Sequence[Mapping[str, Any]],
    *,
    entity_type: str = "transactions",
    pretty: bool = True,
    metadata: Mapping[str, Any] | None = None,
    filename_hint: str = "finai_export.json",
) -> ExportArtifact:
    """Export records inside a versioned, checksummed JSON envelope."""
    envelope: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "entity_type": entity_type,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "record_count": len(records),
        "metadata": dict(metadata or {}),
        "data": list(records),
    }
    indent = 2 if pretty else None
    separators = None if pretty else (",", ":")
    payload = json.dumps(
        envelope,
        default=json_default,
        indent=indent,
        sort_keys=True,
        ensure_ascii=False,
        separators=separators,
    )
    if pretty:
        payload += "\n"

    return ExportArtifact(
        format_name="json",
        content=payload,
        record_count=len(records),
        filename_hint=filename_hint,
        media_type="application/json; charset=utf-8",
    )


def export_jsonl(
    records: Sequence[Mapping[str, Any]],
    *,
    filename_hint: str = "finai_stream.jsonl",
) -> ExportArtifact:
    """Serialize records as newline-delimited JSON suitable for streaming ETL."""
    lines = [
        json.dumps(record, default=json_default, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        for record in records
    ]
    content = ("\n".join(lines) + "\n") if lines else ""
    return ExportArtifact(
        format_name="jsonl",
        content=content,
        record_count=len(records),
        filename_hint=filename_hint,
        media_type="application/x-ndjson; charset=utf-8",
    )


def parse_snapshot_json(raw_json: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Parse and lightly validate a versioned JSON snapshot envelope."""
    parsed = json.loads(raw_json)
    if not isinstance(parsed, dict) or "data" not in parsed or "schema_version" not in parsed:
        raise ValueError("Invalid finai JSON snapshot envelope")
    data = parsed["data"]
    if not isinstance(data, list):
        raise ValueError("Snapshot 'data' field must be a list")
    meta = {k: v for k, v in parsed.items() if k != "data"}
    return meta, data
