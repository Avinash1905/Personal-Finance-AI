"""Local repository/workspace privacy and secret-hygiene scanner.

Walks text files under a target directory (skipping VCS/cache folders) to
detect accidentally stored API keys, private-key headers, SSNs, or raw
``.env`` credential files without printing secret values.
"""

from __future__ import annotations

from pathlib import Path
import re

from finai.diagnostics import DiagnosticReport, DiagnosticStatus

SKIP_DIRS = frozenset({".git", "__pycache__", ".venv", "node_modules", ".mypy_cache", ".pytest_cache"})
TEXT_SUFFIXES = frozenset({".py", ".md", ".txt", ".json", ".yml", ".yaml", ".toml", ".env", ".csv", ".sql"})

SECRET_PATTERNS: dict[str, re.Pattern[str]] = {
    "openai_key": re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    "github_token": re.compile(r"\b(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{20,}\b"),
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "private_key_block": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "ssn_literal": re.compile(r"\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"),
}


def scan_text_secrets(text: str) -> list[tuple[str, int]]:
    """Return ``(pattern_name, line_number)`` pairs found in ``text``."""
    hits: list[tuple[str, int]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        for name, pattern in SECRET_PATTERNS.items():
            if pattern.search(line):
                hits.append((name, line_no))
    return hits


def run_privacy_scan(
    root_dir: Path,
    *,
    max_file_bytes: int = 512_000,
) -> DiagnosticReport:
    """Scan local text files for committed secrets or sensitive PII literals."""
    report = DiagnosticReport(suite="privacy_scan")
    if not root_dir.exists():
        report.add(
            "root_exists",
            DiagnosticStatus.WARN,
            f"Target directory does not exist: {root_dir}",
        )
        return report

    scanned_files = 0
    flagged_files = 0

    for path in sorted(root_dir.rglob("*")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if not path.is_file():
            continue
        if path.name == ".env":
            report.add(
                f"env_file:{path.name}",
                DiagnosticStatus.WARN,
                f"Live .env file present at {path.relative_to(root_dir)}",
                detail="Verify .env is excluded from version control and backups.",
            )
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            if path.stat().st_size > max_file_bytes:
                continue
            content = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        scanned_files += 1
        hits = scan_text_secrets(content)
        if hits:
            flagged_files += 1
            rel = str(path.relative_to(root_dir))
            summary_hits = ", ".join(f"{name}@L{line}" for name, line in hits[:5])
            report.add(
                f"secret_hit:{rel}",
                DiagnosticStatus.FAIL,
                f"Found {len(hits)} sensitive match(es) in {rel}",
                detail=summary_hits,
            )

    if flagged_files == 0:
        report.add(
            "scan_summary",
            DiagnosticStatus.OK,
            f"Scanned {scanned_files} file(s); no secrets or PII literals detected.",
        )
    return report
