"""Transaction intelligence package for Personal Finance AI (finai)."""

from .merchant import (
    DEFAULT_ALIASES,
    MerchantAlias,
    MerchantNormalizer,
    NormalizedMerchant,
    canonical_key,
    clean_descriptor,
)

__all__ = [
    "DEFAULT_ALIASES",
    "MerchantAlias",
    "MerchantNormalizer",
    "NormalizedMerchant",
    "canonical_key",
    "clean_descriptor",
]
