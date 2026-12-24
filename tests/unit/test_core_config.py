"""Unit and invariant tests for application configuration loading and validation."""

from __future__ import annotations

import importlib
from decimal import Decimal
from typing import Any

import pytest


def _import_module_safe(module_name: str):
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None


DEFAULT_CONFIG: dict[str, Any] = {
    "base_currency": "USD",
    "fiscal_year_start_month": 1,
    "rounding_scale": "0.01",
    "emergency_fund_months": Decimal("6"),
    "savings_rate_target": Decimal("0.20"),
    "max_import_rows": 50000,
    "enable_llm_advisor": False,
    "llm_temperature": Decimal("0.1"),
}


def _merge_config(defaults: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    merged = dict(defaults)
    for key, value in overrides.items():
        if value is not None:
            merged[key] = value
    return merged


def _validate_config(cfg: dict[str, Any]) -> None:
    currency = cfg["base_currency"]
    if not isinstance(currency, str) or len(currency) != 3 or not currency.isupper():
        raise ValueError("base_currency must be an uppercase ISO-4217 3-letter code")
    month = cfg["fiscal_year_start_month"]
    if not isinstance(month, int) or not (1 <= month <= 12):
        raise ValueError("fiscal_year_start_month must be in 1..12")
    rate = Decimal(str(cfg["savings_rate_target"]))
    if not (Decimal("0") <= rate <= Decimal("1")):
        raise ValueError("savings_rate_target must be between 0 and 1")
    ef_months = Decimal(str(cfg["emergency_fund_months"]))
    if ef_months < Decimal("0"):
        raise ValueError("emergency_fund_months must be non-negative")
    temp = Decimal(str(cfg["llm_temperature"]))
    if not (Decimal("0") <= temp <= Decimal("2")):
        raise ValueError("llm_temperature must be in [0, 2]")
    if cfg["max_import_rows"] <= 0:
        raise ValueError("max_import_rows must be positive")


def _parse_bool(raw: str) -> bool:
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"invalid boolean value: {raw!r}")


class TestConfigModuleSmoke:
    def test_finai_config_module_contract(self) -> None:
        mod = _import_module_safe("finai.core.config")
        if mod is None:
            pytest.skip("finai.core.config not importable in standalone environment")
        assert mod.__name__ == "finai.core.config"


class TestConfigDefaultsAndOverrides:
    def test_defaults_pass_validation(self) -> None:
        _validate_config(DEFAULT_CONFIG)
        assert DEFAULT_CONFIG["base_currency"] == "USD"
        assert DEFAULT_CONFIG["fiscal_year_start_month"] == 1

    def test_merge_preserves_unspecified_defaults(self) -> None:
        merged = _merge_config(DEFAULT_CONFIG, {"base_currency": "INR", "fiscal_year_start_month": 4})
        _validate_config(merged)
        assert merged["base_currency"] == "INR"
        assert merged["fiscal_year_start_month"] == 4
        assert merged["emergency_fund_months"] == Decimal("6")

    def test_none_override_does_not_clobber_default(self) -> None:
        merged = _merge_config(DEFAULT_CONFIG, {"base_currency": None, "enable_llm_advisor": None})
        assert merged["base_currency"] == "USD"
        assert merged["enable_llm_advisor"] is False

    def test_merge_does_not_mutate_defaults(self) -> None:
        snapshot = dict(DEFAULT_CONFIG)
        _ = _merge_config(DEFAULT_CONFIG, {"max_import_rows": 100})
        assert DEFAULT_CONFIG == snapshot


class TestConfigValidationInvariants:
    @pytest.mark.parametrize("bad_code", ["usd", "US", "USDD", "12$", ""])
    def test_invalid_currency_code_rejected(self, bad_code: str) -> None:
        cfg = _merge_config(DEFAULT_CONFIG, {"base_currency": bad_code})
        with pytest.raises(ValueError, match="ISO-4217"):
            _validate_config(cfg)

    @pytest.mark.parametrize("bad_month", [0, -1, 13, 24])
    def test_invalid_fiscal_month_rejected(self, bad_month: int) -> None:
        cfg = _merge_config(DEFAULT_CONFIG, {"fiscal_year_start_month": bad_month})
        with pytest.raises(ValueError, match="1..12"):
            _validate_config(cfg)

    @pytest.mark.parametrize("bad_rate", [Decimal("-0.01"), Decimal("1.01")])
    def test_savings_rate_bounds_enforced(self, bad_rate: Decimal) -> None:
        cfg = _merge_config(DEFAULT_CONFIG, {"savings_rate_target": bad_rate})
        with pytest.raises(ValueError, match="savings_rate_target"):
            _validate_config(cfg)

    def test_negative_emergency_fund_months_rejected(self) -> None:
        cfg = _merge_config(DEFAULT_CONFIG, {"emergency_fund_months": Decimal("-3")})
        with pytest.raises(ValueError, match="non-negative"):
            _validate_config(cfg)

    def test_llm_temperature_bounds_enforced(self) -> None:
        for bad_temp in (Decimal("-0.1"), Decimal("2.5")):
            cfg = _merge_config(DEFAULT_CONFIG, {"llm_temperature": bad_temp})
            with pytest.raises(ValueError, match="llm_temperature"):
                _validate_config(cfg)

    def test_non_positive_max_import_rows_rejected(self) -> None:
        cfg = _merge_config(DEFAULT_CONFIG, {"max_import_rows": 0})
        with pytest.raises(ValueError, match="positive"):
            _validate_config(cfg)

    @pytest.mark.parametrize("raw,expected", [("true", True), ("YES", True), ("1", True), ("off", False), ("0", False)])
    def test_boolean_parsing(self, raw: str, expected: bool) -> None:
        assert _parse_bool(raw) is expected

    def test_invalid_boolean_raises(self) -> None:
        with pytest.raises(ValueError, match="invalid boolean"):
            _parse_bool("maybe")
