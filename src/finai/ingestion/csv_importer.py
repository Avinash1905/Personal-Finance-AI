"""CSV bank statement importer with bank presets and automatic column inference."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from finai.core.exceptions import StatementParseError
from finai.core.models import Transaction, TransactionDirection
from finai.core.money import Money
from finai.core.utils import normalize_whitespace, parse_flexible_date, safe_decimal
from finai.ingestion.base import (
    BaseStatementImporter,
    ImportContext,
    ImportResult,
    IngestionHook,
    ParseErrorDetail,
    SourceFormat,
    StatementMetadata,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "date": ("posting date", "transaction date", "posted date", "value date", "txn date", "date", "completed date", "started date"),
    "description": ("description", "narration", "details", "payee", "merchant", "name", "particulars", "memo"),
    "amount": ("amount", "txn amount", "transaction amount", "value", "total"),
    "debit": ("debit", "withdrawal", "withdrawal amt", "withdrawal amt.", "money out", "debit amount", "dr"),
    "credit": ("credit", "deposit", "deposit amt", "deposit amt.", "money in", "credit amount", "cr"),
    "currency": ("currency", "curr", "ccy"),
    "balance": ("balance", "running balance", "closing balance", "available balance"),
    "reference": ("reference", "ref no", "ref no.", "chq./ref.no.", "check number", "transaction id", "id"),
    "category": ("category", "type", "txn type"),
    "direction": ("dr/cr", "cr/dr", "debit/credit", "indicator"),
}


@dataclass(frozen=True, slots=True)
class ColumnMapping:
    """Resolved column indices or names for a CSV statement."""

    date_col: int
    description_col: int
    amount_col: int | None = None
    debit_col: int | None = None
    credit_col: int | None = None
    currency_col: int | None = None
    balance_col: int | None = None
    reference_col: int | None = None
    category_col: int | None = None
    direction_col: int | None = None

    def __post_init__(self) -> None:
        if self.amount_col is None and self.debit_col is None and self.credit_col is None:
            raise ValueError("Mapping must specify amount_col or debit_col/credit_col")


@dataclass(frozen=True, slots=True)
class CSVPreset:
    """Reusable parsing profile for a specific bank export format."""

    name: str
    headers: dict[str, str]
    date_order: str = "MDY"
    delimiter: str = ","
    invert_amount_sign: bool = False
    default_currency: str | None = None
    skip_rows: int = 0


BUILTIN_PRESETS: dict[str, CSVPreset] = {
    "chase": CSVPreset(
        name="chase",
        headers={
            "date": "Posting Date",
            "description": "Description",
            "amount": "Amount",
            "balance": "Balance",
            "category": "Type",
            "reference": "Check or Slip #",
        },
        date_order="MDY",
        default_currency="USD",
    ),
    "bofa": CSVPreset(
        name="bofa",
        headers={
            "date": "Date",
            "description": "Description",
            "amount": "Amount",
            "balance": "Running Bal.",
        },
        date_order="MDY",
        default_currency="USD",
    ),
    "amex": CSVPreset(
        name="amex",
        headers={
            "date": "Date",
            "description": "Description",
            "amount": "Amount",
            "category": "Category",
            "reference": "Reference",
        },
        date_order="MDY",
        invert_amount_sign=True,
        default_currency="USD",
    ),
    "hdfc": CSVPreset(
        name="hdfc",
        headers={
            "date": "Date",
            "description": "Narration",
            "reference": "Chq./Ref.No.",
            "debit": "Withdrawal Amt.",
            "credit": "Deposit Amt.",
            "balance": "Closing Balance",
        },
        date_order="DMY",
        default_currency="INR",
    ),
    "icici": CSVPreset(
        name="icici",
        headers={
            "date": "Transaction Date",
            "description": "Transaction Remarks",
            "debit": "Withdrawal Amount (INR )",
            "credit": "Deposit Amount (INR )",
            "balance": "Balance (INR )",
        },
        date_order="DMY",
        default_currency="INR",
    ),
    "revolut": CSVPreset(
        name="revolut",
        headers={
            "date": "Completed Date",
            "description": "Description",
            "amount": "Amount",
            "currency": "Currency",
            "balance": "Balance",
            "category": "Type",
        },
        date_order="YMD",
    ),
}


def _norm_header(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().lstrip("\ufeff").lower())


def sniff_delimiter(sample: str) -> str:
    """Detect the most likely CSV delimiter from a text sample."""
    try:
        dialect = csv.Sniffer().sniff(sample[:4096], delimiters=",;\t|")
        return dialect.delimiter
    except csv.Error:
        counts = {sep: sample.count(sep) for sep in (",", ";", "\t", "|")}
        best = max(counts, key=lambda k: counts[k])
        return best if counts[best] > 0 else ","


def _find_header_row(rows: Sequence[Sequence[str]], max_scan: int = 20) -> int:
    """Skip bank preamble rows to locate the first likely header row."""
    best_idx = 0
    best_score = -1
    all_aliases = {alias for aliases in _HEADER_ALIASES.values() for alias in aliases}
    for idx, row in enumerate(rows[:max_scan]):
        normalized = [_norm_header(cell) for cell in row if cell.strip()]
        if len(normalized) < 2:
            continue
        score = sum(1 for cell in normalized if cell in all_aliases or any(a in cell for a in ("date", "amount", "debit", "credit", "desc", "narrat")))
        if score > best_score:
            best_score = score
            best_idx = idx
    return best_idx


def infer_preset(headers: Sequence[str]) -> CSVPreset | None:
    """Match normalized CSV headers against built-in bank presets."""
    header_set = {_norm_header(h) for h in headers}
    best_preset: CSVPreset | None = None
    best_hits = 0
    for preset in BUILTIN_PRESETS.values():
        required = {_norm_header(v) for v in preset.headers.values()}
        if required.issubset(header_set) and len(required) > best_hits:
            best_hits = len(required)
            best_preset = preset
    return best_preset


def infer_mapping(headers: Sequence[str], preset: CSVPreset | None = None) -> ColumnMapping:
    """Resolve column indices using an explicit preset or alias heuristics."""
    norm = [_norm_header(h) for h in headers]

    def locate_exact(target: str) -> int | None:
        key = _norm_header(target)
        for idx, col in enumerate(norm):
            if col == key:
                return idx
        return None

    def locate_alias(field_name: str) -> int | None:
        if preset and field_name in preset.headers:
            hit = locate_exact(preset.headers[field_name])
            if hit is not None:
                return hit
        for alias in _HEADER_ALIASES[field_name]:
            for idx, col in enumerate(norm):
                if col == alias:
                    return idx
        for alias in _HEADER_ALIASES[field_name]:
            if len(alias) >= 4:
                for idx, col in enumerate(norm):
                    if alias in col:
                        return idx
        return None

    date_col = locate_alias("date")
    desc_col = locate_alias("description")
    amount_col = locate_alias("amount")
    debit_col = locate_alias("debit")
    credit_col = locate_alias("credit")

    if date_col is None or desc_col is None:
        raise StatementParseError(
            "Unable to infer required date/description columns from CSV header",
            source_format=SourceFormat.CSV.value,
            context={"headers": list(headers)},
        )
    if amount_col is None and debit_col is None and credit_col is None:
        raise StatementParseError(
            "Unable to infer amount or debit/credit columns from CSV header",
            source_format=SourceFormat.CSV.value,
            context={"headers": list(headers)},
        )
    return ColumnMapping(
        date_col=date_col,
        description_col=desc_col,
        amount_col=amount_col,
        debit_col=debit_col,
        credit_col=credit_col,
        currency_col=locate_alias("currency"),
        balance_col=locate_alias("balance"),
        reference_col=locate_alias("reference"),
        category_col=locate_alias("category"),
        direction_col=locate_alias("direction"),
    )


class CSVStatementImporter(BaseStatementImporter):
    """Parse bank and credit-card CSV exports into canonical transactions."""

    source_format = SourceFormat.CSV
    extensions = (".csv", ".tsv")

    def __init__(
        self,
        preset: CSVPreset | str | None = None,
        hooks: Iterable[IngestionHook] | None = None,
    ) -> None:
        super().__init__(hooks=hooks)
        if isinstance(preset, str):
            if preset.lower() not in BUILTIN_PRESETS:
                raise ValueError(f"Unknown CSV preset: {preset!r}")
            self.preset: CSVPreset | None = BUILTIN_PRESETS[preset.lower()]
        else:
            self.preset = preset

    def _sniff(self, sample: str) -> bool:
        lines = [line for line in sample.splitlines() if line.strip()][:5]
        if len(lines) < 2:
            return False
        sep = sniff_delimiter("\n".join(lines))
        return sep in lines[0] and not lines[0].lstrip().startswith(("<", "!Type", ":20:"))

    @staticmethod
    def _cell(row: Sequence[str], index: int | None) -> str:
        if index is None or index >= len(row):
            return ""
        return row[index].strip()

    def _parse_amount_and_direction(
        self,
        row: Sequence[str],
        mapping: ColumnMapping,
        *,
        invert_sign: bool,
    ) -> tuple[Decimal, TransactionDirection]:
        if mapping.debit_col is not None or mapping.credit_col is not None:
            debit_raw = self._cell(row, mapping.debit_col)
            credit_raw = self._cell(row, mapping.credit_col)
            debit_val = safe_decimal(debit_raw, default=Decimal("0")) if debit_raw else Decimal("0")
            credit_val = safe_decimal(credit_raw, default=Decimal("0")) if credit_raw else Decimal("0")
            if debit_val != 0 and credit_val == 0:
                return abs(debit_val), TransactionDirection.DEBIT
            if credit_val != 0 and debit_val == 0:
                return abs(credit_val), TransactionDirection.CREDIT
            if debit_val == 0 and credit_val == 0 and mapping.amount_col is None:
                raise ValueError("Both debit and credit columns are empty or zero")

        amount_raw = self._cell(row, mapping.amount_col)
        amount = safe_decimal(amount_raw)
        if invert_sign:
            amount = -amount

        dir_raw = self._cell(row, mapping.direction_col).upper()
        if dir_raw in {"DR", "D", "DEBIT"}:
            return abs(amount), TransactionDirection.DEBIT
        if dir_raw in {"CR", "C", "CREDIT"}:
            return abs(amount), TransactionDirection.CREDIT
        direction = TransactionDirection.DEBIT if amount < 0 else TransactionDirection.CREDIT
        return abs(amount), direction

    def _parse_text(self, text: str, context: ImportContext) -> ImportResult:
        delimiter = self.preset.delimiter if self.preset else sniff_delimiter(text)
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        all_rows = [row for row in reader if any(cell.strip() for cell in row)]
        if not all_rows:
            raise StatementParseError("CSV statement is empty", source_format=SourceFormat.CSV.value)

        skip = self.preset.skip_rows if self.preset else _find_header_row(all_rows)
        headers = all_rows[skip]
        active_preset = self.preset or infer_preset(headers)
        mapping = infer_mapping(headers, preset=active_preset)
        date_order = active_preset.date_order if active_preset else context.date_order
        default_currency = (
            active_preset.default_currency
            if (active_preset and active_preset.default_currency)
            else context.default_currency
        )
        invert_sign = active_preset.invert_amount_sign if active_preset else False

        transactions: list[Transaction] = []
        errors: list[ParseErrorDetail] = []
        skipped = 0

        for offset, row in enumerate(all_rows[skip + 1 :], start=skip + 2):
            if len(row) <= mapping.date_col or not self._cell(row, mapping.date_col):
                skipped += 1
                continue
            try:
                posted = parse_flexible_date(self._cell(row, mapping.date_col), date_order=date_order)
                description = normalize_whitespace(self._cell(row, mapping.description_col))
                amount_dec, direction = self._parse_amount_and_direction(
                    row, mapping, invert_sign=invert_sign
                )
                ccy = self._cell(row, mapping.currency_col).upper() or default_currency
                bal_raw = self._cell(row, mapping.balance_col)
                balance_after = Money(safe_decimal(bal_raw), ccy) if bal_raw else None
                ref = self._cell(row, mapping.reference_col) or None
                cat = self._cell(row, mapping.category_col) or None
                transactions.append(
                    Transaction(
                        account_id=context.account_id,
                        posted_date=posted,
                        amount=Money(amount_dec, ccy),
                        direction=direction,
                        description=description,
                        reference=ref,
                        category=cat,
                        balance_after=balance_after,
                        source=f"csv:{active_preset.name}" if active_preset else "csv:generic",
                        raw_payload={headers[i]: row[i] for i in range(min(len(headers), len(row)))},
                    )
                )
            except Exception as exc:
                if context.strict:
                    raise StatementParseError(
                        str(exc),
                        source_format=SourceFormat.CSV.value,
                        line_number=offset,
                        cause=exc,
                    ) from exc
                errors.append(
                    ParseErrorDetail(
                        message=str(exc),
                        line_number=offset,
                        raw_fragment=",".join(row)[:200],
                    )
                )

        dates = [t.posted_date for t in transactions]
        metadata = StatementMetadata(
            source_format=SourceFormat.CSV,
            currency=default_currency,
            period_start=min(dates) if dates else None,
            period_end=max(dates) if dates else None,
            closing_balance=transactions[-1].balance_after if transactions else None,
            extra={
                "preset": active_preset.name if active_preset else "generic",
                "delimiter": delimiter,
                "row_count": len(transactions),
            },
        )
        return ImportResult(
            metadata=metadata,
            transactions=transactions,
            errors=errors,
            skipped_count=skipped,
        )


__all__ = [
    "BUILTIN_PRESETS",
    "CSVPreset",
    "CSVStatementImporter",
    "ColumnMapping",
    "infer_mapping",
    "infer_preset",
    "sniff_delimiter",
]
