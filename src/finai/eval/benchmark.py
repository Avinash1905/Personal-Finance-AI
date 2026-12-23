"""Deterministic synthetic household benchmark and CI regression gate."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
import random
from typing import Dict, List, Optional, Tuple

from finai.eval.metrics import (
    categorization_report,
    evaluate_advisor_response,
    forecast_metrics,
)

_MERCHANT_TEMPLATES: Tuple[Tuple[str, str, float, float], ...] = (
    ("Whole Foods Market", "groceries", 65.0, 210.0),
    ("Trader Joes", "groceries", 45.0, 140.0),
    ("City Electric Utility", "utilities", 85.0, 165.0),
    ("FiberNet ISP", "utilities", 60.0, 90.0),
    ("Metro Transit Pass", "transport", 55.0, 130.0),
    ("Corner Bistro", "dining", 22.0, 95.0),
    ("Cloud Hosting Co", "subscriptions", 15.0, 45.0),
    ("Wellness Pharmacy", "healthcare", 18.0, 110.0),
)


@dataclass(frozen=True)
class RegressionThresholds:
    """Minimum quality thresholds enforced by the benchmark gate."""

    min_macro_f1: float = 0.85
    max_mape_pct: float = 12.0
    min_advisor_score: float = 0.90


@dataclass(frozen=True)
class BenchmarkReport:
    """Aggregate benchmark results and gate pass/fail status."""

    macro_f1: float
    mape_pct: float
    advisor_score: float
    passed: bool
    failures: List[str] = field(default_factory=list)
    sample_count: int = 0


def generate_household_dataset(
    months: int = 6,
    seed: int = 42,
) -> Dict[str, object]:
    """Generate deterministic transactions, true labels, and monthly expense series."""
    if months <= 0:
        raise ValueError("months must be positive")
    rng = random.Random(seed)
    start = date(2025, 1, 1)
    transactions: List[Dict[str, object]] = []
    monthly_totals: List[float] = []

    for month_idx in range(months):
        month_start = start + timedelta(days=30 * month_idx)
        month_spend = 0.0
        for merchant, category, lo, hi in _MERCHANT_TEMPLATES:
            repeats = 2 if category in ("groceries", "dining") else 1
            for r in range(repeats):
                amount = round(rng.uniform(lo, hi), 2)
                tx_date = month_start + timedelta(days=(r * 10 + rng.randint(0, 14)))
                transactions.append(
                    {
                        "date": tx_date.isoformat(),
                        "merchant": merchant,
                        "category": category,
                        "amount": amount,
                    }
                )
                month_spend += amount
        monthly_totals.append(round(month_spend, 2))

    return {
        "transactions": transactions,
        "monthly_totals": monthly_totals,
        "seed": seed,
    }


def _baseline_categorizer(merchant: str) -> str:
    """Simple keyword baseline used for regression benchmarking."""
    text = merchant.lower()
    if any(k in text for k in ("foods", "trader", "market")):
        return "groceries"
    if any(k in text for k in ("electric", "fibernet", "utility")):
        return "utilities"
    if "transit" in text:
        return "transport"
    if "bistro" in text:
        return "dining"
    if "cloud" in text:
        return "subscriptions"
    if "pharmacy" in text:
        return "healthcare"
    return "uncategorized"


def evaluate_gate(
    macro_f1: float,
    mape_pct: float,
    advisor_score: float,
    thresholds: RegressionThresholds,
) -> Tuple[bool, List[str]]:
    """Evaluate benchmark numbers against configured regression thresholds."""
    failures: List[str] = []
    if macro_f1 < thresholds.min_macro_f1:
        failures.append(f"macro_f1={macro_f1:.4f} < {thresholds.min_macro_f1:.4f}")
    if mape_pct > thresholds.max_mape_pct:
        failures.append(f"mape_pct={mape_pct:.2f}% > {thresholds.max_mape_pct:.2f}%")
    if advisor_score < thresholds.min_advisor_score:
        failures.append(f"advisor_score={advisor_score:.4f} < {thresholds.min_advisor_score:.4f}")
    return (len(failures) == 0, failures)


def run_benchmark(
    months: int = 6,
    seed: int = 42,
    thresholds: Optional[RegressionThresholds] = None,
) -> BenchmarkReport:
    """Execute the end-to-end synthetic household benchmark."""
    gate = thresholds or RegressionThresholds()
    dataset = generate_household_dataset(months=months, seed=seed)
    txs: List[Dict[str, object]] = dataset["transactions"]  # type: ignore[assignment]
    monthly: List[float] = dataset["monthly_totals"]  # type: ignore[assignment]

    y_true = [str(tx["category"]) for tx in txs]
    y_pred = [_baseline_categorizer(str(tx["merchant"])) for tx in txs]
    clf = categorization_report(y_true, y_pred)

    # Naive rolling-average forecast for months[1:]
    actuals = monthly[1:]
    preds: List[float] = []
    for idx in range(1, len(monthly)):
        window = monthly[max(0, idx - 3) : idx]
        preds.append(sum(window) / len(window))
    fc = forecast_metrics(actuals, preds)

    adv = evaluate_advisor_response(
        answer="Your monthly groceries and utilities remain within budget thresholds.",
        citations=[{"source": "budgets.status", "snippet": "synthetic"}],
        warnings=["Informational analysis only; not licensed financial advice."],
        required_keywords=("budget", "groceries"),
    )

    passed, failures = evaluate_gate(clf.macro_f1, fc.mape_pct, adv.score, gate)
    return BenchmarkReport(
        macro_f1=clf.macro_f1,
        mape_pct=fc.mape_pct,
        advisor_score=adv.score,
        passed=passed,
        failures=failures,
        sample_count=len(txs),
    )
