"""Strongly typed application settings loaded from environment variables.

Supports zero-dependency stdlib operation with frozen dataclasses, explicit
validation, secret redaction in string representations, and optional `.env`
file parsing. If ``pydantic`` is installed it is exposed via
``PYDANTIC_AVAILABLE`` for downstream schema adapters.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

try:
    import pydantic as _pydantic  # noqa: F401

    PYDANTIC_AVAILABLE = True
except ImportError:  # pragma: no cover - optional dependency
    PYDANTIC_AVAILABLE = False

if TYPE_CHECKING:
    from collections.abc import Mapping

_TRUE_VALUES = frozenset({"1", "true", "yes", "on", "y"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off", "n"})


class Environment(StrEnum):
    """Runtime deployment environment."""

    DEVELOPMENT = "development"
    TESTING = "testing"
    STAGING = "staging"
    PRODUCTION = "production"


def _mask_secret(value: str | None) -> str:
    """Return a masked representation safe for logs and tracebacks."""
    if not value:
        return "<unset>"
    if len(value) <= 4:
        return "****"
    return f"****{value[-4:]}"


def _parse_bool(raw: str | None, default: bool, key: str) -> bool:
    if raw is None or raw.strip() == "":
        return default
    normalized = raw.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ValueError(f"Invalid boolean for {key}: {raw!r}")


def _parse_int(
    raw: str | None,
    default: int,
    key: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    if raw is None or raw.strip() == "":
        value = default
    else:
        try:
            value = int(raw.strip())
        except ValueError as exc:
            raise ValueError(f"Invalid integer for {key}: {raw!r}") from exc
    if minimum is not None and value < minimum:
        raise ValueError(f"{key} must be >= {minimum}, got {value}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{key} must be <= {maximum}, got {value}")
    return value


def _parse_float(raw: str | None, default: float, key: str) -> float:
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid float for {key}: {raw!r}") from exc


def _parse_csv(raw: str | None, default: tuple[str, ...]) -> tuple[str, ...]:
    if raw is None or raw.strip() == "":
        return default
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def parse_dotenv_file(path: Path) -> dict[str, str]:
    """Parse key=value pairs from a simple `.env` file without side effects."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
            val = val[1:-1]
        if key:
            values[key] = val
    return values


@dataclass(frozen=True, slots=True)
class DatabaseSettings:
    """Database connection and pooling settings."""

    url: str = "sqlite:///./data/finai.db"
    pool_size: int = 5
    max_overflow: int = 10
    echo_sql: bool = False
    connect_timeout_seconds: int = 10

    def __post_init__(self) -> None:
        if not self.url:
            raise ValueError("Database URL must not be empty")
        if self.pool_size < 1:
            raise ValueError("pool_size must be >= 1")
        if self.max_overflow < 0:
            raise ValueError("max_overflow must be >= 0")

    def masked_url(self) -> str:
        """Hide credentials embedded inside a database DSN."""
        if "@" not in self.url or "://" not in self.url:
            return self.url
        scheme, rest = self.url.split("://", 1)
        _, host_part = rest.rsplit("@", 1)
        return f"{scheme}://***@{host_part}"


@dataclass(frozen=True, slots=True)
class LLMSettings:
    """Configuration for optional AI categorization and advisory providers."""

    provider: str = "none"
    model: str = "gpt-4o-mini"
    api_key: str | None = field(default=None, repr=False)
    base_url: str | None = None
    timeout_seconds: float = 30.0
    max_retries: int = 2
    temperature: float = 0.0

    def __post_init__(self) -> None:
        if not 0.0 <= self.temperature <= 2.0:
            raise ValueError("temperature must be between 0.0 and 2.0")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be > 0")
        if self.max_retries < 0:
            raise ValueError("max_retries must be >= 0")

    @property
    def enabled(self) -> bool:
        return self.provider.lower() not in {"", "none", "disabled"} and bool(self.api_key)

    def to_safe_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "api_key": _mask_secret(self.api_key),
            "base_url": self.base_url,
            "timeout_seconds": self.timeout_seconds,
            "max_retries": self.max_retries,
            "temperature": self.temperature,
        }


@dataclass(frozen=True, slots=True)
class IngestionSettings:
    """Controls statement import limits, deduplication, and default locale."""

    max_file_bytes: int = 25 * 1024 * 1024
    default_currency: str = "USD"
    default_date_order: str = "MDY"
    dedup_date_window_days: int = 3
    dedup_fuzzy_threshold: float = 0.85
    allowed_extensions: tuple[str, ...] = (".csv", ".ofx", ".qfx", ".qif", ".sta", ".mt940", ".xml")

    def __post_init__(self) -> None:
        if self.max_file_bytes <= 0:
            raise ValueError("max_file_bytes must be > 0")
        if len(self.default_currency) != 3 or not self.default_currency.isalpha():
            raise ValueError(f"Invalid ISO currency code: {self.default_currency!r}")
        if self.default_date_order not in {"MDY", "DMY", "YMD"}:
            raise ValueError(f"Invalid default_date_order: {self.default_date_order!r}")
        if not 0.0 <= self.dedup_fuzzy_threshold <= 1.0:
            raise ValueError("dedup_fuzzy_threshold must be within [0.0, 1.0]")


