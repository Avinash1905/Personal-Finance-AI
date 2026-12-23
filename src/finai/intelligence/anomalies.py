"""Spending anomaly and fraud-signal detection engine."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import Enum
from statistics import median
from typing import Iterable, Sequence


class Severity(str, Enum):
    """Alert severity levels sorted from informational to critical."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class AnomalyKind(str, Enum):
    """Categories of suspicious or unusual spending behavior."""

    CATEGORY_OUTLIER = "category_outlier"
    MERCHANT_OUTLIER = "merchant_outlier"
    DUPLICATE_CHARGE = "duplicate_charge"
    VELOCITY_BURST = "velocity_burst"
    NEW_HIGH_VALUE_MERCHANT = "new_high_value_merchant"


@dataclass(frozen=True)
class SpendTx:
    """Transaction record inspected by the anomaly detector."""

    transaction_id: str
    account_id: str
    merchant_key: str
    merchant_name: str
    category: str
    timestamp: datetime
    amount: Decimal  # negative for spending debits


@dataclass(frozen=True)
class AnomalyAlert:
    """Actionable anomaly or fraud alert tied to a single transaction."""

    transaction_id: str
    kind: AnomalyKind
    severity: Severity
    risk_score: float  # 0.0 - 1.0
    observed_amount: Decimal
    baseline_amount: Decimal | None
    message: str


