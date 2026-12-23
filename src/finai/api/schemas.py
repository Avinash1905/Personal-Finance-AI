"""Request and response schemas for the Personal Finance AI API.

Uses Pydantic v2 models when available and provides matching stdlib dataclass
fallbacks so callers and tests work without optional dependencies.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field as dc_field, is_dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional

try:  # pragma: no cover - optional dependency
    from pydantic import BaseModel, ConfigDict, Field, field_validator

    PYDANTIC_AVAILABLE = True
except ImportError:  # pragma: no cover - optional dependency
    BaseModel = object  # type: ignore[assignment]
    ConfigDict = dict  # type: ignore[assignment]
    Field = None  # type: ignore[assignment]
    field_validator = None  # type: ignore[assignment]
    PYDANTIC_AVAILABLE = False


class AccountKind(str, Enum):
    CHECKING = "checking"
    SAVINGS = "savings"
    CREDIT = "credit"
    BROKERAGE = "brokerage"
    RETIREMENT = "retirement"
    LOAN = "loan"


class TransactionDirection(str, Enum):
    DEBIT = "debit"
    CREDIT = "credit"


class AlertSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


def normalize_currency(code: str) -> str:
    """Validate and uppercase an ISO-4217 three-letter currency code."""
    cleaned = code.strip().upper()
    if len(cleaned) != 3 or not cleaned.isalpha():
        raise ValueError(f"Invalid ISO-4217 currency code: {code!r}")
    return cleaned


def validate_positive_amount(value: float | Decimal) -> float:
    """Ensure monetary values are finite and non-negative."""
    numeric = float(value)
    if numeric < 0:
        raise ValueError("Amount must be non-negative")
    return round(numeric, 4)


def dump_model(obj: Any) -> Dict[str, Any]:
    """Serialize a Pydantic model, dataclass, or dict to a JSON-friendly dict."""
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")  # type: ignore[no-any-return]
    if is_dataclass(obj) and not isinstance(obj, type):
        return _jsonify(asdict(obj))
    if isinstance(obj, dict):
        return _jsonify(obj)
    raise TypeError(f"Unsupported schema object: {type(obj).__name__}")


def _jsonify(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {k: _jsonify(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonify(v) for v in value]
    return value


if PYDANTIC_AVAILABLE:  # pragma: no cover - pydantic branch

    class APIModel(BaseModel):
        model_config = ConfigDict(extra="forbid", populate_by_name=True)

    class AccountCreateRequest(APIModel):
        name: str = Field(min_length=1, max_length=120)
        kind: AccountKind = AccountKind.CHECKING
        currency: str = "USD"
        opening_balance: float = 0.0
        institution: Optional[str] = None

        @field_validator("currency")
        @classmethod
        def _check_currency(cls, v: str) -> str:
            return normalize_currency(v)

    class AccountResponse(APIModel):
        id: str
        name: str
        kind: AccountKind
        currency: str
        balance: float
        institution: Optional[str] = None
        updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    class LedgerPostingSchema(APIModel):
        account_id: str
        direction: TransactionDirection
        amount: float = Field(gt=0)
        memo: str = ""

    class TransactionCreateRequest(APIModel):
        account_id: str
        merchant: str = Field(min_length=1, max_length=160)
        amount: float = Field(gt=0)
        direction: TransactionDirection = TransactionDirection.DEBIT
        currency: str = "USD"
        category: str = "uncategorized"
        posted_at: date = Field(default_factory=date.today)
        notes: str = ""
        tags: List[str] = Field(default_factory=list)

        @field_validator("currency")
        @classmethod
        def _check_currency(cls, v: str) -> str:
            return normalize_currency(v)

    class TransactionResponse(APIModel):
        id: str
        account_id: str
        merchant: str
        amount: float
        direction: TransactionDirection
        currency: str
        category: str
        posted_at: date
        confidence: float = 1.0
        is_anomaly: bool = False
        notes: str = ""
        tags: List[str] = Field(default_factory=list)

    class BudgetUpsertRequest(APIModel):
        category: str = Field(min_length=1, max_length=80)
        monthly_limit: float = Field(gt=0)
        rollover_enabled: bool = False
        currency: str = "USD"

        @field_validator("currency")
        @classmethod
        def _check_currency(cls, v: str) -> str:
            return normalize_currency(v)

    class BudgetStatusResponse(APIModel):
        category: str
        monthly_limit: float
        spent: float
        rollover_balance: float = 0.0
        remaining: float = 0.0
        utilization_pct: float = 0.0
        status: str = "on_track"

    class HoldingResponse(APIModel):
        symbol: str
        quantity: float
        avg_cost: float
        market_price: float
        market_value: float
        unrealized_gain: float
        weight_pct: float

    class PortfolioSummaryResponse(APIModel):
        total_value: float
        cost_basis: float
        unrealized_gain: float
        xirr_pct: float
        sharpe_ratio: float
        max_drawdown_pct: float
        holdings: List[HoldingResponse] = Field(default_factory=list)

    class AdvisorQueryRequest(APIModel):
        question: str = Field(min_length=3, max_length=2000)
        include_portfolio: bool = True
        include_budget: bool = True
        session_id: Optional[str] = None

    class AdvisorCitation(APIModel):
        source: str
        snippet: str
        confidence: float = 0.9

    class AdvisorQueryResponse(APIModel):
        session_id: str
        answer: str
        warnings: List[str] = Field(default_factory=list)
        citations: List[AdvisorCitation] = Field(default_factory=list)
        masked_entities: int = 0
        audit_hash: str = ""

    class AlertPayload(APIModel):
        id: str
        severity: AlertSeverity
        title: str
        message: str
        created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

else:

    @dataclass
    class AccountCreateRequest:  # type: ignore[no-redef]
        name: str
        kind: AccountKind = AccountKind.CHECKING
        currency: str = "USD"
        opening_balance: float = 0.0
        institution: Optional[str] = None

        def __post_init__(self) -> None:
            if not self.name.strip():
                raise ValueError("Account name cannot be empty")
            self.currency = normalize_currency(self.currency)

    @dataclass
    class AccountResponse:  # type: ignore[no-redef]
        id: str
        name: str
        kind: AccountKind
        currency: str
        balance: float
        institution: Optional[str] = None
        updated_at: datetime = dc_field(default_factory=lambda: datetime.now(timezone.utc))

    @dataclass
    class LedgerPostingSchema:  # type: ignore[no-redef]
        account_id: str
        direction: TransactionDirection
        amount: float
        memo: str = ""

        def __post_init__(self) -> None:
            if self.amount <= 0:
                raise ValueError("Posting amount must be positive")

    @dataclass
    class TransactionCreateRequest:  # type: ignore[no-redef]
        account_id: str
        merchant: str
        amount: float
        direction: TransactionDirection = TransactionDirection.DEBIT
        currency: str = "USD"
        category: str = "uncategorized"
        posted_at: date = dc_field(default_factory=date.today)
        notes: str = ""
        tags: List[str] = dc_field(default_factory=list)

        def __post_init__(self) -> None:
            if not self.merchant.strip():
                raise ValueError("Merchant cannot be empty")
            if self.amount <= 0:
                raise ValueError("Transaction amount must be positive")
            self.currency = normalize_currency(self.currency)

    @dataclass
    class TransactionResponse:  # type: ignore[no-redef]
        id: str
        account_id: str
        merchant: str
        amount: float
        direction: TransactionDirection
        currency: str
        category: str
        posted_at: date
        confidence: float = 1.0
        is_anomaly: bool = False
        notes: str = ""
        tags: List[str] = dc_field(default_factory=list)

    @dataclass
    class BudgetUpsertRequest:  # type: ignore[no-redef]
        category: str
        monthly_limit: float
        rollover_enabled: bool = False
        currency: str = "USD"

        def __post_init__(self) -> None:
            if self.monthly_limit <= 0:
                raise ValueError("monthly_limit must be positive")
            self.currency = normalize_currency(self.currency)

    @dataclass
    class BudgetStatusResponse:  # type: ignore[no-redef]
        category: str
        monthly_limit: float
        spent: float
        rollover_balance: float = 0.0
        remaining: float = 0.0
        utilization_pct: float = 0.0
        status: str = "on_track"

    @dataclass
    class HoldingResponse:  # type: ignore[no-redef]
        symbol: str
        quantity: float
        avg_cost: float
        market_price: float
        market_value: float
        unrealized_gain: float
        weight_pct: float

    @dataclass
    class PortfolioSummaryResponse:  # type: ignore[no-redef]
        total_value: float
        cost_basis: float
        unrealized_gain: float
        xirr_pct: float
        sharpe_ratio: float
        max_drawdown_pct: float
        holdings: List[HoldingResponse] = dc_field(default_factory=list)

    @dataclass
    class AdvisorQueryRequest:  # type: ignore[no-redef]
        question: str
        include_portfolio: bool = True
        include_budget: bool = True
        session_id: Optional[str] = None

    @dataclass
    class AdvisorCitation:  # type: ignore[no-redef]
        source: str
        snippet: str
        confidence: float = 0.9

    @dataclass
    class AdvisorQueryResponse:  # type: ignore[no-redef]
        session_id: str
        answer: str
        warnings: List[str] = dc_field(default_factory=list)
        citations: List[AdvisorCitation] = dc_field(default_factory=list)
        masked_entities: int = 0
        audit_hash: str = ""

    @dataclass
    class AlertPayload:  # type: ignore[no-redef]
        id: str
        severity: AlertSeverity
        title: str
        message: str
        created_at: datetime = dc_field(default_factory=lambda: datetime.now(timezone.utc))
