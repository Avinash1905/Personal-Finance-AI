"""Statement importer protocol, pipeline hooks, and format registry."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from finai.core.cache import content_hash
from finai.core.exceptions import FileTooLargeError, UnsupportedFormatError
from finai.core.models import Transaction
from finai.core.money import Money

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path


class SourceFormat(StrEnum):
    """Supported statement and transaction input formats."""

    CSV = "csv"
    OFX = "ofx"
    QFX = "qfx"
    QIF = "qif"
    MT940 = "mt940"
    CAMT053 = "camt053"
    PLAID = "plaid"
    SMS_UPI = "sms_upi"
    RECEIPT = "receipt"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class StatementMetadata:
    """Header-level metadata extracted alongside statement transactions."""

    source_format: SourceFormat
    file_name: str | None = None
    checksum: str | None = None
    account_ref: str | None = None
    bank_id: str | None = None
    currency: str | None = None
    period_start: date | None = None
    period_end: date | None = None
    opening_balance: Money | None = None
    closing_balance: Money | None = None
    available_balance: Money | None = None
    imported_at: datetime = field(default_factory=lambda: datetime.now(tz=UTC))
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ParseErrorDetail:
    """Non-fatal row/record parsing error recorded during ingestion."""

    message: str
    line_number: int | None = None
    raw_fragment: str | None = None


@dataclass(slots=True)
class ImportResult:
    """Outcome envelope returned by every statement importer."""

    metadata: StatementMetadata
    transactions: list[Transaction] = field(default_factory=list)
    errors: list[ParseErrorDetail] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped_count: int = 0

    @property
    def success_count(self) -> int:
        return len(self.transactions)

    @property
    def has_errors(self) -> bool:
        return bool(self.errors)

    def net_flow(self, currency: str | None = None) -> Money | None:
        if not self.transactions:
            return Money.zero(currency) if currency else None
        target = currency or self.metadata.currency or self.transactions[0].currency
        total = Money.zero(target)
        for txn in self.transactions:
            if txn.currency == target:
                total = total + txn.signed_amount
        return total

    def check_balance_reconciliation(self) -> bool | None:
        """Verify opening + net_flow == closing when both balances are present."""
        if self.metadata.opening_balance is None or self.metadata.closing_balance is None:
            return None
        cur = self.metadata.opening_balance.currency
        net = self.net_flow(cur)
        if net is None:
            return None
        return (self.metadata.opening_balance + net) == self.metadata.closing_balance


@dataclass(frozen=True, slots=True)
class ImportContext:
    """Runtime options passed to importers during parsing."""

    account_id: str = "acct_default"
    default_currency: str = "USD"
    date_order: str = "MDY"
    file_name: str | None = None
    max_file_bytes: int = 25 * 1024 * 1024
    strict: bool = False


class IngestionHook(Protocol):
    """Optional callback executed after transactions are parsed."""

    def __call__(self, result: ImportResult, context: ImportContext) -> ImportResult: ...


@runtime_checkable
class StatementImporter(Protocol):
    """Structural contract satisfied by all FinAI statement importers."""

    source_format: SourceFormat

    def can_handle(self, content: str | bytes, file_name: str | None = None) -> bool:
        """Return True if this importer recognizes the input payload."""
        ...

    def parse(self, content: str | bytes, context: ImportContext | None = None) -> ImportResult:
        """Parse raw bytes or text into normalized ``ImportResult``."""
        ...


def decode_payload(content: str | bytes, *, encodings: Sequence[str] = ("utf-8-sig", "utf-8", "cp1252", "latin-1")) -> str:
    """Decode bytes cleanly across common bank export encodings."""
    if isinstance(content, str):
        return content
    for enc in encodings:
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


class BaseStatementImporter(ABC):
    """Reusable base class providing decoding, size checks, checksums, and hooks."""

    source_format: SourceFormat = SourceFormat.UNKNOWN
    extensions: tuple[str, ...] = ()

    def __init__(self, hooks: Iterable[IngestionHook] | None = None) -> None:
        self._hooks: list[IngestionHook] = list(hooks) if hooks else []

    def add_hook(self, hook: IngestionHook) -> None:
        self._hooks.append(hook)

    def can_handle(self, content: str | bytes, file_name: str | None = None) -> bool:
        if file_name and self.extensions:
            lower = file_name.lower()
            if any(lower.endswith(ext) for ext in self.extensions):
                return True
        return self._sniff(decode_payload(content[:4096] if isinstance(content, bytes) else content[:4096]))

    def _sniff(self, sample: str) -> bool:
        return False

    def parse(self, content: str | bytes, context: ImportContext | None = None) -> ImportResult:
        ctx = context or ImportContext()
        raw_bytes = content.encode("utf-8") if isinstance(content, str) else content
        if len(raw_bytes) > ctx.max_file_bytes:
            raise FileTooLargeError(
                f"Statement exceeds max size ({len(raw_bytes)} > {ctx.max_file_bytes} bytes)",
                context={"size_bytes": len(raw_bytes), "limit_bytes": ctx.max_file_bytes},
            )
        text = decode_payload(raw_bytes)
        result = self._parse_text(text, ctx)
        result.metadata.checksum = result.metadata.checksum or content_hash(raw_bytes)
        result.metadata.file_name = result.metadata.file_name or ctx.file_name
        for hook in self._hooks:
            result = hook(result, ctx)
        return result

    def parse_file(self, path: Path, context: ImportContext | None = None) -> ImportResult:
        ctx = context or ImportContext(file_name=path.name)
        if ctx.file_name is None:
            ctx = ImportContext(
                account_id=ctx.account_id,
                default_currency=ctx.default_currency,
                date_order=ctx.date_order,
                file_name=path.name,
                max_file_bytes=ctx.max_file_bytes,
                strict=ctx.strict,
            )
        return self.parse(path.read_bytes(), ctx)

    @abstractmethod
    def _parse_text(self, text: str, context: ImportContext) -> ImportResult:
        """Subclasses implement format-specific parsing logic."""


class ImporterRegistry:
    """Registry that selects an appropriate importer for arbitrary uploads."""

    def __init__(self) -> None:
        self._importers: list[StatementImporter] = []

    def register(self, importer: StatementImporter) -> None:
        self._importers.append(importer)

    def resolve(
        self,
        content: str | bytes,
        *,
        file_name: str | None = None,
        source_format: SourceFormat | None = None,
    ) -> StatementImporter:
        if source_format is not None:
            for importer in self._importers:
                if importer.source_format is source_format:
                    return importer
            raise UnsupportedFormatError(f"No importer registered for format {source_format.value}")
        for importer in self._importers:
            if importer.can_handle(content, file_name=file_name):
                return importer
        raise UnsupportedFormatError(
            f"Unable to detect statement format for {file_name or '<memory>'}"
        )

    def parse(
        self,
        content: str | bytes,
        *,
        context: ImportContext | None = None,
        source_format: SourceFormat | None = None,
    ) -> ImportResult:
        ctx = context or ImportContext()
        importer = self.resolve(content, file_name=ctx.file_name, source_format=source_format)
        return importer.parse(content, ctx)

    @property
    def registered_formats(self) -> tuple[SourceFormat, ...]:
        return tuple(imp.source_format for imp in self._importers)


__all__ = [
    "BaseStatementImporter",
    "ImportContext",
    "ImportResult",
    "ImporterRegistry",
    "IngestionHook",
    "ParseErrorDetail",
    "SourceFormat",
    "StatementImporter",
    "StatementMetadata",
    "decode_payload",
]