def _quantile(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = (len(sorted_vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _modified_z_score(value: float, samples: Sequence[float]) -> tuple[float, float]:
    """Compute Iglewicz-Hoaglin MAD-based modified z-score and sample median."""
    med = float(median(samples))
    abs_devs = [abs(x - med) for x in samples]
    mad = float(median(abs_devs))
    if mad == 0.0:
        # Fall back to IQR-scaled dispersion if half the samples are identical.
        sorted_s = sorted(samples)
        iqr = _quantile(sorted_s, 0.75) - _quantile(sorted_s, 0.25)
        if iqr == 0.0:
            return (0.0 if value <= med else 5.0), med
        return (value - med) / iqr, med
    return 0.6745 * (value - med) / mad, med


def _iqr_upper_fence(samples: Sequence[float], multiplier: float = 1.5) -> float:
    sorted_s = sorted(samples)
    q1 = _quantile(sorted_s, 0.25)
    q3 = _quantile(sorted_s, 0.75)
    return q3 + multiplier * (q3 - q1)


def _severity_from_score(score: float) -> Severity:
    if score >= 0.85:
        return Severity.CRITICAL
    if score >= 0.65:
        return Severity.HIGH
    if score >= 0.45:
        return Severity.MEDIUM
    return Severity.LOW


class AnomalyDetector:
    """Detect statistical outliers, duplicates, and velocity bursts in debits."""

    def __init__(
        self,
        min_history: int = 5,
        z_threshold: float = 3.5,
        duplicate_window_hours: int = 24,
        velocity_window_hours: int = 24,
        velocity_count_threshold: int = 6,
        new_merchant_amount_threshold: Decimal = Decimal("300.00"),
    ) -> None:
        self.min_history = max(min_history, 3)
        self.z_threshold = z_threshold
        self.duplicate_window = timedelta(hours=duplicate_window_hours)
        self.velocity_window = timedelta(hours=velocity_window_hours)
        self.velocity_count_threshold = velocity_count_threshold
        self.new_merchant_amount_threshold = new_merchant_amount_threshold

    def detect(
        self,
        history: Iterable[SpendTx],
        recent: Iterable[SpendTx],
    ) -> list[AnomalyAlert]:
        """Compare recent debit transactions against historical baselines."""
        hist_debits = [t for t in history if t.amount < 0]
        recent_debits = sorted((t for t in recent if t.amount < 0), key=lambda t: t.timestamp)

        by_category: dict[str, list[float]] = defaultdict(list)
        by_merchant: dict[str, list[float]] = defaultdict(list)
        seen_merchants: set[str] = set()
        for tx in hist_debits:
            amt = float(abs(tx.amount))
            by_category[tx.category].append(amt)
            by_merchant[tx.merchant_key].append(amt)
            seen_merchants.add(tx.merchant_key)

        alerts: list[AnomalyAlert] = []
        recent_by_account: dict[str, list[SpendTx]] = defaultdict(list)
        seen_dup_keys: dict[tuple[str, str, Decimal], SpendTx] = {}

        for tx in recent_debits:
            amt_dec = abs(tx.amount)
            amt = float(amt_dec)

            # 1. Duplicate charge check.
            dup_key = (tx.account_id, tx.merchant_key, amt_dec)
            prev_tx = seen_dup_keys.get(dup_key)
            if prev_tx is not None and (tx.timestamp - prev_tx.timestamp) <= self.duplicate_window:
                gap_mins = int((tx.timestamp - prev_tx.timestamp).total_seconds() // 60)
                score = 0.88 if gap_mins <= 60 else 0.72
                alerts.append(
                    AnomalyAlert(
                        transaction_id=tx.transaction_id,
                        kind=AnomalyKind.DUPLICATE_CHARGE,
                        severity=_severity_from_score(score),
                        risk_score=score,
                        observed_amount=amt_dec,
                        baseline_amount=amt_dec,
                        message=(
                            f"Possible duplicate charge of {amt_dec} at {tx.merchant_name} "
                            f"({gap_mins} min after {prev_tx.transaction_id})."
                        ),
                    )
                )
            seen_dup_keys[dup_key] = tx

            # 2. Merchant-specific outlier check.
            merch_samples = by_merchant.get(tx.merchant_key, [])
            if len(merch_samples) >= self.min_history:
                z, med = _modified_z_score(amt, merch_samples)
                upper = _iqr_upper_fence(merch_samples)
                if z >= self.z_threshold and amt > upper and amt > med * 1.5:
                    score = min(1.0, 0.45 + 0.08 * min(z, 6.0))
                    alerts.append(
                        AnomalyAlert(
                            transaction_id=tx.transaction_id,
                            kind=AnomalyKind.MERCHANT_OUTLIER,
                            severity=_severity_from_score(score),
                            risk_score=round(score, 4),
                            observed_amount=amt_dec,
                            baseline_amount=Decimal(f"{med:.2f}"),
                            message=(
                                f"{tx.merchant_name} charge of {amt_dec} is unusually high "
                                f"vs median {med:.2f} (modified z={z:.2f})."
                            ),
                        )
                    )
            elif tx.merchant_key not in seen_merchants and amt_dec >= self.new_merchant_amount_threshold:
                ratio = float(amt_dec / self.new_merchant_amount_threshold)
                score = min(0.92, 0.50 + 0.15 * min(ratio, 2.5))
                alerts.append(
                    AnomalyAlert(
                        transaction_id=tx.transaction_id,
                        kind=AnomalyKind.NEW_HIGH_VALUE_MERCHANT,
                        severity=_severity_from_score(score),
                        risk_score=round(score, 4),
                        observed_amount=amt_dec,
                        baseline_amount=self.new_merchant_amount_threshold,
                        message=(
                            f"First-time merchant {tx.merchant_name} charged {amt_dec}, "
                            f"exceeding new-merchant threshold {self.new_merchant_amount_threshold}."
                        ),
                    )
                )

            # 3. Category-level outlier check.
            cat_samples = by_category.get(tx.category, [])
            if len(cat_samples) >= self.min_history:
                z_cat, med_cat = _modified_z_score(amt, cat_samples)
                upper_cat = _iqr_upper_fence(cat_samples, multiplier=2.0)
                if z_cat >= self.z_threshold and amt > upper_cat:
                    score = min(0.95, 0.40 + 0.07 * min(z_cat, 7.0))
                    alerts.append(
                        AnomalyAlert(
                            transaction_id=tx.transaction_id,
                            kind=AnomalyKind.CATEGORY_OUTLIER,
                            severity=_severity_from_score(score),
                            risk_score=round(score, 4),
                            observed_amount=amt_dec,
                            baseline_amount=Decimal(f"{med_cat:.2f}"),
                            message=(
                                f"Charge of {amt_dec} in {tx.category} exceeds typical "
                                f"median {med_cat:.2f} (modified z={z_cat:.2f})."
                            ),
                        )
                    )

            # 4. Rolling velocity burst per account.
            acct_window = recent_by_account[tx.account_id]
            acct_window.append(tx)
            cutoff = tx.timestamp - self.velocity_window
            acct_window[:] = [item for item in acct_window if item.timestamp >= cutoff]
            if len(acct_window) >= self.velocity_count_threshold:
                burst_total = sum((abs(item.amount) for item in acct_window), Decimal("0.00"))
                score = min(0.95, 0.55 + 0.05 * (len(acct_window) - self.velocity_count_threshold))
                alerts.append(
                    AnomalyAlert(
                        transaction_id=tx.transaction_id,
                        kind=AnomalyKind.VELOCITY_BURST,
                        severity=_severity_from_score(score),
                        risk_score=round(score, 4),
                        observed_amount=burst_total,
                        baseline_amount=None,
                        message=(
                            f"Velocity burst on account {tx.account_id}: {len(acct_window)} "
                            f"charges totaling {burst_total} within rolling window."
                        ),
                    )
                )

            by_category[tx.category].append(amt)
            by_merchant[tx.merchant_key].append(amt)
            seen_merchants.add(tx.merchant_key)

        alerts.sort(key=lambda a: (-a.risk_score, a.transaction_id))
        return alerts
