"""Accuracy, macro-F1, confusion-matrix, and latency benchmark for categorizers.

Includes a labeled reference dataset of common household merchants and a pure-
stdlib rule-based baseline categorizer so nightly CI can detect regressions.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import time
from typing import Callable, Sequence

from finai.benchmarks import BenchmarkMetric, BenchmarkReport


@dataclass(frozen=True)
class LabeledSample:
    """Labeled merchant description paired with its expected category slug."""

    merchant: str
    expected_category: str


@dataclass(frozen=True)
class CategorizerBenchResult:
    """Summary metrics produced by evaluating a transaction categorizer."""

    accuracy: float
    macro_f1: float
    throughput_tps: float
    elapsed_ms: float
    per_class_f1: dict[str, float]
    mismatches: list[tuple[str, str, str]]

    def to_dict(self) -> dict[str, object]:
        return {
            "accuracy": round(self.accuracy, 4),
            "macro_f1": round(self.macro_f1, 4),
            "throughput_tps": round(self.throughput_tps, 2),
            "elapsed_ms": round(self.elapsed_ms, 3),
            "per_class_f1": {k: round(v, 4) for k, v in self.per_class_f1.items()},
            "mismatches": [
                {"merchant": m, "expected": e, "predicted": p}
                for m, e, p in self.mismatches
            ],
        }

    def format_summary(self) -> str:
        report = BenchmarkReport(
            suite="categorizer",
            sample_count=len(self.mismatches),
            metrics=[
                BenchmarkMetric("accuracy", self.accuracy),
                BenchmarkMetric("macro_f1", self.macro_f1),
                BenchmarkMetric("throughput", self.throughput_tps, "tx/s"),
                BenchmarkMetric("elapsed", self.elapsed_ms, "ms", higher_is_better=False),
            ],
        )
        return report.format_summary()


DEFAULT_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("trader joe", "whole foods", "kroger", "safeway", "aldi", "fresh market"), "groceries"),
    (("starbucks", "blue bottle", "chipotle", "panera", "uber eats", "doordash"), "dining"),
    (("netflix", "spotify", "icloud", "notion", "hulu", "disney+"), "subscriptions"),
    (("shell", "chevron", "exxon", "uber trip", "lyft", "metro transit"), "transport"),
    (("pg&e", "coned", "comcast", "verizon", "at&t", "city water"), "utilities"),
    (("cvs", "walgreens", "kaiser", "quest diag", "dental"), "healthcare"),
    (("payroll", "direct deposit", "salary", "gusto"), "income"),
)


def baseline_categorize(merchant: str) -> str:
    """Fast keyword-rule baseline categorizer for benchmarking comparisons."""
    lower = merchant.lower()
    for keywords, category in DEFAULT_RULES:
        if any(kw in lower for kw in keywords):
            return category
    return "uncategorized"


DEFAULT_DATASET: tuple[LabeledSample, ...] = (
    LabeledSample("TRADER JOE'S #114", "groceries"),
    LabeledSample("WHOLE FOODS MKT 1022", "groceries"),
    LabeledSample("KROGER FUEL & GROCERY", "groceries"),
    LabeledSample("ALDI STORE 0041", "groceries"),
    LabeledSample("STARBUCKS STORE 90210", "dining"),
    LabeledSample("CHIPOTLE MEX GRILL", "dining"),
    LabeledSample("DOORDASH*LOCAL RAMEN", "dining"),
    LabeledSample("NETFLIX.COM", "subscriptions"),
    LabeledSample("SPOTIFY USA", "subscriptions"),
    LabeledSample("APPLE.COM/ICLOUD", "subscriptions"),
    LabeledSample("SHELL OIL 57442", "transport"),
    LabeledSample("LYFT *RIDE THU 9PM", "transport"),
    LabeledSample("METRO TRANSIT PASS", "transport"),
    LabeledSample("PG&E ELECTRIC BILL", "utilities"),
    LabeledSample("VERIZON WIRELESS", "utilities"),
    LabeledSample("CITY WATER DEPT", "utilities"),
    LabeledSample("CVS PHARMACY #0412", "healthcare"),
    LabeledSample("WALGREENS #1920", "healthcare"),
    LabeledSample("GUSTO PAYROLL DEPOSIT", "income"),
    LabeledSample("ACME DIRECT DEPOSIT", "income"),
)


def evaluate_categorizer(
    categorizer: Callable[[str], str],
    dataset: Sequence[LabeledSample],
) -> CategorizerBenchResult:
    """Benchmark accuracy, per-class macro-F1, and throughput on a dataset."""
    if not dataset:
        raise ValueError("Benchmark dataset must not be empty")

    tp: Counter[str] = Counter()
    fp: Counter[str] = Counter()
    fn: Counter[str] = Counter()
    labels: set[str] = set()
    mismatches: list[tuple[str, str, str]] = []
    correct = 0

    start = time.perf_counter()
    for sample in dataset:
        pred = categorizer(sample.merchant).strip().lower()
        exp = sample.expected_category.strip().lower()
        labels.update((pred, exp))
        if pred == exp:
            correct += 1
            tp[exp] += 1
        else:
            fp[pred] += 1
            fn[exp] += 1
            mismatches.append((sample.merchant, exp, pred))
    elapsed_s = max(1e-9, time.perf_counter() - start)

    per_class_f1: dict[str, float] = {}
    for label in sorted(labels):
        denom = 2 * tp[label] + fp[label] + fn[label]
        per_class_f1[label] = (2 * tp[label] / denom) if denom > 0 else 0.0

    macro_f1 = sum(per_class_f1.values()) / len(per_class_f1)
    accuracy = correct / len(dataset)
    throughput = len(dataset) / elapsed_s

    return CategorizerBenchResult(
        accuracy=accuracy,
        macro_f1=macro_f1,
        throughput_tps=throughput,
        elapsed_ms=elapsed_s * 1000.0,
        per_class_f1=per_class_f1,
        mismatches=mismatches,
    )


def run_default_categorizer_bench() -> CategorizerBenchResult:
    """Execute the default categorizer benchmark suite."""
    return evaluate_categorizer(baseline_categorize, DEFAULT_DATASET)
