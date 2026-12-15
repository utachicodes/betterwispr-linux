"""Writing tones, ported from upstream `StyleFormatter.swift`.

Formal leaves the text unchanged. Casual drops commas outside numbers
(and a final period) and joins a one-line greeting onto the next line.
Very casual also lowercases sentence starts, except words whose tail
carries its own casing (iPhone, NASA). Excited turns a final sentence
period into an exclamation mark.
"""

from __future__ import annotations

import re

TONES = ("formal", "casual", "veryCasual", "excited")
STYLE_CONTEXTS = ("personal", "work", "email", "other")


def _final_period(text: str) -> int | None:
    """Index of the period ending the last sentence, or None.

    Skips ellipses, abbreviations like "p.m.", decimals, and list
    markers (a line segment that is all digits before the period).
    """
    end = None
    for i in range(len(text) - 1, -1, -1):
        if text[i] in ".!?":
            end = i
            break
    if end is None or text[end] != ".":
        return None
    after = end + 1
    if after != len(text) and not text[after].isspace():
        return None
    line_start = text.rfind("\n", 0, end) + 1
    segment = text[line_start:end]
    stripped = segment.strip()
    if stripped.isdigit():
        return None
    start = end
    while start > 0 and not text[start - 1].isspace():
        start -= 1
    word = text[start:end]
    last = next((c for c in reversed(word) if not c.isspace()), "")
    if not (last.isalpha() or last.isdigit()):
        return None
    if "." in word:
        return None
    return end


def _sentence_cased(word: str) -> str:
    keeps_case = (
        word == "I"
        or word.startswith("I'")
        or word.startswith("I’")
        or any(c.isupper() for c in word[1:])
    )
    return word if keeps_case else word.lower()


_GREETING = re.compile(r"\A([^\n.!?,]{1,40}),\n+([^\W\d_][\w'’]*)", re.UNICODE)


def _joining_greeting(text: str) -> str:
    match = _GREETING.match(text)
    if not match:
        return text
    greeting, word = match.group(1), match.group(2)
    if len(greeting.split()) > 4:
        return text
    return f"{greeting}, {_sentence_cased(word)}" + text[match.end():]


def _casual(text: str) -> str:
    kept: list[str] = []
    for i, ch in enumerate(text):
        if ch == ",":
            prev = text[i - 1] if i > 0 else ""
            nxt = text[i + 1] if i + 1 < len(text) else ""
            inside_number = prev.isdigit() and nxt.isdigit()
            if not inside_number and nxt != "\n":
                continue
        kept.append(ch)
    result = "".join(kept)
    period = _final_period(result)
    if period is not None and period == len(result) - 1:
        result = result[:period]
    return _joining_greeting(result)


def _lowercasing_sentence_starts(text: str) -> str:
    result: list[str] = []
    at_start = True
    i = 0
    while i < len(text):
        ch = text[i]
        if at_start and ch.isalpha():
            j = i
            while j < len(text) and (text[j].isalpha() or text[j] in "'’"):
                j += 1
            word = text[i:j]
            result.append(word if any(c.isupper() for c in word[1:]) else word.lower())
            at_start = False
            i = j
            continue
        if ch.isalpha() or ch.isdigit():
            at_start = False
        if ch in ".!?\n":
            at_start = True
        result.append(ch)
        i += 1
    return "".join(result)


def apply(tone: str, text: str) -> str:
    """Applies a writing tone; unknown and formal tones leave text unchanged."""
    if tone == "casual":
        return _casual(text)
    if tone == "veryCasual":
        return _lowercasing_sentence_starts(_casual(text))
    if tone == "excited":
        period = _final_period(text)
        if period is None:
            return text
        return text[:period] + "!" + text[period + 1:]
    return text
