"""Portfolio risk metrics: Sharpe, Sortino, drawdown, VaR, and CVaR."""

from __future__ import annotations

from dataclasses import dataclass
import math
from statistics import NormalDist
from typing import Sequence

EPSILON = 1e-12
_STD_NORMAL = NormalDist(0.0, 1.0)


@dataclass(frozen=True)
class DrawdownReport:
    """Maximum peak-to-trough decline metrics over a return or equity curve."""

    max_drawdown: float  # negative fraction (e.g. -0.25 for -25%)
    peak_index: int
    trough_index: int
    recovery_index: int | None
    max_duration_periods: int
    current_drawdown: float
    ulcer_index: float


@dataclass(frozen=True)
class RiskReport:
    """Comprehensive risk-adjusted return summary."""

    periods: int
    periods_per_year: int
    annualized_return: float
    annualized_volatility: float
    downside_deviation: float
    sharpe_ratio: float | None
    sortino_ratio: float | None
    calmar_ratio: float | None
    var_95: float
    cvar_95: float
    var_99: float
    cvar_99: float
    drawdown: DrawdownReport


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def _sample_std(values: Sequence[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    mu = _mean(values)
    var = sum((x - mu) ** 2 for x in values) / (n - 1)
    return math.sqrt(var)


def annualized_volatility(returns: Sequence[float], periods_per_year: int = 252) -> float:
    """Sample standard deviation scaled to an annual horizon."""
    if len(returns) < 2:
        raise ValueError("At least two return observations are required")
    return _sample_std(returns) * math.sqrt(periods_per_year)


def downside_deviation(
    returns: Sequence[float],
    target_return: float = 0.0,
    periods_per_year: int = 252,
) -> float:
    """Annualized semi-deviation below ``target_return`` (per-period)."""
    if len(returns) < 1:
        raise ValueError("returns cannot be empty")
    neg_sq = [min(0.0, r - target_return) ** 2 for r in returns]
    semi_var = sum(neg_sq) / len(returns)
    return math.sqrt(semi_var) * math.sqrt(periods_per_year)


def sharpe_ratio(
    returns: Sequence[float],
    risk_free_rate: float = 0.04,
    periods_per_year: int = 252,
) -> float | None:
    """Annualized Sharpe ratio using geometric/arithmetic excess return."""
    if len(returns) < 2:
        raise ValueError("At least two return observations are required")
    rf_period = risk_free_rate / periods_per_year
    excess = [r - rf_period for r in returns]
    vol = _sample_std(excess)
    if vol <= EPSILON:
        return None
    return (_mean(excess) / vol) * math.sqrt(periods_per_year)


def sortino_ratio(
    returns: Sequence[float],
    risk_free_rate: float = 0.04,
    periods_per_year: int = 252,
) -> float | None:
    """Annualized Sortino ratio penalizing only downside volatility below MAR."""
    if len(returns) < 2:
        raise ValueError("At least two return observations are required")
    rf_period = risk_free_rate / periods_per_year
    dd = downside_deviation(returns, target_return=rf_period, periods_per_year=periods_per_year)
    if dd <= EPSILON:
        return None
    ann_excess = (_mean(returns) - rf_period) * periods_per_year
    return ann_excess / dd


def max_drawdown(returns: Sequence[float]) -> DrawdownReport:
    """Calculate peak-to-trough maximum drawdown, recovery, and Ulcer Index."""
    if not returns:
        raise ValueError("returns cannot be empty")

    equity = [1.0]
    for r in returns:
        equity.append(max(0.0, equity[-1] * (1.0 + r)))

    peak = equity[0]
    peak_idx = 0
    best_dd = 0.0
    best_peak_idx = 0
    best_trough_idx = 0
    drawdowns_pct: list[float] = []

    current_duration = 0
    max_duration = 0

    for idx, val in enumerate(equity):
        if val >= peak:
            peak = val
            peak_idx = idx
            current_duration = 0
            dd = 0.0
        else:
            dd = (val / peak) - 1.0 if peak > EPSILON else 0.0
            current_duration += 1
            if current_duration > max_duration:
                max_duration = current_duration
            if dd < best_dd:
                best_dd = dd
                best_peak_idx = peak_idx
                best_trough_idx = idx
        drawdowns_pct.append(dd * 100.0)

    # Identify recovery point after the worst trough.
    peak_val = equity[best_peak_idx]
    recovery_idx: int | None = None
    if best_dd < 0:
        for idx in range(best_trough_idx + 1, len(equity)):
            if equity[idx] >= peak_val - EPSILON:
                recovery_idx = idx
                break

    ulcer = math.sqrt(sum(d * d for d in drawdowns_pct) / len(drawdowns_pct))
    current_dd = (equity[-1] / peak - 1.0) if peak > EPSILON else 0.0

    return DrawdownReport(
        max_drawdown=round(best_dd, 6),
        peak_index=best_peak_idx,
        trough_index=best_trough_idx,
        recovery_index=recovery_idx,
        max_duration_periods=max_duration,
        current_drawdown=round(current_dd, 6),
        ulcer_index=round(ulcer, 4),
    )


def historical_var(returns: Sequence[float], confidence: float = 0.95) -> float:
    """Historical Value-at-Risk reported as a positive loss magnitude."""
    if not returns:
        raise ValueError("returns cannot be empty")
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be in (0, 1)")
    ordered = sorted(returns)
    idx = max(0, min(len(ordered) - 1, int(math.floor((1.0 - confidence) * len(ordered)))))
    return max(0.0, -ordered[idx])


def parametric_var(returns: Sequence[float], confidence: float = 0.95) -> float:
    """Gaussian parametric Value-at-Risk reported as a positive loss magnitude."""
    if len(returns) < 2:
        raise ValueError("At least two return observations are required")
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be in (0, 1)")
    mu = _mean(returns)
    sigma = _sample_std(returns)
    z = _STD_NORMAL.inv_cdf(1.0 - confidence)
    return max(0.0, -(mu + z * sigma))


def conditional_var(returns: Sequence[float], confidence: float = 0.95) -> float:
    """Historical Conditional VaR / Expected Shortfall as a positive loss magnitude."""
    if not returns:
        raise ValueError("returns cannot be empty")
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be in (0, 1)")
    ordered = sorted(returns)
    cutoff = max(1, int(math.ceil((1.0 - confidence) * len(ordered))))
    tail = ordered[:cutoff]
    return max(0.0, -_mean(tail))


def evaluate_risk(
    returns: Sequence[float],
    risk_free_rate: float = 0.04,
    periods_per_year: int = 252,
) -> RiskReport:
    """Compute a complete suite of volatility, ratio, drawdown, and tail-risk metrics."""
    if len(returns) < 2:
        raise ValueError("At least two return observations are required")

    growth = 1.0
    for r in returns:
        growth *= max(0.0, 1.0 + r)
    years = len(returns) / periods_per_year
    ann_ret = (math.pow(growth, 1.0 / years) - 1.0) if (growth > 0 and years > 0) else -1.0

    ann_vol = annualized_volatility(returns, periods_per_year)
    dd_dev = downside_deviation(returns, risk_free_rate / periods_per_year, periods_per_year)
    sr = sharpe_ratio(returns, risk_free_rate, periods_per_year)
    so = sortino_ratio(returns, risk_free_rate, periods_per_year)
    dd = max_drawdown(returns)
    calmar = (ann_ret / abs(dd.max_drawdown)) if abs(dd.max_drawdown) > EPSILON else None

    return RiskReport(
        periods=len(returns),
        periods_per_year=periods_per_year,
        annualized_return=round(ann_ret, 6),
        annualized_volatility=round(ann_vol, 6),
        downside_deviation=round(dd_dev, 6),
        sharpe_ratio=round(sr, 4) if sr is not None else None,
        sortino_ratio=round(so, 4) if so is not None else None,
        calmar_ratio=round(calmar, 4) if calmar is not None else None,
        var_95=round(historical_var(returns, 0.95), 6),
        cvar_95=round(conditional_var(returns, 0.95), 6),
        var_99=round(historical_var(returns, 0.99), 6),
        cvar_99=round(conditional_var(returns, 0.99), 6),
        drawdown=dd,
    )
