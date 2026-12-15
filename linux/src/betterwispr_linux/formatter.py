"""List layout for dictated text, ported from upstream
`TranscriptListFormatter.swift`.

Upstream asks a language model to identify list items, then renders
them here with strict guards: every item must be found verbatim in the
source, gaps between items may only contain framing words, and a
negation anywhere upstream rejects the layout. This port keeps the
render and the guards, and adds a deterministic path for explicitly
ordered dictations ("first ... second ... third ..."), which needs
no model. Comma-separated lists without explicit order are only laid
out when a polish model identifies the items (see `polisher.py`).
"""

from __future__ import annotations

import re

from .correction_learner import tokenize

TRANSITIONS = {
    "and", "then", "also", "another", "finally", "lastly", "first",
    "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth",
    "ninth", "tenth", "firstly", "secondly", "thirdly",
}
FRAMING = TRANSITIONS | {
    "thing", "things", "more", "next", "of", "all", "number", "step",
    "point", "item", "is", "that",
}
ORDINALS = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth"]
CARDINALS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]

_EXPLICIT_ORDER = re.compile(
    r"(?:\A|[.!?,;:]\s+|\n)(?:first(?:ly)?(?:\s+of\s+all)?|(?:number|step|point|item)\s+(?:one|1))\b.*?"
    r"(?:[.!?,;:]\s+|\n|\band\s+)(?:second(?:ly)?(?:\s+of\s+all)?|(?:number|step|point|item)\s+(?:two|2))\b",
    re.IGNORECASE | re.DOTALL,
)
_MARKER = re.compile(
    r"(?i)(?:(?:number|step|point|item)\s+(one|two|three|four|five|six|seven|eight|nine|ten|\d+)"
    r"|(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)(?:ly)?(?:\s+of\s+all)?)\b"
)


def has_explicit_order(text: str, item_words: int | None = None) -> bool:
    match = _EXPLICIT_ORDER.search(text)
    if not match:
        return False
    if item_words is None:
        return True
    return len(match.group(0).split()) - 2 <= item_words


def is_likely_list(text: str) -> bool:
    if has_explicit_order(text, item_words=15):
        return True
    for sentence in re.split(r"[.!?]\s+", text):
        parts = [p.split() for p in re.split(r"(?i),(?!\d)(?:\s*(?:and|then)\b)?|;|\band\s+then\b|\b(?:and|then)\b", sentence)]
        parts = [p for p in parts if p]
        if len(parts) >= 3 and all(len(p) <= 5 for p in parts[1:]):
            return True
    words = [w.lower() for w in tokenize(text)]
    phrases: dict[str, int] = {}
    for i in range(len(words) - 2):
        phrase = " ".join(words[i:i + 3])
        phrases[phrase] = phrases.get(phrase, 0) + 1
    return any(count >= 3 for count in phrases.values())


def _tokens(value: str) -> set[str]:
    cleaned = re.sub(r"(?i)\bone(?:\s+more)?\s+thing\b", "", value)
    return {t.lower() for t in tokenize(cleaned)}


def _negates(value: str) -> bool:
    return any(
        t in ("no", "not", "never", "cannot", "dont") or t.endswith("n't") or t.endswith("n’t")
        for t in _tokens(value)
    )


def _styled(item: str) -> str:
    trimmed = item.strip()
    ending = trimmed[-1] if trimmed and trimmed[-1] in "?!" else "."
    body = re.sub(r"[\s.,;:!?]+$", "", trimmed)
    words = body.split()
    if words:
        word = words[0]
        if word == word.lower() and not any(c in word for c in "./@_"):
            body = body[0].upper() + body[1:]
    return body + ending


def _without_ordinal(item: str, index: int) -> str:
    if index >= len(ORDINALS):
        return item
    match = re.match(r"(?i)((?:number|step|point|item)\s+)?([a-z0-9]+)(?:\s+of\s+all)?[,:.)]?\s+", item)
    if not match:
        return item
    spoken = match.group(2).lower()
    if match.group(1) is None:
        names = [ORDINALS[index], ORDINALS[index] + "ly"]
    else:
        names = [ORDINALS[index], CARDINALS[index], str(index + 1)]
    return item[match.end():] if spoken in names else item


