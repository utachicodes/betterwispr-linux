"""Spoken numbers as digits in other languages. Ported from
Sources/BetterWisprCore/Transcription/LocalizedSpokenNumbers.swift.

Upstream learns each language's number words from the system spell-out
formatter (ICU), so it works for any locale. Python's standard library
has no spell-out formatter, so this port ships hand-built lexicons for
Portuguese, Spanish, French, German, Italian, Russian and Polish, and
the same Reading/apply logic as upstream. Unsupported languages are
left unchanged. Compound one-word numbers (German
"viertausendfünfhundertsiebenundsechzig", Italian
"quattromilacinquecentosessantasette") are segmented against the
lexicon and evaluated; upstream instead spells the parsed value back
and compares, which needs the system formatter. Separated French
forms ("soixante et onze") are merged into their hyphenated lexicon
words before reading; upstream converts that separated form to
"60 et 11" (verified against EmailDictation's sibling file on
2026-12-14), which this port deliberately does not reproduce.

Language choice mirrors upstream: the chosen language when set, else
detection. Detection here is the cleaner heuristic, falling back to
number-word overlap with the shipped lexicons when the heuristic is
undecided, which is how "PR número quatro cinco seis sete" (no chosen
language) still resolves to Portuguese.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

from . import cleaner
from .numbers import joins as _joins

UNIT, TENS, SMALL, HUNDREDS, MULTIPLIER, SCALE = (
    "unit", "tens", "small", "hundreds", "multiplier", "scale",
)
_INF = 1 << 62

_ANCHORS = {
    _k for _k in (
        "numero", "nummer", "numer", "nr", "nº", "n°",
        "номер", "pr", "issue", "ticket",
    )
}
_SEPARATORS = {
    "virgula": ",", "ponto": ".", "coma": ",", "punto": ".",
    "virgule": ",", "point": ".", "virgola": ",", "komma": ",", "punkt": ".",
}
_PERCENTS = [
    ["por", "cento"], ["porcento"], ["por", "ciento"], ["pour", "cent"],
    ["pourcent"], ["per", "cento"], ["prozent"], ["procent"], ["procento"],
]
_SKIPPED = {"en", "zh", "ja", "ko", "th", "yue", "my", "km", "lo"}


def _key(word: str) -> str:
    """Lowercased, soft hyphens and accents removed, so "Três", "tres"
    and the system's dashed spellings compare equal."""
    decomposed = unicodedata.normalize("NFD", word.lower().replace("\u00ad", ""))
    return "".join(ch for ch in decomposed if not unicodedata.category(ch).startswith("M"))


def _lexicon(units, small, tens, hundreds, multipliers, scales, connectors, compounds):
    words: dict[str, tuple[int, str]] = {}
    for group, kind in (
        (units, UNIT), (small, SMALL), (tens, TENS),
        (hundreds, HUNDREDS), (multipliers, MULTIPLIER), (scales, SCALE),
    ):
        for word, value in group:
            words.setdefault(_key(word), (value, kind))
    return {
        "words": words,
        "connectors": {_key(c) for c in connectors},
        "compounds": compounds,
    }


