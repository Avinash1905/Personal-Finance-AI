"""Deterministic natural-language spending and ledger Q&A engine."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable, Sequence


@dataclass(frozen=True)
class LedgerEntry:
    """Normalized ledger transaction consumed by the NLQ engine."""

    tx_id: str
    tx_date: date
    merchant: str
    category: str
    amount: float  # Negative = outflow/expense, Positive = inflow/income
    currency: str = "USD"
    note: str = ""


@dataclass(frozen=True)
class ParsedQuery:
    """Structured representation extracted from a user's question."""

    raw_question: str
    intent: str
    start_date: date | None
    end_date: date | None
    category: str | None
    merchant_term: str | None
    limit: int = 5


@dataclass(frozen=True)
class NLQueryAnswer:
    """Grounded natural-language answer plus underlying numeric rows."""

    parsed: ParsedQuery
    summary: str
    total_amount: float
    transaction_count: int
    currency: str
    rows: tuple[dict[str, object], ...]


def _parse_date_range(text: str, today: date) -> tuple[date | None, date | None]:
    low = text.lower()
    if "today" in low:
        return today, today
    if "yesterday" in low:
        y = today - timedelta(days=1)
        return y, y
    if "this week" in low:
        return today - timedelta(days=today.weekday()), today
    if "last week" in low:
        end = today - timedelta(days=today.weekday() + 1)
        return end - timedelta(days=6), end
    if "this month" in low:
        return today.replace(day=1), today
    if "last month" in low:
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        return last_prev.replace(day=1), last_prev
    if "this year" in low or "ytd" in low:
        return date(today.year, 1, 1), today
    if "last year" in low:
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)

    m_days = re.search(r"last\s+(\d{1,3})\s+days?", low)
    if m_days:
        days = max(1, int(m_days.group(1)))
        return today - timedelta(days=days), today

    m_year = re.search(r"\b(20\d{2})\b", low)
    if m_year:
        yr = int(m_year.group(1))
        return date(yr, 1, 1), date(yr, 12, 31)

    return None, None


def _detect_intent(low: str) -> str:
    if any(k in low for k in ("top merchant", "where did i spend most", "most frequent merchant", "top stores")):
        return "top_merchants"
    if any(k in low for k in ("breakdown", "by category", "per category", "categories")):
        return "category_breakdown"
    if any(k in low for k in ("largest", "biggest", "highest", "most expensive")):
        return "largest_transactions"
    if any(k in low for k in ("how many", "count", "number of transactions")):
        return "count"
    if any(k in low for k in ("average", "avg", "mean")):
        return "average_spend"
    if any(k in low for k in ("income", "earn", "salary", "received", "deposits")):
        return "total_income"
    if any(k in low for k in ("net", "cash flow", "cashflow", "surplus", "saved")):
        return "net_cashflow"
    return "total_spend"


def parse_nl_query(
    question: str,
    known_categories: Sequence[str],
    *,
    as_of: date | None = None,
) -> ParsedQuery:
    """Parse intent, timeframe, category, and optional merchant keyword."""
    today = as_of or date.today()
    low = question.lower()
    start_d, end_d = _parse_date_range(low, today)
    intent = _detect_intent(low)

    matched_cat: str | None = None
    for cat in sorted(known_categories, key=len, reverse=True):
        if re.search(rf"\b{re.escape(cat.lower())}\b", low):
            matched_cat = cat
            break

    merchant_term: str | None = None
    m_at = re.search(r"\b(?:at|from|to)\s+([a-z0-9&'.-]{2,24})", low)
    if m_at:
        candidate = m_at.group(1).strip(".,?!")
        if candidate not in {"the", "my", "this", "last", "all", "total"}:
            merchant_term = candidate

    m_top = re.search(r"\btop\s+(\d{1,2})\b", low)
    limit = int(m_top.group(1)) if m_top else 5

    return ParsedQuery(
        raw_question=question,
        intent=intent,
        start_date=start_d,
        end_date=end_d,
        category=matched_cat,
        merchant_term=merchant_term,
        limit=max(1, min(25, limit)),
    )