@dataclass(frozen=True, slots=True)
class SecuritySettings:
    """Security, webhook verification, and PII redaction options."""

    secret_key: str | None = field(default=None, repr=False)
    webhook_secret: str | None = field(default=None, repr=False)
    redact_pii_in_logs: bool = True
    token_ttl_seconds: int = 3600

    def to_safe_dict(self) -> dict[str, Any]:
        return {
            "secret_key": _mask_secret(self.secret_key),
            "webhook_secret": _mask_secret(self.webhook_secret),
            "redact_pii_in_logs": self.redact_pii_in_logs,
            "token_ttl_seconds": self.token_ttl_seconds,
        }


@dataclass(frozen=True, slots=True)
class TelemetrySettings:
    """Logging, metrics, and tracing configuration."""

    log_level: str = "INFO"
    log_json: bool = True
    enable_metrics: bool = True
    enable_tracing: bool = False
    service_name: str = "finai"

    def __post_init__(self) -> None:
        valid = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if self.log_level.upper() not in valid:
            raise ValueError(f"Invalid log_level: {self.log_level!r}")


@dataclass(frozen=True, slots=True)
class AppSettings:
    """Top-level immutable configuration aggregate for FinAI."""

    app_name: str = "finai"
    environment: Environment = Environment.DEVELOPMENT
    debug: bool = False
    base_currency: str = "USD"
    timezone: str = "UTC"
    data_dir: Path = field(default_factory=lambda: Path("./data"))
    database: DatabaseSettings = field(default_factory=DatabaseSettings)
    llm: LLMSettings = field(default_factory=LLMSettings)
    ingestion: IngestionSettings = field(default_factory=IngestionSettings)
    security: SecuritySettings = field(default_factory=SecuritySettings)
    telemetry: TelemetrySettings = field(default_factory=TelemetrySettings)

    def __post_init__(self) -> None:
        if self.environment is Environment.PRODUCTION and self.debug:
            raise ValueError("debug mode must be disabled in production")
        if self.environment is Environment.PRODUCTION and not self.security.secret_key:
            raise ValueError("FINAI_SECRET_KEY is required in production")

    @property
    def is_production(self) -> bool:
        return self.environment is Environment.PRODUCTION

    @property
    def is_testing(self) -> bool:
        return self.environment is Environment.TESTING

    def to_safe_dict(self) -> dict[str, Any]:
        """Serialize settings with all secrets masked for diagnostics."""
        return {
            "app_name": self.app_name,
            "environment": self.environment.value,
            "debug": self.debug,
            "base_currency": self.base_currency,
            "timezone": self.timezone,
            "data_dir": str(self.data_dir),
            "database": {
                "url": self.database.masked_url(),
                "pool_size": self.database.pool_size,
                "max_overflow": self.database.max_overflow,
                "echo_sql": self.database.echo_sql,
            },
            "llm": self.llm.to_safe_dict(),
            "ingestion": {
                "max_file_bytes": self.ingestion.max_file_bytes,
                "default_currency": self.ingestion.default_currency,
                "default_date_order": self.ingestion.default_date_order,
                "dedup_date_window_days": self.ingestion.dedup_date_window_days,
                "dedup_fuzzy_threshold": self.ingestion.dedup_fuzzy_threshold,
            },
            "security": self.security.to_safe_dict(),
            "telemetry": {
                "log_level": self.telemetry.log_level,
                "log_json": self.telemetry.log_json,
                "enable_metrics": self.telemetry.enable_metrics,
                "enable_tracing": self.telemetry.enable_tracing,
                "service_name": self.telemetry.service_name,
            },
        }