_LEXICONS: dict[str, dict] = {
    "pt": _lexicon(
        units=[("zero", 0), ("um", 1), ("uma", 1), ("dois", 2), ("duas", 2),
               ("três", 3), ("quatro", 4), ("cinco", 5), ("seis", 6),
               ("sete", 7), ("oito", 8), ("nove", 9)],
        small=[("dez", 10), ("onze", 11), ("doze", 12), ("treze", 13),
               ("quatorze", 14), ("catorze", 14), ("quinze", 15),
               ("dezesseis", 16), ("dezessete", 17), ("dezoito", 18),
               ("dezenove", 19)],
        tens=[("vinte", 20), ("trinta", 30), ("quarenta", 40), ("cinquenta", 50),
              ("sessenta", 60), ("setenta", 70), ("oitenta", 80), ("noventa", 90)],
        hundreds=[("cem", 100), ("cento", 100), ("duzentos", 200), ("duzentas", 200),
                  ("trezentos", 300), ("trezentas", 300), ("quatrocentos", 400),
                  ("quatrocentas", 400), ("quinhentos", 500), ("quinhentas", 500),
                  ("seiscentos", 600), ("seiscentas", 600), ("setecentos", 700),
                  ("setecentas", 700), ("oitocentos", 800), ("oitocentas", 800),
                  ("novecentos", 900), ("novecentas", 900)],
        multipliers=[],
        scales=[("mil", 1_000), ("milhão", 1_000_000), ("milhões", 1_000_000),
                ("bilhão", 1_000_000_000), ("bilhões", 1_000_000_000)],
        connectors=["e"], compounds=False,
    ),
    "es": _lexicon(
        units=[("cero", 0), ("uno", 1), ("una", 1), ("un", 1), ("dos", 2), ("tres", 3),
               ("cuatro", 4), ("cinco", 5), ("seis", 6), ("siete", 7),
               ("ocho", 8), ("nueve", 9)],
        small=[("diez", 10), ("once", 11), ("doce", 12), ("trece", 13),
               ("catorce", 14), ("quince", 15), ("dieciséis", 16),
               ("diecisiete", 17), ("dieciocho", 18), ("diecinueve", 19)],
        tens=[("veinte", 20), ("treinta", 30), ("cuarenta", 40), ("cincuenta", 50),
              ("sesenta", 60), ("setenta", 70), ("ochenta", 80), ("noventa", 90)],
        hundreds=[("cien", 100), ("ciento", 100), ("doscientos", 200),
                  ("doscientas", 200), ("trescientos", 300), ("trescientas", 300),
                  ("cuatrocientos", 400), ("cuatrocientas", 400), ("quinientos", 500),
                  ("quinientas", 500), ("seiscientos", 600), ("seiscientas", 600),
                  ("setecientos", 700), ("setecientas", 700), ("ochocientos", 800),
                  ("ochocientas", 800), ("novecientos", 900), ("novecientas", 900)],
        multipliers=[],
        scales=[("mil", 1_000), ("millón", 1_000_000), ("millones", 1_000_000),
                ("billón", 1_000_000_000), ("billones", 1_000_000_000)],
        connectors=["y"], compounds=False,
    ),
    "fr": _lexicon(
        units=[("zéro", 0), ("un", 1), ("deux", 2), ("trois", 3), ("quatre", 4),
               ("cinq", 5), ("six", 6), ("sept", 7), ("huit", 8), ("neuf", 9)],
        small=[("dix", 10), ("onze", 11), ("douze", 12), ("treize", 13),
               ("quatorze", 14), ("quinze", 15), ("seize", 16), ("dix-sept", 17),
               ("dix-huit", 18), ("dix-neuf", 19), ("soixante-sept", 67),
               ("soixante-huit", 68), ("soixante-neuf", 69),
               ("soixante-et-onze", 71), ("soixante-douze", 72),
               ("soixante-treize", 73), ("soixante-quatorze", 74),
               ("soixante-quinze", 75), ("soixante-seize", 76),
               ("soixante-dix-sept", 77),
               ("soixante-dix-huit", 78), ("soixante-dix-neuf", 79),
               ("quatre-vingt-un", 81), ("quatre-vingt-deux", 82),
               ("quatre-vingt-trois", 83), ("quatre-vingt-quatre", 84),
               ("quatre-vingt-cinq", 85), ("quatre-vingt-six", 86),
               ("quatre-vingt-sept", 87), ("quatre-vingt-huit", 88),
               ("quatre-vingt-neuf", 89), ("quatre-vingt-dix", 90),
               ("quatre-vingt-onze", 91),
               ("quatre-vingt-douze", 92), ("quatre-vingt-treize", 93),
               ("quatre-vingt-quatorze", 94), ("quatre-vingt-quinze", 95),
               ("quatre-vingt-seize", 96), ("quatre-vingt-dix-sept", 97),
               ("quatre-vingt-dix-huit", 98), ("quatre-vingt-dix-neuf", 99)],
        tens=[("vingt", 20), ("trente", 30), ("quarante", 40), ("cinquante", 50),
              ("soixante", 60), ("soixante-dix", 70), ("quatre-vingts", 80)],
        hundreds=[("cent", 100)],
        multipliers=[("cents", 100)],
        scales=[("mille", 1_000), ("million", 1_000_000), ("millions", 1_000_000),
                ("milliard", 1_000_000_000)],
        connectors=["et"], compounds=False,
    ),
    "de": _lexicon(
        units=[("null", 0), ("ein", 1), ("eine", 1), ("eins", 1), ("zwei", 2), ("drei", 3),
               ("vier", 4), ("fünf", 5), ("sechs", 6), ("sieben", 7),
               ("acht", 8), ("neun", 9)],
        small=[("zehn", 10), ("elf", 11), ("zwölf", 12), ("dreizehn", 13),
               ("vierzehn", 14), ("fünfzehn", 15), ("sechzehn", 16),
               ("siebzehn", 17), ("achtzehn", 18), ("neunzehn", 19)],
        tens=[("zwanzig", 20), ("dreißig", 30), ("vierzig", 40), ("fünfzig", 50),
              ("sechzig", 60), ("siebzig", 70), ("achtzig", 80), ("neunzig", 90)],
        hundreds=[],
        multipliers=[("hundert", 100)],
        scales=[("tausend", 1_000), ("million", 1_000_000), ("millionen", 1_000_000),
                ("milliarde", 1_000_000_000)],
        connectors=["und"], compounds=True,
    ),
    "it": _lexicon(
        units=[("zero", 0), ("uno", 1), ("un", 1), ("una", 1), ("due", 2),
               ("tre", 3), ("quattro", 4), ("cinque", 5), ("sei", 6),
               ("sette", 7), ("otto", 8), ("nove", 9)],
        small=[("dieci", 10), ("undici", 11), ("dodici", 12), ("tredici", 13),
               ("quattordici", 14), ("quindici", 15), ("sedici", 16),
               ("diciassette", 17), ("diciotto", 18), ("diciannove", 19),
               ("ventuno", 21), ("trentuno", 31), ("quarantuno", 41),
               ("cinquantuno", 51), ("sessantuno", 61), ("settantuno", 71),
               ("ottantuno", 81), ("novantuno", 91),
               ("ventotto", 28), ("trentotto", 38), ("quarantotto", 48),
               ("cinquantotto", 58), ("sessantotto", 68), ("settantotto", 78),
               ("ottantotto", 88), ("novantotto", 98)],
        tens=[("venti", 20), ("trenta", 30), ("quaranta", 40), ("cinquanta", 50),
              ("sessanta", 60), ("settanta", 70), ("ottanta", 80), ("novanta", 90)],
        hundreds=[("cento", 100)],
        multipliers=[],
        scales=[("mille", 1_000), ("mila", 1_000), ("milione", 1_000_000),
                ("milioni", 1_000_000)],
        connectors=[], compounds=True,
    ),
    "ru": _lexicon(
        units=[("ноль", 0), ("один", 1), ("одна", 1), ("одно", 1), ("два", 2),
               ("две", 2), ("три", 3), ("четыре", 4), ("пять", 5), ("шесть", 6),
               ("семь", 7), ("восемь", 8), ("девять", 9)],
        small=[("десять", 10), ("одиннадцать", 11), ("двенадцать", 12),
               ("тринадцать", 13), ("четырнадцать", 14), ("пятнадцать", 15),
               ("шестнадцать", 16), ("семнадцать", 17), ("восемнадцать", 18),
               ("девятнадцать", 19)],
        tens=[("двадцать", 20), ("тридцать", 30), ("сорок", 40), ("пятьдесят", 50),
              ("шестьдесят", 60), ("семьдесят", 70), ("восемьдесят", 80),
              ("девяносто", 90)],
        hundreds=[("сто", 100), ("двести", 200), ("триста", 300), ("четыреста", 400),
                  ("пятьсот", 500), ("шестьсот", 600), ("семьсот", 700),
                  ("восемьсот", 800), ("девятьсот", 900)],
        multipliers=[],
        scales=[("тысяча", 1_000), ("тысячи", 1_000), ("тысяч", 1_000),
                ("миллион", 1_000_000), ("миллиона", 1_000_000), ("миллионов", 1_000_000)],
        connectors=[], compounds=False,
    ),
    "pl": _lexicon(
        units=[("zero", 0), ("jeden", 1), ("jedna", 1), ("jedno", 1), ("dwa", 2),
               ("dwie", 2), ("trzy", 3), ("cztery", 4), ("pięć", 5), ("sześć", 6),
               ("siedem", 7), ("osiem", 8), ("dziewięć", 9)],
        small=[("dziesięć", 10), ("jedenaście", 11), ("dwanaście", 12),
               ("trzynaście", 13), ("czternaście", 14), ("piętnaście", 15),
               ("szesnaście", 16), ("siedemnaście", 17), ("osiemnaście", 18),
               ("dziewiętnaście", 19)],
        tens=[("dwadzieścia", 20), ("trzydzieści", 30), ("czterdzieści", 40),
              ("pięćdziesiąt", 50), ("sześćdziesiąt", 60), ("siedemdziesiąt", 70),
              ("osiemdziesiąt", 80), ("dziewięćdziesiąt", 90)],
        hundreds=[("sto", 100), ("dwieście", 200), ("trzysta", 300), ("czterysta", 400),
                  ("pięćset", 500), ("sześćset", 600), ("siedemset", 700),
                  ("osiemset", 800), ("dziewięćset", 900)],
        multipliers=[],
        scales=[("tysiąc", 1_000), ("tysiące", 1_000), ("tysięcy", 1_000),
                ("milion", 1_000_000), ("miliony", 1_000_000)],
        connectors=[], compounds=False,
    ),
}


