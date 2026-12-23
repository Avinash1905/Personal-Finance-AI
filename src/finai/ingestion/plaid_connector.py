"""Plaid / bank aggregator cursor-sync connector and webhook adapter."""

from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Protocol

from finai.core.exceptions import ConnectorError, RateLimitError, WebhookVerificationError
from finai.core.models import Transaction, TransactionDirection, TransactionStatus

try:
    import plaid as _plaid  # noqa: F401

    PLAID_AVAILABLE = True
except ImportError:  # pragma: no cover - optional dependency
    PLAID_AVAILABLE = False

from finai.core.money import Money

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True, slots=True)
class PlaidConfig:
    """Credentials and sync controls for the Plaid aggregator."""

    client_id: str
    secret: str = field(repr=False)
    environment: str = "sandbox"
    webhook_secret: str | None = field(default=None, repr=False)
    page_size: int = 100
    max_retries: int = 3
    retry_backoff_seconds: float = 0.25

    def __post_init__(self) -> None:
        if not self.client_id or not self.secret:
            raise ValueError("Plaid client_id and secret are required")
        if not 1 <= self.page_size <= 500:
            raise ValueError("page_size must be between 1 and 500")


@dataclass(frozen=True, slots=True)
class SyncPage:
    """Single cursor-paginated response from an aggregator sync endpoint."""

    added: list[dict[str, Any]]
    modified: list[dict[str, Any]]
    removed: list[str]
    next_cursor: str
    has_more: bool


@dataclass(slots=True)
class SyncResult:
    """Normalized delta produced by an incremental cursor sync."""

    added: list[Transaction] = field(default_factory=list)
    modified: list[Transaction] = field(default_factory=list)
    removed_ids: list[str] = field(default_factory=list)
    cursor: str = ""
    pages_fetched: int = 0
    synced_at: datetime = field(default_factory=lambda: datetime.now(tz=UTC))


@dataclass(frozen=True, slots=True)
class PlaidWebhookEvent:
    """Structured representation of an incoming Plaid webhook payload."""

    webhook_type: str
    webhook_code: str
    item_id: str
    new_transactions: int = 0
    error: dict[str, Any] | None = None
    raw_payload: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> PlaidWebhookEvent:
        return cls(
            webhook_type=str(payload.get("webhook_type", "")).upper(),
            webhook_code=str(payload.get("webhook_code", "")).upper(),
            item_id=str(payload.get("item_id", "")),
            new_transactions=int(payload.get("new_transactions", 0) or 0),
            error=payload.get("error"),
            raw_payload=dict(payload),
        )


class PlaidClientProtocol(Protocol):
    """Minimal transport interface allowing real SDK or fake test adapters."""

    def transactions_sync(
        self,
        *,
        access_token: str,
        cursor: str | None,
        count: int,
    ) -> SyncPage: ...


class WebhookVerifier:
    """Timing-safe HMAC-SHA256 webhook signature verifier."""

    def __init__(self, secret: str) -> None:
        if not secret:
            raise ValueError("Webhook secret must not be empty")
        self._secret = secret.encode("utf-8")

    def sign(self, body: bytes) -> str:
        """Compute hex HMAC-SHA256 digest for testing or outbound signing."""
        return hmac.new(self._secret, body, hashlib.sha256).hexdigest()

    def verify(self, body: bytes, signature: str | None) -> bool:
        """Verify incoming signature header; raises ``WebhookVerificationError`` on mismatch."""
        if not signature:
            raise WebhookVerificationError("Missing webhook signature header")
        expected = self.sign(body)
        if not hmac.compare_digest(expected, signature.strip().lower()):
            raise WebhookVerificationError("Invalid webhook signature")
        return True


def normalize_plaid_transaction(
    raw: dict[str, Any],
    *,
    account_id_map: dict[str, str] | None = None,
    default_currency: str = "USD",
) -> Transaction:
    """Convert a Plaid transaction dict into a canonical ``Transaction`` model.

    Note: Plaid reports outflows as positive numbers and inflows as negative
    numbers, so the sign is intentionally inverted to match FinAI conventions.
    """
    plaid_acct_id = str(raw.get("account_id", ""))
    local_account_id = (account_id_map or {}).get(plaid_acct_id, plaid_acct_id or "acct_plaid")
    amt = Decimal(str(raw["amount"]))
    direction = TransactionDirection.DEBIT if amt >= 0 else TransactionDirection.CREDIT
    ccy = str(raw.get("iso_currency_code") or default_currency).upper()
    posted = date.fromisoformat(str(raw["date"]))
    status = TransactionStatus.PENDING if raw.get("pending") else TransactionStatus.POSTED
    pfc = raw.get("personal_finance_category") or {}
    category = pfc.get("primary") or (
        (raw.get("category") or [None])[0] if isinstance(raw.get("category"), list) else None
    )
    subcategory = pfc.get("detailed")
    merchant = raw.get("merchant_name") or raw.get("name")

    return Transaction(
        account_id=local_account_id,
        posted_date=posted,
        amount=Money(abs(amt), ccy),
        direction=direction,
        status=status,
        description=str(raw.get("name") or merchant or "Plaid Transaction"),
        external_id=raw.get("transaction_id"),
        reference=raw.get("pending_transaction_id"),
        merchant=str(merchant) if merchant else None,
        category=str(category) if category else None,
        subcategory=str(subcategory) if subcategory else None,
        source="plaid",
        raw_payload=dict(raw),
    )


