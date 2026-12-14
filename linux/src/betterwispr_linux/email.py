"""Spoken email layout. Ported from
Sources/BetterWisprCore/Transcription/EmailDictation.swift.

"Write an email to Sarah saying I will be on holiday tomorrow. Thanks.
Best regards, Cardic." becomes a greeting, body and sign-off. Ordinary
dictation that merely mentions email is left alone.

Deviation: Swift's \\p{L} letter class is approximated with [^\\W\\d_]
(Unicode letters and marks), so names are letters/marks plus ' ’ . -
only — digits and underscores stay ordinary dictation, as upstream.
Everything else, including the regexes, is a direct translation.
"""

from __future__ import annotations

import re

_FORMAL_CLOSINGS = ["regards", "sincerely", "yours", "wishes"]
_LETTER = r"[^\W\d_]"
# Swift: \p{L}[\p{L}'’.-]* — a letter, then letters/marks or ' ’ . -
_WORD = _LETTER + r"(?:[^\W\d_]|['’.\-])*"
_NAME = _WORD + rf"(?:\s+{_WORD}){{0,2}}"

_REQUEST_RE = re.compile(
    r"(?:^|[.?!,:]\s*|\b(?:please|you|so|now|just|and|then|okay|ok|uh|um)\s+)"
    r"(?:please\s+)?(?:write|draft|compose|send)\s+(?:me\s+)?"
    r"(?:an?\s+|this\s+|the\s+)?(?:quick\s+|short\s+)?e-?mail\b",
    re.IGNORECASE,
)

_COMPOSE_RE = re.compile(
    r"\s*(?:please\s+)?(?:write|draft|compose)\s+(?:an?\s+)?"
    r"(?:quick\s+|short\s+)?e-?mail\s+to\s+(?:the\s+)?"
    rf"(?P<name>{_NAME}?)\s*"
    r"(?:,?\s+(?:saying|telling\s+(?:him|her|them)|letting\s+(?:him|her|them)\s+know"
    r"|to\s+say|that|with\s+(?:this|the\s+following)\s+(?:content|message|text|body))[,:]?|:)"
    r"\s+(?:that\s+)?(?P<body>.+)",
    re.IGNORECASE | re.DOTALL,
)

_CLOSING_RE = re.compile(
    r"(?P<lead>^|[.,!?;])\s*"
    r"(?P<closing>best regards|kind regards|warm regards|warmest regards|yours sincerely"
    r"|yours truly|many thanks|best wishes|thank you|sincerely|regards|cheers|thanks|best)"
    rf"(?:[,.!]\s*(?P<name>{_NAME}))?[.!]?\s*$",
    re.IGNORECASE,
)


def _request(text: str) -> re.Match | None:
    return _REQUEST_RE.search(text[:160])


def is_request(text: str) -> bool:
    """Whether the dictation opens by asking for an email, such as
    "can you write an email to Sam …"."""
    return _request(text) is not None


def after_request(text: str) -> str:
    """The text after the spoken email request's sentence, or the whole
    text when there is no request."""
    match = _request(text)
    if match is None:
        return text
    rest = text[match.end():]
    for i, ch in enumerate(rest):
        if ch in ".?!:":
            return rest[i + 1:]
    return rest


def compose(text: str) -> str | None:
    """Lays out "write an email to Sam saying …" as a greeting, body and
    sign-off, or returns None for any other text."""
    match = _COMPOSE_RE.fullmatch(text)
    if match is None:
        return None
    body = (match.group("body") or "").strip()
    sign_off: str | None = None
    closing = _CLOSING_RE.search(body)
    if closing:
        phrase = closing.group("closing").lower()
        raw_name = closing.group("name")
        name = raw_name.strip(".") if raw_name else None
        formal = any(f in phrase for f in _FORMAL_CLOSINGS)
        names_signer = formal or name is None or all(
            w[:1].isupper() for w in name.split()
        )
        lead = closing.group("lead") or ""
        kept = _trimmed(body[:closing.start()] + (lead if lead in "!?." or lead == "" else ""))
        if names_signer and kept:
            sign_off = _capitalized(phrase, False) + (
                ",\n" + _capitalized(name, True) if name else ""
            )
            body = kept
    body = _trimmed(body)
    if not body:
        return None
    if body[-1] not in ".!?":
        body += "."
    greeting = f"Hi {_capitalized(match.group('name') or '', True)},\n\n{_capitalized(body, False)}"
    return f"{greeting}\n\n{sign_off}" if sign_off else greeting


def _trimmed(text: str) -> str:
    return re.sub(r"^[\s,;:]+|[\s,;:]+$", "", text)


def _capitalized(text: str, every_word: bool) -> str:
    if not every_word:
        return text[:1].upper() + text[1:] if text else text
    return " ".join(w[:1].upper() + w[1:] for w in text.split())