@dataclass
class _Token:
    text: str
    leading: str
    core: str
    trailing: str
    key: str

    def __init__(self, text: str):
        def is_word_character(ch: str) -> bool:
            return ch.isalpha() or ch.isdigit() or ch == "-"

        end = len(text)
        while end > 0 and not is_word_character(text[end - 1]):
            end -= 1
        start = 0
        while start < end and not is_word_character(text[start]):
            start += 1
        self.text = text
        self.leading = text[:start]
        self.core = text[start:end]
        self.trailing = text[end:]
        self.key = _key(self.core)


@dataclass
class _Reading:
    total: int = 0
    group: int = 0
    limit: int = _INF
    scale: int = _INF
    scales: int = 0
    words: int = 0
    last: str | None = None

    @property
    def value(self) -> int:
        return self.total + self.group

    def copy(self) -> "_Reading":
        return _Reading(self.total, self.group, self.limit, self.scale,
                        self.scales, self.words, self.last)

    def read(self, word: tuple[int, str]) -> bool:
        value, kind = word
        if kind == SCALE:
            count = self.group if self.group > 0 else (1 if self.words == 0 else 0)
            if not (count > 0 and value < self.scale):
                return False
            self.total += count * value
            self.group = 0
            self.limit = _INF
            self.scale = value
            self.scales += 1
        elif kind == MULTIPLIER or (
            kind == HUNDREDS and value == 100 and self.last == UNIT
            and 1 <= self.group <= 9
        ):
            if not (self.last == UNIT and 1 <= self.group <= 9):
                return False
            self.group *= 100
            self.limit = 100
        elif kind == HUNDREDS:
            if self.limit != _INF:
                return False
            self.group += value
            self.limit = 100
        else:  # unit, tens, small
            if not (value < self.limit and (value > 0 or self.words == 0)):
                return False
            self.group += value
            self.limit = 10 if kind == TENS else 1
        self.last = kind
        self.words += 1
        return True


