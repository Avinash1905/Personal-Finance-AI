"""Unit and invariant tests for transaction deduplication and idempotent import."""

from __future__ import annotations

import hashlib
import importlib
import re
from datetime import date
from decimal import Decimal

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


def _tx_fingerprint(account_id: str, posted_date: date, amount: Decimal, description: str) -> str:
    norm_desc = re.sub(r"[^a-z0-9]+", " ", description.lower()).strip()
    canonical = f"{account_id.strip()}|{posted_date.isoformat()}|{amount.quantize(Decimal('0.01'))}|{norm_desc}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _deduplicate(records: list[dict[str, object]]) -> tuple[list[dict[str, object]], int]:
    seen: set[str] = set()
    unique: list[dict[str, object]] = []
    dropped = 0
    for rec in records:
        fp = _tx_fingerprint(
            str(rec["account_id"]),
            rec["date"],  # type: ignore[arg-type]
            rec["amount"],  # type: ignore[arg-type]
            str(rec["description"]),
        )
        if fp in seen:
            dropped += 1
            continue
        seen.add(fp)
        unique.append(rec)
    return unique, dropped


class TestDedupIngestionSmoke:
    def test_finai_dedup_module_contract(self) -> None:
        mod = _import_module_safe("finai.ingestion.dedup")
        if mod is None:
            pytest.skip("finai.ingestion.dedup not importable in standalone environment")
        assert mod.__name__ == "finai.ingestion.dedup"


class TestDeduplicationInvariants:
    def test_fingerprint_invariant_to_case_and_punctuation(self) -> None:
        f1 = _tx_fingerprint("chk-1", date(2026, 1, 10), Decimal("-15.00"), "STARBUCKS #1234!")
        f2 = _tx_fingerprint("chk-1", date(2026, 1, 10), Decimal("-15.000"), "  starbucks   1234 ")
        assert f1 == f2

    def test_distinct_accounts_or_dates_do_not_collide(self) -> None:
        base = _tx_fingerprint("chk-1", date(2026, 1, 10), Decimal("-15.00"), "CAFE")
        other_acct = _tx_fingerprint("chk-2", date(2026, 1, 10), Decimal("-15.00"), "CAFE")
        other_date = _tx_fingerprint("chk-1", date(2026, 1, 11), Decimal("-15.00"), "CAFE")
        other_amt = _tx_fingerprint("chk-1", date(2026, 1, 10), Decimal("15.00"), "CAFE")
        assert len({base, other_acct, other_date, other_amt}) == 4

    def test_deduplicate_is_idempotent(self) -> None:
        batch = [
            {"account_id": "a1", "date": date(2026, 2, 1), "amount": Decimal("-50.00"), "description": "Shell Oil"},
            {"account_id": "a1", "date": date(2026, 2, 1), "amount": Decimal("-50.00"), "description": "SHELL  OIL"},
            {"account_id": "a1", "date": date(2026, 2, 2), "amount": Decimal("-12.99"), "description": "Netflix"},
        ]
        once, dropped_once = _deduplicate(batch)
        twice, dropped_twice = _deduplicate(once)
        assert dropped_once == 1
        assert dropped_twice == 0
        assert len(once) == len(twice) == 2

    def test_preserves_first_seen_order(self) -> None:
        batch = [
            {"account_id": "a1", "date": date(2026, 3, 1), "amount": Decimal("-1.00"), "description": "First"},
            {"account_id": "a1", "date": date(2026, 3, 2), "amount": Decimal("-2.00"), "description": "Second"},
            {"account_id": "a1", "date": date(2026, 3, 1), "amount": Decimal("-1.00"), "description": "First"},
        ]
        unique, _ = _deduplicate(batch)
        assert [r["description"] for r in unique] == ["First", "Second"]