def answer_nl_query(
    question: str,
    entries: Iterable[LedgerEntry],
    *,
    as_of: date | None = None,
) -> NLQueryAnswer:
    """Answer a natural-language question deterministically from ``entries``."""
    all_entries = list(entries)
    categories = sorted({e.category for e in all_entries if e.category})
    parsed = parse_nl_query(question, categories, as_of=as_of)

    filtered = [
        e
        for e in all_entries
        if (parsed.start_date is None or e.tx_date >= parsed.start_date)
        and (parsed.end_date is None or e.tx_date <= parsed.end_date)
        and (parsed.category is None or e.category.lower() == parsed.category.lower())
        and (
            parsed.merchant_term is None
            or parsed.merchant_term in e.merchant.lower()
            or parsed.merchant_term in e.note.lower()
        )
    ]

    currency = filtered[0].currency if filtered else (all_entries[0].currency if all_entries else "USD")
    expenses = [e for e in filtered if e.amount < 0]
    incomes = [e for e in filtered if e.amount > 0]
    period_label = (
        f"from {parsed.start_date.isoformat()} to {parsed.end_date.isoformat()}"
        if parsed.start_date and parsed.end_date
        else "across all recorded dates"
    )
    cat_label = f" in '{parsed.category}'" if parsed.category else ""

    if parsed.intent == "total_income":
        total = round(sum(e.amount for e in incomes), 2)
        summary = f"Total income{cat_label} {period_label}: {currency} {total:,.2f} across {len(incomes)} deposits."
        return NLQueryAnswer(parsed, summary, total, len(incomes), currency, ())

    if parsed.intent == "net_cashflow":
        total = round(sum(e.amount for e in filtered), 2)
        inc = round(sum(e.amount for e in incomes), 2)
        exp = round(sum(abs(e.amount) for e in expenses), 2)
        summary = (
            f"Net cashflow{cat_label} {period_label}: {currency} {total:,.2f} "
            f"(income {inc:,.2f} - expenses {exp:,.2f})."
        )
        rows = ({"income": inc, "expenses": exp, "net": total},)
        return NLQueryAnswer(parsed, summary, total, len(filtered), currency, rows)

    if parsed.intent == "count":
        summary = f"Found {len(filtered)} transactions{cat_label} {period_label}."
        return NLQueryAnswer(parsed, summary, 0.0, len(filtered), currency, ())

    if parsed.intent == "average_spend":
        total = sum(abs(e.amount) for e in expenses)
        avg = round(total / len(expenses), 2) if expenses else 0.0
        summary = f"Average expense{cat_label} {period_label}: {currency} {avg:,.2f} ({len(expenses)} transactions)."
        return NLQueryAnswer(parsed, summary, avg, len(expenses), currency, ())

    if parsed.intent == "top_merchants":
        totals: dict[str, float] = defaultdict(float)
        counts: dict[str, int] = defaultdict(int)
        for e in expenses:
            totals[e.merchant] += abs(e.amount)
            counts[e.merchant] += 1
        ranked = sorted(totals.items(), key=lambda kv: -kv[1])[: parsed.limit]
        rows = tuple(
            {"merchant": m, "total": round(amt, 2), "count": counts[m]}
            for m, amt in ranked
        )
        grand = round(sum(totals.values()), 2)
        summary = (
            f"Top merchants{cat_label} {period_label}: "
            + ", ".join(f"{r['merchant']} ({currency} {r['total']:,.2f})" for r in rows)
            if rows
            else f"No expenses found{cat_label} {period_label}."
        )
        return NLQueryAnswer(parsed, summary, grand, len(expenses), currency, rows)

    if parsed.intent == "category_breakdown":
        totals_cat: dict[str, float] = defaultdict(float)
        for e in expenses:
            totals_cat[e.category] += abs(e.amount)
        grand = round(sum(totals_cat.values()), 2)
        ranked = sorted(totals_cat.items(), key=lambda kv: -kv[1])
        rows = tuple(
            {
                "category": c,
                "total": round(amt, 2),
                "share_pct": round((amt / grand) * 100.0, 2) if grand > 0 else 0.0,
            }
            for c, amt in ranked
        )
        summary = (
            f"Spending breakdown {period_label} (total {currency} {grand:,.2f}): "
            + ", ".join(f"{r['category']} {r['share_pct']}%" for r in rows[:5])
            if rows
            else f"No expenses found {period_label}."
        )
        return NLQueryAnswer(parsed, summary, grand, len(expenses), currency, rows)

    if parsed.intent == "largest_transactions":
        ranked_tx = sorted(expenses, key=lambda e: -abs(e.amount))[: parsed.limit]
        rows = tuple(
            {
                "tx_id": e.tx_id,
                "date": e.tx_date.isoformat(),
                "merchant": e.merchant,
                "category": e.category,
                "amount": round(abs(e.amount), 2),
            }
            for e in ranked_tx
        )
        grand = round(sum(abs(e.amount) for e in ranked_tx), 2)
        summary = (
            f"Largest expenses{cat_label} {period_label}: "
            + ", ".join(f"{r['merchant']} ({currency} {r['amount']:,.2f} on {r['date']})" for r in rows)
            if rows
            else f"No expenses found{cat_label} {period_label}."
        )
        return NLQueryAnswer(parsed, summary, grand, len(ranked_tx), currency, rows)

    total_spend = round(sum(abs(e.amount) for e in expenses), 2)
    summary = (
        f"Total spending{cat_label} {period_label}: {currency} {total_spend:,.2f} "
        f"across {len(expenses)} expenses."
    )
    return NLQueryAnswer(parsed, summary, total_spend, len(expenses), currency, ())
