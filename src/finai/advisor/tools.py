"""Safe, read-only financial calculator tool registry for advisor agents."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Mapping

ToolFunc = Callable[..., dict[str, Any]]


@dataclass(frozen=True)
class ToolSpec:
    """Metadata and parameter contract for a read-only advisor tool."""

    name: str
    description: str
    parameters_schema: dict[str, Any]
    func: ToolFunc
    read_only: bool = True

    def to_openai_tool(self) -> dict[str, Any]:
        """Export specification in OpenAI function-calling schema format."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters_schema,
            },
        }


@dataclass(frozen=True)
class ToolResult:
    """Structured outcome returned by executing a registered tool."""

    name: str
    ok: bool
    data: dict[str, Any] | None = None
    error: str | None = None


class ToolRegistry:
    """Allow-listed registry enforcing read-only, schema-validated tool execution."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if not spec.read_only:
            raise ValueError(f"Tool '{spec.name}' must be marked read_only=True.")
        if spec.name in self._tools:
            raise ValueError(f"Tool '{spec.name}' is already registered.")
        self._tools[spec.name] = spec

    def list_specs(self) -> list[ToolSpec]:
        return [self._tools[k] for k in sorted(self._tools)]

    def export_schemas(self) -> list[dict[str, Any]]:
        return [spec.to_openai_tool() for spec in self.list_specs()]

    def execute(self, name: str, arguments: Mapping[str, Any]) -> ToolResult:
        spec = self._tools.get(name)
        if spec is None:
            return ToolResult(name=name, ok=False, error=f"Unknown or disallowed tool: '{name}'.")

        props = spec.parameters_schema.get("properties", {})
        required = spec.parameters_schema.get("required", [])
        missing = [req for req in required if req not in arguments]
        if missing:
            return ToolResult(name=name, ok=False, error=f"Missing required arguments: {', '.join(missing)}.")

        unknown = [k for k in arguments if k not in props]
        if unknown:
            return ToolResult(name=name, ok=False, error=f"Unexpected arguments: {', '.join(unknown)}.")

        try:
            result = spec.func(**dict(arguments))
        except (TypeError, ValueError, ZeroDivisionError) as exc:
            return ToolResult(name=name, ok=False, error=str(exc))

        return ToolResult(name=name, ok=True, data=result)


def _compound_growth(
    principal: float,
    monthly_contribution: float,
    annual_rate: float,
    years: float,
) -> dict[str, Any]:
    if principal < 0 or monthly_contribution < 0 or years < 0:
        raise ValueError("Principal, contribution, and years must be non-negative.")
    months = int(round(years * 12))
    r = annual_rate / 12.0
    if abs(r) < 1e-12:
        future_value = principal + monthly_contribution * months
    else:
        factor = (1.0 + r) ** months
        future_value = principal * factor + monthly_contribution * ((factor - 1.0) / r)
    contributed = principal + monthly_contribution * months
    return {
        "future_value": round(future_value, 2),
        "total_contributed": round(contributed, 2),
        "total_growth": round(future_value - contributed, 2),
        "months": months,
    }


def _loan_emi(principal: float, annual_rate: float, tenure_months: int) -> dict[str, Any]:
    if principal <= 0 or tenure_months <= 0 or annual_rate < 0:
        raise ValueError("Principal and tenure must be positive; rate must be non-negative.")
    r = annual_rate / 12.0
    if r == 0.0:
        emi = principal / tenure_months
    else:
        factor = (1.0 + r) ** tenure_months
        emi = principal * r * factor / (factor - 1.0)
    total_paid = emi * tenure_months
    return {
        "monthly_payment": round(emi, 2),
        "total_payment": round(total_paid, 2),
        "total_interest": round(total_paid - principal, 2),
    }


def _emergency_fund(monthly_essential_expenses: float, months_coverage: float = 6.0, current_cash: float = 0.0) -> dict[str, Any]:
    if monthly_essential_expenses < 0 or months_coverage <= 0 or current_cash < 0:
        raise ValueError("Expenses and cash must be non-negative; months must be positive.")
    target = monthly_essential_expenses * months_coverage
    gap = max(0.0, target - current_cash)
    covered = current_cash / monthly_essential_expenses if monthly_essential_expenses > 0 else 0.0
    return {
        "target_amount": round(target, 2),
        "current_months_covered": round(covered, 2),
        "funding_gap": round(gap, 2),
    }


def _rule_of_72(annual_rate_pct: float) -> dict[str, Any]:
    if annual_rate_pct <= 0:
        raise ValueError("Annual rate percentage must be positive.")
    approx = 72.0 / annual_rate_pct
    exact = math.log(2.0) / math.log(1.0 + annual_rate_pct / 100.0)
    return {
        "rule_of_72_years": round(approx, 2),
        "exact_doubling_years": round(exact, 2),
    }


def _cashflow_ratios(monthly_income: float, monthly_expenses: float, monthly_debt_payments: float = 0.0) -> dict[str, Any]:
    if monthly_income <= 0 or monthly_expenses < 0 or monthly_debt_payments < 0:
        raise ValueError("Income must be positive; expenses and debt payments must be non-negative.")
    savings = monthly_income - monthly_expenses
    return {
        "monthly_savings": round(savings, 2),
        "savings_rate_pct": round((savings / monthly_income) * 100.0, 2),
        "debt_to_income_pct": round((monthly_debt_payments / monthly_income) * 100.0, 2),
    }


def build_default_tool_registry() -> ToolRegistry:
    """Instantiate a registry preloaded with safe financial calculators."""
    reg = ToolRegistry()
    reg.register(
        ToolSpec(
            name="compound_growth",
            description="Calculate future value with monthly compounding and recurring contributions.",
            parameters_schema={
                "type": "object",
                "properties": {
                    "principal": {"type": "number"},
                    "monthly_contribution": {"type": "number"},
                    "annual_rate": {"type": "number", "description": "Decimal, e.g. 0.08 for 8%"},
                    "years": {"type": "number"},
                },
                "required": ["principal", "monthly_contribution", "annual_rate", "years"],
            },
            func=_compound_growth,
        )
    )
    reg.register(
        ToolSpec(
            name="loan_emi",
            description="Compute fixed monthly loan payment, total payment, and total interest.",
            parameters_schema={
                "type": "object",
                "properties": {
                    "principal": {"type": "number"},
                    "annual_rate": {"type": "number"},
                    "tenure_months": {"type": "integer"},
                },
                "required": ["principal", "annual_rate", "tenure_months"],
            },
            func=_loan_emi,
        )
    )
    reg.register(
        ToolSpec(
            name="emergency_fund_target",
            description="Calculate emergency fund target, current runway in months, and shortfall.",
            parameters_schema={
                "type": "object",
                "properties": {
                    "monthly_essential_expenses": {"type": "number"},
                    "months_coverage": {"type": "number"},
                    "current_cash": {"type": "number"},
                },
                "required": ["monthly_essential_expenses"],
            },
            func=_emergency_fund,
        )
    )
    reg.register(
        ToolSpec(
            name="rule_of_72",
            description="Estimate years required to double capital at a given annual return percentage.",
            parameters_schema={
                "type": "object",
                "properties": {"annual_rate_pct": {"type": "number"}},
                "required": ["annual_rate_pct"],
            },
            func=_rule_of_72,
        )
    )
    reg.register(
        ToolSpec(
            name="cashflow_ratios",
            description="Compute monthly savings, savings rate, and debt-to-income ratio.",
            parameters_schema={
                "type": "object",
                "properties": {
                    "monthly_income": {"type": "number"},
                    "monthly_expenses": {"type": "number"},
                    "monthly_debt_payments": {"type": "number"},
                },
                "required": ["monthly_income", "monthly_expenses"],
            },
            func=_cashflow_ratios,
        )
    )
    return reg
