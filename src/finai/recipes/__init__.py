"""Composable personal-finance workflow recipes for ``finai``.

Each recipe encapsulates a repeatable financial ritual—monthly close,
subscription audits, debt payoff plans, tax season prep, portfolio
rebalancing, FIRE readiness, salary splitting, cashflow alerting, and
household reporting—using pure stdlib Python and ``Decimal`` precision.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Mapping

RecipeHandler = Callable[[Mapping[str, Any]], "RecipeResult"]


@dataclass(frozen=True)
class RecipeMetadata:
    """Static metadata describing a registered finance recipe."""

    name: str
    title: str
    description: str
    frequency: str
    tags: tuple[str, ...] = ()
    requires_accounts: bool = True


@dataclass(frozen=True)
class RecipeResult:
    """Standard envelope returned by every executed recipe."""

    recipe: str
    status: str
    summary: str
    metrics: dict[str, Decimal | int | str | bool] = field(default_factory=dict)
    findings: list[str] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    generated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> dict[str, Any]:
        """Serialize Decimal metrics as fixed-point strings for JSON transport."""
        serialized_metrics: dict[str, str | int | bool] = {
            key: (str(val) if isinstance(val, Decimal) else val)
            for key, val in self.metrics.items()
        }
        return {
            "recipe": self.recipe,
            "status": self.status,
            "summary": self.summary,
            "metrics": serialized_metrics,
            "findings": list(self.findings),
            "recommendations": list(self.recommendations),
            "generated_at": self.generated_at,
        }


class RecipeRegistry:
    """In-memory catalog that registers and dispatches finance recipes."""

    def __init__(self) -> None:
        self._entries: dict[str, tuple[RecipeMetadata, RecipeHandler]] = {}

    def register(self, metadata: RecipeMetadata, handler: RecipeHandler) -> None:
        """Register a recipe handler under its unique slug."""
        if not metadata.name or not metadata.name.replace("_", "").isalnum():
            raise ValueError(f"Invalid recipe slug: {metadata.name!r}")
        if metadata.name in self._entries:
            raise KeyError(f"Recipe already registered: {metadata.name}")
        self._entries[metadata.name] = (metadata, handler)

    def get(self, name: str) -> tuple[RecipeMetadata, RecipeHandler]:
        """Fetch metadata and callable for a registered recipe."""
        if name not in self._entries:
            raise KeyError(f"Unknown recipe: {name}")
        return self._entries[name]

    def list_recipes(self, tag: str | None = None) -> list[RecipeMetadata]:
        """List registered recipe metadata, optionally filtered by tag."""
        metas = [meta for meta, _ in self._entries.values()]
        if tag is not None:
            metas = [m for m in metas if tag in m.tags]
        return sorted(metas, key=lambda m: m.name)

    def run(self, name: str, context: Mapping[str, Any]) -> RecipeResult:
        """Execute a named recipe against the supplied input context."""
        _, handler = self.get(name)
        return handler(context)


DEFAULT_RECIPE_SLUGS: tuple[str, ...] = (
    "monthly_close",
    "subscription_audit",
    "debt_free_plan",
    "tax_season_prep",
    "rebalance_check",
    "fire_readiness",
    "salary_split",
    "cashflow_alerting",
    "household_report",
)

__all__ = [
    "DEFAULT_RECIPE_SLUGS",
    "RecipeHandler",
    "RecipeMetadata",
    "RecipeRegistry",
    "RecipeResult",
]
