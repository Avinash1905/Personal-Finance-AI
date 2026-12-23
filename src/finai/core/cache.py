"""Thread-safe LRU/TTL cache and deterministic SHA-256 content hashing."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from functools import wraps
from typing import TYPE_CHECKING, Any, Generic, TypeVar

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

T = TypeVar("T")
F = TypeVar("F", bound="Callable[..., Any]")


@dataclass(frozen=True, slots=True)
class CacheStats:
    """Snapshot of cache hit/miss/eviction metrics."""

    size: int
    max_size: int
    hits: int
    misses: int
    evictions: int
    expirations: int

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return (self.hits / total) if total else 0.0


@dataclass(slots=True)
class _CacheEntry(Generic[T]):
    value: T
    expires_at: float | None


class LRUTTLCache(Generic[T]):
    """Bounded least-recently-used cache with per-entry TTL expiration."""

    def __init__(
        self,
        max_size: int = 1024,
        default_ttl_seconds: float | None = 300.0,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_size < 1:
            raise ValueError("max_size must be >= 1")
        if default_ttl_seconds is not None and default_ttl_seconds <= 0:
            raise ValueError("default_ttl_seconds must be > 0 or None")
        self.max_size = max_size
        self.default_ttl_seconds = default_ttl_seconds
        self._clock = clock
        self._lock = threading.RLock()
        self._items: OrderedDict[str, _CacheEntry[T]] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._expirations = 0

    def _is_expired(self, entry: _CacheEntry[T], now: float) -> bool:
        return entry.expires_at is not None and now >= entry.expires_at

    def get(self, key: str, default: T | None = None) -> T | None:
        """Fetch a cached value, promoting it as most-recently used."""
        with self._lock:
            entry = self._items.get(key)
            if entry is None:
                self._misses += 1
                return default
            if self._is_expired(entry, self._clock()):
                del self._items[key]
                self._expirations += 1
                self._misses += 1
                return default
            self._items.move_to_end(key)
            self._hits += 1
            return entry.value

    def set(self, key: str, value: T, *, ttl_seconds: float | None = None) -> None:
        """Insert or update ``key`` with optional TTL override."""
        ttl = self.default_ttl_seconds if ttl_seconds is None else ttl_seconds
        if ttl is not None and ttl <= 0:
            self.delete(key)
            return
        expires_at = (self._clock() + ttl) if ttl is not None else None
        with self._lock:
            if key in self._items:
                self._items[key] = _CacheEntry(value=value, expires_at=expires_at)
                self._items.move_to_end(key)
                return
            while len(self._items) >= self.max_size:
                self._items.popitem(last=False)
                self._evictions += 1
            self._items[key] = _CacheEntry(value=value, expires_at=expires_at)

    def get_or_set(
        self,
        key: str,
        factory: Callable[[], T],
        *,
        ttl_seconds: float | None = None,
    ) -> T:
        """Return cached value or compute, store, and return via ``factory``."""
        with self._lock:
            entry = self._items.get(key)
            now = self._clock()
            if entry is not None and not self._is_expired(entry, now):
                self._items.move_to_end(key)
                self._hits += 1
                return entry.value
            if entry is not None:
                del self._items[key]
                self._expirations += 1
            self._misses += 1
            value = factory()
            self.set(key, value, ttl_seconds=ttl_seconds)
            return value

    def delete(self, key: str) -> bool:
        with self._lock:
            return self._items.pop(key, None) is not None

    def invalidate_prefix(self, prefix: str) -> int:
        """Remove all keys starting with ``prefix`` and return the count deleted."""
        with self._lock:
            victims = [k for k in self._items if k.startswith(prefix)]
            for key in victims:
                del self._items[key]
            return len(victims)

    def prune_expired(self) -> int:
        """Actively purge all expired entries."""
        now = self._clock()
        with self._lock:
            expired = [k for k, v in self._items.items() if self._is_expired(v, now)]
            for key in expired:
                del self._items[key]
            self._expirations += len(expired)
            return len(expired)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def stats(self) -> CacheStats:
        with self._lock:
            return CacheStats(
                size=len(self._items),
                max_size=self.max_size,
                hits=self._hits,
                misses=self._misses,
                evictions=self._evictions,
                expirations=self._expirations,
            )

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        with self._lock:
            entry = self._items.get(key)
            if entry is None:
                return False
            if self._is_expired(entry, self._clock()):
                del self._items[key]
                self._expirations += 1
                return False
            return True

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)


def content_hash(data: bytes | str, *, algorithm: str = "sha256") -> str:
    """Compute a deterministic hex digest for bytes or UTF-8 text."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    hasher = hashlib.new(algorithm)
    hasher.update(raw)
    return hasher.hexdigest()


def canonical_json_hash(payload: Any, *, algorithm: str = "sha256") -> str:
    """Hash a JSON-serializable structure independent of dict key order."""
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return content_hash(serialized, algorithm=algorithm)


def file_checksum(path: Path, *, algorithm: str = "sha256", chunk_size: int = 65536) -> str:
    """Stream a file in fixed-size chunks to produce its cryptographic digest."""
    hasher = hashlib.new(algorithm)
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            hasher.update(chunk)
    return hasher.hexdigest()


def cached(
    cache: LRUTTLCache[Any],
    *,
    key_prefix: str = "",
    ttl_seconds: float | None = None,
) -> Callable[[F], F]:
    """Memoize a callable inside ``cache`` using canonicalized argument hashes."""

    def decorator(func: F) -> F:
        prefix = key_prefix or f"{func.__module__}.{func.__qualname__}"

        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            arg_digest = canonical_json_hash({"args": args, "kwargs": kwargs})
            cache_key = f"{prefix}:{arg_digest}"
            return cache.get_or_set(
                cache_key,
                lambda: func(*args, **kwargs),
                ttl_seconds=ttl_seconds,
            )

        return wrapper  # type: ignore[return-value]

    return decorator


__all__ = [
    "CacheStats",
    "LRUTTLCache",
    "cached",
    "canonical_json_hash",
    "content_hash",
    "file_checksum",
]
