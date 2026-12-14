"""Vocabulary replacements. Ported from
Sources/BetterWisprCore/Transcription/VocabularyProcessor.swift and the
VocabularyEntry value type in Domain/Transcript.swift.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import commands as _commands

# Unicode word boundary: letters, marks, numbers, underscore (Swift's class).
# \w covers letters/numbers/underscore; the Devanagari range covers combining
# signs (e.g. हिंदी) that Python's \w misses. Combining marks elsewhere remain
# a known approximation of Swift's \p{M}.
_BOUNDARY = r"[\w\u0900-\u097F]"


@dataclass(frozen=True)
class VocabularyEntry:
    phrase: str
    replacement: str = ""
    learned: bool = False  # learned from a user correction, not typed in by hand

    @property
    def effective_replacement(self) -> str:
        return self.replacement if self.replacement else self.phrase


def apply(entries: list[VocabularyEntry], text: str) -> str:
    return corrected(entries, text)[0]


def hints(entries: list[VocabularyEntry]) -> list[str]:
    """Spellings to boost; spoken commands are left out because boosting them
    rewrites neighbouring words."""
    return [
        e.effective_replacement
        for e in entries
        if not _commands.is_spoken_command(e.replacement)
    ]


def corrected_commands(entries: list[VocabularyEntry], text: str) -> tuple[str, int]:
    """Applies only entries written as a spoken command, so "Coma" can become
    "comma" before voice commands run."""
    return corrected(
        [e for e in entries if _commands.is_spoken_command(e.replacement)], text
    )


def corrected(entries: list[VocabularyEntry], text: str) -> tuple[str, int]:
    """One pass, longest phrase first, so replacements never cascade.
    Returns (text, number of matches whose spelling actually changed)."""
    usable = sorted(
        (e for e in entries if e.phrase.strip()),
        key=lambda e: len(e.phrase),
        reverse=True,
    )
    if not usable:
        return text.strip(), 0
    pattern = re.compile(
        r"(?<!" + _BOUNDARY + r")(?:"
        + "|".join(re.escape(e.phrase) for e in usable)
        + r")(?!" + _BOUNDARY + r")",
        re.IGNORECASE,
    )
    by_phrase = {}
    for e in usable:
        by_phrase.setdefault(e.phrase.casefold(), e)
    fixes = 0

    def replace(match: re.Match) -> str:
        nonlocal fixes
        phrase = match.group(0)
        entry = by_phrase.get(phrase.casefold())
        if entry is None:
            return phrase
        replacement = entry.effective_replacement
        if replacement != phrase:
            fixes += 1
        return replacement

    return pattern.sub(replace, text).strip(), fixes
