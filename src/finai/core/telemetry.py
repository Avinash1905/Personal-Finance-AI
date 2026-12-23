"""Thread-safe metrics registry and lightweight tracing spans."""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any
from uuid import uuid4

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

LabelKey = tuple[tuple[str, str], ...]

_DEFAULT_BUCKETS: tuple[float, ...] = (
    0.001,
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
)

_current_span_var: ContextVar[Span | None] = ContextVar("finai_current_span", default=None)


def _freeze_labels(labels: Mapping[str, str] | None) -> LabelKey:
    if not labels:
        return ()
    return tuple(sorted((str(k), str(v)) for k, v in labels.items()))


class Counter:
    """Monotonically increasing numeric counter partitioned by label sets."""

    def __init__(self, name: str, description: str = "") -> None:
        self.name = name
        self.description = description
        self._lock = threading.Lock()
        self._values: dict[LabelKey, float] = {}

    def inc(self, amount: float = 1.0, labels: Mapping[str, str] | None = None) -> float:
        if amount < 0:
            raise ValueError("Counter increment must be non-negative")
        key = _freeze_labels(labels)
        with self._lock:
            new_val = self._values.get(key, 0.0) + amount
            self._values[key] = new_val
            return new_val

    def get(self, labels: Mapping[str, str] | None = None) -> float:
        key = _freeze_labels(labels)
        with self._lock:
            return self._values.get(key, 0.0)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            samples = [
                {"labels": dict(k), "value": v} for k, v in sorted(self._values.items())
            ]
        return {"name": self.name, "type": "counter", "description": self.description, "samples": samples}


class Gauge:
    """Mutable point-in-time numeric metric partitioned by label sets."""

    def __init__(self, name: str, description: str = "") -> None:
        self.name = name
        self.description = description
        self._lock = threading.Lock()
        self._values: dict[LabelKey, float] = {}

    def set(self, value: float, labels: Mapping[str, str] | None = None) -> None:
        key = _freeze_labels(labels)
        with self._lock:
            self._values[key] = value

    def inc(self, delta: float = 1.0, labels: Mapping[str, str] | None = None) -> float:
        key = _freeze_labels(labels)
        with self._lock:
            new_val = self._values.get(key, 0.0) + delta
            self._values[key] = new_val
            return new_val

    def dec(self, delta: float = 1.0, labels: Mapping[str, str] | None = None) -> float:
        return self.inc(-delta, labels=labels)

    def get(self, labels: Mapping[str, str] | None = None) -> float:
        key = _freeze_labels(labels)
        with self._lock:
            return self._values.get(key, 0.0)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            samples = [
                {"labels": dict(k), "value": v} for k, v in sorted(self._values.items())
            ]
        return {"name": self.name, "type": "gauge", "description": self.description, "samples": samples}


class _HistogramState:
    __slots__ = ("bucket_counts", "count", "max_val", "min_val", "samples", "sum_val")

    def __init__(self, num_buckets: int) -> None:
        self.bucket_counts: list[int] = [0] * (num_buckets + 1)
        self.count: int = 0
        self.sum_val: float = 0.0
        self.min_val: float = float("inf")
        self.max_val: float = float("-inf")
        self.samples: list[float] = []


class Histogram:
    """Distribution tracker capturing bucket counts, sum, count, and quantiles."""

    def __init__(
        self,
        name: str,
        description: str = "",
        buckets: Sequence[float] = _DEFAULT_BUCKETS,
        max_retained_samples: int = 2048,
    ) -> None:
        self.name = name
        self.description = description
        self.buckets: tuple[float, ...] = tuple(sorted(buckets))
        self._max_retained = max_retained_samples
        self._lock = threading.Lock()
        self._states: dict[LabelKey, _HistogramState] = {}

    def observe(self, value: float, labels: Mapping[str, str] | None = None) -> None:
        key = _freeze_labels(labels)
        with self._lock:
            state = self._states.get(key)
            if state is None:
                state = _HistogramState(len(self.buckets))
                self._states[key] = state
            state.count += 1
            state.sum_val += value
            state.min_val = min(state.min_val, value)
            state.max_val = max(state.max_val, value)
            placed = False
            for idx, bound in enumerate(self.buckets):
                if value <= bound:
                    state.bucket_counts[idx] += 1
                    placed = True
                    break
            if not placed:
                state.bucket_counts[-1] += 1
            if len(state.samples) < self._max_retained:
                state.samples.append(value)

    @staticmethod
    def _quantile(sorted_vals: list[float], q: float) -> float:
        if not sorted_vals:
            return 0.0
        pos = q * (len(sorted_vals) - 1)
        low = int(pos)
        high = min(low + 1, len(sorted_vals) - 1)
        frac = pos - low
        return sorted_vals[low] + (sorted_vals[high] - sorted_vals[low]) * frac

    def snapshot(self) -> dict[str, Any]:
        entries: list[dict[str, Any]] = []
        with self._lock:
            for key, state in sorted(self._states.items()):
                ordered = sorted(state.samples)
                cumulative = 0
                bucket_map: dict[str, int] = {}
                for bound, count in zip(self.buckets, state.bucket_counts[:-1], strict=True):
                    cumulative += count
                    bucket_map[f"<={bound}"] = cumulative
                cumulative += state.bucket_counts[-1]
                bucket_map["+Inf"] = cumulative
                entries.append(
                    {
                        "labels": dict(key),
                        "count": state.count,
                        "sum": state.sum_val,
                        "min": state.min_val if state.count else 0.0,
                        "max": state.max_val if state.count else 0.0,
                        "p50": round(self._quantile(ordered, 0.50), 6),
                        "p95": round(self._quantile(ordered, 0.95), 6),
                        "p99": round(self._quantile(ordered, 0.99), 6),
                        "buckets": bucket_map,
                    }
                )
        return {
            "name": self.name,
            "type": "histogram",
            "description": self.description,
            "samples": entries,
        }


