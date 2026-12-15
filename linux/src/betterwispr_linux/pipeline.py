"""The dictation post-processing pipeline, in upstream's fixed order
(AppModel.swift, transcript preparation):

1. Chinese script conversion when configured.
2. Light cleanup (TranscriptCleaner), unless cleanup is "none" (trim only).
3. Writing-mode trigger matching on the lightly cleaned text; the mode
   may override cleanup and tone and strip its trigger word.
4. Vocabulary entries written as a spoken command ("Coma" -> "comma").
5. Voice commands and spoken numbers as digits, for automatic or English
   language (matching the upstream condition). Localized (non-English)
   spoken numbers are rewritten as digits right after, when digits are on.
6. Dictate-and-format shaping, spoken email layout, or Medium LLM polish
   (in that priority, upstream's branch order), then the writing tone.
7. Full vocabulary replacements last, so they restore names other steps
   may have lowercased.

The LLM polish step is opt-in through explicit settings (endpoint and
model); any failure keeps the Light text, and no other engine is ever
substituted. Raw and final text stay distinct in the result.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import chinese, cleaner, commands, email, formatter, localized_numbers, modes as modes_module, polisher, styles, vocabulary

# Dictate-and-format rules per app category, ported from upstream
# `DictationFormat.registry`. The `other` category has no format rules.
FORMAT_RULES: dict[str, str] = {
    "email": """- Write an email body: a greeting line, then the message in short paragraphs.
- Use a name in the greeting only when it was spoken; otherwise use a greeting like "Hi,".
- Add a sign-off only when one was spoken.""",
    "work": """- Write a work chat message, as in Slack or Teams: short and direct, with no greeting, sign-off or headings unless spoken.
- Put code, commands, file names, paths and identifiers in backticks.""",
    "personal": """- Write a personal chat message: relaxed and conversational, in short lines, with no greeting, sign-off or headings unless spoken.
- Keep informal wording and spoken abbreviations.""",
    "aiPrompts": """- Write a prompt for an AI assistant: literal and plain, in the speaker's words and order.
- Keep every request, constraint and detail as spoken. Add no requirements, greetings, headings or emphasis, and do not answer the prompt.""",
    "documents": """- Write document text: clear paragraphs, with bullet or numbered lists for listed items and steps.
- Use a heading only when one was dictated.""",
}
FORMAT_CATEGORIES = ("other", "email", "work", "personal", "aiPrompts", "documents")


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
    *,
    modes: list[modes_module.WritingMode] | None = None,
    app_id: str | None = None,
    url: str | None = None,
    tones: dict[str, str] | None = None,
    style_context: str = "other",
    chinese_script: str = "",
    format_category: str = "other",
    polish_transport=None,
) -> PreparedTranscript:
    entries = entries or []
    recognized = chinese.convert(raw, chinese_script or None, language) if chinese_script else raw
    lightly = cleaner.clean(recognized, language)

    match = modes_module.match_modes(modes or [], transcript=lightly, url=url, app_id=app_id)
    mode = match.mode if match else None
    base_tone = (tones or {}).get(style_context, "formal")
    effective_cleanup, tone, mode_instructions = modes_module.resolve(mode, cleanup, base_tone)

    base = recognized.strip() if effective_cleanup == "none" else lightly
    cleaned = base
    if match is not None and match.transcript is not None:
        # Upstream re-matches the trigger on the base text (which differs
        # from the lightly cleaned text when cleanup is "none").
        rematch = modes_module.match_modes([mode], transcript=base) if mode else None
        if rematch is not None and rematch.transcript is not None:
            cleaned = rematch.transcript

    heard, command_fixes = vocabulary.corrected_commands(entries, cleaned)
    code = (language or "").lower()
    spoken = (
        commands.apply(heard, digits=digits)
        if (not code or code == "auto" or code.startswith("en"))
        else heard
    )
    if digits:
        spoken = localized_numbers.apply(spoken, language)

    english = cleaner.is_english(spoken, language)
    format_rules = FORMAT_RULES.get(format_category)
    hints = [e.phrase for e in entries]
    if format_rules and english and polish_transport is not None:
        formatted = polisher.polish(
            spoken, polish_transport, vocabulary=hints,
            extra_instructions=mode_instructions, format_rules=format_rules,
        )
        if formatted is None and format_category == "email":
            composed = email.compose(spoken)
            if composed is not None:
                spoken = composed
            else:
                spoken = styles.apply(tone, spoken)
        else:
            spoken = styles.apply(tone, formatted or spoken)
    elif english and email_layout and (composed := email.compose(spoken)) is not None:
        spoken = composed
    elif english and effective_cleanup == "medium" and polish_transport is not None:
        polished = polisher.polish(
            spoken, polish_transport, vocabulary=hints,
            extra_instructions=mode_instructions,
        )
        spoken = styles.apply(tone, polished or spoken)
    elif english:
        spoken = styles.apply(tone, spoken)

    # Deterministic list layout for explicitly ordered dictations when no
    # polish pass already laid them out (single-line inputs only, matching
    # the upstream formatter's own guard).
    if "\n" not in spoken and formatter.has_explicit_order(spoken):
        spoken = formatter.layout_explicit_order(spoken)

    text, fixes = vocabulary.corrected(entries, spoken)
    return PreparedTranscript(raw=raw, text=text, vocabulary_fixes=fixes + command_fixes)



def prepare_with_settings(raw: str, settings, entries=None, cleanup: str | None = None, **kwargs) -> PreparedTranscript:
    """`prepare` wired from a Settings object (daemon and CLI paths)."""
    from . import config as _config

    return prepare(
        raw,
        language=settings.engine_language(),
        entries=entries,
        cleanup=cleanup or settings.cleanup,
        digits=settings.digits,
        email_layout=settings.email_layout,
        modes=_config.load_writing_modes(),
        tones={
            "personal": settings.style_personal,
            "work": settings.style_work,
            "email": settings.style_email,
            "other": settings.style_other,
        },
        chinese_script=settings.chinese_script,
        format_category=settings.format_category,
        polish_transport=polisher.transport_for(settings),
        **kwargs,
    )
