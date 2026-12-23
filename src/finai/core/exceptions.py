"""Structured domain exception hierarchy and machine-readable error codes."""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    """Canonical error codes emitted across FinAI modules."""

    INTERNAL_ERROR = "FINAI_INTERNAL_ERROR"
    CONFIGURATION_ERROR = "FINAI_CONFIGURATION_ERROR"
    VALIDATION_ERROR = "FINAI_VALIDATION_ERROR"
    CURRENCY_MISMATCH = "FINAI_CURRENCY_MISMATCH"
    FX_RATE_NOT_FOUND = "FINAI_FX_RATE_NOT_FOUND"
    LEDGER_IMBALANCE = "FINAI_LEDGER_IMBALANCE"
    JOURNAL_ALREADY_POSTED = "FINAI_JOURNAL_ALREADY_POSTED"
    ACCOUNT_NOT_FOUND = "FINAI_ACCOUNT_NOT_FOUND"
    ACCOUNT_DUPLICATE = "FINAI_ACCOUNT_DUPLICATE"
    TRANSACTION_NOT_FOUND = "FINAI_TRANSACTION_NOT_FOUND"
    DUPLICATE_TRANSACTION = "FINAI_DUPLICATE_TRANSACTION"
    BUDGET_EXCEEDED = "FINAI_BUDGET_EXCEEDED"
    INGESTION_ERROR = "FINAI_INGESTION_ERROR"
    STATEMENT_PARSE_ERROR = "FINAI_STATEMENT_PARSE_ERROR"
    UNSUPPORTED_FORMAT = "FINAI_UNSUPPORTED_FORMAT"
    FILE_TOO_LARGE = "FINAI_FILE_TOO_LARGE"
    CONNECTOR_ERROR = "FINAI_CONNECTOR_ERROR"
    WEBHOOK_VERIFICATION_FAILED = "FINAI_WEBHOOK_VERIFICATION_FAILED"
    RATE_LIMITED = "FINAI_RATE_LIMITED"
    AUTHENTICATION_ERROR = "FINAI_AUTHENTICATION_ERROR"
    AUTHORIZATION_ERROR = "FINAI_AUTHORIZATION_ERROR"
    CACHE_ERROR = "FINAI_CACHE_ERROR"
    STORAGE_ERROR = "FINAI_STORAGE_ERROR"


class FinAIError(Exception):
    """Base exception for all structured FinAI domain errors."""

    default_code: ErrorCode = ErrorCode.INTERNAL_ERROR
    default_http_status: int = 500
    default_retryable: bool = False

    def __init__(
        self,
        message: str,
        *,
        code: ErrorCode | None = None,
        context: dict[str, Any] | None = None,
        http_status: int | None = None,
        retryable: bool | None = None,
        cause: Exception | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.default_code
        self.context: dict[str, Any] = dict(context) if context else {}
        self.http_status = http_status if http_status is not None else self.default_http_status
        self.retryable = retryable if retryable is not None else self.default_retryable
        if cause is not None:
            self.__cause__ = cause

    def with_context(self, **extra: Any) -> FinAIError:
        """Attach additional diagnostic key-value pairs and return ``self``."""
        self.context.update(extra)
        return self

    def to_dict(self) -> dict[str, Any]:
        """Serialize into a JSON-safe error envelope."""
        payload: dict[str, Any] = {
            "error": self.__class__.__name__,
            "code": self.code.value,
            "message": self.message,
            "http_status": self.http_status,
            "retryable": self.retryable,
        }
        if self.context:
            payload["context"] = self.context
        return payload

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}(code={self.code.value!r}, "
            f"message={self.message!r}, retryable={self.retryable})"
        )


class ConfigurationError(FinAIError):
    """Raised when application settings are missing or invalid."""

    default_code = ErrorCode.CONFIGURATION_ERROR
    default_http_status = 500


class ValidationError(FinAIError):
    """Raised when domain inputs violate invariants or schema constraints."""

    default_code = ErrorCode.VALIDATION_ERROR
    default_http_status = 422

    def __init__(
        self,
        message: str,
        *,
        field: str | None = None,
        value: Any = None,
        **kwargs: Any,
    ) -> None:
        context = dict(kwargs.pop("context", None) or {})
        if field is not None:
            context["field"] = field
        if value is not None:
            context["value"] = repr(value)
        super().__init__(message, context=context, **kwargs)


class CurrencyMismatchError(ValidationError):
    """Raised when combining amounts with incompatible ISO 4217 currencies."""

    default_code = ErrorCode.CURRENCY_MISMATCH
    default_http_status = 400

    def __init__(self, expected: str, actual: str, **kwargs: Any) -> None:
        super().__init__(
            f"Currency mismatch: expected {expected}, got {actual}",
            context={"expected": expected, "actual": actual},
            **kwargs,
        )


class FXRateNotFoundError(FinAIError):
    """Raised when no direct, inverse, or triangulated FX quote exists."""

    default_code = ErrorCode.FX_RATE_NOT_FOUND
    default_http_status = 404

    def __init__(self, base: str, quote: str, **kwargs: Any) -> None:
        super().__init__(
            f"FX rate not found for pair {base}/{quote}",
            context={"base": base, "quote": quote},
            **kwargs,
        )


