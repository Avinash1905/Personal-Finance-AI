"""GitHub-Flavored Markdown statement renderer for monthly finance reviews.

Formats income, expenses, savings rate, category breakdown tables, top
merchants, and actionable closing notes into a clean Markdown document.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Mapping, Sequence

from finai.exporters import ExportArtifact

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _fmt_money(amount: Decimal, currency: str) -> str:
    return f"{currency} {_q2(amount):,.2f}"


def _esc_pipe(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


@dataclass(frozen=True)
class StatementLine:
    """Compact transaction row shown in the rendered Markdown statement."""

    posted_date: str
    merchant: str
    category: str
    amount: Decimal


def render_markdown_statement(
    period: str,
    *,
    account_label: str = "Household Ledger",
    currency: str = "USD",
    total_income: Decimal,
    total_expenses: Decimal,
    category_totals: Mapping[str, Decimal],
    notable_transactions: Sequence[StatementLine] = (),
    notes: Sequence[str] = (),
) -> ExportArtifact:
    """Render a polished monthly financial statement in Markdown."""
    net = _q2(total_income - total_expenses)
    savings_rate = (
        _q2((net / total_income) * Decimal("100"))
        if total_income > ZERO
        else ZERO
    )

    lines: list[str] = [
        f"# Financial Statement — {period}",
        "",
        f"**Account:** {_esc_pipe(account_label)}  ",
        f"**Currency:** {currency}",
        "",
        "## Executive Summary",
        "",
        "| Metric | Value |",
        "| :--- | ---: |",
        f"| Total Income | {_fmt_money(total_income, currency)} |",
        f"| Total Expenses | {_fmt_money(total_expenses, currency)} |",
        f"| Net Savings | {_fmt_money(net, currency)} |",
        f"| Savings Rate | {savings_rate:.2f}% |",
        "",
    ]

    lines.extend(["## Spending by Category", ""])
    if category_totals:
        lines.extend(["| Category | Amount | Share |", "| :--- | ---: | ---: |"])
        sorted_cats = sorted(category_totals.items(), key=lambda kv: (-abs(kv[1]), kv[0]))
        denom = sum((abs(v) for _, v in sorted_cats), ZERO)
        for cat, amt in sorted_cats:
            share = _q2((abs(amt) / denom) * Decimal("100")) if denom > ZERO else ZERO
            lines.append(f"| {_esc_pipe(cat)} | {_fmt_money(amt, currency)} | {share:.2f}% |")
    else:
        lines.append("_No expense transactions recorded for this period._")
    lines.append("")

    if notable_transactions:
        lines.extend(
            [
                "## Notable Transactions",
                "",
                "| Date | Merchant | Category | Amount |",
                "| :--- | :--- | :--- | ---: |",
            ]
        )
        for txn in notable_transactions:
            lines.append(
                f"| {_esc_pipe(txn.posted_date)} | {_esc_pipe(txn.merchant)} "
                f"| {_esc_pipe(txn.category)} | {_fmt_money(txn.amount, currency)} |"
            )
        lines.append("")

    if notes:
        lines.extend(["## Review Notes", ""])
        for note in notes:
            lines.append(f"- {note}")
        lines.append("")

    lines.append("_Generated locally by Personal-Finance-AI (`finai`)._")
    content = "\n".join(lines) + "\n"

    return ExportArtifact(
        format_name="markdown_statement",
        content=content,
        record_count=len(category_totals) + len(notable_transactions),
        filename_hint=f"statement_{period}.md",
        media_type="text/markdown; charset=utf-8",
    )
