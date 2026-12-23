"""Structured logging, correlation context propagation, and PII redaction."""

from __future__ import annotations

import json
import logging
import re
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import uuid4

if TYPE_CHECKING:
    from collections.abc import Iterator

correlation_id_var: ContextVar[str | None] = ContextVar("finai_correlation_id", default=None)
request_id_var: ContextVar[str | None] = ContextVar("finai_request_id", default=None)
user_id_var: ContextVar[str | None] = ContextVar("finai_user_id", default=None)
component_var: ContextVar[str | None] = ContextVar("finai_component", default=None)

_REDACTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Potential payment card numbers (13-19 digits, optional spaces/hyphens)
    (re.compile(r"\b(?:\d[ -]?){13,18}\d\b"), "[REDACTED_PAN]"),
    # IBAN-like identifiers
    (re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,26}\b"), "[REDACTED_IBAN]"),
    # US SSN pattern
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    # Bearer tokens / API keys
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._\-]{12,}"), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"]?[^\s,'\"]+"), r"\1=[REDACTED]"),
    # Email addresses
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
)

_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "secret",
        "api_key",
        "apikey",
        "token",
        "access_token",
        "refresh_token",
        "authorization",
        "card_number",
        "pan",
        "cvv",
        "ssn",
        "iban",
        "account_number",
        "webhook_secret",
    }
)

_RESERVED_RECORD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


def redact_text(value: str) -> str:
    """Apply regex-based redaction rules to scrub PII and secrets from text."""
    redacted = value
    for pattern, replacement in _REDACTION_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def sanitize_value(value: Any) -> Any:
    """Recursively sanitize dictionaries, lists, and strings for safe logging."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            key_str = str(key)
            if key_str.lower() in _SENSITIVE_KEYS:
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = sanitize_value(item)
        return sanitized
    if isinstance(value, (list, tuple)):
        return [sanitize_value(item) for item in value]
    return value


def new_correlation_id() -> str:
    """Generate a compact trace/correlation identifier."""
    return uuid4().hex[:16]


def get_correlation_context() -> dict[str, str]:
    """Return currently active correlation context attributes."""
    ctx: dict[str, str] = {}
    if (cid := correlation_id_var.get()) is not None:
        ctx["correlation_id"] = cid
    if (rid := request_id_var.get()) is not None:
        ctx["request_id"] = rid
    if (uid := user_id_var.get()) is not None:
        ctx["user_id"] = uid
    if (comp := component_var.get()) is not None:
        ctx["component"] = comp
    return ctx


@contextmanager
def correlation_context(
    *,
    correlation_id: str | None = None,
    request_id: str | None = None,
    user_id: str | None = None,
    component: str | None = None,
) -> Iterator[str]:
    """Bind correlation metadata for the duration of a context block."""
    cid = correlation_id or correlation_id_var.get() or new_correlation_id()
    bindings: list[tuple[ContextVar[str | None], Any]] = [
        (correlation_id_var, correlation_id_var.set(cid))
    ]
    if request_id is not None:
        bindings.append((request_id_var, request_id_var.set(request_id)))
    if user_id is not None:
        bindings.append((user_id_var, user_id_var.set(user_id)))
    if component is not None:
        bindings.append((component_var, component_var.set(component)))
    try:
        yield cid
    finally:
        for var, token in reversed(bindings):
            var.reset(token)


class RedactingFilter(logging.Filter):
    """Injects correlation metadata and scrubs sensitive data from log records."""

    def __init__(self, *, redact_pii: bool = True) -> None:
        super().__init__()
        self.redact_pii = redact_pii

    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = correlation_id_var.get()
        record.request_id = request_id_var.get()
        record.user_id = user_id_var.get()
        record.component = component_var.get()
        if self.redact_pii:
            rendered = record.getMessage()
            record.msg = redact_text(rendered)
            record.args = ()
        return True


class JSONFormatter(logging.Formatter):
    """Emit single-line structured JSON log records."""

    def __init__(self, *, service_name: str = "finai", redact_pii: bool = True) -> None:
        super().__init__()
        self.service_name = service_name
        self.redact_pii = redact_pii

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "service": self.service_name,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for attr in ("correlation_id", "request_id", "user_id", "component"):
            val = getattr(record, attr, None)
            if val is not None:
                payload[attr] = val

        extras: dict[str, Any] = {}
        for key, value in record.__dict__.items():
            if key in _RESERVED_RECORD_ATTRS or key in {
                "correlation_id",
                "request_id",
                "user_id",
                "component",
            }:
                continue
            extras[key] = sanitize_value(value) if self.redact_pii else value
        if extras:
            payload["extra"] = extras

        if record.exc_info:
            exc_text = self.formatException(record.exc_info)
            payload["exception"] = redact_text(exc_text) if self.redact_pii else exc_text

        return json.dumps(payload, default=str, ensure_ascii=False)


class ConsoleFormatter(logging.Formatter):
    """Compact human-readable formatter for local development."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=UTC).strftime("%H:%M:%S")
        cid = getattr(record, "correlation_id", None)
        cid_part = f" [{cid}]" if cid else ""
        base = f"{ts} {record.levelname:<8} {record.name}{cid_part}: {record.getMessage()}"
        if record.exc_info:
            base = f"{base}\n{self.formatException(record.exc_info)}"
        return base


def configure_logging(
    *,
    level: str = "INFO",
    json_output: bool = True,
    redact_pii: bool = True,
    service_name: str = "finai",
    stream: Any = None,
) -> logging.Logger:
    """Configure the root ``finai`` logger with structured formatting."""
    logger = logging.getLogger("finai")
    logger.setLevel(level.upper())
    logger.handlers.clear()
    logger.propagate = False

    handler = logging.StreamHandler(stream or sys.stdout)
    handler.addFilter(RedactingFilter(redact_pii=redact_pii))
    handler.setFormatter(
        JSONFormatter(service_name=service_name, redact_pii=redact_pii)
        if json_output
        else ConsoleFormatter()
    )
    logger.addHandler(handler)
    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a child logger namespaced under ``finai``."""
    return logging.getLogger(name if name.startswith("finai") else f"finai.{name}")


@contextmanager
def log_execution(
    logger: logging.Logger,
    operation: str,
    *,
    level: int = logging.INFO,
    **fields: Any,
) -> Iterator[None]:
    """Log operation start, completion duration, and failures."""
    start = time.perf_counter()
    logger.log(level, "Starting %s", operation, extra={"operation": operation, **fields})
    try:
        yield
    except Exception:
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.exception(
            "Failed %s after %.2fms",
            operation,
            elapsed_ms,
            extra={"operation": operation, "duration_ms": elapsed_ms, **fields},
        )
        raise
    else:
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.log(
            level,
            "Completed %s in %.2fms",
            operation,
            elapsed_ms,
            extra={"operation": operation, "duration_ms": elapsed_ms, **fields},
        )


__all__ = [
    "ConsoleFormatter",
    "JSONFormatter",
    "RedactingFilter",
    "component_var",
    "configure_logging",
    "correlation_context",
    "correlation_id_var",
    "get_correlation_context",
    "get_logger",
    "log_execution",
    "new_correlation_id",
    "redact_text",
    "request_id_var",
    "sanitize_value",
    "user_id_var",
]