class PlaidConnector:
    """High-level cursor sync manager and webhook event router."""

    def __init__(
        self,
        config: PlaidConfig,
        client: PlaidClientProtocol,
        *,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self.client = client
        self._sleep = sleep_fn
        self._verifier = WebhookVerifier(config.webhook_secret) if config.webhook_secret else None
        self._handlers: dict[tuple[str, str], list[Callable[[PlaidWebhookEvent], Any]]] = {}

    def _fetch_page(self, access_token: str, cursor: str | None) -> SyncPage:
        last_exc: Exception | None = None
        for attempt in range(self.config.max_retries + 1):
            try:
                return self.client.transactions_sync(
                    access_token=access_token,
                    cursor=cursor,
                    count=self.config.page_size,
                )
            except (ConnectorError, RateLimitError) as exc:
                last_exc = exc
                if attempt >= self.config.max_retries:
                    break
                delay = self.config.retry_backoff_seconds * (2**attempt)
                if isinstance(exc, RateLimitError):
                    retry_after = exc.context.get("retry_after_seconds")
                    if isinstance(retry_after, (int, float)):
                        delay = max(delay, float(retry_after))
                self._sleep(delay)
        assert last_exc is not None
        raise last_exc

    def sync_transactions(
        self,
        access_token: str,
        *,
        cursor: str | None = None,
        account_id_map: dict[str, str] | None = None,
        default_currency: str = "USD",
    ) -> SyncResult:
        """Exhaust all pages from ``cursor`` forward and normalize deltas."""
        result = SyncResult(cursor=cursor or "")
        next_cursor = cursor
        has_more = True
        while has_more:
            page = self._fetch_page(access_token, next_cursor)
            result.pages_fetched += 1
            for item in page.added:
                result.added.append(
                    normalize_plaid_transaction(
                        item,
                        account_id_map=account_id_map,
                        default_currency=default_currency,
                    )
                )
            for item in page.modified:
                result.modified.append(
                    normalize_plaid_transaction(
                        item,
                        account_id_map=account_id_map,
                        default_currency=default_currency,
                    )
                )
            result.removed_ids.extend(page.removed)
            next_cursor = page.next_cursor
            result.cursor = next_cursor
            has_more = page.has_more
        return result

    def on_webhook(
        self,
        webhook_type: str,
        webhook_code: str,
        handler: Callable[[PlaidWebhookEvent], Any],
    ) -> None:
        key = (webhook_type.upper(), webhook_code.upper())
        self._handlers.setdefault(key, []).append(handler)

    def handle_webhook(
        self,
        payload: dict[str, Any],
        *,
        raw_body: bytes | None = None,
        signature: str | None = None,
    ) -> PlaidWebhookEvent:
        """Verify optional HMAC signature and dispatch registered listeners."""
        if self._verifier is not None and raw_body is not None:
            self._verifier.verify(raw_body, signature)
        event = PlaidWebhookEvent.from_payload(payload)
        for handler in self._handlers.get((event.webhook_type, event.webhook_code), ()):
            handler(event)
        return event


class InMemoryPlaidAdapter:
    """Offline in-memory implementation of ``PlaidClientProtocol`` for tests."""

    def __init__(self, pages: list[SyncPage]) -> None:
        self._pages = list(pages)
        self._index = 0

    def transactions_sync(
        self,
        *,
        access_token: str,
        cursor: str | None,
        count: int,
    ) -> SyncPage:
        if self._index >= len(self._pages):
            return SyncPage([], [], [], next_cursor=cursor or "end", has_more=False)
        page = self._pages[self._index]
        self._index += 1
        return page


__all__ = [
    "PLAID_AVAILABLE",
    "InMemoryPlaidAdapter",
    "PlaidClientProtocol",
    "PlaidConfig",
    "PlaidConnector",
    "PlaidWebhookEvent",
    "SyncPage",
    "SyncResult",
    "WebhookVerifier",
    "normalize_plaid_transaction",
]