def _compound_value(core: str, lexicon: dict) -> int | None:
    if not lexicon["compounds"]:
        return None
    words: dict = lexicon["words"]
    connectors: set = lexicon["connectors"]
    key = _key(core)
    if len(key) < 6 or not core.isalpha():
        return None
    if not any(len(w) >= 3 and key.startswith(w) for w in words):
        return None
    if not any(len(w) >= 3 and key.endswith(w) for w in words):
        return None
    pieces_all = sorted(set(words) | connectors, key=len, reverse=True)

    def evaluate(pieces: list[str]) -> int | None:
        # German inverted pairs: "siebenundsechzig" is 60 + 7.
        seq: list[str] = []
        i = 0
        while i < len(pieces):
            if (
                i + 2 < len(pieces)
                and pieces[i] in words and words[pieces[i]][1] == UNIT
                and pieces[i + 1] in connectors
                and pieces[i + 2] in words and words[pieces[i + 2]][1] == TENS
            ):
                seq += [pieces[i + 2], pieces[i]]
                i += 3
            else:
                seq.append(pieces[i])
                i += 1
        reading = _Reading()
        for piece in seq:
            if piece in connectors:
                continue
            if not reading.read(words[piece]):
                return None
        return reading.value if reading.words else None

    def search(pos: int, acc: list[str], seen: set[int]) -> int | None:
        if pos == len(key):
            if acc and acc[0] in words and acc[-1] in words:
                return evaluate(acc)
            return None
        if pos in seen:
            return None
        seen = seen | {pos}
        for piece in pieces_all:
            if piece and key.startswith(piece, pos):
                result = search(pos + len(piece), [*acc, piece], seen)
                if result is not None:
                    return result
        return None

    return search(0, [], set())


