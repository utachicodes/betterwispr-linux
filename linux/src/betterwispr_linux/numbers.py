"""Spoken English numbers as digits. Ported from
Sources/BetterWisprCore/Transcription/SpokenNumbers.swift.

"two hundred and fifty thousand" -> "250,000", "two lakh fifty thousand" ->
"2,50,000", "four five six seven" -> "4567", "ten percent" -> "10%".
Pronoun uses ("one of them", "no one"), ordinals and times ("eleven thirty")
are kept as words, as in the Swift original.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# kind names mirror the Swift enum cases
UNIT, TEEN, TENS, HUNDRED, SCALE, AND = "unit", "teen", "tens", "hundred", "scale", "and"

_LEXICON: dict[str, tuple[int, str]] = {
    "zero": (0, UNIT), "one": (1, UNIT), "two": (2, UNIT), "three": (3, UNIT),
    "four": (4, UNIT), "five": (5, UNIT), "six": (6, UNIT), "seven": (7, UNIT),
    "eight": (8, UNIT), "nine": (9, UNIT),
    "ten": (10, TEEN), "eleven": (11, TEEN), "twelve": (12, TEEN), "thirteen": (13, TEEN),
    "fourteen": (14, TEEN), "fifteen": (15, TEEN), "sixteen": (16, TEEN),
    "seventeen": (17, TEEN), "eighteen": (18, TEEN), "nineteen": (19, TEEN),
    "twenty": (20, TENS), "thirty": (30, TENS), "forty": (40, TENS), "fifty": (50, TENS),
    "sixty": (60, TENS), "seventy": (70, TENS), "eighty": (80, TENS), "ninety": (90, TENS),
    "hundred": (100, HUNDRED), "thousand": (1_000, SCALE), "million": (1_000_000, SCALE),
    "billion": (1_000_000_000, SCALE), "trillion": (1_000_000_000_000, SCALE),
    "lakh": (100_000, SCALE), "lakhs": (100_000, SCALE),
    "crore": (10_000_000, SCALE), "crores": (10_000_000, SCALE),
}
_INDIAN_SCALES = {"lakh", "lakhs", "crore", "crores"}
_FOLLOWS: dict[str | None, set[str]] = {
    None: {UNIT, TEEN, TENS},
    UNIT: {HUNDRED, SCALE},
    TEEN: {HUNDRED, SCALE},
    TENS: {UNIT, HUNDRED, SCALE},
    HUNDRED: {UNIT, TEEN, TENS, SCALE, AND},
    SCALE: {UNIT, TEEN, TENS, AND},
    AND: {UNIT, TEEN, TENS},
}
_ORDINALS = {
    "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth",
    "tenth", "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth",
    "seventeenth", "eighteenth", "nineteenth", "twentieth", "thirtieth", "fortieth",
    "fiftieth", "sixtieth", "seventieth", "eightieth", "ninetieth",
    "hundredth", "thousandth", "millionth", "billionth", "trillionth",
}
_ANCHORS = {"number", "pr", "issue", "ticket"}
_SUFFIXES: list[tuple[list[str], str]] = [
    (["percent"], "%"), (["percentage"], "%"), (["per", "cent"], "%"), (["k"], "K"),
]
_DIGITS_RE = re.compile(r"\d+(?:[.,]\d+)*")


@dataclass
class _Token:
    text: str
    leading: str
    core: str
    trailing: str
    key: str
    words: list[tuple[int, str]] | None

    def __init__(self, text: str):
        self.text = text
        end = len(text)
        while end > 0 and not (text[end - 1].isalpha() or text[end - 1].isdigit()):
            end -= 1
        start = 0
        while start < end and not (text[start].isalpha() or text[start].isdigit()):
            start += 1
        self.leading = text[:start]
        self.core = text[start:end]
        self.trailing = text[end:]
        self.key = self.core.lower()
        pieces = self.key.split("-")
        found = [_LEXICON.get(p) for p in pieces]
        self.words = found if all(w is not None for w in found) else None  # type: ignore[assignment]


@dataclass
class _Reading:
    total: int = 0
    group: int = 0
    scale: int = 1 << 62
    scales: int = 0
    last: str | None = None

    @property
    def value(self) -> int:
        return self.total + self.group

    def copy(self) -> "_Reading":
        return _Reading(self.total, self.group, self.scale, self.scales, self.last)

    def read(self, word: tuple[int, str]) -> bool:
        value, kind = word
        if kind not in _FOLLOWS.get(self.last, set()):
            return False
        if kind in (UNIT, TEEN, TENS):
            if not (value > 0 or self.last is None):
                return False
            self.group += value
        elif kind == HUNDRED:
            if not (1 <= self.group <= 99):
                return False
            self.group *= 100
        elif kind == SCALE:
            if not (self.group > 0 and value < self.scale):
                return False
            self.total += self.group * value
            self.group = 0
            self.scale = value
            self.scales += 1
        self.last = kind
        return True

    def read_all(self, words: list[tuple[int, str]]) -> bool:
        probe = self.copy()
        if not all(probe.read(w) for w in words):
            return False
        self.total, self.group, self.scale, self.scales, self.last = (
            probe.total, probe.group, probe.scale, probe.scales, probe.last,
        )
        return True


def joins(values: list[int], anchored: bool) -> bool:
    """Whether numbers read one after another are one number (see Swift)."""
    return anchored or len(values) > 2 or (
        len(values) == 2 and 13 <= values[0] <= 29 and values[1] >= 10
    )


def apply(text: str) -> str:
    tokens = [_Token(t) for t in text.split(" ")]
    out: list[str] = []
    i = 0
    while i < len(tokens):
        run = _run(i, tokens)
        if run is not None:
            out.append(run[0])
            i = run[1]
            continue
        digits, end = _number(i, tokens)
        out += [digits] if digits is not None else [t.text for t in tokens[i:end]]
        i = end
    return " ".join(out)


def _run(start: int, tokens: list[_Token]) -> tuple[str, int] | None:
    def open_(j: int) -> bool:
        return j < len(tokens) and (
            j == start or (not tokens[j - 1].trailing and not tokens[j].leading)
        )

    pieces: list[tuple[int, int]] = []
    j = start
    while open_(j):
        reading = _Reading()
        end = j
        while open_(end) and tokens[end].words:
            if not reading.read_all(tokens[end].words):  # type: ignore[arg-type]
                break
            end += 1
        if reading.last is None or (pieces and reading.value >= 100):
            break
        pieces.append((reading.value, j))
        j = end
    if (
        open_(j)
        and pieces
        and (
            tokens[j].key in _ORDINALS
            or tokens[j].key == "point"
            or any(s[0][0] == tokens[j].key for s in _SUFFIXES)
        )
    ):
        j = pieces.pop()[1]
    if len(pieces) <= 1:
        return None
    anchored = start > 0 and not tokens[start - 1].trailing and tokens[start - 1].key in _ANCHORS
    if not joins([v for v, _ in pieces], anchored):
        return (" ".join(t.text for t in tokens[start:j]), j)
    return (tokens[start].leading + "".join(str(v) for v, _ in pieces) + tokens[j - 1].trailing, j)


def _number(start: int, tokens: list[_Token]) -> tuple[str | None, int]:
    def open_(j: int) -> bool:
        return j < len(tokens) and (
            j == start or (not tokens[j - 1].trailing and not tokens[j].leading)
        )

    def is_number_word(j: int) -> bool:
        return open_(j) and tokens[j].words is not None

    def single(j: int, kind: str) -> tuple[int, str] | None:
        if open_(j) and tokens[j].words and len(tokens[j].words) == 1 and tokens[j].words[0][1] == kind:
            return tokens[j].words[0]
        return None

    def words_at(j: int) -> list[tuple[int, str]] | None:
        if j < len(tokens) and tokens[j].key == "and":
            return [(0, AND)]
        if j == start and j < len(tokens) and tokens[j].key == "a":
            nxt = single(j + 1, HUNDRED) or single(j + 1, SCALE)
            if nxt is not None:
                return [(1, UNIT)]
        return tokens[j].words if j < len(tokens) else None

    def suffix_at(j: int) -> tuple[str, int] | None:
        for words, symbol in _SUFFIXES:
            if all(open_(j + k) and tokens[j + k].key == words[k] for k in range(len(words))):
                return (symbol, j + len(words))
        return None

    first = tokens[start]
    if _DIGITS_RE.fullmatch(first.core):
        suf = suffix_at(start + 1)
        if suf:
            symbol, end = suf
            return (first.leading + first.core + symbol + tokens[end - 1].trailing, end)

    reading = _Reading()
    end = start
    before_and: tuple[_Reading, int] | None = None
    after_scale: tuple[_Reading, int] | None = None
    while open_(end):
        spoken = words_at(end)
        if not spoken:
            break
        probe = reading.copy()
        if not all(probe.read(w) for w in spoken):
            break
        if probe.last == AND:
            before_and = (reading.copy(), end)
        if probe.last == SCALE:
            after_scale = (probe.copy(), end + 1)
        reading = probe
        end += 1
    if end <= start:
        return (None, start + 1)

    scale_follows = single(end, SCALE) is not None
    if before_and is not None and (reading.last == AND or is_number_word(end)):
        reading, end = before_and[0].copy(), before_and[1]
    elif scale_follows and reading.group > 0 and after_scale is not None:
        reading, end = after_scale[0].copy(), after_scale[1]

    fraction = ""
    named: str | None = None
    while open_(end) and tokens[end].key == "point":
        digits = ""
        j = end + 1
        while True:
            digit = single(j, UNIT)
            if digit is None:
                break
            digits += str(digit[0])
            j += 1
        if not digits:
            break
        fraction += "." + digits
        end = j
    if fraction and single(end, SCALE) is not None:
        named = tokens[end].core
        end += 1

    if open_(end) and tokens[end].key in _ORDINALS:
        return (None, end)
    unit = suffix_at(end)
    anchored = start > 0 and not tokens[start - 1].trailing and tokens[start - 1].key in _ANCHORS
    lone = end - start == 1 and reading.value == 1 and not anchored
    bare_a = first.key == "a" and end - start <= 2
    if unit is None and (lone or bare_a):
        return (None, end)

    value = reading.value
    if (
        not fraction
        and reading.last == SCALE
        and reading.scales == 1
        and reading.scale >= 100_000
        and value // reading.scale < 1_000
    ):
        value //= reading.scale
        named = tokens[end - 1].core
    last = unit[1] if unit else end
    indian = any(t.key in _INDIAN_SCALES for t in tokens[start:end])
    digits = (
        (str(value) if anchored else _format(value, indian))
        + fraction
        + ((" " + named) if named else "")
        + (unit[0] if unit else "")
    )
    return (first.leading + digits + tokens[last - 1].trailing, last)


def _format(value: int, indian: bool) -> str:
    if value < 10_000:
        return str(value)
    if not indian:
        return f"{value:,}"
    # Indian grouping: last three digits, then pairs. "2,50,000", "1,20,00,000".
    s = str(value)
    head, tail = s[:-3], s[-3:]
    pairs = []
    while len(head) > 2:
        pairs.append(head[-2:])
        head = head[:-2]
    return ",".join([head, *reversed(pairs), tail])
