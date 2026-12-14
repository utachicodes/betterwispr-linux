"""Spoken punctuation, line breaks, symbols and "scratch that".
Ported from Sources/BetterWisprCore/Transcription/VoiceCommands.swift.
"""

from __future__ import annotations

import re

from . import numbers as _numbers

_EDGE_PUNCTUATION = '.,!?;:…"\u201c\u201d'
_SENTENCE_ENDS = {".", "!", "?", "\n"}
_NOUN_MARKERS = {"a", "an", "the", "this", "that", "oxford", "serial"}
_REQUESTS = {"add", "insert", "put"}
_APOLOGIES = {"sorry", "oops", "wait"}

# attachment kinds
_HANDLE, _NUMBER, _NOTHING = "handle", "number", "nothing"

_ALWAYS_PUNCTUATION: list[tuple[list[str], str]] = [
    (["exclamation", "mark"], "!"), (["exclamation", "point"], "!"),
    (["exclamatory", "mark"], "!"), (["question", "mark"], "?"),
    (["full", "stop"], "."), (["semicolon"], ";"), (["comma"], ","),
]
_REQUESTED_PUNCTUATION: list[tuple[list[str], str]] = [
    (["period"], "."), (["colon"], ":"), (["dash"], " \u2013"), (["hyphen"], "-"),
]
_SYMBOLS: list[tuple[list[str], str, str]] = [
    (["at", "the", "rate"], "@", _HANDLE), (["at", "sign"], "@", _HANDLE),
    (["at", "symbol"], "@", _HANDLE), (["@"], "@", _HANDLE),
    (["hash", "tag"], "#", _HANDLE), (["hashtag"], "#", _HANDLE),
    (["hash", "sign"], "#", _NOTHING), (["hash", "symbol"], "#", _NOTHING),
    (["hash"], "#", _NUMBER), (["percent", "sign"], "%", _NOTHING),
    (["percentage", "sign"], "%", _NOTHING), (["percent"], "%", _NOTHING),
    (["percentage"], "%", _NOTHING),
]
_FUNCTION_WORDS = {
    "of", "is", "was", "are", "we", "you", "they", "it", "for", "and", "to",
    "the", "a", "an", "per", "which", "that",
}
_TOP_LEVEL_DOMAINS = {"com", "org", "net", "io", "ai", "edu", "gov"}
_WORD_LIKE_DOMAINS = {"in", "me", "co", "app", "dev"}


def _normalized(word: str) -> str:
    return word.lower().strip(_EDGE_PUNCTUATION)


def _is_domain(key: str) -> bool:
    labels = key.split(".")
    return (
        len(labels) > 1
        and labels[-1] in (_TOP_LEVEL_DOMAINS | _WORD_LIKE_DOMAINS)
        and all(label and all(c.isalnum() or c == "-" for c in label) for label in labels)
    )


def _joining_domains(words: list[str]) -> list[str]:
    joined: list[str] = []
    i = 0
    while i < len(words):
        word = words[i]
        ending = words[i + 1] if i + 1 < len(words) else ""
        if (
            len(word) >= 2 and word[-1] == "."
            and (word[-2].isalpha() or word[-2].isdigit())
            and ending[:1].islower()
            and _normalized(ending) in _TOP_LEVEL_DOMAINS
        ):
            word += ending
            i += 1
            ending = words[i + 1] if i + 1 < len(words) else ""
        ends_clause = i + 2 == len(words) or (
            bool(ending) and not (ending[-1].isalpha() or ending[-1].isdigit())
        )
        if (
            word.lower() == "dot"
            and joined
            and (joined[-1][-1].isalpha() or joined[-1][-1].isdigit())
            and _normalized(joined[-1]) not in {"the", "a", "an"}
            and (
                _normalized(ending) in _TOP_LEVEL_DOMAINS
                or (_normalized(ending) in _WORD_LIKE_DOMAINS and ends_clause)
            )
        ):
            joined[-1] += "." + words[i + 1]
            i += 2
            continue
        remainder = word[4:]
        if (
            [_normalized(w) for w in joined[-2:]] == ["at", "the"]
            and word.lower().startswith("rate")
            and _is_domain(_normalized(remainder))
        ):
            joined += [word[:4], remainder]
        else:
            joined.append(word)
        i += 1
    return joined


