"""Merchant name cleaner, canonicalizer, and fuzzy matcher for bank descriptors."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Iterable, Mapping, Sequence

# Payment facilitator and bank-channel prefixes stripped before brand matching.
_PREFIX_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^(?:POS\s+|DEBIT\s+|CREDIT\s+|ACH\s+|CHECKCARD\s+|DBT\s+)+", re.I),
    re.compile(r"^(?:PURCHASE|RECURRING|AUTOPAY|PAYMENT|DEPOSIT)\s+", re.I),
    re.compile(r"^(?:AUTHORIZED\s+ON\s+\d{1,2}/\d{1,2}\s+)", re.I),
    re.compile(r"^(?:SQ\s*\*|TST\s*\*|PY\s*\*|PP\s*\*|SP\s*\*|STRIPE\s*\*|IN\s*\*)", re.I),
    re.compile(r"^(?:PAYPAL\s*\*|VENMO\s*\*|ZELLE\s+(?:TO|FROM)\s+)", re.I),
    re.compile(r"^(?:AMZN\s+MKTP\s+US\*|AMZN\s+MKTP\s+)", re.I),
    re.compile(r"^(?:APLPAY\s+|GOOGLE\s*\*|APPLE\.COM/BILL\s*)", re.I),
)

# Noise tokens removed from descriptors regardless of position.
_NOISE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b"),
    re.compile(r"\b(?:CARD|CRD|REF|TRACE|AUTH|ID|CONF|SEQ|TERM)\s*#?\s*[A-Z0-9-]{3,}\b", re.I),
    re.compile(r"#\s*\d+[A-Z0-9-]*", re.I),
    re.compile(r"\bSTORE\s*\d+\b", re.I),
    re.compile(r"\b(?:\d{3}[-.\s]?){2}\d{4}\b"),
    re.compile(r"\bHTTPS?://\S+", re.I),
    re.compile(r"\bWWW\.", re.I),
    re.compile(r"\.(?:COM|NET|ORG|IO|CO|US)\b", re.I),
    re.compile(r"\b(?:INC|LLC|LTD|CORP|CO|LP|PLC|NA)\b\.?", re.I),
    re.compile(r"\b[A-Z0-9]{8,}\b"),
)

_TRAILING_LOCATION_RE = re.compile(
    r"\s+(?:[A-Z]{2}\s+\d{5}(?:-\d{4})?|[A-Z]{2}|USA|US)\s*$"
)
_US_STATES: frozenset[str] = frozenset(
    {
        "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
        "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
        "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
        "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
        "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
        "DC",
    }
)
_MULTISPACE_RE = re.compile(r"\s+")
_PUNCT_CLEAN_RE = re.compile(r"[^A-Za-z0-9\s&']")


@dataclass(frozen=True)
class MerchantAlias:
    """Canonical merchant mapping entry with optional default category hint."""

    canonical_name: str
    patterns: tuple[str, ...]
    category_hint: str | None = None
    is_subscription_likely: bool = False


@dataclass(frozen=True)
class NormalizedMerchant:
    """Result of cleaning and resolving a raw bank transaction descriptor."""

    raw_descriptor: str
    cleaned_name: str
    canonical_name: str
    key: str
    match_method: str
    confidence: float
    channel: str | None = None
    category_hint: str | None = None
    is_subscription_likely: bool = False


DEFAULT_ALIASES: tuple[MerchantAlias, ...] = (
    MerchantAlias("Amazon", ("AMAZON", "AMZN", "PRIME VIDEO"), "Shopping"),
    MerchantAlias("Whole Foods Market", ("WHOLE FOODS", "WHOLEFDS"), "Groceries"),
    MerchantAlias("Trader Joe's", ("TRADER JOE",), "Groceries"),
    MerchantAlias("Costco", ("COSTCO WHSE", "COSTCO GAS", "COSTCO"), "Groceries"),
    MerchantAlias("Walmart", ("WALMART", "WAL-MART", "WM SUPERCENTER"), "Groceries"),
    MerchantAlias("Target", ("TARGET",), "Shopping"),
    MerchantAlias("Starbucks", ("STARBUCKS", "SBUX"), "Coffee & Dining"),
    MerchantAlias("Chipotle", ("CHIPOTLE",), "Dining"),
    MerchantAlias("Uber Eats", ("UBER EATS", "UBEREATS"), "Dining"),
    MerchantAlias("Uber", ("UBER TRIP", "UBER"), "Transport"),
    MerchantAlias("Lyft", ("LYFT",), "Transport"),
    MerchantAlias("Netflix", ("NETFLIX",), "Subscriptions", True),
    MerchantAlias("Spotify", ("SPOTIFY",), "Subscriptions", True),
    MerchantAlias("Apple", ("APPLE.COM/BILL", "ITUNES", "APPLE SERVICES", "APPLE"), "Subscriptions"),
    MerchantAlias("Google", ("GOOGLE CLOUD", "GOOGLE ONE", "GOOGLE PLAY", "YOUTUBE"), "Subscriptions"),
    MerchantAlias("AT&T", ("AT&T", "ATT*"), "Utilities", True),
    MerchantAlias("Verizon", ("VERIZON", "VZWRLSS"), "Utilities", True),
    MerchantAlias("Comcast Xfinity", ("COMCAST", "XFINITY"), "Utilities", True),
    MerchantAlias("Shell", ("SHELL OIL", "SHELL SERVICE", "SHELL"), "Fuel"),
    MerchantAlias("Chevron", ("CHEVRON",), "Fuel"),
)


def _detect_channel(raw: str) -> str | None:
    upper = raw.upper()
    if upper.startswith("SQ*") or "SQ *" in upper:
        return "square"
    if upper.startswith("TST*") or "TST *" in upper:
        return "toast"
    if "PAYPAL" in upper or upper.startswith("PP*"):
        return "paypal"
    if "VENMO" in upper:
        return "venmo"
    if "ZELLE" in upper:
        return "zelle"
    if upper.startswith("APLPAY") or "APPLE PAY" in upper:
        return "apple_pay"
    if upper.startswith("ACH"):
        return "ach"
    if upper.startswith("POS") or upper.startswith("DEBIT") or upper.startswith("CHECKCARD"):
        return "card_pos"
    return None


def _strip_trailing_state(text: str) -> str:
    tokens = text.split()
    if len(tokens) >= 2 and tokens[-1].upper() in ("US", "USA"):
        tokens = tokens[:-1]
    if len(tokens) >= 2 and re.fullmatch(r"\d{5}(?:-\d{4})?", tokens[-1]):
        tokens = tokens[:-1]
    if len(tokens) >= 2 and tokens[-1].upper() in _US_STATES:
        tokens = tokens[:-1]
    return " ".join(tokens)


def clean_descriptor(raw: str) -> str:
    """Strip processor prefixes, IDs, dates, URLs, and trailing locations."""
    if not raw or not raw.strip():
        return ""
    text = raw.strip().replace("*", "* ")
    for pattern in _PREFIX_PATTERNS:
        text = pattern.sub("", text).strip()
    text = text.replace("*", " ")
    for pattern in _NOISE_PATTERNS:
        text = pattern.sub(" ", text)
    text = _PUNCT_CLEAN_RE.sub(" ", text)
    text = _TRAILING_LOCATION_RE.sub("", text)
    text = _MULTISPACE_RE.sub(" ", text).strip(" -_&'")
    text = _strip_trailing_state(text)
    if not text:
        return ""
    return _format_display_name(text)


def _format_display_name(cleaned: str) -> str:
    words: list[str] = []
    for token in cleaned.split():
        if token.upper() in ("AT&T", "H&M", "BP", "CVS", "UPS", "USPS", "DHL", "REI", "KFC"):
            words.append(token.upper())
        elif len(token) == 1 and token.isalpha():
            words.append(token.upper())
        else:
            words.append(token.capitalize())
    return " ".join(words)


def canonical_key(name: str) -> str:
    """Build a lowercase alphanumeric grouping key for merchant names."""
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def _token_jaccard(a: str, b: str) -> float:
    ta = set(re.findall(r"[a-z0-9]+", a.lower()))
    tb = set(re.findall(r"[a-z0-9]+", b.lower()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _levenshtein_similarity(a: str, b: str) -> float:
    sa, sb = a.lower(), b.lower()
    if sa == sb:
        return 1.0
    if not sa or not sb:
        return 0.0
    prev = list(range(len(sb) + 1))
    for i, ca in enumerate(sa, start=1):
        curr = [i]
        for j, cb in enumerate(sb, start=1):
            cost = 0 if ca == cb else 1
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost))
        prev = curr
    distance = prev[-1]
    return 1.0 - (distance / max(len(sa), len(sb)))


@dataclass
class MerchantNormalizer:
    """Normalize raw bank descriptors into canonical merchant identities."""

    aliases: Sequence[MerchantAlias] = field(default_factory=lambda: DEFAULT_ALIASES)
    custom_overrides: Mapping[str, str] = field(default_factory=dict)
    fuzzy_threshold: float = 0.78

    def __post_init__(self) -> None:
        self._override_map = {k.strip().upper(): v for k, v in self.custom_overrides.items()}
        self._known_names: dict[str, MerchantAlias] = {}
        for alias in self.aliases:
            self._known_names[canonical_key(alias.canonical_name)] = alias

    def normalize(self, raw_descriptor: str) -> NormalizedMerchant:
        """Clean and resolve a single raw transaction descriptor."""
        channel = _detect_channel(raw_descriptor)
        upper_raw = raw_descriptor.strip().upper()
        cleaned = clean_descriptor(raw_descriptor)
        if not cleaned:
            return NormalizedMerchant(
                raw_descriptor=raw_descriptor,
                cleaned_name="Unknown",
                canonical_name="Unknown",
                key="unknown",
                match_method="empty",
                confidence=0.0,
                channel=channel,
            )

        if upper_raw in self._override_map:
            name = self._override_map[upper_raw]
            return NormalizedMerchant(
                raw_descriptor=raw_descriptor,
                cleaned_name=cleaned,
                canonical_name=name,
                key=canonical_key(name),
                match_method="override",
                confidence=1.0,
                channel=channel,
            )

        cleaned_upper = cleaned.upper()
        for alias in self.aliases:
            for pat in alias.patterns:
                pat_up = pat.upper()
                if pat_up in upper_raw or pat_up in cleaned_upper:
                    return NormalizedMerchant(
                        raw_descriptor=raw_descriptor,
                        cleaned_name=cleaned,
                        canonical_name=alias.canonical_name,
                        key=canonical_key(alias.canonical_name),
                        match_method="alias",
                        confidence=0.96,
                        channel=channel,
                        category_hint=alias.category_hint,
                        is_subscription_likely=alias.is_subscription_likely,
                    )

        best_alias: MerchantAlias | None = None
        best_score = 0.0
        for alias in self.aliases:
            jaccard = _token_jaccard(cleaned, alias.canonical_name)
            edit = _levenshtein_similarity(cleaned, alias.canonical_name)
            score = max(edit, 0.5 * jaccard + 0.5 * edit)
            if score > best_score:
                best_score = score
                best_alias = alias

        if best_alias is not None and best_score >= self.fuzzy_threshold:
            return NormalizedMerchant(
                raw_descriptor=raw_descriptor,
                cleaned_name=cleaned,
                canonical_name=best_alias.canonical_name,
                key=canonical_key(best_alias.canonical_name),
                match_method="fuzzy",
                confidence=round(best_score, 4),
                channel=channel,
                category_hint=best_alias.category_hint,
                is_subscription_likely=best_alias.is_subscription_likely,
            )

        return NormalizedMerchant(
            raw_descriptor=raw_descriptor,
            cleaned_name=cleaned,
            canonical_name=cleaned,
            key=canonical_key(cleaned),
            match_method="cleaned",
            confidence=0.6,
            channel=channel,
        )

    def normalize_many(self, descriptors: Iterable[str]) -> list[NormalizedMerchant]:
        """Normalize a batch of raw transaction descriptors."""
        return [self.normalize(desc) for desc in descriptors]