def load_settings(
    env: Mapping[str, str] | None = None,
    *,
    prefix: str = "FINAI_",
    dotenv_path: Path | None = None,
) -> AppSettings:
    """Build validated ``AppSettings`` from environment variables.

    Variables in ``env`` (default ``os.environ``) take precedence over values
    loaded from ``dotenv_path`` when provided.
    """
    merged: dict[str, str] = {}
    if dotenv_path is not None:
        merged.update(parse_dotenv_file(dotenv_path))
    source = os.environ if env is None else env
    merged.update(source)

    def get(name: str, default: str | None = None) -> str | None:
        return merged.get(f"{prefix}{name}", default)

    raw_env = (get("ENV", Environment.DEVELOPMENT.value) or "development").strip().lower()
    try:
        environment = Environment(raw_env)
    except ValueError as exc:
        valid = ", ".join(item.value for item in Environment)
        raise ValueError(f"Invalid {prefix}ENV={raw_env!r}; expected one of {valid}") from exc

    base_currency = (get("BASE_CURRENCY", "USD") or "USD").strip().upper()
    db_settings = DatabaseSettings(
        url=get("DB_URL", "sqlite:///./data/finai.db") or "sqlite:///./data/finai.db",
        pool_size=_parse_int(get("DB_POOL_SIZE"), 5, f"{prefix}DB_POOL_SIZE", minimum=1),
        max_overflow=_parse_int(get("DB_MAX_OVERFLOW"), 10, f"{prefix}DB_MAX_OVERFLOW", minimum=0),
        echo_sql=_parse_bool(get("DB_ECHO_SQL"), False, f"{prefix}DB_ECHO_SQL"),
        connect_timeout_seconds=_parse_int(
            get("DB_CONNECT_TIMEOUT"), 10, f"{prefix}DB_CONNECT_TIMEOUT", minimum=1
        ),
    )
    llm_settings = LLMSettings(
        provider=(get("LLM_PROVIDER", "none") or "none").strip(),
        model=(get("LLM_MODEL", "gpt-4o-mini") or "gpt-4o-mini").strip(),
        api_key=get("LLM_API_KEY"),
        base_url=get("LLM_BASE_URL"),
        timeout_seconds=_parse_float(get("LLM_TIMEOUT"), 30.0, f"{prefix}LLM_TIMEOUT"),
        max_retries=_parse_int(get("LLM_MAX_RETRIES"), 2, f"{prefix}LLM_MAX_RETRIES", minimum=0),
        temperature=_parse_float(get("LLM_TEMPERATURE"), 0.0, f"{prefix}LLM_TEMPERATURE"),
    )
    ingestion_settings = IngestionSettings(
        max_file_bytes=_parse_int(
            get("MAX_FILE_BYTES"), 25 * 1024 * 1024, f"{prefix}MAX_FILE_BYTES", minimum=1
        ),
        default_currency=(get("DEFAULT_CURRENCY", base_currency) or base_currency).strip().upper(),
        default_date_order=(get("DEFAULT_DATE_ORDER", "MDY") or "MDY").strip().upper(),
        dedup_date_window_days=_parse_int(
            get("DEDUP_WINDOW_DAYS"), 3, f"{prefix}DEDUP_WINDOW_DAYS", minimum=0
        ),
        dedup_fuzzy_threshold=_parse_float(
            get("DEDUP_THRESHOLD"), 0.85, f"{prefix}DEDUP_THRESHOLD"
        ),
        allowed_extensions=_parse_csv(
            get("ALLOWED_EXTENSIONS"),
            (".csv", ".ofx", ".qfx", ".qif", ".sta", ".mt940", ".xml"),
        ),
    )
    security_settings = SecuritySettings(
        secret_key=get("SECRET_KEY"),
        webhook_secret=get("WEBHOOK_SECRET"),
        redact_pii_in_logs=_parse_bool(get("REDACT_PII"), True, f"{prefix}REDACT_PII"),
        token_ttl_seconds=_parse_int(get("TOKEN_TTL"), 3600, f"{prefix}TOKEN_TTL", minimum=60),
    )
    telemetry_settings = TelemetrySettings(
        log_level=(get("LOG_LEVEL", "INFO") or "INFO").strip().upper(),
        log_json=_parse_bool(get("LOG_JSON"), True, f"{prefix}LOG_JSON"),
        enable_metrics=_parse_bool(get("ENABLE_METRICS"), True, f"{prefix}ENABLE_METRICS"),
        enable_tracing=_parse_bool(get("ENABLE_TRACING"), False, f"{prefix}ENABLE_TRACING"),
        service_name=(get("SERVICE_NAME", "finai") or "finai").strip(),
    )
    return AppSettings(
        app_name=(get("APP_NAME", "finai") or "finai").strip(),
        environment=environment,
        debug=_parse_bool(get("DEBUG"), False, f"{prefix}DEBUG"),
        base_currency=base_currency,
        timezone=(get("TIMEZONE", "UTC") or "UTC").strip(),
        data_dir=Path(get("DATA_DIR", "./data") or "./data"),
        database=db_settings,
        llm=llm_settings,
        ingestion=ingestion_settings,
        security=security_settings,
        telemetry=telemetry_settings,
    )


__all__ = [
    "PYDANTIC_AVAILABLE",
    "AppSettings",
    "DatabaseSettings",
    "Environment",
    "IngestionSettings",
    "LLMSettings",
    "SecuritySettings",
    "TelemetrySettings",
    "load_settings",
    "parse_dotenv_file",
]
