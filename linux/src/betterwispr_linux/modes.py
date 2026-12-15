"""Writing modes, ported from upstream `WritingMode.swift`.

A mode takes over for a spoken trigger word, a website, or an app.
Linux has no bundle identifiers or browser URL access in the daemon,
so the app tier matches the caller-supplied app id (desktop id) and
the website tier matches a caller-supplied URL; the trigger tier
works from the transcript alone, exactly as upstream.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import asdict, dataclass, field

from .styles import TONES

CLEANUP_LEVELS = ("none", "light", "medium")


@dataclass
class WritingMode:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    name: str = ""
    is_enabled: bool = True
    apps: list[str] = field(default_factory=list)
    websites: list[str] = field(default_factory=list)
    trigger_words: list[str] = field(default_factory=list)
    cleanup: str | None = None
    tone: str | None = None
    instructions: str = ""

    INSTRUCTION_LIMIT = 2000

    @classmethod
    def from_dict(cls, raw: dict) -> "WritingMode":
        """Tolerant decode: unknown levels/tones become None (inherit), like upstream."""
        cleanup = raw.get("cleanup")
        tone = raw.get("tone")
        return cls(
            id=str(raw.get("id") or uuid.uuid4().hex),
            name=str(raw.get("name") or ""),
            is_enabled=raw.get("isEnabled") is not False,
            apps=[str(x) for x in raw.get("apps") or []],
            websites=[str(x) for x in raw.get("websites") or []],
            trigger_words=[str(x) for x in raw.get("triggerWords") or []],
            cleanup=cleanup if cleanup in CLEANUP_LEVELS else None,
            tone=tone if tone in TONES else None,
            instructions=str(raw.get("instructions") or "")[: cls.INSTRUCTION_LIMIT],
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "isEnabled": self.is_enabled,
            "apps": list(self.apps),
            "websites": list(self.websites),
            "triggerWords": list(self.trigger_words),
            "cleanup": self.cleanup,
            "tone": self.tone,
            "instructions": self.instructions,
        }


def _address(text: str) -> tuple[str, str]:
    text = text.strip().lower()
    text = re.sub(r"^[a-z][a-z0-9+.\-]*://", "", text)
    text = re.sub(r"^(?:www|\*)\.", "", text)
    location = re.split(r"[?#]", text, maxsplit=1)[0]
    slash = location.find("/")
    host, path = (location, "") if slash < 0 else (location[:slash], location[slash:])
    host = host.split(":", 1)[0]
    path = path.strip("/*")
    return host, path


def website_matches(pattern: str, url: str) -> bool:
    """Host matches itself or a subdomain; path must match a segment prefix."""
    p_host, p_path = _address(pattern)
    u_host, u_path = _address(url)
    if not p_host or not (u_host == p_host or u_host.endswith("." + p_host)):
        return False
    return not p_path or u_path == p_path or u_path.startswith(p_path + "/")


def _stripping_leading(word: str, text: str) -> str | None:
    stripped = text.strip()
    match = re.match(re.escape(word), stripped, re.IGNORECASE)
    if not match:
        return None
    rest = stripped[match.end():]
    if rest and (rest[0].isalpha() or rest[0].isdigit()):
        return None
    rest = re.sub(r"^[,.!?;:\s]+", "", rest)
    if not rest:
        return ""
    return rest[0].upper() + rest[1:]


def _stripping_trailing(word: str, text: str) -> str | None:
    body = re.sub(r"[,.!?;]+$", "", text)
    match = re.search(re.escape(word) + r"$", body, re.IGNORECASE)
    if not match:
        return None
    start = match.start()
    if start > 0 and (body[start - 1].isalpha() or body[start - 1].isdigit()):
        return None
    rest = re.sub(r"[,;:\s]+$", "", body[:start])
    if text and text[-1] in ".!?" and rest and rest[-1] not in ".!?":
        rest += text[-1]
    return rest


def _stripping(word: str, text: str) -> str | None:
    trailing = _stripping_trailing(word, text)
    if trailing is not None:
        leading = _stripping_leading(word, trailing)
        return leading if leading is not None else trailing
    return _stripping_leading(word, text)


@dataclass(frozen=True)
class ModeMatch:
    mode: WritingMode
    transcript: str | None = None


def match_trigger(text: str, modes: list[WritingMode]) -> ModeMatch | None:
    """Longest trigger word first, then mode order, then word order."""
    candidates: list[tuple[int, WritingMode, str]] = []
    for mode in modes:
        if not mode.is_enabled:
            continue
        for word in mode.trigger_words:
            word = word.strip()
            if word:
                candidates.append((len(candidates), mode, word))
    candidates.sort(key=lambda c: (-len(c[2]), c[0]))
    for _, mode, word in candidates:
        rest = _stripping(word, text)
        if rest is not None:
            return ModeMatch(mode=mode, transcript=rest)
    return None


def match_modes(
    modes: list[WritingMode],
    transcript: str | None = None,
    url: str | None = None,
    app_id: str | None = None,
) -> ModeMatch | None:
    """First enabled mode by tier: trigger word, then website, then app."""
    enabled = [m for m in modes if m.is_enabled]
    if transcript is not None:
        hit = match_trigger(transcript, enabled)
        if hit:
            return hit
    if url is not None:
        for mode in enabled:
            if any(website_matches(p, url) for p in mode.websites):
                return ModeMatch(mode=mode)
    if app_id is not None:
        for mode in enabled:
            if app_id in mode.apps:
                return ModeMatch(mode=mode)
    return None


def needs_website(modes: list[WritingMode]) -> bool:
    return any(m.is_enabled and any(w.strip() for w in m.websites) for m in modes)


def resolve(mode: WritingMode | None, base_cleanup: str, base_tone: str) -> tuple[str, str, str]:
    """Effective (cleanup, tone, instructions) after applying a mode's overrides."""
    if mode is None:
        return base_cleanup, base_tone, ""
    return (
        mode.cleanup or base_cleanup,
        mode.tone or base_tone,
        mode.instructions or "",
    )