def apply(text: str, digits: bool = True) -> str:
    """Applies spoken numbers (unless digits=False), punctuation, line breaks,
    "scratch that" and the @, # and % symbols."""
    source = _numbers.apply(text) if digits else text
    tokens = _joining_domains([t for t in re.split(r"[ \t]", source) if t != ""])
    spoken = [s for s in (_normalized(t) for t in tokens) if s]
    for words, symbol, _attach in _SYMBOLS:
        if words == spoken:
            return symbol
    for words, symbol in _REQUESTED_PUNCTUATION:
        if words == spoken:
            return symbol.strip()

    out = ""
    capitalize_next = False
    i = 0

    def key(j: int) -> str:
        return _normalized(tokens[j]) if 0 <= j < len(tokens) else ""

    def is_initial(j: int) -> bool:
        return len(key(j)) == 1 and tokens[j][:1].isalpha()

    def ends_set_off(j: int) -> bool:
        if j < 0:
            return True
        return (tokens[j][-1:] in (",", ".", "!", "?", ";", ":", "…")) or key(j) in _APOLOGIES

    def matches(words: list[str], at: int) -> bool:
        return all(key(at + k) == words[k] for k in range(len(words)))

    def trim_trailing(chars: str) -> None:
        nonlocal out
        while out and (out[-1] == " " or out[-1] in chars):
            out = out[:-1]

    def drop_apology() -> None:
        nonlocal out
        trim_trailing(",;:")
        words = out.split(" ")
        if not words:
            return
        last = words[-1]
        if last.lower().strip(_EDGE_PUNCTUATION) in _APOLOGIES:
            out = out[: len(out) - len(last)]

    def append(word: str) -> None:
        nonlocal out, capitalize_next
        if capitalize_next and word[:1].islower():
            word = word[:1].upper() + word[1:]
        capitalize_next = False
        if out and not out.endswith("\n"):
            out += " "
        out += word

    def punctuation(at: int) -> tuple[str, int] | None:
        requested = key(at - 1) in _REQUESTS or (
            key(at - 1) in _NOUN_MARKERS and key(at - 2) in _REQUESTS
        )
        if not requested and key(at - 1) in _NOUN_MARKERS:
            return None
        for words, symbol in _ALWAYS_PUNCTUATION:
            if matches(words, at):
                return (symbol, len(words))
        is_last = all(
            not t.strip(_EDGE_PUNCTUATION) for t in tokens[at + 1:]
        )
        for words, symbol in _REQUESTED_PUNCTUATION:
            if matches(words, at) and (requested or (is_last and words == ["period"])):
                return (symbol, len(words))
        return None

    while i < len(tokens):
        k = key(i)

        if k in _REQUESTS:
            target = i + 2 if key(i + 1) in _NOUN_MARKERS else i + 1
            if target < len(tokens) and punctuation(target) is not None:
                i = target
                continue

        hit = punctuation(i)
        if hit:
            symbol, length = hit
            trim_trailing(",;:" + ("" if symbol == "," else ".!?"))
            out += symbol
            capitalize_next = symbol in ".!?"
            i += length
            continue

        if k in ("new", "next") and key(i + 1) in ("line", "paragraph") and key(i - 1) not in _NOUN_MARKERS:
            trim_trailing("")
            out += "\n" if key(i + 1) == "line" else "\n\n"
            capitalize_next = True
            i += 2
            continue

        forced = k in ("scratch", "strike") and key(i + 1) == "that"
        set_off = (
            k in ("remove", "delete", "undo", "cancel")
            and key(i + 1) == "that"
            and ends_set_off(i - 1)
            and (i + 2 == len(tokens) or ends_set_off(i + 1))
        )
        if forced or set_off:
            drop_apology()
            trim_trailing(",;:.!?…")
            end = max((j for j, c in enumerate(out) if c in _SENTENCE_ENDS), default=-1)
            out = out[: end + 1] if end >= 0 else ""
            capitalize_next = True
            i += 2
            continue

        symbol_hit = next(
            ((w, s, a) for w, s, a in _SYMBOLS if matches(w, i)), None
        )
        if symbol_hit:
            words, symbol, attaches = symbol_hit
            name = i + len(words)
            if symbol == "@" and name < len(tokens) and _is_domain(key(name)):
                if out and (out[-1].isalpha() or out[-1].isdigit()):
                    out += "@" + tokens[name]
                else:
                    append("@" + tokens[name])
                i = name + 1
                continue
            handle = (
                attaches == _HANDLE
                and key(name) != ""
                and key(name) not in _FUNCTION_WORDS
            )
            number = (
                attaches == _NUMBER
                and key(name) != ""
                and all(c.isdigit() for c in key(name))
            )
            if handle or number:
                end = name + 1
                while (
                    end - 1 < len(tokens)
                    and len(tokens[end - 1]) == 1
                    and is_initial(end - 1)
                    and is_initial(end)
                ):
                    end += 1
                capitalize_next = False
                append(symbol + "".join(tokens[name:end]))
                i = end
                continue

        append(tokens[i])
        i += 1

    out = re.sub(r"[ \t]+([,.!?;:])", r"\1", out)
    out = re.sub(r"([,;:])[,;:]+", r"\1", out)
    out = re.sub(r"[ \t]*\n[ \t]*", "\n", out)
    return out.strip()


def is_spoken_command(phrase: str) -> bool:
    """Whether the phrase is wholly a spoken command, as "question mark" -> "?"."""
    phrase = phrase.strip()
    written = apply(phrase)
    return written != phrase and not any(c.isalpha() for c in written)
