"""Local runtime, filesystem, disk-space, and SQLite health check probes.

Validates Python version compatibility, writable data/export directories, free
disk capacity, and optional SQLite ``PRAGMA integrity_check`` results.
"""

from __future__ import annotations

from pathlib import Path
import shutil
import sqlite3
import sys

from finai.diagnostics import DiagnosticFinding, DiagnosticReport, DiagnosticStatus


def check_python_version(min_major: int = 3, min_minor: int = 10) -> DiagnosticFinding:
    """Ensure the active interpreter satisfies the minimum supported version."""
    current = sys.version_info[:3]
    ok = (current[0], current[1]) >= (min_major, min_minor)
    return DiagnosticFinding(
        check="python_version",
        status=DiagnosticStatus.OK if ok else DiagnosticStatus.FAIL,
        summary=f"Python {current[0]}.{current[1]}.{current[2]}",
        detail="" if ok else f"Requires Python >= {min_major}.{min_minor}.",
    )


def check_directory_writable(label: str, path: Path) -> DiagnosticFinding:
    """Verify a directory exists (or can be created) and accepts writes."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".finai_write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return DiagnosticFinding(
            check=f"dir_writable:{label}",
            status=DiagnosticStatus.OK,
            summary=f"Writable directory: {path}",
        )
    except OSError as exc:
        return DiagnosticFinding(
            check=f"dir_writable:{label}",
            status=DiagnosticStatus.FAIL,
            summary=f"Cannot write to {path}",
            detail=str(exc),
        )


def check_disk_space(path: Path, min_free_mb: int = 250) -> DiagnosticFinding:
    """Report free disk space under ``path`` against warning/failure thresholds."""
    try:
        usage = shutil.disk_usage(path)
    except OSError as exc:
        return DiagnosticFinding(
            check="disk_space",
            status=DiagnosticStatus.WARN,
            summary=f"Unable to inspect disk usage for {path}",
            detail=str(exc),
        )

    free_mb = usage.free // (1024 * 1024)
    if free_mb < max(50, min_free_mb // 4):
        status = DiagnosticStatus.FAIL
    elif free_mb < min_free_mb:
        status = DiagnosticStatus.WARN
    else:
        status = DiagnosticStatus.OK

    return DiagnosticFinding(
        check="disk_space",
        status=status,
        summary=f"{free_mb} MiB free at {path}",
        metadata={"free_mb": str(free_mb), "threshold_mb": str(min_free_mb)},
    )


def check_sqlite_integrity(db_path: Path) -> DiagnosticFinding:
    """Run SQLite quick integrity check against a local ledger database file."""
    if not db_path.exists():
        return DiagnosticFinding(
            check="sqlite_integrity",
            status=DiagnosticStatus.WARN,
            summary=f"Database file not found: {db_path}",
        )
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            row = conn.execute("PRAGMA quick_check(1);").fetchone()
            result = str(row[0]) if row else "unknown"
        finally:
            conn.close()
        ok = result.lower() == "ok"
        return DiagnosticFinding(
            check="sqlite_integrity",
            status=DiagnosticStatus.OK if ok else DiagnosticStatus.FAIL,
            summary=f"SQLite quick_check: {result}",
            metadata={"path": str(db_path)},
        )
    except sqlite3.Error as exc:
        return DiagnosticFinding(
            check="sqlite_integrity",
            status=DiagnosticStatus.FAIL,
            summary="SQLite integrity check failed",
            detail=str(exc),
        )


def run_health_checks(data_dir: Path, sqlite_path: Path | None = None) -> DiagnosticReport:
    """Execute standard local health checks and return an aggregate report."""
    report = DiagnosticReport(suite="runtime_health")
    report.findings.append(check_python_version())
    report.findings.append(check_directory_writable("data", data_dir))
    report.findings.append(check_disk_space(data_dir))
    if sqlite_path is not None:
        report.findings.append(check_sqlite_integrity(sqlite_path))
    return report
