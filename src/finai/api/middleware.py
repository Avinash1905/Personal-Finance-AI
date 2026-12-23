"""API middleware utilities for rate limiting, CORS, and request tracing.

Core logic is framework-agnostic so it can be unit-tested and reused outside
FastAPI/Starlette environments.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import logging
import threading
import time
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple
import uuid

logger = logging.getLogger("finai.api.middleware")


@dataclass(frozen=True)
class CORSConfig:
    """Allowed cross-origin settings for the HTTP API."""

    allow_origins: Tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")
    allow_credentials: bool = True
    allow_methods: Tuple[str, ...] = ("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")
    allow_headers: Tuple[str, ...] = ("Authorization", "Content-Type", "X-Request-ID", "X-API-Key")
    expose_headers: Tuple[str, ...] = ("X-Request-ID", "X-RateLimit-Remaining", "X-Process-Time-Ms")
    max_age: int = 600

    def as_kwargs(self) -> Dict[str, Any]:
        return {
            "allow_origins": list(self.allow_origins),
            "allow_credentials": self.allow_credentials,
            "allow_methods": list(self.allow_methods),
            "allow_headers": list(self.allow_headers),
            "expose_headers": list(self.expose_headers),
            "max_age": self.max_age,
        }


@dataclass(frozen=True)
class RateLimitDecision:
    """Result of evaluating a client request against the rate limiter."""

    allowed: bool
    remaining: int
    limit: int
    reset_after_seconds: float
    client_key: str

    def to_headers(self) -> Dict[str, str]:
        headers = {
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": str(max(0, self.remaining)),
            "X-RateLimit-Reset": f"{max(0.0, self.reset_after_seconds):.2f}",
        }
        if not self.allowed:
            headers["Retry-After"] = str(max(1, int(self.reset_after_seconds + 0.999)))
        return headers


class TokenBucketLimiter:
    """Thread-safe token-bucket rate limiter keyed by client IP or API key."""

    def __init__(
        self,
        capacity: int = 120,
        refill_per_second: float = 2.0,
        clock: Callable[[], float] = time.monotonic,
        stale_after_seconds: float = 600.0,
    ) -> None:
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        if refill_per_second <= 0:
            raise ValueError("refill_per_second must be positive")
        self.capacity = int(capacity)
        self.refill_per_second = float(refill_per_second)
        self._clock = clock
        self._stale_after = stale_after_seconds
        self._lock = threading.Lock()
        self._buckets: Dict[str, Tuple[float, float]] = {}

    def check(self, client_key: str, cost: float = 1.0) -> RateLimitDecision:
        """Consume ``cost`` tokens for ``client_key`` if available."""
        if cost <= 0:
            raise ValueError("cost must be positive")
        now = self._clock()
        with self._lock:
            tokens, last_ts = self._buckets.get(client_key, (float(self.capacity), now))
            elapsed = max(0.0, now - last_ts)
            tokens = min(float(self.capacity), tokens + elapsed * self.refill_per_second)
            if tokens >= cost:
                tokens -= cost
                self._buckets[client_key] = (tokens, now)
                return RateLimitDecision(
                    allowed=True,
                    remaining=int(tokens),
                    limit=self.capacity,
                    reset_after_seconds=(self.capacity - tokens) / self.refill_per_second,
                    client_key=client_key,
                )
            self._buckets[client_key] = (tokens, now)
            wait = (cost - tokens) / self.refill_per_second
            return RateLimitDecision(
                allowed=False,
                remaining=0,
                limit=self.capacity,
                reset_after_seconds=wait,
                client_key=client_key,
            )

    def prune_stale(self) -> int:
        """Evict inactive client buckets to bound memory usage."""
        now = self._clock()
        with self._lock:
            stale_keys = [k for k, (_, ts) in self._buckets.items() if now - ts > self._stale_after]
            for key in stale_keys:
                del self._buckets[key]
            return len(stale_keys)


@dataclass
class RequestContext:
    """Per-request metadata emitted to structured logs and response headers."""

    request_id: str
    method: str
    path: str
    client_ip: str
    started_at: float = field(default_factory=time.perf_counter)

    @property
    def elapsed_ms(self) -> float:
        return (time.perf_counter() - self.started_at) * 1000.0


def build_security_headers() -> Dict[str, str]:
    """Return baseline hardened HTTP response headers."""
    return {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Cache-Control": "no-store",
        "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    }


def extract_client_key(headers: Dict[str, str], remote_addr: Optional[str]) -> str:
    """Prefer API key hash hint or forwarded address, falling back to socket IP."""
    api_key = headers.get("x-api-key")
    if api_key:
        return f"key:{api_key[:8]}"
    forwarded = headers.get("x-forwarded-for")
    if forwarded:
        return f"ip:{forwarded.split(',')[0].strip()}"
    return f"ip:{remote_addr or 'unknown'}"


def register_middlewares(
    app: Any,
    cors_config: CORSConfig,
    limiter: TokenBucketLimiter,
    exempt_paths: Tuple[str, ...] = ("/health", "/ready"),
) -> None:
    """Attach CORS, security headers, tracing, and rate limiting to a FastAPI app."""
    try:
        from fastapi import Request
        from fastapi.middleware.cors import CORSMiddleware
        from fastapi.responses import JSONResponse
    except ImportError:  # pragma: no cover - optional dependency
        logger.debug("FastAPI not installed; skipping middleware registration")
        return

    app.add_middleware(CORSMiddleware, **cors_config.as_kwargs())
    recent_latencies: Deque[float] = deque(maxlen=500)
    app.state.recent_latencies_ms = recent_latencies

    @app.middleware("http")
    async def request_guard_middleware(request: Request, call_next: Callable[[Request], Any]) -> Any:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        client_ip = request.client.host if request.client else "unknown"
        ctx = RequestContext(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
            client_ip=client_ip,
        )
        request.state.request_id = request_id
        security_headers = build_security_headers()

        if ctx.path not in exempt_paths:
            hdrs = {k.lower(): v for k, v in request.headers.items()}
            decision = limiter.check(extract_client_key(hdrs, client_ip))
            if not decision.allowed:
                headers = {**security_headers, **decision.to_headers(), "X-Request-ID": request_id}
                return JSONResponse(
                    status_code=429,
                    content={"error": "rate_limit_exceeded", "request_id": request_id},
                    headers=headers,
                )
            rate_headers = decision.to_headers()
        else:
            rate_headers = {}

        response = await call_next(request)
        elapsed_ms = ctx.elapsed_ms
        recent_latencies.append(elapsed_ms)
        response.headers.update(security_headers)
        response.headers.update(rate_headers)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.2f}"
        logger.info(
            "http_request id=%s method=%s path=%s status=%s ms=%.2f",
            request_id,
            ctx.method,
            ctx.path,
            getattr(response, "status_code", 0),
            elapsed_ms,
        )
        return response
