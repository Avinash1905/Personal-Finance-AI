"""Versioned financial advisor prompt registry and token-budgeted context packer."""

from __future__ import annotations

import json
import math
import string
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence


def estimate_tokens(text: str) -> int:
    """Fast heuristic token estimator (~4 characters per token for English/JSON)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4.0))


@dataclass(frozen=True)
class PromptTemplate:
    """Versioned system + user prompt template."""

    name: str
    version: str
    system: str
    user: str
    description: str = ""
    required_vars: tuple[str, ...] = ()

    def render(self, variables: Mapping[str, Any]) -> tuple[str, str]:
        """Validate required variables and safely render ``(system, user)`` strings."""
        missing = [k for k in self.required_vars if k not in variables]
        if missing:
            raise ValueError(f"Prompt '{self.name}' missing required variables: {', '.join(missing)}")

        safe_vars = {
            k: (json.dumps(v, ensure_ascii=True, separators=(",", ":")) if isinstance(v, (dict, list, tuple)) else str(v))
            for k, v in variables.items()
        }
        formatter = string.Formatter()
        try:
            sys_text = formatter.vformat(self.system, (), safe_vars)
            usr_text = formatter.vformat(self.user, (), safe_vars)
        except KeyError as exc:
            raise ValueError(f"Prompt '{self.name}' references missing variable {exc}") from exc
        return sys_text, usr_text


@dataclass(frozen=True)
class ContextChunk:
    """A single labeled financial context block eligible for prompt packing."""

    key: str
    content: str
    priority: int = 50  # Higher value = retained first
    must_include: bool = False

    @property
    def estimated_tokens(self) -> int:
        return estimate_tokens(self.formatted)

    @property
    def formatted(self) -> str:
        return f"[{self.key}]\n{self.content.strip()}"


@dataclass(frozen=True)
class PackedContext:
    """Result of fitting financial context chunks into a token budget."""

    text: str
    used_tokens: int
    budget_tokens: int
    included_keys: tuple[str, ...]
    dropped_keys: tuple[str, ...]
    truncated_keys: tuple[str, ...]


def pack_context(
    chunks: Sequence[ContextChunk],
    *,
    max_tokens: int = 2000,
    separator: str = "\n\n",
) -> PackedContext:
    """Pack highest-priority chunks inside ``max_tokens``, truncating gently if needed."""
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive.")

    ordered = sorted(
        chunks,
        key=lambda c: (not c.must_include, -c.priority, c.estimated_tokens, c.key),
    )

    sep_tokens = estimate_tokens(separator)
    included_parts: list[str] = []
    included_keys: list[str] = []
    dropped_keys: list[str] = []
    truncated_keys: list[str] = []
    used = 0

    for chunk in ordered:
        block = chunk.formatted
        block_tokens = estimate_tokens(block)
        overhead = sep_tokens if included_parts else 0

        if used + overhead + block_tokens <= max_tokens:
            included_parts.append(block)
            included_keys.append(chunk.key)
            used += overhead + block_tokens
            continue

        remaining_tokens = max_tokens - used - overhead
        if chunk.must_include and remaining_tokens > 16:
            max_chars = remaining_tokens * 4 - 16
            clipped = block[: max(0, max_chars)].rstrip() + "\n...[truncated]"
            included_parts.append(clipped)
            included_keys.append(chunk.key)
            truncated_keys.append(chunk.key)
            used += overhead + estimate_tokens(clipped)
        else:
            dropped_keys.append(chunk.key)

    return PackedContext(
        text=separator.join(included_parts),
        used_tokens=used,
        budget_tokens=max_tokens,
        included_keys=tuple(included_keys),
        dropped_keys=tuple(dropped_keys),
        truncated_keys=tuple(truncated_keys),
    )


@dataclass
class PromptRegistry:
    """In-memory registry of versioned advisor prompt templates."""

    _templates: dict[str, dict[str, PromptTemplate]] = field(default_factory=dict)

    def register(self, template: PromptTemplate) -> None:
        versions = self._templates.setdefault(template.name, {})
        versions[template.version] = template

    def get(self, name: str, version: str | None = None) -> PromptTemplate:
        versions = self._templates.get(name)
        if not versions:
            raise KeyError(f"Unknown prompt template: {name}")
        if version is not None:
            if version not in versions:
                raise KeyError(f"Prompt '{name}' has no version '{version}'")
            return versions[version]
        # Latest lexical semantic version key
        latest = sorted(versions.keys())[-1]
        return versions[latest]

    def list_templates(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for name in sorted(self._templates):
            for ver in sorted(self._templates[name]):
                out.append((name, ver))
        return out


BASE_ADVISOR_SYSTEM = (
    "You are FinAI, a careful, educational personal finance assistant. "
    "Use only the provided numeric facts; never fabricate balances, tax laws, or guaranteed returns. "
    "Keep answers structured, concise, and free of personalized fiduciary investment directives."
)


def build_default_registry() -> PromptRegistry:
    """Create a registry populated with FinAI's core financial advisor templates."""
    registry = PromptRegistry()
    registry.register(
        PromptTemplate(
            name="spend_qa",
            version="1.0.0",
            description="Answer natural-language questions grounded in summarized ledger facts.",
            system=BASE_ADVISOR_SYSTEM,
            user=(
                "User question: {question}\n\n"
                "Financial context:\n{context}\n\n"
                "Answer directly using exact figures and mention the timeframe covered."
            ),
            required_vars=("question", "context"),
        )
    )
    registry.register(
        PromptTemplate(
            name="monthly_review",
            version="1.0.0",
            description="Generate a concise monthly cash-flow and savings review.",
            system=BASE_ADVISOR_SYSTEM,
            user=(
                "Period: {period}\n"
                "Summary metrics:\n{metrics}\n\n"
                "Provide: (1) 2-3 highlights, (2) 2 risks or anomalies, (3) 2 concrete next-month actions."
            ),
            required_vars=("period", "metrics"),
        )
    )
    registry.register(
        PromptTemplate(
            name="tax_checklist",
            version="1.0.0",
            description="Summarize tax-saving opportunities prior to fiscal year-end.",
            system=BASE_ADVISOR_SYSTEM,
            user=(
                "Jurisdiction: {jurisdiction}\n"
                "Tax profile:\n{profile}\n\n"
                "List prioritized tax-planning checks as an educational checklist."
            ),
            required_vars=("jurisdiction", "profile"),
        )
    )
    registry.register(
        PromptTemplate(
            name="goal_plan",
            version="1.0.0",
            description="Explain inflation-adjusted goal funding gap and monthly contribution options.",
            system=BASE_ADVISOR_SYSTEM,
            user=(
                "Goal: {goal_name}\n"
                "Projection:\n{projection}\n\n"
                "Explain the inflation impact and practical steps to close any funding gap."
            ),
            required_vars=("goal_name", "projection"),
        )
    )
    return registry
