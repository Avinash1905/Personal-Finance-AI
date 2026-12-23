"""Personal Finance AI HTTP API package.

Provides a FastAPI application factory with clean fallbacks when optional
web dependencies (``fastapi``, ``pydantic``, ``uvicorn``) are not installed.
"""

from __future__ import annotations

from finai.api.app import APIConfig, ServiceContainer, create_app, has_fastapi
from finai.api.middleware import (
    CORSConfig,
    RateLimitDecision,
    RequestContext,
    TokenBucketLimiter,
    build_security_headers,
)

__all__ = [
    "APIConfig",
    "CORSConfig",
    "RateLimitDecision",
    "RequestContext",
    "ServiceContainer",
    "TokenBucketLimiter",
    "build_security_headers",
    "create_app",
    "has_fastapi",
]
