"""Self-contained static HTML dashboard exporter with inline CSS and SVG bars.

Produces an offline-viewable, XSS-safe report featuring KPI cards, category
spending horizontal bars, and an account balances table with zero external
JavaScript or CDN dependencies.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import html
from typing import Mapping

from finai.exporters import ExportArtifact

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _money(value: Decimal, currency: str) -> str:
    return html.escape(f"{currency} {_q2(value):,.2f}")


def _build_category_bars(categories: Mapping[str, Decimal], currency: str) -> str:
    if not categories:
        return "<p class='muted'>No category spend recorded.</p>"
    sorted_items = sorted(categories.items(), key=lambda kv: (-abs(kv[1]), kv[0]))
    max_val = max(abs(v) for _, v in sorted_items)
    rows: list[str] = []
    for cat, amt in sorted_items:
        width = float((abs(amt) / max_val) * 100) if max_val > ZERO else 0.0
        rows.append(
            f"<div class='bar-row'>"
            f"<span class='bar-label'>{html.escape(cat)}</span>"
            f"<div class='bar-track'><div class='bar-fill' style='width:{width:.1f}%'></div></div>"
            f"<span class='bar-val'>{_money(amt, currency)}</span>"
            f"</div>"
        )
    return "\n".join(rows)


def _build_account_rows(balances: Mapping[str, Decimal], currency: str) -> str:
    if not balances:
        return "<tr><td colspan='2' class='muted'>No accounts supplied.</td></tr>"
    rows: list[str] = []
    for acct, bal in sorted(balances.items()):
        cls = "pos" if bal >= ZERO else "neg"
        rows.append(
            f"<tr><td>{html.escape(acct)}</td><td class='num {cls}'>{_money(bal, currency)}</td></tr>"
        )
    return "\n".join(rows)


def render_html_dashboard(
    title: str,
    period: str,
    *,
    currency: str = "USD",
    net_worth: Decimal,
    monthly_income: Decimal,
    monthly_expenses: Decimal,
    category_totals: Mapping[str, Decimal],
    account_balances: Mapping[str, Decimal],
) -> ExportArtifact:
    """Render an offline HTML finance dashboard with escaped user values."""
    surplus = _q2(monthly_income - monthly_expenses)
    savings_rate = (
        _q2((surplus / monthly_income) * Decimal("100"))
        if monthly_income > ZERO
        else ZERO
    )

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)} — {html.escape(period)}</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; margin: 0; padding: 2rem; background: #0f172a; color: #e2e8f0; }}
    .wrap {{ max-width: 960px; margin: 0 auto; }}
    h1 {{ margin: 0 0 .25rem; font-size: 1.75rem; }}
    .sub {{ color: #94a3b8; margin-bottom: 1.5rem; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 1rem; margin-bottom: 1.5rem; }}
    .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 1rem; }}
    .kpi-label {{ color: #94a3b8; font-size: .8rem; text-transform: uppercase; letter-spacing: .05em; }}
    .kpi-val {{ font-size: 1.35rem; font-weight: 700; margin-top: .35rem; }}
    .pos {{ color: #34d399; }} .neg {{ color: #f87171; }} .muted {{ color: #94a3b8; }}
    h2 {{ font-size: 1.1rem; margin: 0 0 .75rem; }}
    .bar-row {{ display: grid; grid-template-columns: 150px 1fr 120px; align-items: center; gap: .75rem; margin-bottom: .5rem; }}
    .bar-track {{ background: #0f172a; border-radius: 6px; height: 12px; overflow: hidden; }}
    .bar-fill {{ background: linear-gradient(90deg, #38bdf8, #818cf8); height: 100%; border-radius: 6px; }}
    .bar-val {{ text-align: right; font-variant-numeric: tabular-nums; font-size: .9rem; }}
    table {{ width: 100%; border-collapse: collapse; }}
    th, td {{ padding: .55rem .4rem; border-bottom: 1px solid #334155; text-align: left; }}
    td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
    footer {{ margin-top: 1.5rem; color: #64748b; font-size: .8rem; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>{html.escape(title)}</h1>
    <div class="sub">Period: {html.escape(period)} &middot; Currency: {html.escape(currency)}</div>
    <section class="grid">
      <div class="card"><div class="kpi-label">Net Worth</div><div class="kpi-val">{_money(net_worth, currency)}</div></div>
      <div class="card"><div class="kpi-label">Income</div><div class="kpi-val pos">{_money(monthly_income, currency)}</div></div>
      <div class="card"><div class="kpi-label">Expenses</div><div class="kpi-val neg">{_money(monthly_expenses, currency)}</div></div>
      <div class="card"><div class="kpi-label">Savings Rate</div><div class="kpi-val">{savings_rate:.2f}%</div></div>
    </section>
    <section class="card" style="margin-bottom: 1.25rem;">
      <h2>Category Spending</h2>
      {_build_category_bars(category_totals, currency)}
    </section>
    <section class="card">
      <h2>Account Balances</h2>
      <table>
        <thead><tr><th>Account</th><th class="num">Balance</th></tr></thead>
        <tbody>{_build_account_rows(account_balances, currency)}</tbody>
      </table>
    </section>
    <footer>Rendered offline by Personal-Finance-AI (finai).</footer>
  </div>
</body>
</html>
"""
    return ExportArtifact(
        format_name="html_dashboard",
        content=page,
        record_count=len(category_totals) + len(account_balances),
        filename_hint=f"dashboard_{period}.html",
        media_type="text/html; charset=utf-8",
    )
