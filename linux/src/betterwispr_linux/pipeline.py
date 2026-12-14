"""The dictation post-processing pipeline, in the macOS app's fixed order
(AppModel.swift, transcript preparation):

1. Light cleanup (TranscriptCleaner), unless cleanup is "none" (trim only).
2. Vocabulary entries written as a spoken command ("Coma" -> "comma").
3. Voice commands and spoken numbers as digits, for automatic or English
   language (matching the macOS condition). Localized (non-English) spoken
   numbers are not ported yet; see docs/linux-port.md.
4. Full vocabulary replacements last, so they restore names other steps
   may have lowercased.

The LLM "medium" cleanup step of the macOS app is not in the Linux v1
pipeline. Raw and final text stay distinct in the result.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import cleaner, commands, vocabulary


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
    text, fixes = vocabulary.corrected(entries, spoken)
    return PreparedTranscript(raw=raw, text=text, vocabulary_fixes=fixes + command_fixes)
