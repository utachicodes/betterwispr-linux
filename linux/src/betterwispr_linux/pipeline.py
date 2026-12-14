"""The dictation post-processing pipeline, in upstream's fixed order
(AppModel.swift, transcript preparation):

1. Light cleanup (TranscriptCleaner), unless cleanup is "none" (trim only).
2. Vocabulary entries written as a spoken command ("Coma" -> "comma").
3. Voice commands and spoken numbers as digits, for automatic or English
   language (matching the upstream condition). Localized (non-English) spoken
   numbers are not ported yet; see docs/linux-port.md.
4. Full vocabulary replacements last, so they restore names other steps
   may have lowercased.

Localized spoken numbers (Portuguese, Spanish, French, German, Italian,
Russian, Polish) are rewritten as digits right after voice commands when
digits are on, as upstream does. Between that and final vocabulary, an
English spoken email request ("write an email to Sam saying …") is laid
out as greeting, body and sign-off, as upstream does on its Light path.

The LLM "medium" cleanup step upstream is not in the Linux v1
pipeline. Raw and final text stay distinct in the result.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import cleaner, commands, email, localized_numbers, vocabulary


@dataclass(frozen=True)
class PreparedTranscript:
    raw: str
    text: str
    vocabulary_fixes: int = 0


def prepare(
    raw: str,
    language: str | None = None,
    entries: list[vocabulary.VocabularyEntry] | None = None,
    cleanup: str = "light",
    digits: bool = True,
    email_layout: bool = True,
) -> PreparedTranscript:
    entries = entries or []
    base = raw.strip() if cleanup == "none" else cleaner.clean(raw, language)
    heard, command_fixes = vocabulary.corrected_commands(entries, base)
    code = (language or "").lower()
    spoken = (
        commands.apply(heard, digits=digits)
        if (not code or code == "auto" or code.startswith("en"))
        else heard
    )
    if digits:
        spoken = localized_numbers.apply(spoken, language)
    if email_layout and cleaner.is_english(spoken, language):
        composed = email.compose(spoken)
        if composed is not None:
            spoken = composed
    text, fixes = vocabulary.corrected(entries, spoken)
    return PreparedTranscript(raw=raw, text=text, vocabulary_fixes=fixes + command_fixes)