def _language_code(text: str, language: str | None) -> str | None:
    if language:
        if language.lower() != "auto":
            return language.split("-")[0].split("_")[0].lower() or None
    detected = cleaner.detect_language(text)
    if detected and detected in _LEXICONS:
        return detected
    if detected:
        return detected
    # Fallback: number-word overlap decides when the heuristic cannot.
    # With an anchor present ("il numero sei"), one uniquely matching
    # number word is enough; without one, two are required, so an English
    # "once upon a time" (once = 11 in Spanish) never resolves to Spanish.
    keys = [_key(t.core) for t in (_Token(t) for t in text.split(" "))]
    scores = {
        code: sum(1 for k in keys if k in lexicon["words"])
        for code, lexicon in _LEXICONS.items()
    }
    best_score = max(scores.values(), default=0)
    leaders = [c for c, s in scores.items() if s == best_score]
    if len(leaders) != 1:
        return None
    if best_score >= 2:
        return leaders[0]
    if best_score == 1 and any(k in _ANCHORS for k in keys):
        return leaders[0]
    return None


def apply(text: str, language: str | None = None) -> str:
    code = _language_code(text, language)
    if code is None or code in _SKIPPED or code not in _LEXICONS:
        return text
    lexicon = _LEXICONS[code]
    words: dict = lexicon["words"]
    connectors: set = lexicon["connectors"]
    tokens = [_Token(t) for t in text.split(" ") if t != ""]

    def joined(j: int) -> bool:
        return 0 < j < len(tokens) and not tokens[j - 1].trailing and not tokens[j].leading

    def is_number_word(j: int) -> bool:
        return j < len(tokens) and tokens[j].key in words

    if code == "fr":
        # Speech models often write French numbers without hyphens:
        # "soixante et onze" (71) and "quatre vingt onze" (91) are single
        # lexicon words when hyphenated. Upstream, which learns only the
        # hyphenated forms, converts the separated "soixante et onze" to
        # "60 et 11"; merging the tokens avoids that corruption here.
        merged: list[_Token] = []
        idx = 0
        while idx < len(tokens):
            def joined_key(*candidate_keys: str) -> str | None:
                return next((c for c in candidate_keys if c in words), None)

            def merge(group: list[_Token], key: str) -> _Token:
                token = _Token(" ".join(t.text for t in group))
                token.leading = group[0].leading
                token.trailing = group[-1].trailing
                token.core = key
                token.key = key
                return token

            key3 = None
            if idx + 2 < len(tokens) and joined(idx + 1) and joined(idx + 2):
                if tokens[idx].key == "soixante" and tokens[idx + 1].key == "et":
                    key3 = joined_key(
                        f"soixante-et-{tokens[idx + 2].key}",
                        f"soixante-{tokens[idx + 2].key}",
                    )
                elif tokens[idx].key == "quatre" and tokens[idx + 1].key in ("vingt", "vingts"):
                    key3 = joined_key(f"quatre-{tokens[idx + 1].key}-{tokens[idx + 2].key}")
            if key3:
                merged.append(merge(tokens[idx:idx + 3], key3))
                idx += 3
                continue
            if (
                idx + 1 < len(tokens) and joined(idx + 1)
                and tokens[idx].key == "quatre" and tokens[idx + 1].key == "vingts"
            ):
                merged.append(merge(tokens[idx:idx + 2], "quatre-vingts"))
                idx += 2
                continue
            merged.append(tokens[idx])
            idx += 1
        tokens = merged

    def reading(at: int) -> tuple[_Reading, int]:
        result = _Reading()
        if at >= len(tokens):
            return result, at
        if not is_number_word(at):
            value = _compound_value(tokens[at].core, lexicon)
            if value is not None:
                result.group = value
                result.words = 1
                return result, at + 1
        end = at
        while end < len(tokens):
            j = end
            if result.words > 0:
                if not joined(j):
                    break
                if tokens[j].key in connectors:
                    j += 1
                    if not joined(j):
                        break
            word = words.get(tokens[j].key) if j < len(tokens) else None
            if word is None:
                break
            nxt = result.copy()
            if not nxt.read(word):
                break
            result = nxt
            end = j + 1
        return result, end

    out: list[str] = []
    i = 0
    while i < len(tokens):
        number, first_end = reading(i)
        end = first_end
        if end <= i:
            out.append(tokens[i].text)
            i += 1
            continue
        anchored = i > 0 and not tokens[i - 1].trailing and tokens[i - 1].key in _ANCHORS
        digits = str(number.value)
        values = [number.value]
        marked = False
        while joined(end):
            mark = _SEPARATORS.get(tokens[end].key)
            start = end + 1 if mark else end
            if mark is not None and not joined(start):
                break
            nxt, after = reading(start)
            if after <= start or (mark is None and nxt.value >= 100):
                break
            digits += (mark or "") + str(nxt.value)
            values.append(nxt.value)
            marked = marked or mark is not None
            end = after
        if not marked and len(values) > 1 and not _joins(values, anchored):
            out += [t.text for t in tokens[i:end]]
            i = end
            continue
        percent = None
        for words_phrase in _PERCENTS:
            if all(
                joined(end + k) and end + k < len(tokens)
                and tokens[end + k].key == words_phrase[k]
                for k in range(len(words_phrase))
            ):
                percent = words_phrase
                break
        last = end + (len(percent) if percent else 0)
        if end == first_end:
            if percent is None and end - i == 1 and (
                (number.value == 1 and not anchored) or number.last == SCALE
            ):
                out += [t.text for t in tokens[i:end]]
                i = end
                continue
            if number.last == SCALE and number.scales == 1 and number.scale >= 1_000_000:
                digits = f"{number.value // number.scale} {tokens[end - 1].core}"
        out.append(
            tokens[i].leading + digits + ("%" if percent else "")
            + tokens[last - 1].trailing
        )
        i = last
    return " ".join(out)