def render_list_layout(text: str, kind: str, items: list[str], closing: str = "") -> str:
    """Renders model-identified items into a list, or returns text unchanged.

    Ported guards: fragments must occur verbatim in order, gaps may
    only hold framing words, negations reject the layout.
    """
    if kind == "prose" or not (2 <= len(items) <= 20):
        return text
    lowered = text.lower()
    spans: list[tuple[int, int]] = []
    cursor = 0
    shared: set[str] = set()
    for item in items:
        fragment = item.strip().strip(" \t\n\r.,;:!?\"'“”‘’()[]{}")
        if not fragment:
            return text
        if _tokens(fragment) <= FRAMING:
            continue
        start = lowered.find(fragment.lower(), cursor)
        if start < 0:
            return text
        gap = text[cursor:start]
        if not spans:
            shared = _tokens(gap)
        elif not _tokens(gap) <= (FRAMING | shared):
            return text
        elif _tokens(gap) and not any(not c.isalnum() and not c.isspace() for c in gap) \
                and not (_tokens(gap) & (TRANSITIONS | shared)):
            return text
        spans.append((start, start + len(fragment)))
        cursor = start + len(fragment)
    if not spans:
        return text
    explicitly_ordered = has_explicit_order(text)
    if len(spans) < (2 if explicitly_ordered else 3):
        return text
    introduction = text[:spans[0][0]].strip()
    explicit = re.search(r"(?i)\b(?:first(?:\s+of\s+all|ly)?|(?:number|step|point|item)\s+(?:one|1))[,:)]?$", introduction)
    if explicit:
        introduction = introduction[:explicit.start()].strip()
    if _negates(text[:spans[1][0]]):
        return text
    if _tokens(introduction) <= FRAMING:
        introduction = ""
    if introduction and introduction[-1] not in ".!?:":
        introduction = introduction.rstrip(",;") + ":"
    closing_start = len(text)
    if closing:
        at = lowered.find(closing.lower(), spans[-1][1])
        if at >= 0 and not _tokens(text[spans[-1][1]:at]):
            closing_start = at
    numbered = kind == "numbered" or explicit is not None or explicitly_ordered
    lines: list[str] = []
    for index, (start, end) in enumerate(spans):
        item = text[start:end]
        tail_end = spans[index + 1][0] if index + 1 < len(spans) else closing_start
        tail = text[end:tail_end]
        if index == len(spans) - 1 and _tokens(tail):
            item += tail
        else:
            item += re.match(r"[.!?]*", tail).group(0)
        if numbered:
            lines.append(f"{index + 1}. " + _styled(_without_ordinal(item, index)))
        else:
            lines.append("- " + _styled(item))
    ending = text[closing_start:].strip()
    return (f"{introduction}\n\n" if introduction else "") + "\n".join(lines) + (f"\n\n{ending}" if ending else "")


def layout_explicit_order(text: str) -> str:
    """Deterministic numbered layout for explicitly ordered dictations.

    Splits on spoken ordinal markers ("first ... second ... third")
    and renders through the same guarded renderer. Text without
    explicit order is returned unchanged.
    """
    if not has_explicit_order(text):
        return text
    markers = list(_MARKER.finditer(text))
    if len(markers) < 2:
        return text
    items: list[str] = []
    for i, marker in enumerate(markers):
        end = markers[i + 1].start() if i + 1 < len(markers) else len(text)
        clause = text[marker.end():end].strip()
        # Drop the conjunction that led into the next marker.
        clause = re.sub(r"(?i)[\s,;:]*\b(?:and|then|also)\s*$", "", clause)
        items.append(clause)
    return render_list_layout(text, "numbered", items)
