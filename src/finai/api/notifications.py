"""Notification and alert dispatcher supporting multiple delivery channels."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import logging
from typing import Any, Callable, Dict, List, Set

logger = logging.getLogger("finai.notifications")

SEVERITY_ORDER: Dict[str, int] = {"info": 0, "warning": 1, "critical": 2}


@dataclass(frozen=True)
class NotificationEvent:
    """Alert emitted by budget, anomaly, or portfolio monitors."""

    title: str
    message: str
    severity: str = "info"
    category: str = "general"
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @property
    def fingerprint(self) -> str:
        raw = f"{self.category}|{self.severity}|{self.title}|{self.message}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class AlertDispatcher:
    """Routes deduplicated alerts to registered sinks above a minimum severity."""

    def __init__(self, min_severity: str = "info") -> None:
        if min_severity not in SEVERITY_ORDER:
            raise ValueError(f"Unsupported severity: {min_severity}")
        self.min_severity = min_severity
        self._channels: Dict[str, Callable[[NotificationEvent], bool]] = {}
        self._seen: Set[str] = set()
        self.history: List[NotificationEvent] = []

    def register_channel(self, name: str, handler: Callable[[NotificationEvent], bool]) -> None:
        self._channels[name] = handler

    def dispatch(self, event: NotificationEvent, deduplicate: bool = True) -> Dict[str, bool]:
        """Deliver ``event`` to every channel; returns per-channel success map."""
        if SEVERITY_ORDER.get(event.severity, 0) < SEVERITY_ORDER[self.min_severity]:
            return {}
        if deduplicate and event.fingerprint in self._seen:
            logger.debug("Skipping duplicate alert %s", event.fingerprint)
            return {}

        self._seen.add(event.fingerprint)
        self.history.append(event)
        results: Dict[str, bool] = {}
        for name, handler in self._channels.items():
            try:
                results[name] = bool(handler(event))
            except Exception as exc:  # pragma: no cover - defensive boundary
                logger.warning("Alert channel %s failed: %s", name, exc)
                results[name] = False
        return results

    def clear_dedup_cache(self) -> None:
        self._seen.clear()