class MetricsRegistry:
    """Registry managing named counters, gauges, and histograms."""

    def __init__(self, namespace: str = "finai") -> None:
        self.namespace = namespace
        self._lock = threading.Lock()
        self._counters: dict[str, Counter] = {}
        self._gauges: dict[str, Gauge] = {}
        self._histograms: dict[str, Histogram] = {}

    def _qualify(self, name: str) -> str:
        prefix = f"{self.namespace}_"
        return name if name.startswith(prefix) else f"{prefix}{name}"

    def counter(self, name: str, description: str = "") -> Counter:
        full = self._qualify(name)
        with self._lock:
            if full not in self._counters:
                self._counters[full] = Counter(full, description)
            return self._counters[full]

    def gauge(self, name: str, description: str = "") -> Gauge:
        full = self._qualify(name)
        with self._lock:
            if full not in self._gauges:
                self._gauges[full] = Gauge(full, description)
            return self._gauges[full]

    def histogram(
        self,
        name: str,
        description: str = "",
        buckets: Sequence[float] = _DEFAULT_BUCKETS,
    ) -> Histogram:
        full = self._qualify(name)
        with self._lock:
            if full not in self._histograms:
                self._histograms[full] = Histogram(full, description, buckets=buckets)
            return self._histograms[full]

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            counters = list(self._counters.values())
            gauges = list(self._gauges.values())
            histograms = list(self._histograms.values())
        return {
            "counters": [c.snapshot() for c in counters],
            "gauges": [g.snapshot() for g in gauges],
            "histograms": [h.snapshot() for h in histograms],
        }

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._gauges.clear()
            self._histograms.clear()


class SpanStatus(StrEnum):
    """Completion state of a tracing span."""

    OK = "ok"
    ERROR = "error"


@dataclass(slots=True)
class Span:
    """In-memory tracing span capturing timing, attributes, and events."""

    name: str
    trace_id: str
    span_id: str = field(default_factory=lambda: uuid4().hex[:16])
    parent_span_id: str | None = None
    start_time: datetime = field(default_factory=lambda: datetime.now(tz=UTC))
    end_time: datetime | None = None
    _start_mono: float = field(default_factory=time.perf_counter)
    duration_ms: float | None = None
    status: SpanStatus = SpanStatus.OK
    error_message: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value

    def add_event(self, name: str, **attributes: Any) -> None:
        self.events.append(
            {
                "name": name,
                "timestamp": datetime.now(tz=UTC).isoformat(),
                "attributes": attributes,
            }
        )

    def finish(self, error: BaseException | None = None) -> None:
        if self.end_time is not None:
            return
        self.end_time = datetime.now(tz=UTC)
        self.duration_ms = round((time.perf_counter() - self._start_mono) * 1000.0, 3)
        if error is not None:
            self.status = SpanStatus.ERROR
            self.error_message = f"{type(error).__name__}: {error}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "duration_ms": self.duration_ms,
            "status": self.status.value,
            "error_message": self.error_message,
            "attributes": dict(self.attributes),
            "events": list(self.events),
        }


class Tracer:
    """Minimal tracer storing completed spans for inspection or export."""

    def __init__(self, service_name: str = "finai", max_spans: int = 1000) -> None:
        self.service_name = service_name
        self._max_spans = max_spans
        self._lock = threading.Lock()
        self._completed: list[Span] = []

    @contextmanager
    def span(self, name: str, **attributes: Any) -> Iterator[Span]:
        parent = _current_span_var.get()
        active = Span(
            name=name,
            trace_id=parent.trace_id if parent else uuid4().hex,
            parent_span_id=parent.span_id if parent else None,
            attributes={"service": self.service_name, **attributes},
        )
        token = _current_span_var.set(active)
        try:
            yield active
        except BaseException as exc:
            active.finish(error=exc)
            raise
        else:
            active.finish()
        finally:
            _current_span_var.reset(token)
            with self._lock:
                self._completed.append(active)
                if len(self._completed) > self._max_spans:
                    del self._completed[: len(self._completed) - self._max_spans]

    def drain_spans(self) -> list[Span]:
        with self._lock:
            spans = list(self._completed)
            self._completed.clear()
            return spans

    @property
    def current_span(self) -> Span | None:
        return _current_span_var.get()


@contextmanager
def record_duration(
    histogram: Histogram,
    labels: Mapping[str, str] | None = None,
) -> Iterator[None]:
    """Observe elapsed wall time in seconds into ``histogram``."""
    start = time.perf_counter()
    try:
        yield
    finally:
        histogram.observe(time.perf_counter() - start, labels=labels)


default_registry = MetricsRegistry()
default_tracer = Tracer()

__all__ = [
    "Counter",
    "Gauge",
    "Histogram",
    "MetricsRegistry",
    "Span",
    "SpanStatus",
    "Tracer",
    "default_registry",
    "default_tracer",
    "record_duration",
]