class LedgerImbalanceError(FinAIError):
    """Raised when a journal entry's debits do not equal its credits."""

    default_code = ErrorCode.LEDGER_IMBALANCE
    default_http_status = 422

    def __init__(self, debits: str, credits: str, currency: str, **kwargs: Any) -> None:
        super().__init__(
            f"Unbalanced journal entry in {currency}: debits={debits}, credits={credits}",
            context={"debits": debits, "credits": credits, "currency": currency},
            **kwargs,
        )


class AccountNotFoundError(FinAIError):
    """Raised when referencing an unregistered account identifier."""

    default_code = ErrorCode.ACCOUNT_NOT_FOUND
    default_http_status = 404

    def __init__(self, account_id: str, **kwargs: Any) -> None:
        super().__init__(
            f"Account not found: {account_id}",
            context={"account_id": account_id},
            **kwargs,
        )


class DuplicateAccountError(FinAIError):
    """Raised when attempting to register an account ID that already exists."""

    default_code = ErrorCode.ACCOUNT_DUPLICATE
    default_http_status = 409


class DuplicateTransactionError(FinAIError):
    """Raised when rejecting an already-ingested transaction."""

    default_code = ErrorCode.DUPLICATE_TRANSACTION
    default_http_status = 409

    def __init__(self, external_id: str, **kwargs: Any) -> None:
        super().__init__(
            f"Duplicate transaction detected: {external_id}",
            context={"external_id": external_id},
            **kwargs,
        )


class BudgetExceededError(FinAIError):
    """Raised when a strict budget policy rejects an overspend."""

    default_code = ErrorCode.BUDGET_EXCEEDED
    default_http_status = 422


class IngestionError(FinAIError):
    """Base error for statement and alert ingestion failures."""

    default_code = ErrorCode.INGESTION_ERROR
    default_http_status = 400


class StatementParseError(IngestionError):
    """Raised when a statement file cannot be parsed into records."""

    default_code = ErrorCode.STATEMENT_PARSE_ERROR
    default_http_status = 422

    def __init__(
        self,
        message: str,
        *,
        source_format: str | None = None,
        line_number: int | None = None,
        **kwargs: Any,
    ) -> None:
        context = dict(kwargs.pop("context", None) or {})
        if source_format:
            context["source_format"] = source_format
        if line_number is not None:
            context["line_number"] = line_number
        super().__init__(message, context=context, **kwargs)


class UnsupportedFormatError(IngestionError):
    """Raised when no registered importer supports the input format."""

    default_code = ErrorCode.UNSUPPORTED_FORMAT
    default_http_status = 415


class FileTooLargeError(IngestionError):
    """Raised when an uploaded statement exceeds configured byte limits."""

    default_code = ErrorCode.FILE_TOO_LARGE
    default_http_status = 413


class ConnectorError(FinAIError):
    """Raised when an external aggregator or banking API fails."""

    default_code = ErrorCode.CONNECTOR_ERROR
    default_http_status = 502
    default_retryable = True


class WebhookVerificationError(FinAIError):
    """Raised when an incoming webhook signature fails verification."""

    default_code = ErrorCode.WEBHOOK_VERIFICATION_FAILED
    default_http_status = 401


class RateLimitError(ConnectorError):
    """Raised when an upstream provider throttles requests."""

    default_code = ErrorCode.RATE_LIMITED
    default_http_status = 429
    default_retryable = True

    def __init__(
        self,
        message: str = "Upstream rate limit exceeded",
        *,
        retry_after_seconds: float | None = None,
        **kwargs: Any,
    ) -> None:
        context = dict(kwargs.pop("context", None) or {})
        if retry_after_seconds is not None:
            context["retry_after_seconds"] = retry_after_seconds
        super().__init__(message, context=context, **kwargs)


class AuthenticationError(FinAIError):
    """Raised on missing or invalid API credentials."""

    default_code = ErrorCode.AUTHENTICATION_ERROR
    default_http_status = 401


class AuthorizationError(FinAIError):
    """Raised when a principal lacks permission for an operation."""

    default_code = ErrorCode.AUTHORIZATION_ERROR
    default_http_status = 403


class CacheError(FinAIError):
    """Raised on cache backend failures."""

    default_code = ErrorCode.CACHE_ERROR
    default_http_status = 500
    default_retryable = True


class StorageError(FinAIError):
    """Raised on persistence layer failures."""

    default_code = ErrorCode.STORAGE_ERROR
    default_http_status = 500
    default_retryable = True


__all__ = [
    "AccountNotFoundError",
    "AuthenticationError",
    "AuthorizationError",
    "BudgetExceededError",
    "CacheError",
    "ConfigurationError",
    "ConnectorError",
    "CurrencyMismatchError",
    "DuplicateAccountError",
    "DuplicateTransactionError",
    "ErrorCode",
    "FXRateNotFoundError",
    "FileTooLargeError",
    "FinAIError",
    "IngestionError",
    "LedgerImbalanceError",
    "RateLimitError",
    "StatementParseError",
    "StorageError",
    "UnsupportedFormatError",
    "ValidationError",
    "WebhookVerificationError",
]
