"""Hybrid deterministic-rule and Multinomial Naive Bayes transaction categorizer."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
import math
import re
from typing import Iterable, Mapping, Sequence

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS: frozenset[str] = frozenset(
    {"the", "and", "for", "with", "pos", "debit", "credit", "card", "inc", "llc", "us"}
)


@dataclass(frozen=True)
class CategorizerInput:
    """Normalized transaction fields consumed by the categorizer."""

    description: str
    amount: Decimal
    merchant: str = ""
    transaction_id: str | None = None


@dataclass(frozen=True)
class LabeledTransaction:
    """Supervised training example for the Naive Bayes model."""

    item: CategorizerInput
    category: str


@dataclass(frozen=True)
class CategoryRule:
    """Deterministic priority-ordered categorization rule."""

    name: str
    category: str
    pattern: str
    priority: int = 100
    is_regex: bool = False
    match_merchant_only: bool = False
    min_abs_amount: Decimal | None = None
    max_abs_amount: Decimal | None = None
    sign: str | None = None  # "debit", "credit", or None

    def matches(self, item: CategorizerInput) -> bool:
        """Return True when this rule matches the supplied transaction."""
        if self.sign == "debit" and item.amount >= 0:
            return False
        if self.sign == "credit" and item.amount <= 0:
            return False
        abs_amt = abs(item.amount)
        if self.min_abs_amount is not None and abs_amt < self.min_abs_amount:
            return False
        if self.max_abs_amount is not None and abs_amt > self.max_abs_amount:
            return False

        target = item.merchant if self.match_merchant_only else f"{item.merchant} {item.description}"
        if self.is_regex:
            return re.search(self.pattern, target, flags=re.IGNORECASE) is not None
        return self.pattern.lower() in target.lower()


@dataclass(frozen=True)
class CategoryPrediction:
    """Predicted category with provenance, confidence, and review flag."""

    category: str
    confidence: float
    source: str  # "override", "rule:<name>", "naive_bayes", "fallback"
    needs_review: bool
    alternatives: tuple[tuple[str, float], ...] = ()


def _amount_bucket(amount: Decimal) -> str:
    sign = "in" if amount > 0 else "out"
    value = abs(amount)
    if value < Decimal("10"):
        return f"amt_{sign}_micro"
    if value < Decimal("35"):
        return f"amt_{sign}_small"
    if value < Decimal("120"):
        return f"amt_{sign}_medium"
    if value < Decimal("500"):
        return f"amt_{sign}_large"
    return f"amt_{sign}_xlarge"


def extract_features(item: CategorizerInput) -> list[str]:
    """Extract unigrams, bigrams, merchant prefix, and amount-bucket tokens."""
    raw = f"{item.merchant} {item.merchant} {item.description}".lower()
    tokens = [t for t in _TOKEN_RE.findall(raw) if len(t) > 1 and t not in _STOPWORDS]
    features = list(tokens)
    for i in range(len(tokens) - 1):
        features.append(f"{tokens[i]}_{tokens[i + 1]}")
    if item.merchant:
        merchant_key = "_".join(_TOKEN_RE.findall(item.merchant.lower()))
        if merchant_key:
            features.append(f"merch={merchant_key}")
    features.append(_amount_bucket(item.amount))
    return features


class MultinomialNaiveBayes:
    """Multinomial Naive Bayes classifier with Laplace smoothing and online updates."""

    def __init__(self, alpha: float = 1.0) -> None:
        if alpha <= 0:
            raise ValueError("alpha must be positive")
        self.alpha = alpha
        self._class_doc_counts: Counter[str] = Counter()
        self._class_token_totals: Counter[str] = Counter()
        self._token_counts: dict[str, Counter[str]] = defaultdict(Counter)
        self._vocabulary: set[str] = set()
        self._total_docs = 0

    @property
    def classes(self) -> tuple[str, ...]:
        return tuple(sorted(self._class_doc_counts.keys()))

    @property
    def is_fitted(self) -> bool:
        return self._total_docs > 0

    def fit(self, examples: Iterable[LabeledTransaction]) -> "MultinomialNaiveBayes":
        """Reset model state and train on the provided labeled examples."""
        self._class_doc_counts.clear()
        self._class_token_totals.clear()
        self._token_counts.clear()
        self._vocabulary.clear()
        self._total_docs = 0
        return self.partial_fit(examples)

    def partial_fit(self, examples: Iterable[LabeledTransaction]) -> "MultinomialNaiveBayes":
        """Incrementally update token and prior counts with new labeled examples."""
        for example in examples:
            label = example.category
            feats = extract_features(example.item)
            self._class_doc_counts[label] += 1
            self._total_docs += 1
            counter = self._token_counts[label]
            for feat in feats:
                counter[feat] += 1
                self._class_token_totals[label] += 1
                self._vocabulary.add(feat)
        return self

    def predict_proba(self, item: CategorizerInput) -> dict[str, float]:
        """Compute softmax-calibrated posterior probabilities across all classes."""
        if not self.is_fitted:
            return {}
        feats = extract_features(item)
        vocab_size = max(len(self._vocabulary), 1)
        log_scores: dict[str, float] = {}
        for label in self._class_doc_counts:
            log_prob = math.log(self._class_doc_counts[label] / self._total_docs)
            denom = self._class_token_totals[label] + self.alpha * vocab_size
            counts = self._token_counts[label]
            for feat in feats:
                log_prob += math.log((counts.get(feat, 0) + self.alpha) / denom)
            log_scores[label] = log_prob

        max_log = max(log_scores.values())
        exp_scores = {k: math.exp(v - max_log) for k, v in log_scores.items()}
        total = sum(exp_scores.values())
        return {k: v / total for k, v in exp_scores.items()}


@dataclass
class HybridCategorizer:
    """Two-stage transaction categorizer combining rules and Naive Bayes."""

    rules: Sequence[CategoryRule] = field(default_factory=tuple)
    merchant_overrides: Mapping[str, str] = field(default_factory=dict)
    model: MultinomialNaiveBayes = field(default_factory=MultinomialNaiveBayes)
    review_threshold: float = 0.65
    fallback_category: str = "Uncategorized"

    def __post_init__(self) -> None:
        self._sorted_rules = sorted(self.rules, key=lambda r: r.priority)
        self._overrides = {k.strip().lower(): v for k, v in self.merchant_overrides.items()}

    def train(self, examples: Iterable[LabeledTransaction]) -> None:
        """Train the underlying Naive Bayes model from scratch."""
        self.model.fit(examples)

    def learn(self, item: CategorizerInput, category: str) -> None:
        """Record a user correction incrementally in the Naive Bayes model."""
        self.model.partial_fit([LabeledTransaction(item=item, category=category)])

    def categorize(self, item: CategorizerInput) -> CategoryPrediction:
        """Predict the category for a single transaction."""
        merchant_norm = item.merchant.strip().lower()
        if merchant_norm and merchant_norm in self._overrides:
            return CategoryPrediction(
                category=self._overrides[merchant_norm],
                confidence=1.0,
                source="override",
                needs_review=False,
            )

        for rule in self._sorted_rules:
            if rule.matches(item):
                return CategoryPrediction(
                    category=rule.category,
                    confidence=0.97,
                    source=f"rule:{rule.name}",
                    needs_review=False,
                )

        probs = self.model.predict_proba(item)
        if not probs:
            return CategoryPrediction(
                category=self.fallback_category,
                confidence=0.0,
                source="fallback",
                needs_review=True,
            )

        ranked = sorted(probs.items(), key=lambda pair: pair[1], reverse=True)
        best_cat, best_prob = ranked[0]
        alternatives = tuple((c, round(p, 4)) for c, p in ranked[1:4])
        if best_prob < 0.25:
            return CategoryPrediction(
                category=self.fallback_category,
                confidence=round(best_prob, 4),
                source="fallback",
                needs_review=True,
                alternatives=tuple((c, round(p, 4)) for c, p in ranked[:3]),
            )

        return CategoryPrediction(
            category=best_cat,
            confidence=round(best_prob, 4),
            source="naive_bayes",
            needs_review=best_prob < self.review_threshold,
            alternatives=alternatives,
        )

    def categorize_many(self, items: Iterable[CategorizerInput]) -> list[CategoryPrediction]:
        """Categorize a batch of transactions preserving order."""
        return [self.categorize(item) for item in items]


def evaluate_predictions(
    truths: Sequence[str],
    predictions: Sequence[CategoryPrediction],
) -> dict[str, float]:
    """Compute overall accuracy and macro-averaged F1 across labeled samples."""
    if len(truths) != len(predictions):
        raise ValueError("truths and predictions must have the same length")
    if not truths:
        return {"accuracy": 0.0, "macro_f1": 0.0}

    correct = sum(1 for t, p in zip(truths, predictions) if t == p.category)
    labels = sorted(set(truths) | {p.category for p in predictions})
    f1_scores: list[float] = []
    for label in labels:
        tp = sum(1 for t, p in zip(truths, predictions) if t == label and p.category == label)
        fp = sum(1 for t, p in zip(truths, predictions) if t != label and p.category == label)
        fn = sum(1 for t, p in zip(truths, predictions) if t == label and p.category != label)
        denom = 2 * tp + fp + fn
        f1_scores.append((2 * tp / denom) if denom else 0.0)
    return {
        "accuracy": round(correct / len(truths), 4),
        "macro_f1": round(sum(f1_scores) / len(f1_scores), 4),
    }
