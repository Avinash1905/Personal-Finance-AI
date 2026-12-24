"""Redacted runtime environment snapshot for bug reports and support bundles.

Collects interpreter, OS, timezone, locale, and safe ``FINAI_*`` configuration
flags while strictly masking credentials, tokens, and secrets.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
import platform
import sys
from typing import Any, Mapping

SECRET_KEY_TOKENS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "DSN", "URI")
DEFAULT_PREFIXES = ("FINAI_",)


def _should_redact(env_name: str) -> bool:
    upper = env_name.upper()
    return any(tok in upper for tok in SECRET_KEY_TOKENS)


def filter_safe_env(
    environ: Mapping[str, str],
    *,
    prefixes: tuple[str, ...] = DEFAULT_PREFIXES,
) -> dict[str, str]:
    """Extract only prefixed configuration keys and redact any secret values."""
    selected: dict[str, str] = {}
    for key in sorted(environ.keys()):
        if not key.startswith(prefixes):
            continue
        if _should_redact(key):
            selected[key] = "***REDACTED***" if environ[key] else "<empty>"
        else:
            selected[key] = environ[key]
    return selected


@dataclass(frozen=True)
class EnvReport:
    """Privacy-safe snapshot of the local ``finai`` runtime environment."""

    python_version: str
    python_implementation: str
    platform_summary: str
    architecture: str
    cwd_name: str
    utc_timestamp: str
    finai_env: dict[str, str] = field(default_factory=dict)
    installed_optional_packages: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "python_version": self.python_version,
            "python_implementation": self.python_implementation,
            "platform_summary": self.platform_summary,
            "architecture": self.architecture,
            "cwd_name": self.cwd_name,
            "utc_timestamp": self.utc_timestamp,
            "finai_env": dict(self.finai_env),
            "installed_optional_packages": dict(self.installed_optional_packages),
        }

    def format_markdown(self) -> str:
        """Render the environment snapshot as a paste-ready Markdown block."""
        lines = [
            "### Environment Report",
            f"- **Python:** `{self.python_version}` ({self.python_implementation})",
            f"- **Platform:** `{self.platform_summary}` ({self.architecture})",
            f"- **Workspace Folder:** `{self.cwd_name}`",
            f"- **Captured (UTC):** `{self.utc_timestamp}`",
        ]
        if self.finai_env:
            lines.append("- **FINAI Config:**")
            for k, v in self.finai_env.items():
                lines.append(f"  - `{k}={v}`")
        if self.installed_optional_packages:
            lines.append("- **Optional Packages:**")
            for pkg, ver in self.installed_optional_packages.items():
                lines.append(f"  - `{pkg}=={ver}`")
        return "\n".join(lines) + "\n"


def _probe_optional_packages(names: tuple[str, ...]) -> dict[str, str]:
    found: dict[str, str] = {}
    try:
        from importlib import metadata
    except ImportError:
        return found
    for name in names:
        try:
            found[name] = metadata.version(name)
        except Exception:
            found[name] = "not-installed"
    return found


def collect_env_report(
    *,
    environ: Mapping[str, str] | None = None,
    optional_packages: tuple[str, ...] = ("pydantic", "fastapi", "sqlite-utils", "pytest"),
) -> EnvReport:
    """Capture a redacted snapshot of the active Python and ``finai`` runtime."""
    env = os.environ if environ is None else environ
    return EnvReport(
        python_version=sys.version.split()[0],
        python_implementation=platform.python_implementation(),
        platform_summary=platform.platform(),
        architecture=platform.machine() or "unknown",
        cwd_name=os.path.basename(os.getcwd()) or ".",
        utc_timestamp=datetime.now(timezone.utc).isoformat(),
        finai_env=filter_safe_env(env),
        installed_optional_packages=_probe_optional_packages(optional_packages),
    )
