"""Sensitive financial identifier masking (account, card, PAN, SSN, UPI, email)."""

from __future__ import annotations

import re
from typing import Any, Mapping

_PAN_RE = re.compile(r"\b([A-Z]{5}\d{4}[A-Z])\b")
_SSN_RE = re.compile(r"\b(\d{3})-?(\d{2})-?(\d{4})\b")
_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
_UPI_RE = re.compile(r"\b([a-zA-Z0-9._-]{2,64})@([a-zA-Z]{2,20})\b")
_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")

_KNOWN_UPI_HANDLES = frozenset(
    {
        "upi",
        "ybl",
        "ibl",
        "axl",
        "okaxis",
        "okhdfcbank",
        "okicici",
        "oksbi",
        "paytm",
        "apl",
        "idfcbank",
        "icici",
        "hdfcbank",
        "sbi",
    }
)

_SENSITIVE_KEYS = frozenset(
    {
        "account_number",
        "acct_no",
        "iban",
        "routing_number",
        "card_number",
        "pan",
        "ssn",
        "tax_id",
        "upi",
        "upi_id",
        "vpa",
        "email",
        "secret",
        "password",
        "api_key",
        "token",
    }
)


def is_valid_luhn(number: str) -> bool:
    """Validate a payment card number string using the Luhn mod-10 checksum."""
    digits = [int(ch) for ch in number if ch.isdigit()]
    if len(digits) < 13 or len(digits) > 19:
        return False
    total = 0
    parity = len(digits) % 2
    for idx, digit in enumerate(digits):
        val = digit * 2 if idx % 2 == parity else digit
        if val > 9:
            val -= 9
        total += val
    return total % 10 == 0


def mask_account_number(value: str, *, visible_tail: int = 4, mask_char: str = "*") -> str:
    """Mask bank/brokerage account number keeping only the trailing digits."""
    clean = value.strip()
    if not clean:
        return clean
    tail = max(0, min(visible_tail, len(clean) - 1)) if len(clean) > 1 else 0
    masked_len = len(clean) - tail
    return (mask_char * masked_len) + (clean[-tail:] if tail else "")


def mask_card_number(value: str, *, mask_char: str = "*") -> str:
    """Mask payment card digits leaving only the last 4 digits visible."""
    digits = re.sub(r"\D", "", value)
    if len(digits) < 4:
        return mask_char * len(digits)
    head = mask_char * (len(digits) - 4)
    grouped = head + digits[-4:]
    return " ".join(grouped[i : i + 4] for i in range(0, len(grouped), 4))


def mask_pan(value: str) -> str:
    """Mask Indian Permanent Account Number (e.g. ``ABCDE1234F`` -> ``AB***12**F``)."""
    raw = value.strip().upper()
    if len(raw) != 10:
        return mask_account_number(raw, visible_tail=2)
    return f"{raw[:2]}*****{raw[7:9]}{raw[9]}"


def mask_ssn(value: str) -> str:
    """Mask US Social Security Number as ``***-**-1234``."""
    digits = re.sub(r"\D", "", value)
    if len(digits) != 9:
        return mask_account_number(digits, visible_tail=4)
    return f"***-**-{digits[-4:]}"


def mask_upi(value: str) -> str:
    """Mask Indian UPI ID keeping first 2 chars of username and full provider handle."""
    raw = value.strip()
    if "@" not in raw:
        return mask_account_number(raw, visible_tail=2)
    user, handle = raw.split("@", 1)
    if len(user) <= 2:
        masked_user = "*" * len(user)
    else:
        masked_user = user[:2] + ("*" * (len(user) - 2))
    return f"{masked_user}@{handle}"


def mask_email(value: str) -> str:
    """Mask email local-part while preserving the domain."""
    raw = value.strip()
    if "@" not in raw:
        return mask_account_number(raw, visible_tail=2)
    local, domain = raw.split("@", 1)
    prefix = local[:1] if local else ""
    return f"{prefix}***@{domain}"


def mask_text(text: str) -> str:
    """Scan arbitrary text and mask detected PAN, SSN, card, UPI, and email values."""

    def _replace_card(match: re.Match[str]) -> str:
        raw = match.group(0)
        if is_valid_luhn(raw):
            return mask_card_number(raw)
        return raw

    def _replace_upi(match: re.Match[str]) -> str:
        user, handle = match.group(1), match.group(2)
        if handle.lower() in _KNOWN_UPI_HANDLES:
            return mask_upi(f"{user}@{handle}")
        return match.group(0)

    out = _SSN_RE.sub(lambda m: mask_ssn(m.group(0)), text)
    out = _PAN_RE.sub(lambda m: mask_pan(m.group(1)), out)
    out = _CARD_RE.sub(_replace_card, out)
    out = _EMAIL_RE.sub(lambda m: mask_email(m.group(0)), out)
    out = _UPI_RE.sub(_replace_upi, out)
    return out


def mask_payload(payload: Any) -> Any:
    """Recursively mask sensitive dictionary keys and free-text string values."""
    if isinstance(payload, Mapping):
        sanitized: dict[str, Any] = {}
        for key, val in payload.items():
            low_key = str(key).lower()
            if isinstance(val, str) and low_key in _SENSITIVE_KEYS:
                if "ssn" in low_key:
                    sanitized[str(key)] = mask_ssn(val)
                elif "pan" in low_key:
                    sanitized[str(key)] = mask_pan(val)
                elif "card" in low_key:
                    sanitized[str(key)] = mask_card_number(val)
                elif "upi" in low_key or "vpa" in low_key:
                    sanitized[str(key)] = mask_upi(val)
                elif "email" in low_key:
                    sanitized[str(key)] = mask_email(val)
                elif low_key in {"secret", "password", "api_key", "token"}:
                    sanitized[str(key)] = "********"
                else:
                    sanitized[str(key)] = mask_account_number(val)
            else:
                sanitized[str(key)] = mask_payload(val)
        return sanitized
    if isinstance(payload, list):
        return [mask_payload(item) for item in payload]
    if isinstance(payload, tuple):
        return tuple(mask_payload(item) for item in payload)
    if isinstance(payload, str):
        return mask_text(payload)
    return payload
