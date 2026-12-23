"""Top-level smoke and metadata tests for Personal Finance AI."""

from __future__ import annotations

import importlib
import re

import pytest

import finai


def test_package_version_semver() -> None:
    """Verify finai exposes a valid semantic version string."""
    assert hasattr(finai, "__version__")
    assert isinstance(finai.__version__, str)
    assert re.match(r"^\d+\.\d+\.\d+", finai.__version__)
    assert "__version__" in finai.__all__


@pytest.mark.parametrize(
    "module_name",
    [
        "finai.core",
        "finai.ingestion",
        "finai.intelligence",
        "finai.budgeting",
        "finai.debt",
        "finai.investing",
        "finai.planning",
        "finai.advisor",
        "finai.security",
        "finai.eval",
    ],
)
def test_subpackage_imports(module_name: str) -> None:
    """Core finai subpackages should import cleanly with stdlib dependencies."""
    mod = importlib.import_module(module_name)
    assert mod is not None


def test_api_and_cli_modules_importable() -> None:
    """API and CLI modules should be importable without hard-failing on optional extras."""
    api_mod = importlib.import_module("finai.api")
    cli_mod = importlib.import_module("finai.cli")
    assert api_mod is not None
    assert cli_mod is not None
