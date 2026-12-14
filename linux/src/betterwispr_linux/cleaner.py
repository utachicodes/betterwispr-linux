"""Light transcript cleanup. Ported from Sources/BetterWisprCore/Transcription/TranscriptCleaner.swift.

Removes English filled pauses, set-off "you know" and unpunctuated stutters,
and resolves self-corrections that repeat a word ("to Pune, sorry, no, to
Delhi" -> "to Delhi"). Other languages are only trimmed.

Differences from the Swift original, kept honest:
- Swift uses NaturalLanguage to detect the language when none is chosen.
  Python's standard library has no language detector, so detection is a small
  word-list heuristic (see _detect_language). When nothing is detected the
  text counts as English, exactly as in Swift.
- The token regex uses Python's \\w (Unicode word characters) where Swift
  spells out letter/mark/number classes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_FILLERS = {"uh", "uhh", "uhm", "um", "umm", "er", "erm", "hm", "hmm", "mm", "mmm"}
_KEPT_DOUBLES = {"that", "had", "is", "very", "really", "long", "bye", "no", "ha"}
_NUMBER_WORDS = {
    "zero", "oh", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
    "nineteen", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
}
_REPAIR_CUES = [["sorry"], ["no"], ["wait"], ["oops"], ["actually"], ["i", "mean"]]
_CORRECTING_CUES = {("no",), ("i", "mean")}
_SUBJECT_PRONOUNS = {"i", "we", "you", "he", "she", "it", "they"}
_REPAIR_PREPOSITIONS = {"in", "at", "on", "from", "near", "into", "by", "with"}
_APOLOGY_LEADS = {
    "so", "very", "really", "too", "am", "i'm", "i\u2019m", "was", "were", "is", "are", "feel", "felt",
}
_REPAIR_REACH = 4
_SENTENCE_ENDERS = {".", "?", "!"}
_TERMINATORS = _SENTENCE_ENDERS | {"\u2026"}
_CLAUSE_BREAKS = _TERMINATORS | {","}

_TOKEN_RE = re.compile(r"[\w'’\-]+", re.UNICODE)
_SPACES_RE = re.compile(r" {2,}")


@dataclass
class _Token:
    word: str
    trailing: str


def clean(text: str, language: str | None = None) -> str:
    """Light cleanup for one transcript. `language` is a code like "en" or "auto"."""
    matches = list(_TOKEN_RE.finditer(text))
    tokens: list[_Token] = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        tokens.append(_Token(word=m.group(0), trailing=text[m.end():end]))
    spoken = " ".join(t.word for t in tokens if t.word.lower() not in _FILLERS)
    if not is_english(spoken, language):
        return text.strip()
    leading = text[: matches[0].start()] if matches else text
    rebuilt = leading + "".join(
        t.word + t.trailing for t in _destutter(_drop_repairs(_drop_fillers(tokens)))
    )
    result = _SPACES_RE.sub(" ", rebuilt).strip()
    if result.endswith(","):
        result = result[:-1]
    return result.strip()


def is_english(text: str, language: str | None = None) -> bool:
    code = _language_code(text, language)
    return code is None or code == "en"


def _language_code(text: str, language: str | None) -> str | None:
    if language:
        if language.lower() == "auto":
            return _detect_language(text)
        return re.split(r"[-_]", language)[0].lower() or None
    return _detect_language(text)


# --- language detection heuristic (no stdlib detector exists) -----------------
# Small marker lists. Only used when the user chose automatic language.
_MARKERS = {
    "en": {"the", "is", "and", "i", "you", "we", "it", "to", "of", "a", "in", "that",
           "this", "are", "was", "for", "on", "with", "as", "be", "have", "will"},
    "de": {"ich", "wir", "und", "ist", "der", "die", "das", "nicht", "ein", "eine",
           "uhr", "treffen", "uns", "mit", "den", "von", "zu", "später", "heute",
           "vier", "sechs", "sieben"},
    "es": {"necesito", "comprar", "por", "favor", "gracias", "los", "las", "una",
           "tengo", "gatos", "perros", "hola", "buenos", "días", "cuatro",
           "siete", "quince", "leche"},
    "fr": {"les", "des", "une", "est", "je", "nous", "vous", "avec", "pour",
           "aujourd'hui", "merci", "chats", "chiens", "quatre", "sept", "cinq"},
    "pt": {"eu", "tenho", "gatos", "cachorros", "obrigado", "obrigada", "por",
           "favor", "também", "depois", "merja", "fazer", "quero", "comprar",
           "desses", "leite", "quatro", "seis", "sete"},
    "it": {"comprare", "latte", "pane", "uova", "per", "favore", "grazie", "sono"},
    "nl": {"ik", "wij", "de", "het", "een", "niet", "van", "met", "graag"},
}


def detect_language(text: str) -> str | None:
    """Detected language code, or None when undetectable (counts as English
    for cleanup; localized numbers may still resolve it by number words)."""
    return _detect_language(text)


def _detect_language(text: str) -> str | None:
    if not text.strip():
        return None
    # Scripts English dictation does not output: kana, hangul, han, cyrillic,
    # arabic, hebrew, devanagari, thai.
    non_latin = sum(
        1 for ch in text
        if "\u3040" <= ch <= "\u30ff" or "\uac00" <= ch <= "\ud7a3"
        or "\u4e00" <= ch <= "\u9fff" or "\u0400" <= ch <= "\u04ff"
        or "\u0600" <= ch <= "\u06ff" or "\u0590" <= ch <= "\u05ff"
        or "\u0900" <= ch <= "\u097f" or "\u0e00" <= ch <= "\u0e7f"
    )
    latin = sum(1 for ch in text if ch.isalpha() and ord(ch) < 0x250)
    if non_latin and non_latin >= max(1, latin // 2):
        return "other"
    words = {w.lower().strip(".,!?;:") for w in text.split()}
    scores = {code: len(words & markers) for code, markers in _MARKERS.items()}
    best = max(scores, key=lambda c: scores[c])
    if scores[best] == 0:
        return None
    return best


# --- filler removal ------------------------------------------------------------

def _drop_fillers(tokens: list[_Token]) -> list[_Token]:
    kept: list[_Token] = []
    capitalize_next = False
    to_skip = 0
    for index, token in enumerate(tokens):
        if to_skip > 0:
            to_skip -= 1
            continue
        removed = _filler_length(tokens, index, kept[-1].trailing if kept else None)
        if removed > 0:
            to_skip = removed - 1
            removed_trailing = tokens[index + to_skip].trailing
            if not kept:
                capitalize_next = True
                continue
            previous = kept[-1].trailing
            capitalize_next = any(c in previous for c in _SENTENCE_ENDERS)
            if any(c in removed_trailing for c in _TERMINATORS) and not any(
                c in previous for c in _TERMINATORS
            ):
                kept[-1].trailing = removed_trailing
            elif removed > 1 and "," in previous and "," in removed_trailing:
                kept[-1].trailing = previous.replace(",", "")
            continue
        if capitalize_next and token.word == token.word.lower():
            token = _Token(word=token.word[:1].upper() + token.word[1:], trailing=token.trailing)
        capitalize_next = False
        kept.append(token)
    return kept


def _filler_length(tokens: list[_Token], index: int, previous: str | None) -> int:
    word = tokens[index].word.lower()
    follows_number = index > 0 and tokens[index - 1].word.isdigit()
    if word in _FILLERS and not (word == "mm" and follows_number):
        return 1
    return 2 if _is_set_off_you_know(tokens, index, previous) else 0


def _is_set_off_you_know(tokens: list[_Token], index: int, previous: str | None) -> bool:
    if index + 1 >= len(tokens):
        return False
    if tokens[index].word.lower() != "you" or tokens[index + 1].word.lower() != "know":
        return False
    if tokens[index].trailing.strip():
        return False
    following = tokens[index + 1].trailing
    set_off_before = True if previous is None else any(c in previous for c in _CLAUSE_BREAKS)
    set_off_after = "?" not in following and (
        index + 2 == len(tokens) or any(c in following for c in _CLAUSE_BREAKS)
    )
    return set_off_before and set_off_after


# --- self-correction repair -----------------------------------------------------

def _drop_repairs(tokens: list[_Token]) -> list[_Token]:
    tokens = list(tokens)
    i = 1
    while i < len(tokens):
        window_start = max(0, i - _REPAIR_REACH)
        sentence_start = window_start
        for j in range(i - 1, window_start - 1, -1):
            if any(c in tokens[j].trailing for c in _TERMINATORS):
                sentence_start = j + 1
                break
        onset = _repair_onset(tokens, i)
        if onset is None:
            i += 1
            continue
        anchor = -1
        for j in range(i - 1, sentence_start - 1, -1):
            if tokens[j].word.lower() == tokens[onset].word.lower():
                anchor = j
                break
        if anchor < 0:
            i += 1
            continue
        anchor_stem = re.split(r"['’]", tokens[anchor].word.lower())[0]
        if _SUBJECT_PRONOUNS.__contains__(anchor_stem):
            nxt_same = (
                onset + 1 < len(tokens)
                and anchor + 1 < len(tokens)
                and tokens[anchor + 1].word.lower() == tokens[onset + 1].word.lower()
            )
            if not nxt_same:
                i += 1
                continue
        if not _closes_clause(tokens, onset, i - anchor + 1):
            i += 1
            continue
        tokens[anchor].trailing = tokens[onset].trailing
        del tokens[anchor + 1: onset + 1]
        i = anchor + 1
    return tokens


def _closes_clause(tokens: list[_Token], start: int, length: int) -> bool:
    if len(tokens) - start <= length:
        return True
    return any(
        any(c in t.trailing for c in _CLAUSE_BREAKS)
        for t in tokens[start: start + length]
    )


def _repair_onset(tokens: list[_Token], start: int) -> int | None:
    end = start
    cues: list[tuple[str, ...]] = []
    while True:
        cue = next(
            (c for c in _REPAIR_CUES
             if end + len(c) <= len(tokens)
             and all(tokens[end + k].word.lower() == c[k] for k in range(len(c)))),
            None,
        )
        if cue is None:
            break
        cues.append(tuple(cue))
        end += len(cue)
    if not cues or end >= len(tokens):
        return None
    if any(any(c in t.trailing for c in _TERMINATORS) for t in tokens[start:end]):
        return None
    if cues != [("sorry",)]:
        set_off = "," in tokens[start - 1].trailing and (
            len(cues) > 1 or "," in tokens[end - 1].trailing
        )
        apologized = len(cues) > 1 and ("sorry",) in cues
        return end if (set_off or apologized) and any(c in _CORRECTING_CUES for c in cues) else None
    restart = [t.word.lower() for t in tokens[end: end + 2]]
    if (
        restart
        and restart[0] in _REPAIR_PREPOSITIONS
        and restart != ["in", "advance"]
        and tokens[start - 1].word.lower() not in _APOLOGY_LEADS
    ):
        return end
    return None


# --- stutter removal ------------------------------------------------------------

def _destutter(tokens: list[_Token]) -> list[_Token]:
    tokens = list(tokens)
    i = 0
    while i < len(tokens):
        n = next((k for k in (3, 2, 1) if _repeats(tokens, i, k)), None)
        if n is None:
            i += 1
            continue
        tokens[i + n - 1].trailing = tokens[i + 2 * n - 1].trailing
        del tokens[i + n: i + 2 * n]
    return tokens


def _repeats(tokens: list[_Token], i: int, n: int) -> bool:
    if i + 2 * n > len(tokens):
        return False
    span = tokens[i: i + 2 * n]
    if not all(
        tokens[i + k].word.lower() == tokens[i + n + k].word.lower() for k in range(n)
    ):
        return False
    if not all(not t.trailing.strip() for t in span[:-1]):
        return False
    if any(_is_protected(t.word.lower(), single=(n == 1)) for t in span):
        return False
    if n == 2 and _is_emphasis(tokens, i):
        return False
    return True


def _is_emphasis(tokens: list[_Token], i: int) -> bool:
    def word(j: int) -> str:
        return tokens[j].word.lower() if 0 <= j < len(tokens) else ""

    return (word(i + 1) == "and" and word(i + 4) == word(i)) or (
        word(i) == "and" and word(i - 1) == word(i + 1)
    )


def _is_protected(word: str, single: bool) -> bool:
    return (
        any(ch.isdigit() for ch in word)
        or word in _NUMBER_WORDS
        or (single and word in _KEPT_DOUBLES)
    )
