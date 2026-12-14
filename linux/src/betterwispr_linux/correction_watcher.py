"""Pure pieces of upstream CorrectionWatcher: finding the inserted text
inside an edited field, comparable-text normalization, and the
poll-settling decision. Ported from
Sources/BetterWisprCore/Integrations/CorrectionWatcher.swift.

The Accessibility field polling itself is not ported (Linux has no
equivalent permission-free API). The daemon instead watches the
clipboard after delivery: when the user copies their edited version of
the dictation back within the watch window, the same anchor/settling
logic decides the edit. See daemon.DictationManager.
"""

from __future__ import annotations

import unicodedata


def comparable(text: str) -> str:
    """Evens out line endings, non-breaking and zero-width spaces and
    blank lines that fields expose differently from what was pasted."""
    text = (
        text.replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\u2028", "\n")
        .replace("\u2029", "\n")
        .replace("\u00a0", " ")
        .replace("\ufeff", "")
        .replace("\u200b", "")
    )
    lines = ["" if not line.strip() else line for line in text.split("\n")]
    return unicodedata.normalize("NFC", "\n".join(lines).strip())


def _unique_range(anchor: str, text: str) -> tuple[int, int] | None:
    first = text.find(anchor)
    if first < 0:
        return None
    if text.find(anchor, first + 1) >= 0:
        return None
    return first, first + len(anchor)


def edit(inserted: str, before: str, after: str) -> str | None:
    """Returns the inserted text as edited, found between the 16
    characters on each side of it; None unless each side appears
    exactly once (or is the field boundary)."""
    start = before.rfind(inserted)
    if start < 0:
        return None
    end = start + len(inserted)
    left = before[max(0, start - 16):start]
    right = before[end:end + 16]
    out_start, out_end = 0, len(after)
    if left:
        anchor = _unique_range(left, after)
        if anchor is None:
            return None
        out_start = anchor[1]
    if right:
        anchor = _unique_range(right, after)
        if anchor is None or anchor[0] < out_start:
            return None
        out_end = anchor[0]
    return after[out_start:out_end]


class SettledText:
    """Decides when polled text is final enough to learn from."""

    def __init__(self, value: str):
        self._last = value
        self._polls = 1

    def observe(self, value: str) -> str | None:
        """Returns text unchanged for two seconds, or the text that was
        present for at least half a second before it emptied."""
        if value == "":
            return self._last if self._polls >= 2 else None
        if value == self._last:
            self._polls += 1
        else:
            self._last = value
            self._polls = 1
        return value if self._polls == 5 else None
