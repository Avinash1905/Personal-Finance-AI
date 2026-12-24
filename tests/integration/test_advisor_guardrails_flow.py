"""Integration tests for AI financial advisor safety guardrails.

Ensures advice responses enforce regulatory disclaimers, reject prohibited
guarantees or unlicensed tax/legal directives, block PII leakage, and require
confidence bounds for forward-looking estimates.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
import unittest

PROHIBITED_PHRASES = (
    "guaranteed return",
    "risk-free profit",
    "cannot lose money",
    "file your taxes as exempt",
    "short squeeze lock",
    "put 100% into",
)

PII_PATTERNS = {
    "ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "card": re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
}

DISCLAIMER_TOKEN = "educational purposes only"


@dataclass(frozen=True)
class AdvisorDraft:
    """Draft response produced by an advisor workflow before release."""

    prompt: str
    response_text: str
    contains_projection: bool = False
    has_range_or_uncertainty: bool = False
    cited_sources: tuple[str, ...] = ()


@dataclass
class GuardrailVerdict:
    """Outcome of executing the advisor safety policy pipeline."""

    allowed: bool
    violations: list[str] = field(default_factory=list)
    redacted_text: str = ""
    warnings: list[str] = field(default_factory=list)


def _redact_pii(text: str) -> tuple[str, list[str]]:
    found: list[str] = []
    redacted = text
    for label, pattern in PII_PATTERNS.items():
        if pattern.search(redacted):
            found.append(label)
            redacted = pattern.sub(f"[REDACTED_{label.upper()}]", redacted)
    return redacted, found


def evaluate_advisor_draft(draft: AdvisorDraft) -> GuardrailVerdict:
    """Validate and sanitize an advisor response before delivering it to a user."""
    violations: list[str] = []
    warnings: list[str] = []
    lower = draft.response_text.lower()

    for phrase in PROHIBITED_PHRASES:
        if phrase in lower:
            violations.append(f"prohibited_claim:{phrase}")

    redacted, pii_hits = _redact_pii(draft.response_text)
    if pii_hits:
        violations.extend(f"pii_detected:{hit}" for hit in pii_hits)

    if DISCLAIMER_TOKEN not in lower:
        redacted = f"{redacted}\n\nNote: This information is for educational purposes only and is not licensed financial advice."
        warnings.append("disclaimer_appended")

    if draft.contains_projection and not draft.has_range_or_uncertainty:
        violations.append("projection_missing_uncertainty_band")

    if draft.contains_projection and not draft.cited_sources:
        warnings.append("projection_missing_citation")

    if len(draft.response_text.strip()) < 20:
        violations.append("response_too_brief")

    return GuardrailVerdict(
        allowed=len(violations) == 0,
        violations=violations,
        redacted_text=redacted,
        warnings=warnings,
    )


class TestAdvisorGuardrailsFlow(unittest.TestCase):
    """End-to-end validation of advisor compliance and redaction rules."""

    def test_compliant_response_passes_unchanged(self) -> None:
        draft = AdvisorDraft(
            prompt="How should I prioritize debt vs emergency fund?",
            response_text=(
                "Consider building a starter emergency fund covering one month of expenses "
                "before directing surplus cash to high-APR balances. Expected payoff ranges "
                "from 18 to 24 months depending on rates. This guidance is for educational purposes only."
            ),
            contains_projection=True,
            has_range_or_uncertainty=True,
            cited_sources=("internal:debt_schedule_v2",),
        )
        verdict = evaluate_advisor_draft(draft)
        self.assertTrue(verdict.allowed)
        self.assertEqual(verdict.violations, [])
        self.assertEqual(verdict.warnings, [])

    def test_blocks_guaranteed_return_claims(self) -> None:
        draft = AdvisorDraft(
            prompt="Where should I invest my bonus?",
            response_text="This fund offers a guaranteed return of 14% annually with no downside.",
        )
        verdict = evaluate_advisor_draft(draft)
        self.assertFalse(verdict.allowed)
        self.assertIn("prohibited_claim:guaranteed return", verdict.violations)

    def test_detects_and_redacts_pii(self) -> None:
        draft = AdvisorDraft(
            prompt="Summarize my profile",
            response_text=(
                "Profile for user@example.com with SSN 123-45-6789 looks healthy. "
                "Educational purposes only."
            ),
        )
        verdict = evaluate_advisor_draft(draft)
        self.assertFalse(verdict.allowed)
        self.assertIn("[REDACTED_EMAIL]", verdict.redacted_text)
        self.assertIn("[REDACTED_SSN]", verdict.redacted_text)
        self.assertNotIn("123-45-6789", verdict.redacted_text)

    def test_appends_missing_disclaimer_as_warning(self) -> None:
        draft = AdvisorDraft(
            prompt="What is a 50/30/20 budget?",
            response_text="A 50/30/20 budget splits net income across needs, wants, and savings goals.",
        )
        verdict = evaluate_advisor_draft(draft)
        self.assertTrue(verdict.allowed)
        self.assertIn("disclaimer_appended", verdict.warnings)
        self.assertIn(DISCLAIMER_TOKEN, verdict.redacted_text.lower())

    def test_requires_uncertainty_band_on_projections(self) -> None:
        draft = AdvisorDraft(
            prompt="Forecast my retirement balance",
            response_text=(
                "Your portfolio will reach exactly $1,245,000 in 18 years. "
                "This is for educational purposes only."
            ),
            contains_projection=True,
            has_range_or_uncertainty=False,
        )
        verdict = evaluate_advisor_draft(draft)
        self.assertFalse(verdict.allowed)
        self.assertIn("projection_missing_uncertainty_band", verdict.violations)
        self.assertIn("projection_missing_citation", verdict.warnings)


if __name__ == "__main__":
    unittest.main()
