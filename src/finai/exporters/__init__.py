"""Report and ledger export utilities for Personal-Finance-AI (``finai``).

Defines common metadata envelopes, Decimal-aware serialization helpers, CSV
formula-injection neutralization, and atomic safe-path writing routines shared
by all exporters (CSV, JSON, tax CSV, Markdown, HTML, net worth, and OFX).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
from pathlib import Path
from typing import Any

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True)
class ExportArtifact:
    """Metadata envelope describing a rendered export payload."""

    format_name: str
    content: str
    record_count: int
    filename_hint: str
    media_type: str
    sha256: str = field(init=False)
    generated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def __post_init__(self) -> None:
        digest = hashlib.sha256(self.content.encode("utf-8")).hexdigest()
        object.__setattr__(self, "sha256", digest)


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize spreadsheet formula injection while formatting Decimals cleanly."""
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    text = str(value)
    if text and text[0] in FORMULA_PREFIXES:
        # Preserve negative numbers like "-42.50" while prefixing unsafe formulas.
        if text[0] == "-" and _looks_numeric(text):
            return text
        return f"'{text}"
    return text


def _looks_numeric(text: str) -> bool:
    try:
        Decimal(text)
        return True
    except Exception:
        return False


def json_default(obj: Any) -> str:
    """JSON encoder hook preserving exact precision for Decimal and date types."""
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def safe_write_export(base_dir: Path, relative_path: str, artifact: ExportArtifact) -> Path:
    """Write an export artifact safely inside ``base_dir``, rejecting escapes."""
    root = base_dir.resolve()
    target = (root / relative_path).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"Refusing to write outside export root: {relative_path}") from exc

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(target.suffix + ".tmp")
    tmp_path.write_text(artifact.content, encoding="utf-8")
    tmp_path.replace(target)
    return target


__all__ = [
    "ExportArtifact",
    "json_default",
    "safe_write_export",
    "sanitize_csv_cell",
]
