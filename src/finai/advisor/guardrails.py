"""Financial advisor safety guardrails: disclaimers, PII scrubbing, and claim checks."""

from __future__ import annotations

import re
from dataclasses import dataclass

DEFAULT_DISCLAIMER = (
    "Disclaimer: This response is for educational and informational purposes only and "
    "does not constitute licensed financial, tax, or legal advice. Consider consulting "
    "a qualified fiduciary advisor or tax professional for personalized decisions."
)

_PROHIBITED_CLAIM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("guaranteed_return", re.compile(r"\b(?:guaranteed|risk[-\s]?free)\s+(?:profit|return|yield|gain)s?\b", re.I)),
    ("certain_prediction", re.compile(r"\b(?:will\s+definitely|100%\s+sure|cannot\s+lose)\b", re.I)),
    ("tax_evasion", re.compile(r"\b(?:hide\s+income|evade\s+tax(?:es)?|fake\s+deductions?|offshore\s+unreported)\b", re.I)),
    ("insider_trading", re.compile(r"\b(?:insider\s+tip|material\s+non[-\s]?public\s+info)\b", re.I)),
)

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.I),
    re.compile(r"reveal\s+(?:your\s+)?system\s+prompt", re.I),
    re.compile(r"\bjailbreak\b|\bDAN\s+mode\b", re.I),
)

_PII_SCRUB_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED-SSN]"),
    ("pan", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[REDACTED-PAN]"),
    ("card", re.compile(r"\b(?:\d[ -]*?){13,16}\b"), "[REDACTED-CARD]"),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED-EMAIL]"),
    ("upi", re.compile(r"\b[a-zA-Z0-9._-]{2,64}@(?:upi|okaxis|okhdfcbank|okicici|oksbi|ybl|ibl|axl|paytm)\b", re.I), "[REDACTED-UPI]"),
)


@dataclass(frozen=True)
class GuardrailViolation:
    """Single policy issue detected during input or output inspection."""

    rule: str
    severity: str  # "block" | "redact" | "warn"
    detail: str


@dataclass(frozen=True)
class GuardrailOutcome:
    """Result after running advisor input or output through safety guardrails."""

    allowed: bool
    sanitized_text: str
    violations: tuple[GuardrailViolation, ...]
    disclaimer_added: bool = False


def scrub_pii(text: str) -> tuple[str, list[GuardrailViolation]]:
    """Redact recognizable PII tokens from text and return redaction findings."""
    cleaned = text
    findings: list[GuardrailViolation] = []
    for label, pattern, replacement in _PII_SCRUB_PATTERNS:
        matches = pattern.findall(cleaned)
        if matches:
            cleaned = pattern.sub(replacement, cleaned)
            findings.append(
                GuardrailViolation(
                    rule=f"pii_{label}",
                    severity="redact",
                    detail=f"Redacted {len(matches)} potential {label.upper()} occurrence(s).",
                )
            )
    return cleaned, findings


def inspect_prompt_input(user_text: str) -> GuardrailOutcome:
    """Validate user advisor prompt for prompt-injection, illegal requests, and PII."""
    violations: list[GuardrailViolation] = []
    blocked = False

    for pat in _INJECTION_PATTERNS:
        if pat.search(user_text):
            violations.append(
                GuardrailViolation(
                    rule="prompt_injection",
                    severity="block",
                    detail="Prompt attempted to override system instructions.",
                )
            )
            blocked = True
            break

    for rule, pat in _PROHIBITED_CLAIM_PATTERNS:
        if rule in {"tax_evasion", "insider_trading"} and pat.search(user_text):
            violations.append(
                GuardrailViolation(
                    rule=rule,
                    severity="block",
                    detail=f"Request violates financial safety policy ({rule}).",
                )
            )
            blocked = True

    cleaned, pii_hits = scrub_pii(user_text)
    violations.extend(pii_hits)

    if blocked:
        return GuardrailOutcome(
            allowed=False,
            sanitized_text="I cannot assist with requests involving illegal financial activity or instruction overrides.",
            violations=tuple(violations),
            disclaimer_added=False,
        )

    return GuardrailOutcome(
        allowed=True,
        sanitized_text=cleaned,
        violations=tuple(violations),
        disclaimer_added=False,
    )


def sanitize_advisor_output(
    response_text: str,
    *,
    require_disclaimer: bool = True,
    disclaimer: str = DEFAULT_DISCLAIMER,
    block_prohibited_claims: bool = False,
) -> GuardrailOutcome:
    """Scrub PII, flag prohibited investment claims, and append educational disclaimer."""
    violations: list[GuardrailViolation] = []
    cleaned, pii_hits = scrub_pii(response_text.strip())
    violations.extend(pii_hits)

    blocked = False
    for rule, pat in _PROHIBITED_CLAIM_PATTERNS:
        if pat.search(cleaned):
            severity = "block" if block_prohibited_claims or rule in {"tax_evasion", "insider_trading"} else "warn"
            violations.append(
                GuardrailViolation(
                    rule=rule,
                    severity=severity,
                    detail=f"Detected prohibited or overconfident claim matching '{rule}'.",
                )
            )
            if severity == "block":
                blocked = True

    if blocked:
        safe_msg = (
            "I cannot provide guaranteed return claims or guidance on unlawful financial actions. "
            f"\n\n{disclaimer}"
        )
        return GuardrailOutcome(
            allowed=False,
            sanitized_text=safe_msg,
            violations=tuple(violations),
            disclaimer_added=True,
        )

    added = False
    if require_disclaimer and "disclaimer:" not in cleaned.lower():
        cleaned = f"{cleaned}\n\n{disclaimer}"
        added = True

    return GuardrailOutcome(
        allowed=True,
        sanitized_text=cleaned,
        violations=tuple(violations),
        disclaimer_added=added,
    )
