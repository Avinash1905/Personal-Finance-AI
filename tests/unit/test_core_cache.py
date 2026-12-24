"""Unit and invariant tests for bounded TTL caching behavior."""

from __future__ import annotations

import hashlib
import importlib
import json
from collections import OrderedDict
from decimal import Decimal
from typing import Any

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


class BoundedTTLCache:
    def __init__(self, max_size: int = 128, default_ttl: float = 300.0) -> None:
        if max_size <= 0:
            raise ValueError("max_size must be positive")
        self.max_size = max_size
        self.default_ttl = default_ttl
        self._store: OrderedDict[str, tuple[Any, float]] = OrderedDict()
        self.hits = 0
        self.misses = 0

    def set(self, key: str, value: Any, now: float, ttl: float | None = None) -> None:
        lifetime = self.default_ttl if ttl is None else ttl
        if lifetime <= 0:
            raise ValueError("ttl must be positive")
        expires_at = now + lifetime
        if key in self._store:
            self._store.move_to_end(key)
        self._store[key] = (value, expires_at)
        while len(self._store) > self.max_size:
            self._store.popitem(last=False)

    def get(self, key: str, now: float) -> Any | None:
        item = self._store.get(key)
        if item is None:
            self.misses += 1
            return None
        value, expires_at = item
        if now >= expires_at:
            del self._store[key]
            self.misses += 1
            return None
        self._store.move_to_end(key)
        self.hits += 1
        return value

    def invalidate_prefix(self, prefix: str) -> int:
        keys = [k for k in self._store if k.startswith(prefix)]
        for k in keys:
            del self._store[k]
        return len(keys)

    def __len__(self) -> int:
        return len(self._store)


def _stable_cache_key(namespace: str, params: dict[str, Any]) -> str:
    payload = json.dumps(params, sort_keys=True, default=str, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return f"{namespace}:{digest}"


class TestCacheModuleSmoke:
    def test_finai_cache_module_contract(self) -> None:
        mod = _import_module_safe("finai.core.cache")
        if mod is None:
            pytest.skip("finai.core.cache not importable in standalone environment")
        assert mod.__name__ == "finai.core.cache"


class TestBoundedTTLCacheInvariants:
    def test_hit_before_expiry_and_miss_at_expiry(self) -> None:
        cache = BoundedTTLCache(max_size=4, default_ttl=60.0)
        cache.set("fx:USD:EUR", Decimal("0.92"), now=100.0)
        assert cache.get("fx:USD:EUR", now=159.9) == Decimal("0.92")
        assert cache.get("fx:USD:EUR", now=160.0) is None
        assert cache.hits == 1
        assert cache.misses == 1

    def test_lru_eviction_retains_recently_read_entries(self) -> None:
        cache = BoundedTTLCache(max_size=2, default_ttl=60.0)
        cache.set("a", 1, now=0.0)
        cache.set("b", 2, now=1.0)
        assert cache.get("a", now=2.0) == 1  # promotes 'a'
        cache.set("c", 3, now=3.0)  # evicts 'b'
        assert cache.get("a", now=4.0) == 1
        assert cache.get("b", now=4.0) is None
        assert cache.get("c", now=4.0) == 3
        assert len(cache) == 2

    def test_overwrite_updates_value_and_ttl(self) -> None:
        cache = BoundedTTLCache(max_size=4, default_ttl=10.0)
        cache.set("net_worth", Decimal("1000.00"), now=0.0)
        cache.set("net_worth", Decimal("1250.00"), now=5.0)
        assert cache.get("net_worth", now=12.0) == Decimal("1250.00")

    def test_prefix_invalidation_isolates_namespaces(self) -> None:
        cache = BoundedTTLCache(max_size=10, default_ttl=60.0)
        cache.set("ledger:acct1", 1, now=0.0)
        cache.set("ledger:acct2", 2, now=0.0)
        cache.set("fx:USD:INR", Decimal("83.40"), now=0.0)
        removed = cache.invalidate_prefix("ledger:")
        assert removed == 2
        assert len(cache) == 1
        assert cache.get("fx:USD:INR", now=1.0) == Decimal("83.40")

    def test_invalid_capacity_and_ttl_rejected(self) -> None:
        with pytest.raises(ValueError, match="max_size"):
            BoundedTTLCache(max_size=0)
        cache = BoundedTTLCache(max_size=2)
        with pytest.raises(ValueError, match="ttl"):
            cache.set("x", 1, now=0.0, ttl=0.0)

    def test_cache_key_is_order_independent(self) -> None:
        k1 = _stable_cache_key("forecast", {"months": 12, "start": "2026-01-01", "rate": Decimal("0.07")})
        k2 = _stable_cache_key("forecast", {"rate": Decimal("0.07"), "start": "2026-01-01", "months": 12})
        k3 = _stable_cache_key("forecast", {"rate": Decimal("0.08"), "start": "2026-01-01", "months": 12})
        assert k1 == k2
        assert k1 != k3
