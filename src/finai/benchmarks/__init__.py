"""Performance and accuracy benchmark helpers for ``finai`` pipelines.

Provides lightweight timing utilities, percentile calculators, and JSON-ready
benchmark result envelopes using only the Python standard library.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
from typing import Any, Callable, Sequence
import time


def percentile(values: Sequence[float], pct: float) -> float:
    """Compute linear-interpolated percentile (0-100) from a numeric sequence."""
    if not values:
        return 0.0
    if pct <= 0:
        return float(min(values))
    if pct >= 100:
        return float(max(values))
    ordered = sorted(values)
    rank = (pct / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return float(ordered[lo])
    frac = rank - lo
    return float(ordered[lo] + (ordered[hi] - ordered[lo]) * frac)


def measure_latency_ms(fn: Callable[[], Any], iterations: int = 1) -> tuple[float, float, float]:
    """Measure mean, p50, and p95 latency in milliseconds across iterations."""
    if iterations <= 0:
        raise ValueError("iterations must be positive")
    samples: list[float] = []
    for _ in range(iterations):
        start = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - start) * 1000.0)
    mean_ms = sum(samples) / len(samples)
    return mean_ms, percentile(samples, 50.0), percentile(samples, 95.0)


@dataclass(frozen=True)
class BenchmarkMetric:
    """Single named scalar measurement recorded during a benchmark run."""

    name: str
    value: float
    unit: str = ""
    higher_is_better: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "value": round(self.value, 6),
            "unit": self.unit,
            "higher_is_better": self.higher_is_better,
        }


@dataclass
class BenchmarkReport:
    """Structured result emitted by ``finai`` accuracy and latency benchmarks."""

    suite: str
    sample_count: int
    metrics: list[BenchmarkMetric] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)
    recorded_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "suite": self.suite,
            "sample_count": self.sample_count,
            "recorded_at": self.recorded_at,
            "metrics": [m.to_dict() for m in self.metrics],
            "details": dict(self.details),
        }

    def format_summary(self) -> str:
        lines = [f"Benchmark: {self.suite} (n={self.sample_count})"]
        for metric in self.metrics:
            suffix = f" {metric.unit}" if metric.unit else ""
            lines.append(f"  - {metric.name}: {metric.value:.4f}{suffix}")
        return "\n".join(lines)


__all__ = [
    "BenchmarkMetric",
    "BenchmarkReport",
    "measure_latency_ms",
    "percentile",
]
