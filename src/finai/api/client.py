"""Python SDK client for the Personal Finance AI HTTP API.

Uses ``httpx`` when installed and transparently falls back to ``urllib``.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional
from urllib import request as urllib_request

try:  # pragma: no cover - optional dependency
    import httpx

    HTTPX_AVAILABLE = True
except ImportError:  # pragma: no cover - optional dependency
    httpx = None  # type: ignore[assignment]
    HTTPX_AVAILABLE = False


class FinAIClient:
    """Synchronous HTTP client for FinAI endpoints."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        api_key: Optional[str] = None,
        timeout: float = 10.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def _headers(self) -> Dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    def _request(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = f"{self.base_url}{path}"
        if HTTPX_AVAILABLE:  # pragma: no cover - optional httpx branch
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.request(method, url, json=payload, headers=self._headers())
                resp.raise_for_status()
                return resp.json()  # type: ignore[no-any-return]

        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib_request.Request(url, data=body, headers=self._headers(), method=method)
        with urllib_request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
            return json.loads(resp.read().decode("utf-8"))  # type: ignore[no-any-return]

    def health(self) -> Dict[str, Any]:
        return self._request("GET", "/health")

    def list_accounts(self) -> Dict[str, Any]:
        return self._request("GET", "/api/v1/accounts")

    def create_account(self, name: str, kind: str = "checking", opening_balance: float = 0.0) -> Dict[str, Any]:
        return self._request(
            "POST",
            "/api/v1/accounts",
            {"name": name, "kind": kind, "opening_balance": opening_balance},
        )

    def get_budget_status(self, month: Optional[str] = None) -> Dict[str, Any]:
        suffix = f"?month={month}" if month else ""
        return self._request("GET", f"/api/v1/budgets/status{suffix}")

    def get_portfolio_summary(self) -> Dict[str, Any]:
        return self._request("GET", "/api/v1/portfolio/summary")

    def ask_advisor(self, question: str) -> Dict[str, Any]:
        return self._request("POST", "/api/v1/advisor/query", {"question": question})
