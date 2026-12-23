"""Financial planning modules for taxes, retirement, FIRE, inflation, and net worth."""

from finai.planning.tax_brackets import (
    BracketSlice,
    Jurisdiction,
    RegimeComparison,
    TaxBracket,
    TaxCalculationResult,
    TaxRegime,
    USFilingStatus,
    calculate_tax,
    compare_india_regimes,
    estimate_marginal_savings,
    get_india_schedule,
    get_us_schedule,
)

__all__ = [
    "BracketSlice",
    "Jurisdiction",
    "RegimeComparison",
    "TaxBracket",
    "TaxCalculationResult",
    "TaxRegime",
    "USFilingStatus",
    "calculate_tax",
    "compare_india_regimes",
    "estimate_marginal_savings",
    "get_india_schedule",
    "get_us_schedule",
]
