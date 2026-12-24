"""Cashflow forecasting accuracy benchmark (MAE, RMSE, MAPE, bias, latency).

Evaluates rolling monthly spending predictors using exact ``Decimal`` input
series against synthetic household spending histories with seasonality.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import math
import time
from typing import Callable, Sequence

from finai.benchmarks import BenchmarkMetric, BenchmarkReport

Forecaster = Callable[[Sequence[Decimal]], Decimal]


@dataclass(frozen=True)
class ForecastBenchResult:
    """Standard forecast error metrics computed across backtest windows."""

    windows: int
    mae: float
    rmse: float
    mape_pct: float
    mean_bias: float
    elapsed_ms: float

    def to_dict(self) -> dict[str, object]:
        return {
            "windows": self.windows,
            "mae": round(self.mae, 4),
            "rmse": round(self.rmse, 4),
            "mape_pct": round(self.mape_pct, 4),
            "mean_bias": round(self.mean_bias, 4),
            "elapsed_ms": round(self.elapsed_ms, 3),
        }

    def format_summary(self) -> str:
        report = BenchmarkReport(
            suite="cashflow_forecast",
            sample_count=self.windows,
            metrics=[
                BenchmarkMetric("MAE", self.mae, "USD", higher_is_better=False),
                BenchmarkMetric("RMSE", self.rmse, "USD", higher_is_better=False),
                BenchmarkMetric("MAPE", self.mape_pct, "%", higher_is_better=False),
                BenchmarkMetric("mean_bias", self.mean_bias, "USD", higher_is_better=False),
                BenchmarkMetric("elapsed", self.elapsed_ms, "ms", higher_is_better=False),
            ],
        )
        return report.format_summary()


def naive_last_value(history: Sequence[Decimal]) -> Decimal:
    """Persistence baseline returning the most recent observed month."""
    return history[-1]


def moving_average_forecaster(history: Sequence[Decimal], window: int = 3) -> Decimal:
    """Simple trailing moving-average predictor."""
    slice_vals = history[-window:]
    return sum(slice_vals, Decimal("0")) / Decimal(len(slice_vals))


def ewma_forecaster(history: Sequence[Decimal], alpha: Decimal = Decimal("0.5")) -> Decimal:
    """Exponentially weighted moving-average predictor."""
    estimate = history[0]
    one_minus = Decimal("1") - alpha
    for obs in history[1:]:
        estimate = alpha * obs + one_minus * estimate
    return estimate


DEFAULT_MONTHLY_SPEND: tuple[Decimal, ...] = (
    Decimal("3120.00"), Decimal("2980.00"), Decimal("3050.00"),
    Decimal("3240.00"), Decimal("3180.00"), Decimal("3310.00"),
    Decimal("3490.00"), Decimal("3360.00"), Decimal("3190.00"),
    Decimal("3280.00"), Decimal("3620.00"), Decimal("4050.00"),
    Decimal("3150.00"), Decimal("3020.00"), Decimal("3110.00"),
    Decimal("3270.00"), Decimal("3210.00"), Decimal("3380.00"),
)


def evaluate_forecaster(
    series: Sequence[Decimal],
    forecaster: Forecaster,
    *,
    min_history: int = 4,
) -> ForecastBenchResult:
    """Run expanding-window one-step-ahead backtest over a numeric series."""
    if len(series) <= min_history:
        raise ValueError("series length must exceed min_history")

    errors: list[float] = []
    abs_errors: list[float] = []
    sq_errors: list[float] = []
    pct_errors: list[float] = []

    start = time.perf_counter()
    for idx in range(min_history, len(series)):
        history = series[:idx]
        actual = float(series[idx])
        predicted = float(forecaster(history))
        err = predicted - actual
        errors.append(err)
        abs_errors.append(abs(err))
        sq_errors.append(err * err)
        if actual != 0.0:
            pct_errors.append((abs(err) / abs(actual)) * 100.0)
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    n = len(errors)
    mae = sum(abs_errors) / n
    rmse = math.sqrt(sum(sq_errors) / n)
    mape = (sum(pct_errors) / len(pct_errors)) if pct_errors else 0.0
    bias = sum(errors) / n

    return ForecastBenchResult(
        windows=n,
        mae=mae,
        rmse=rmse,
        mape_pct=mape,
        mean_bias=bias,
        elapsed_ms=elapsed_ms,
    )


def run_default_forecast_bench() -> ForecastBenchResult:
    """Benchmark the EWMA forecaster against the reference monthly spend series."""
    return evaluate_forecaster(DEFAULT_MONTHLY_SPEND, ewma_forecaster, min_history=4)
