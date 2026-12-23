"""FastAPI application factory and runtime dependency container for FinAI."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import os
from typing import Any, Callable, Dict, List, Optional

from finai.api.middleware import CORSConfig, TokenBucketLimiter, register_middlewares

logger = logging.getLogger("finai.api.app")

try:  # pragma: no cover - optional dependency
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse

    _FASTAPI_AVAILABLE = True
except ImportError:  # pragma: no cover - optional dependency
    FastAPI = None  # type: ignore[assignment]
    Request = Any  # type: ignore[assignment]
    JSONResponse = None  # type: ignore[assignment]
    _FASTAPI_AVAILABLE = False


def has_fastapi() -> bool:
    """Return True when FastAPI is importable in the current environment."""
    return _FASTAPI_AVAILABLE


@dataclass
class APIConfig:
    """Configuration for the FinAI HTTP service."""

    title: str = "Personal Finance AI API"
    version: str = "0.1.0"
    environment: str = "development"
    api_prefix: str = "/api/v1"
    debug: bool = False
    rate_limit_capacity: int = 120
    rate_limit_refill_per_sec: float = 2.0
    cors: CORSConfig = field(default_factory=CORSConfig)
    enable_docs: bool = True

    @classmethod
    def from_env(cls) -> "APIConfig":
        """Build configuration from ``FINAI_*`` environment variables."""
        raw_origins = os.getenv("FINAI_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
        origins = tuple(item.strip() for item in raw_origins.split(",") if item.strip())
        env = os.getenv("FINAI_ENV", "development").lower()
        return cls(
            title=os.getenv("FINAI_API_TITLE", "Personal Finance AI API"),
            version=os.getenv("FINAI_API_VERSION", "0.1.0"),
            environment=env,
            api_prefix=os.getenv("FINAI_API_PREFIX", "/api/v1"),
            debug=os.getenv("FINAI_DEBUG", "false").lower() == "true",
            rate_limit_capacity=int(os.getenv("FINAI_RATE_LIMIT_CAPACITY", "120")),
            rate_limit_refill_per_sec=float(os.getenv("FINAI_RATE_LIMIT_REFILL", "2.0")),
            cors=CORSConfig(allow_origins=origins),
            enable_docs=env != "production",
        )


@dataclass
class ServiceContainer:
    """Lightweight in-memory service container attached to ``app.state``."""

    accounts: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    transactions: List[Dict[str, Any]] = field(default_factory=list)
    budgets: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    holdings: List[Dict[str, Any]] = field(default_factory=list)
    alerts: List[Dict[str, Any]] = field(default_factory=list)
    readiness_checks: List[Callable[[], bool]] = field(default_factory=list)

    def is_ready(self) -> bool:
        return all(check() for check in self.readiness_checks)


def _register_core_routes(app: Any, config: APIConfig, container: ServiceContainer) -> None:
    @app.get("/health", tags=["system"])
    def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "service": "finai-api",
            "version": config.version,
            "environment": config.environment,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    @app.get("/ready", tags=["system"])
    def ready() -> Any:
        is_ok = container.is_ready()
        payload = {
            "status": "ready" if is_ok else "degraded",
            "accounts_loaded": len(container.accounts),
            "transactions_loaded": len(container.transactions),
        }
        return JSONResponse(status_code=200 if is_ok else 503, content=payload)


def _register_error_handlers(app: Any) -> None:
    @app.exception_handler(ValueError)
    async def value_error_handler(request: Request, exc: ValueError) -> Any:
        req_id = getattr(request.state, "request_id", None)
        return JSONResponse(
            status_code=400,
            content={"error": "invalid_input", "detail": str(exc), "request_id": req_id},
        )

    @app.exception_handler(KeyError)
    async def key_error_handler(request: Request, exc: KeyError) -> Any:
        req_id = getattr(request.state, "request_id", None)
        return JSONResponse(
            status_code=404,
            content={"error": "not_found", "detail": str(exc), "request_id": req_id},
        )


def _try_include_routers(app: Any, prefix: str) -> None:
    """Attach optional feature routers when available."""
    router_modules = (
        ("finai.api.routes_ledger", "router"),
        ("finai.api.routes_budgets", "router"),
        ("finai.api.routes_portfolio", "router"),
        ("finai.api.routes_advisor", "router"),
    )
    for mod_name, attr in router_modules:
        try:
            module = __import__(mod_name, fromlist=[attr])
            router = getattr(module, attr, None)
            if router is not None:
                app.include_router(router, prefix=prefix)
        except ImportError:
            logger.debug("Optional router module %s unavailable", mod_name)


def create_app(
    config: Optional[APIConfig] = None,
    container: Optional[ServiceContainer] = None,
    limiter: Optional[TokenBucketLimiter] = None,
) -> Any:
    """Create and configure a FastAPI application instance.

    Raises ``RuntimeError`` when FastAPI is not installed.
    """
    if not _FASTAPI_AVAILABLE:
        raise RuntimeError(
            "FastAPI is required to build the HTTP app. Install with: pip install 'finai[api]'"
        )
    cfg = config or APIConfig.from_env()
    svc = container or ServiceContainer()
    rate_limiter = limiter or TokenBucketLimiter(
        capacity=cfg.rate_limit_capacity,
        refill_per_second=cfg.rate_limit_refill_per_sec,
    )
    app = FastAPI(
        title=cfg.title,
        version=cfg.version,
        debug=cfg.debug,
        docs_url="/docs" if cfg.enable_docs else None,
        redoc_url="/redoc" if cfg.enable_docs else None,
    )
    app.state.config = cfg
    app.state.container = svc
    app.state.limiter = rate_limiter

    register_middlewares(app, cfg.cors, rate_limiter)
    _register_error_handlers(app)
    _register_core_routes(app, cfg, svc)
    _try_include_routers(app, cfg.api_prefix)
    return app
