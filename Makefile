.PHONY: help install lint format typecheck test coverage check build clean

PYTHON ?= python3
PYTEST ?= pytest
RUFF ?= ruff
MYPY ?= mypy

help: ## Show available make targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-14s %s\n", $$1, $$2}'

install: ## Install package in editable mode with dev dependencies
	$(PYTHON) -m pip install -e ".[dev]"

lint: ## Run ruff linter checks
	$(RUFF) check src tests

format: ## Format code and fix import ordering with ruff
	$(RUFF) check --select I --fix src tests
	$(RUFF) format src tests

typecheck: ## Run strict mypy type checks
	$(MYPY) src/finai

test: ## Run unit test suite
	$(PYTEST)

coverage: ## Run tests with branch coverage report
	$(PYTEST) --cov=finai --cov-report=term-missing --cov-report=xml

check: lint typecheck test ## Run full local verification suite

build: ## Build source and wheel distributions
	$(PYTHON) -m build

clean: ## Remove build artifacts and caches
	rm -rf build dist *.egg-info .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage coverage.xml
