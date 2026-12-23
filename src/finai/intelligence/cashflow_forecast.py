"""EWMA damped-trend and day-of-week seasonal cash-flow forecaster."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import math
from typing import Iterable, Sequence

_CENT = Decimal("0.01")
_Z_90 = 1.6449


@dataclass(frozen=True)
class DailyCashFlow:
    """Observed net daily cash flow (inflows minus outflows)."""

    flow_date: date
    net_amount: Decimal


@dataclass(frozen=True)
class ScheduledCashItem:
    """Known future bill or paycheck overlaid onto statistical forecasts."""

    due_date: date
    amount: Decimal  # positive inflow, negative outflow
    label: str = ""


@dataclass(frozen=True)
class ForecastPoint:
    """Single day forecast with uncertainty band and cumulative balance."""

    forecast_date: date
    expected_net: Decimal
    scheduled_net: Decimal
    lower_bound: Decimal
    upper_bound: Decimal
    projected_balance: Decimal


@dataclass(frozen=True)
class ForecastMetrics:
    """In-sample or backtest error metrics for forecast diagnostics."""

    mae: Decimal
    rmse: Decimal
    residual_std: float


@dataclass(frozen=True)
class CashFlowForecast:
    """Complete multi-day cash-flow forecast and liquidity risk summary."""

    start_date: date
    horizon_days: int
    opening_balance: Decimal
    points: tuple[ForecastPoint, ...]
    ending_balance: Decimal
    min_balance: Decimal
    min_balance_date: date
    low_cash_warning_date: date | None
    metrics: ForecastMetrics


def _q(value: Decimal | float) -> Decimal:
    return Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)


def _fill_daily_series(history: Sequence[DailyCashFlow]) -> list[DailyCashFlow]:
    if not history:
        return []
    by_day: dict[date, Decimal] = defaultdict(lambda: Decimal("0.00"))
    for row in history:
        by_day[row.flow_date] += row.net_amount
    start = min(by_day.keys())
    end = max(by_day.keys())
    cursor = start
    filled: list[DailyCashFlow] = []
    while cursor <= end:
        filled.append(DailyCashFlow(flow_date=cursor, net_amount=by_day.get(cursor, Decimal("0.00"))))
        cursor += timedelta(days=1)
    return filled


def _estimate_dow_seasonality(series: Sequence[DailyCashFlow]) -> list[float]:
    """Compute additive day-of-week seasonal adjustments summing to zero."""
    if len(series) < 14:
        return [0.0] * 7
    overall_mean = sum(float(p.net_amount) for p in series) / len(series)
    buckets: list[list[float]] = [[] for _ in range(7)]
    for pt in series:
        buckets[pt.flow_date.weekday()].append(float(pt.net_amount) - overall_mean)
    raw = [sum(b) / len(b) if b else 0.0 for b in buckets]
    drift = sum(raw) / 7.0
    return [r - drift for r in raw]


class CashFlowForecaster:
    """Forecast daily net cash flows and balances using damped EWMA + seasonality."""

    def __init__(
        self,
        alpha: float = 0.25,
        beta: float = 0.08,
        phi: float = 0.85,
        low_cash_threshold: Decimal = Decimal("500.00"),
    ) -> None:
        if not (0.0 < alpha <= 1.0):
            raise ValueError("alpha must be in (0, 1]")
        if not (0.0 <= beta <= 1.0):
            raise ValueError("beta must be in [0, 1]")
        if not (0.0 < phi <= 1.0):
            raise ValueError("phi must be in (0, 1]")
        self.alpha = alpha
        self.beta = beta
        self.phi = phi
        self.low_cash_threshold = low_cash_threshold

    def _fit_state(
        self,
        series: Sequence[DailyCashFlow],
        seasonal: Sequence[float],
    ) -> tuple[float, float, ForecastMetrics]:
        deseasonalized = [float(p.net_amount) - seasonal[p.flow_date.weekday()] for p in series]
        level = deseasonalized[0]
        trend = 0.0
        residuals: list[float] = []
        for idx in range(1, len(deseasonalized)):
            pred = level + self.phi * trend
            actual = deseasonalized[idx]
            residuals.append(actual - pred)
            new_level = self.alpha * actual + (1.0 - self.alpha) * pred
            trend = self.beta * (new_level - level) + (1.0 - self.beta) * self.phi * trend
            level = new_level

        if residuals:
            mae = sum(abs(r) for r in residuals) / len(residuals)
            mse = sum(r * r for r in residuals) / len(residuals)
            rmse = math.sqrt(mse)
        else:
            mae = 0.0
            rmse = 0.0
        return level, trend, ForecastMetrics(mae=_q(mae), rmse=_q(rmse), residual_std=rmse)

    def forecast(
        self,
        history: Iterable[DailyCashFlow],
        opening_balance: Decimal,
        horizon_days: int = 30,
        scheduled: Iterable[ScheduledCashItem] = (),
        start_date: date | None = None,
    ) -> CashFlowForecast:
        """Generate a ``horizon_days`` cash-flow forecast with 90% prediction bands."""
        if horizon_days < 1:
            raise ValueError("horizon_days must be positive")
        filled = _fill_daily_series(list(history))
        if start_date is None:
            start_date = (filled[-1].flow_date + timedelta(days=1)) if filled else date.today()

        sched_by_day: dict[date, Decimal] = defaultdict(lambda: Decimal("0.00"))
        for item in scheduled:
            sched_by_day[item.due_date] += item.amount

        if filled:
            seasonal = _estimate_dow_seasonality(filled)
            level, trend, metrics = self._fit_state(filled, seasonal)
        else:
            seasonal = [0.0] * 7
            level, trend = 0.0, 0.0
            metrics = ForecastMetrics(mae=Decimal("0.00"), rmse=Decimal("0.00"), residual_std=0.0)

        points: list[ForecastPoint] = []
        running = _q(opening_balance)
        min_bal = running
        min_date = start_date
        warning_date: date | None = None
        phi_accum = 0.0

        for h in range(1, horizon_days + 1):
            f_date = start_date + timedelta(days=h - 1)
            phi_accum += self.phi ** h
            stat_expected = level + phi_accum * trend + seasonal[f_date.weekday()]
            sched_net = _q(sched_by_day.get(f_date, Decimal("0.00")))
            expected_net = _q(stat_expected) + sched_net
            half_width = _Z_90 * metrics.residual_std * math.sqrt(h)
            lower = expected_net - _q(half_width)
            upper = expected_net + _q(half_width)
            running = _q(running + expected_net)

            if running < min_bal or h == 1:
                min_bal = running
                min_date = f_date
            if warning_date is None and running < self.low_cash_threshold:
                warning_date = f_date

            points.append(
                ForecastPoint(
                    forecast_date=f_date,
                    expected_net=expected_net,
                    scheduled_net=sched_net,
                    lower_bound=lower,
                    upper_bound=upper,
                    projected_balance=running,
                )
            )

        return CashFlowForecast(
            start_date=start_date,
            horizon_days=horizon_days,
            opening_balance=_q(opening_balance),
            points=tuple(points),
            ending_balance=running,
            min_balance=min_bal,
            min_balance_date=min_date,
            low_cash_warning_date=warning_date,
            metrics=metrics,
        )

    def backtest(self, history: Sequence[DailyCashFlow], holdout_days: int = 14) -> ForecastMetrics:
        """Evaluate out-of-sample MAE/RMSE on the final ``holdout_days`` of history."""
        filled = _fill_daily_series(list(history))
        if len(filled) <= holdout_days + 7:
            return ForecastMetrics(mae=Decimal("0.00"), rmse=Decimal("0.00"), residual_std=0.0)
        train = filled[:-holdout_days]
        test = filled[-holdout_days:]
        fc = self.forecast(train, opening_balance=Decimal("0.00"), horizon_days=holdout_days, start_date=test[0].flow_date)
        errors = [float(actual.net_amount - pred.expected_net) for actual, pred in zip(test, fc.points)]
        mae = sum(abs(e) for e in errors) / len(errors)
        rmse = math.sqrt(sum(e * e for e in errors) / len(errors))
        return ForecastMetrics(mae=_q(mae), rmse=_q(rmse), residual_std=rmse)
