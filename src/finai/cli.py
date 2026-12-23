"""Command-line interface for Personal Finance AI."""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from finai.api.client import FinAIClient


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="finai", description="Personal Finance AI CLI")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="FinAI API base URL")
    parser.add_argument("--api-key", default=None, help="Optional API key header")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("health", help="Check API health status")
    sub.add_parser("accounts", help="List linked accounts")

    budget_p = sub.add_parser("budget", help="Show monthly budget utilization")
    budget_p.add_argument("--month", default=None, help="Target month (YYYY-MM)")

    sub.add_parser("portfolio", help="Display portfolio valuation summary")

    ask_p = sub.add_parser("ask", help="Ask the AI financial advisor a question")
    ask_p.add_argument("question", help="Natural language question")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    client = FinAIClient(base_url=args.url, api_key=args.api_key)

    if args.command == "health":
        out = client.health()
    elif args.command == "accounts":
        out = client.list_accounts()
    elif args.command == "budget":
        out = client.get_budget_status(month=args.month)
    elif args.command == "portfolio":
        out = client.get_portfolio_summary()
    elif args.command == "ask":
        out = client.ask_advisor(args.question)
    else:  # pragma: no cover
        parser.error(f"Unknown command: {args.command}")
        return 2

    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
