"""PII redaction: emails, phone numbers, payment cards, SSNs, IBANs.

Detected spans are replaced with stable placeholders (``[EMAIL_1]``, …) before
the text reaches the model or any log. The original values are returned only
in the in-memory ``RedactionResult`` so callers can decide what (not) to
persist — traces store placeholders and entity types, never raw values.

Card candidates must pass a Luhn check so order IDs and tracking numbers
don't get redacted; phone matches inside longer digit runs are rejected.
"""

import re
from dataclasses import dataclass, field

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# 13-19 digits with optional space/dash separators, not embedded in letters.
_CARD_RE = re.compile(r"(?<![A-Za-z0-9])(?:\d[ -]?){13,19}(?![A-Za-z0-9])")
_SSN_RE = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
_IBAN_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}[A-Z0-9]{11,30}(?![A-Za-z0-9])")
# Phone: optional +country, then 7-12 digits grouped by space/dash/dot/parens.
_PHONE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:\+\d{1,3}[ .-]?)?(?:\(\d{2,4}\)[ .-]?)?\d{3}[ .-]\d{3,4}[ .-]?\d{0,4}(?![A-Za-z0-9])"
)


@dataclass(frozen=True)
class PIIEntity:
    type: str          # email | phone | card | ssn | iban
    placeholder: str   # e.g. "[EMAIL_1]"
    value: str         # original text — in-memory only, never persisted


@dataclass(frozen=True)
class RedactionResult:
    text: str
    entities: list[PIIEntity] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for e in self.entities:
            out[e.type] = out.get(e.type, 0) + 1
        return out


def _luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def redact_pii(text: str) -> RedactionResult:
    entities: list[PIIEntity] = []
    counters: dict[str, int] = {}
    taken: list[tuple[int, int]] = []  # spans already claimed by an earlier type

    def claim(match: re.Match, etype: str, validate=None) -> str | None:
        start, end = match.span()
        if any(s < end and start < e for s, e in taken):
            return None
        value = match.group(0)
        if validate and not validate(value):
            return None
        counters[etype] = counters.get(etype, 0) + 1
        placeholder = f"[{etype.upper()}_{counters[etype]}]"
        entities.append(PIIEntity(type=etype, placeholder=placeholder, value=value))
        taken.append((start, end))
        return placeholder

    replacements: list[tuple[int, int, str]] = []

    # Order matters: specific/high-precision types claim spans first so the
    # looser phone pattern can't grab part of a card or SSN.
    passes = [
        (_EMAIL_RE, "email", None),
        (_SSN_RE, "ssn", None),
        (_IBAN_RE, "iban", None),
        (_CARD_RE, "card", lambda v: _luhn_ok(re.sub(r"\D", "", v)) and len(re.sub(r"\D", "", v)) >= 13),
        (_PHONE_RE, "phone", lambda v: 7 <= len(re.sub(r"\D", "", v)) <= 15),
    ]
    for regex, etype, validate in passes:
        for match in regex.finditer(text):
            placeholder = claim(match, etype, validate)
            if placeholder is not None:
                replacements.append((match.start(), match.end(), placeholder))

    replacements.sort(key=lambda t: t[0], reverse=True)
    redacted = text
    for start, end, placeholder in replacements:
        redacted = redacted[:start] + placeholder + redacted[end:]

    return RedactionResult(text=redacted, entities=entities)
