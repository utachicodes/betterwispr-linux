"""Learn vocabulary fixes from edited dictation. Ported from
Sources/BetterWisprCore/Transcription/CorrectionLearner.swift, plus the
deterministic decision-to-entry mapping of CorrectionReviewer.swift
(`entries(for:in:)`) restricted to the rules-only decision upstream
falls back to when no reviewer model answers:
replacementAndVocabulary for every candidate.

The LLM reviewer itself is not ported (no notes model on Linux yet):
candidates the rules accept are learned directly, which is exactly
upstream's fallback when review is unavailable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .vocabulary import VocabularyEntry

COMMON_WORDS = frozenset("""
    the and for not with you this but his from they say her she will one all would
    there their what out about who get which when make can like time just him know
    take into year your good some could them see other than then now look only come
    over think also back after use two how our work first well way even new want
    because any these give day most are was were been has had did does said went
    made got came took saw knew thought where why here very much many still too again
    off down never every own same another both each few more less last next while
    before through under between should might must being have that its yes okay
    """.split())

_LIST_MARKER_RE = re.compile(r"^[ \t]*(?:\d+[.)]|[-*•])[ \t]+", re.MULTILINE)


@dataclass(frozen=True)
class LearnedCorrection:
    heard: str
    corrected: str


def without_list_markers(text: str) -> str:
    """Removes the bullet or number that starts each line."""
    return _LIST_MARKER_RE.sub("", text)


def _is_token_char(ch: str) -> bool:
    # Swift's alphanumerics include combining marks; Python's isalnum
    # excludes them, which would truncate e.g. Devanagari tokens.
    import unicodedata

    return ch.isalnum() or ch == "_" or unicodedata.category(ch).startswith("M")


def tokenize(text: str) -> list[str]:
    tokens = []
    for piece in text.split():
        token = piece.strip()
        start = 0
        while start < len(token) and not _is_token_char(token[start]):
            start += 1
        end = len(token)
        while end > start and not _is_token_char(token[end - 1]):
            end -= 1
        if end > start:
            tokens.append(token[start:end])
    return tokens


def is_common(phrase: str) -> bool:
    """Whether the heard phrase is an everyday word that must not be
    rewritten everywhere."""
    return phrase.lower() in COMMON_WORDS


def corrections(original: str, edited: str) -> list[LearnedCorrection]:
    """Word-level fixes the user made to dictated text, skipping rewrites
    and ordinary word swaps."""
    before = tokenize(without_list_markers(original))
    after = tokenize(without_list_markers(edited))
    if not before or not after or before == after:
        return []
    subs = _substitutions(before, after)
    if len(subs) > max(1, len(before) // 2):
        return []
    seen: set[str] = set()
    result = []
    for change in subs:
        key = change.corrected.lower()
        first_seen = key not in seen
        seen.add(key)
        if first_seen and _is_vocabulary(change):
            result.append(change)
    return result


def entries_for(candidates: list[LearnedCorrection],
                vocabulary: list[VocabularyEntry]) -> list[VocabularyEntry]:
    """The entries these corrections add to a vocabulary, skipping terms
    it already has and stopping at 200 entries (upstream semantics with
    the rules-only replacementAndVocabulary decision)."""
    known = set()
    for entry in vocabulary:
        known.add(entry.phrase.lower())
        known.add(entry.effective_replacement.lower())
    added: list[VocabularyEntry] = []
    for candidate in candidates:
        if is_common(candidate.heard):
            entry = VocabularyEntry(phrase=candidate.corrected, replacement="", learned=True)
        else:
            entry = VocabularyEntry(
                phrase=candidate.heard, replacement=candidate.corrected, learned=True)
        terms = {t.lower() for t in (entry.phrase, entry.effective_replacement) if t}
        if len(vocabulary) + len(added) >= 200 or not known.isdisjoint(terms):
            continue
        added.append(entry)
        known |= terms
    return added


def _is_vocabulary(change: LearnedCorrection) -> bool:
    heard = change.heard.lower()
    corrected = change.corrected.lower()
    if not any(c.isalpha() for c in change.corrected):
        return False
    if heard == corrected:
        return any(c.isupper() for c in change.corrected[1:])
    if len(change.corrected) < 3 and not any(c.isupper() for c in change.corrected):
        return False
    if corrected in COMMON_WORDS:
        return False
    compact_heard = "".join(c for c in heard if not c.isspace())
    compact_corrected = "".join(c for c in corrected if not c.isspace())
    distance = _edit_distance(compact_heard, compact_corrected)
    return distance / max(len(compact_heard), len(compact_corrected)) <= 0.65


def _substitutions(before: list[str], after: list[str]) -> list[LearnedCorrection]:
    m, n = len(before), len(after)
    lcs = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(m - 1, -1, -1):
        for j in range(n - 1, -1, -1):
            lcs[i][j] = lcs[i + 1][j + 1] + 1 if before[i] == after[j] else max(
                lcs[i + 1][j], lcs[i][j + 1])
    result: list[LearnedCorrection] = []
    removed: list[str] = []
    added: list[str] = []

    def flush() -> None:
        nonlocal removed, added
        if 1 <= len(removed) <= 3 and 1 <= len(added) <= 3:
            result.append(LearnedCorrection(
                heard=" ".join(removed), corrected=" ".join(added)))
        removed, added = [], []

    i = j = 0
    while i < m or j < n:
        if i < m and j < n and before[i] == after[j]:
            flush()
            i += 1
            j += 1
        elif j < n and (i == m or lcs[i][j + 1] > lcs[i + 1][j]):
            added.append(after[j])
            j += 1
        else:
            removed.append(before[i])
            i += 1
    flush()
    return result


def _edit_distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a):
        current = [i + 1]
        for j, y in enumerate(b):
            current.append(previous[j] if x == y else 1 + min(
                previous[j], previous[j + 1], current[j]))
        previous = current
    return previous[len(b)]
