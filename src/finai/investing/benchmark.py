"""Benchmark-relative analytics: alpha, beta, correlation, and capture ratios."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping, Sequence

EPSILON = 1e-12


@dataclass(frozen=True)
class BenchmarkReport:
    """Relative performance and factor-sensitivity report vs a benchmark."""

    periods: int
    periods_per_year: int
    portfolio_ann_return: float
    benchmark_ann_return: float
    excess_ann_return: float
    beta: float | None
    jensen_alpha: float | None
    correlation: float | None
    r_squared: float | None
    tracking_error: float
    information_ratio: float | None
    treynor_ratio: float | None
    upside_capture: float | None
    downside_capture: float | None


def _validate_pair(portfolio_returns: Sequence[float], benchmark_returns: Sequence[float]) -> None:
    if len(portfolio_returns) != len(benchmark_returns):
        raise ValueError("Return series must have identical length")
    if len(portfolio_returns) < 2:
        raise ValueError("At least two paired observations are required")


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def _covariance(x: Sequence[float], y: Sequence[float]) -> float:
    mx = _mean(x)
    my = _mean(y)
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / (len(x) - 1)


def _variance(x: Sequence[float]) -> float:
    mx = _mean(x)
    return sum((a - mx) ** 2 for a in x) / (len(x) - 1)


def _annualized_geo_return(returns: Sequence[float], periods_per_year: int) -> float:
    growth = 1.0
    for r in returns:
        growth *= max(0.0, 1.0 + r)
    years = len(returns) / periods_per_year
    if growth <= 0 or years <= 0:
        return -1.0
    return math.pow(growth, 1.0 / years) - 1.0


def beta(portfolio_returns: Sequence[float], benchmark_returns: Sequence[float]) -> float | None:
    """Sample CAPM beta measuring sensitivity to benchmark movements."""
    _validate_pair(portfolio_returns, benchmark_returns)
    bench_var = _variance(benchmark_returns)
    if bench_var <= EPSILON:
        return None
    return _covariance(portfolio_returns, benchmark_returns) / bench_var


def correlation(series_a: Sequence[float], series_b: Sequence[float]) -> float | None:
    """Pearson correlation coefficient bounded in [-1, 1]."""
    _validate_pair(series_a, series_b)
    var_a = _variance(series_a)
    var_b = _variance(series_b)
    denom = math.sqrt(var_a * var_b)
    if denom <= EPSILON:
        return None
    r = _covariance(series_a, series_b) / denom
    return max(-1.0, min(1.0, r))


def tracking_error(
    portfolio_returns: Sequence[float],
    benchmark_returns: Sequence[float],
    periods_per_year: int = 252,
) -> float:
    """Annualized standard deviation of active returns (portfolio - benchmark)."""
    _validate_pair(portfolio_returns, benchmark_returns)
    active = [p - b for p, b in zip(portfolio_returns, benchmark_returns)]
    return math.sqrt(_variance(active)) * math.sqrt(periods_per_year)


def information_ratio(
    portfolio_returns: Sequence[float],
    benchmark_returns: Sequence[float],
    periods_per_year: int = 252,
) -> float | None:
    """Annualized active return divided by tracking error."""
    _validate_pair(portfolio_returns, benchmark_returns)
    te = tracking_error(portfolio_returns, benchmark_returns, periods_per_year)
    if te <= EPSILON:
        return None
    active = [p - b for p, b in zip(portfolio_returns, benchmark_returns)]
    return (_mean(active) * periods_per_year) / te


def capture_ratios(
    portfolio_returns: Sequence[float],
    benchmark_returns: Sequence[float],
) -> tuple[float | None, float | None]:
    """Compute upside and downside capture ratios relative to the benchmark."""
    _validate_pair(portfolio_returns, benchmark_returns)

    up_pairs = [(p, b) for p, b in zip(portfolio_returns, benchmark_returns) if b > 0]
    dn_pairs = [(p, b) for p, b in zip(portfolio_returns, benchmark_returns) if b < 0]

    upside: float | None = None
    if up_pairs:
        p_up = math.prod(1.0 + p for p, _ in up_pairs) - 1.0
        b_up = math.prod(1.0 + b for _, b in up_pairs) - 1.0
        if abs(b_up) > EPSILON:
            upside = p_up / b_up

    downside: float | None = None
    if dn_pairs:
        p_dn = math.prod(1.0 + p for p, _ in dn_pairs) - 1.0
        b_dn = math.prod(1.0 + b for _, b in dn_pairs) - 1.0
        if abs(b_dn) > EPSILON:
            downside = p_dn / b_dn

    return upside, downside


def analyze_against_benchmark(
    portfolio_returns: Sequence[float],
    benchmark_returns: Sequence[float],
    risk_free_rate: float = 0.04,
    periods_per_year: int = 252,
) -> BenchmarkReport:
    """Produce a full benchmark-relative performance and attribution report."""
    _validate_pair(portfolio_returns, benchmark_returns)
    p_ann = _annualized_geo_return(portfolio_returns, periods_per_year)
    b_ann = _annualized_geo_return(benchmark_returns, periods_per_year)
    excess = p_ann - b_ann

    b = beta(portfolio_returns, benchmark_returns)
    corr = correlation(portfolio_returns, benchmark_returns)
    r2 = (corr * corr) if corr is not None else None
    te = tracking_error(portfolio_returns, benchmark_returns, periods_per_year)
    ir = information_ratio(portfolio_returns, benchmark_returns, periods_per_year)
    up_cap, dn_cap = capture_ratios(portfolio_returns, benchmark_returns)

    jensen: float | None = None
    treynor: float | None = None
    if b is not None:
        jensen = (p_ann - risk_free_rate) - b * (b_ann - risk_free_rate)
        if abs(b) > EPSILON:
            treynor = (p_ann - risk_free_rate) / b

    return BenchmarkReport(
        periods=len(portfolio_returns),
        periods_per_year=periods_per_year,
        portfolio_ann_return=round(p_ann, 6),
        benchmark_ann_return=round(b_ann, 6),
        excess_ann_return=round(excess, 6),
        beta=round(b, 4) if b is not None else None,
        jensen_alpha=round(jensen, 6) if jensen is not None else None,
        correlation=round(corr, 4) if corr is not None else None,
        r_squared=round(r2, 4) if r2 is not None else None,
        tracking_error=round(te, 6),
        information_ratio=round(ir, 4) if ir is not None else None,
        treynor_ratio=round(treynor, 4) if treynor is not None else None,
        upside_capture=round(up_cap, 4) if up_cap is not None else None,
        downside_capture=round(dn_cap, 4) if dn_cap is not None else None,
    )


def correlation_matrix(return_series: Mapping[str, Sequence[float]]) -> dict[str, dict[str, float]]:
    """Compute pairwise Pearson correlation matrix across named return series."""
    keys = list(return_series.keys())
    matrix: dict[str, dict[str, float]] = {k: {} for k in keys}
    for k1 in keys:
        for k2 in keys:
            if k1 == k2:
                matrix[k1][k2] = 1.0
            else:
                val = correlation(return_series[k1], return_series[k2])
                matrix[k1][k2] = round(val, 4) if val is not None else 0.0
    return matrix
