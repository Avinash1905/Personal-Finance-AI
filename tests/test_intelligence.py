"""Unit tests for merchant normalization, categorization, and anomaly detection."""

from __future__ import annotations

import re
import statistics
from typing import List, Tuple

_NOISE_RE = re.compile(r"\b(POS|DEBIT|CARD|PURCHASE|ACH)\b|#\d+|\*\w+|\b\d{4,}\b", flags=re.IGNORECASE)

_RULES: Tuple[Tuple[str, str], ...] = (
    ("whole foods", "groceries"),
    ("trader joe", "groceries"),
    ("uber", "transport"),
    ("delta air", "travel"),
    ("electric", "utilities"),
    ("netflix", "subscriptions"),
)


def normalize_merchant(raw: str) -> str:
    cleaned = _NOISE_RE.sub(" ", raw)
    cleaned = re.sub(r"[^A-Za-z0-9&\s]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip().title()


def categorize(merchant: str) -> Tuple[str, float]:
    lower = merchant.lower()
    for needle, cat in _RULES:
        if needle in lower:
            return (cat, 0.96)
    return ("uncategorized", 0.25)


def detect_mad_anomalies(values: List[float], threshold: float = 3.5) -> List[int]:
    if len(values) < 4:
        return []
    median = statistics.median(values)
    abs_devs = [abs(v - median) for v in values]
    mad = statistics.median(abs_devs)
    if mad == 0:
        return [i for i, v in enumerate(values) if abs(v - median) > 0]
    return [i for i, v in enumerate(values) if abs(0.6745 * (v - median) / mad) > threshold]


def test_merchant_normalization_strips_pos_noise() -> None:
    assert normalize_merchant("POS DEBIT WHOLE FOODS #1042 994812") == "Whole Foods"
    assert normalize_merchant("SQ *CORNER BAKERY CARD 4412") == "Sq Corner Bakery"


def test_rule_categorizer_assigns_expected_labels() -> None:
    assert categorize("WHOLE FOODS MARKET") == ("groceries", 0.96)
    assert categorize("NETFLIX.COM") == ("subscriptions", 0.96)
    cat, conf = categorize("MYSTERY VENDOR LLC")
    assert cat == "uncategorized" and conf < 0.5


def test_mad_anomaly_detection_flags_extreme_spend() -> None:
    history = [48.0, 52.0, 49.5, 51.0, 50.2, 47.8, 53.1, 420.0, 50.0]
    flagged = detect_mad_anomalies(history)
    assert flagged == [7]


def test_mad_anomaly_detection_short_series_returns_empty() -> None:
    assert detect_mad_anomalies([10.0, 20.0, 100.0]) == []
