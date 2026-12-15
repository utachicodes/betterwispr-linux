"""Meeting value types, transcript echo removal, and the on-disk store.
Ported from Sources/BetterWisprCore/Domain/Meeting.swift and
Persistence/MeetingStore.swift.

Files are upstream-format compatible: `{"version": 1, "meeting": {...}}`
per `<UUID>.json`, dates as JSON numbers in seconds since the Swift
reference date (2001-01-01 UTC), nil optionals omitted. A meetings
folder written upstream can be read here unchanged, and files written
here read upstream (an `askThread` is carried opaquely and only
list-of-objects validated, so a malformed one may not round-trip).
The default directory differs (XDG data
`betterwispr-linux/Meetings` instead of the upstream app-support path);
`MeetingStore(directory=...)` can point anywhere.

Deviations: markdown dates follow a small set of locales (en/de/fr/es/
pt/it patterns with localized month names via the C locale database)
instead of the full ICU locale machinery upstream uses; `askThread`
is carried opaquely in the store and only appended to by the Ask
feature (`meeting_notes.py`), never rendered by MCP.
"""

from __future__ import annotations

import calendar as _calendar
import hashlib
import json
import locale as _locale
import math
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .config import data_dir

SWIFT_EPOCH = 978307200  # 2001-01-01T00:00:00Z, JSONEncoder's date origin


def _reject_constant(value: str):
    # Python's json accepts NaN/Infinity by default; Swift rejects them.
    raise ValueError(f"invalid JSON constant {value}")

MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def _swift_seconds(unix_ts: float) -> float:
    return unix_ts - SWIFT_EPOCH


def _clean_str(value, field_name: str) -> str:
    """Swift-Codable-strict string: must be str and UTF-8 encodable
    (lone surrogates, which Python's json accepts, are rejected)."""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{field_name} is not valid UTF-8 text") from exc
    return value


def _clean_num(value, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{field_name} must be finite")
    return number


def _clean_ts(value, field_name: str) -> float:
    """A Swift-epoch date number within datetime range (year 1..9999)."""
    unix = _clean_num(value, field_name) + SWIFT_EPOCH
    if not (-62135596800 <= unix <= 253402300799):
        raise ValueError(f"{field_name} is out of datetime range")
    return unix


def _unix_seconds(value) -> float:
    if isinstance(value, str):
        return _parse_iso(value)
    return _clean_ts(value, "date")


def _parse_iso(text: str) -> float:
    import datetime as _dt

    parsed = _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_dt.timezone.utc)
    return parsed.timestamp()


def _new_uuid() -> str:
    return str(uuid.uuid4()).upper()


def speaker_label(speaker: str) -> str:
    return "Me" if speaker == "me" else "Them"


@dataclass
class MeetingSegment:
    speaker: str  # "me" | "them"
    start: float
    duration: float
    text: str
    raw_text: str
    id: str = field(default_factory=_new_uuid)
    participant: int | None = None

    def label(self, names: dict[int, str] | None = None) -> str:
        if self.participant is None:
            return speaker_label(self.speaker)
        return label_of(self.participant, names)

    @staticmethod
    def label_of(participant: int | None, names: dict[int, str] | None = None) -> str:
        if participant is None:
            return "Them"
        name = (names or {}).get(participant, "").strip()
        return name if name else f"Speaker {participant}"

    @property
    def timestamp(self) -> str:
        seconds = max(0, int(self.start))
        return f"{seconds // 60:02d}:{seconds % 60:02d}"

    def to_dict(self) -> dict:
        data = {
            "id": self.id, "speaker": self.speaker, "start": self.start,
            "duration": self.duration, "text": self.text, "rawText": self.raw_text,
        }
        if self.participant is not None:
            data["participant"] = self.participant
        return data

    @classmethod
    def from_dict(cls, raw: dict) -> "MeetingSegment":
        if not isinstance(raw, dict):
            raise ValueError("segment is not an object")
        speaker = raw["speaker"]
        if speaker not in ("me", "them"):
            raise ValueError(f"bad speaker {speaker!r}")
        segment_id = _clean_str(raw["id"], "segment id")
        uuid.UUID(segment_id)  # validate
        participant = raw.get("participant")
        if participant is not None and (
            isinstance(participant, bool) or not isinstance(participant, int)
        ):
            raise ValueError("participant must be an integer")
        return cls(
            id=segment_id.upper(),
            speaker=speaker,
            start=_clean_num(raw["start"], "start"),
            duration=_clean_num(raw["duration"], "duration"),
            text=_clean_str(raw["text"], "text"),
            raw_text=_clean_str(raw["rawText"], "rawText"),
            participant=participant,
        )


def label_of(participant: int | None, names: dict[int, str] | None = None) -> str:
    return MeetingSegment.label_of(participant, names)


@dataclass
class ActionItem:
    text: str
    is_done: bool = False
    id: str = field(default_factory=_new_uuid)

    def to_dict(self) -> dict:
        return {"id": self.id, "text": self.text, "isDone": self.is_done}

    @classmethod
    def from_dict(cls, raw: dict) -> "ActionItem":
        if not isinstance(raw, dict):
            raise ValueError("action item is not an object")
        if not isinstance(raw["isDone"], bool):
            raise ValueError("isDone must be a boolean")
        return cls(id=_clean_str(raw["id"], "action item id").upper(),
                   text=_clean_str(raw["text"], "action item text"),
                   is_done=raw["isDone"])


def _require_list(raw: dict, key: str) -> list:
    values = raw[key]
    if not isinstance(values, list):
        raise ValueError(f"{key} must be an array")
    return values


@dataclass
class MeetingSummary:
    overview: str
    key_points: list[str] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    action_items: list[ActionItem] = field(default_factory=list)
    model_name: str | None = None
    source_fingerprint: str | None = None
    generated_at: float = 0.0  # unix seconds

    def to_dict(self) -> dict:
        data = {
            "overview": self.overview,
            "keyPoints": self.key_points,
            "decisions": self.decisions,
            "actionItems": [a.to_dict() for a in self.action_items],
            "generatedAt": _swift_seconds(self.generated_at),
        }
        if self.model_name is not None:
            data["modelName"] = self.model_name
        if self.source_fingerprint is not None:
            data["sourceFingerprint"] = self.source_fingerprint
        return data

    @classmethod
    def from_dict(cls, raw: dict) -> "MeetingSummary":
        if not isinstance(raw, dict):
            raise ValueError("summary is not an object")

        def str_list(key: str) -> list[str]:
            values = raw[key]
            if not isinstance(values, list):
                raise ValueError(f"{key} must be an array")
            return [_clean_str(v, key) for v in values]

        model_name = raw.get("modelName")
        if model_name is not None:
            model_name = _clean_str(model_name, "modelName")
        fingerprint = raw.get("sourceFingerprint")
        if fingerprint is not None:
            fingerprint = _clean_str(fingerprint, "sourceFingerprint")
        return cls(
            overview=_clean_str(raw["overview"], "overview"),
            key_points=str_list("keyPoints"),
            decisions=str_list("decisions"),
            action_items=[ActionItem.from_dict(a) for a in _require_list(raw, "actionItems")],
            model_name=model_name,
            source_fingerprint=fingerprint,
            generated_at=_clean_ts(raw["generatedAt"], "generatedAt"),
        )


def one_line(text: str) -> str:
    parts = [part for part in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if part != ""]
    return " ".join(parts)


def _lang_prefix(locale_name: str | None) -> str:
    raw = locale_name or os.environ.get("BETTERWISPR_LOCALE") or ""
    if not raw:
        try:
            raw = _locale.getlocale()[0] or ""
        except Exception:
            raw = ""
    return raw.replace("-", "_").split(".")[0].split("@")[0].lower()[:2] or "en"


def _localized_months(prefix: str) -> tuple[list[str], list[str]]:
    """Localized (month name, month abbreviation) lists via the C locale
    database when available; English otherwise. The process locale is
    restored afterwards, so callers are unaffected."""
    candidates = []
    for cand in (os.environ.get("BETTERWISPR_LOCALE"), prefix, f"{prefix}_US", f"{prefix}_GB"):
        if cand and cand not in candidates:
            candidates.append(cand)
    previous = None
    try:
        previous = _locale.setlocale(_locale.LC_TIME)
        for cand in candidates:
            try:
                _locale.setlocale(_locale.LC_TIME, cand)
                break
            except _locale.Error:
                continue
        names = [str(_calendar.month_name[i]) for i in range(1, 13)]
        abbrs = [str(_calendar.month_abbr[i]) for i in range(1, 13)]
        return names, abbrs
    except Exception:
        abbr = [m[:3] for m in MONTHS]
        return list(MONTHS), abbr
    finally:
        if previous is not None:
            try:
                _locale.setlocale(_locale.LC_TIME, previous)
            except _locale.Error:
                pass


def _format_long_date(unix_ts: float, locale_name: str | None = None) -> str:
    """Upstream `Date.formatted(date: .long, time: .shortened)` for the
    locales in `_LONG_PATTERNS`; other locales use the English pattern
    with localized month names when the C locale database has them."""
    tm = time.localtime(unix_ts)
    prefix = _lang_prefix(locale_name)
    names, _abbrs = _localized_months(prefix)
    month = names[tm.tm_mon - 1]
    hour12 = tm.tm_hour % 12 or 12
    ampm = "AM" if tm.tm_hour < 12 else "PM"
    if prefix == "de":
        return f"{tm.tm_mday}. {month} {tm.tm_year} um {tm.tm_hour}:{tm.tm_min:02d}"
    if prefix == "fr":
        return f"{tm.tm_mday} {month} {tm.tm_year} \u00e0 {tm.tm_hour}:{tm.tm_min:02d}"
    if prefix in ("es", "pt"):
        return f"{tm.tm_mday} de {month} de {tm.tm_year} a las {tm.tm_hour}:{tm.tm_min:02d}"
    if prefix == "it":
        return f"{tm.tm_mday} {month} {tm.tm_year} alle {tm.tm_hour}:{tm.tm_min:02d}"
    return (
        f"{month} {tm.tm_mday}, {tm.tm_year} "
        f"at {hour12}:{tm.tm_min:02d} {ampm}"
    )


def _format_abbreviated_date(unix_ts: float, locale_name: str | None = None) -> str:
    """Upstream `Date.formatted(date: .abbreviated, time: .shortened)`."""
    tm = time.localtime(unix_ts)
    prefix = _lang_prefix(locale_name)
    _names, abbrs = _localized_months(prefix)
    month = abbrs[tm.tm_mon - 1]
    if prefix == "en":
        hour12 = tm.tm_hour % 12 or 12
        ampm = "AM" if tm.tm_hour < 12 else "PM"
        return f"{month} {tm.tm_mday}, {tm.tm_year}, {hour12}:{tm.tm_min:02d} {ampm}"
    return f"{tm.tm_mday} {month} {tm.tm_year}, {tm.tm_hour}:{tm.tm_min:02d}"


@dataclass
class Meeting:
    model_name: str
    language: str
    id: str = field(default_factory=_new_uuid)
    title: str = ""
    created_at: float = 0.0  # unix seconds
    duration: float = 0.0
    notes: str = ""
    summary: MeetingSummary | None = None
    segments: list[MeetingSegment] = field(default_factory=list)
    participant_names: dict[int, str] | None = None
    attendees: list[str] | None = None
    event_id: str | None = None
    ask_thread: object = None  # carried opaquely, never rendered here

    @property
    def display_title(self) -> str:
        title = self.title.strip()
        return title if title else "New Meeting"

    def insert(self, segment: MeetingSegment) -> None:
        index = next(
            (i for i, s in enumerate(self.segments) if s.start > segment.start),
            len(self.segments),
        )
        self.segments.insert(index, segment)

    @property
    def participants(self) -> list[int]:
        return sorted({s.participant for s in self.segments if s.participant is not None})

    @property
    def named_participants(self) -> set[int]:
        return {
            n for n, name in (self.participant_names or {}).items()
            if name.strip()
        }

    @property
    def next_participant(self) -> int:
        used = set(self.participants) | self.named_participants
        number = 1
        while number in used:
            number += 1
        return number

    @staticmethod
    def _name_key(name: str) -> str:
        return name.strip().lower()

    @property
    def unused_attendees(self) -> list[str]:
        taken = {self._name_key(n) for n in (self.participant_names or {}).values()}
        result = []
        for attendee in self.attendees or []:
            key = self._name_key(attendee)
            if key and key not in taken:
                result.append(attendee)
                taken.add(key)
        return result

    @property
    def has_content(self) -> bool:
        return any(s.text for s in self.segments) or bool(self.notes.strip())

    def assign_segment(self, segment_id: str, participant: int | None) -> bool:
        """Moves a line to another voice, or back to plain Me/Them (None)."""
        for segment in self.segments:
            if segment.id.upper() == str(segment_id).upper():
                segment.participant = participant
                return True
        return False

    def number_speakers(self, speakers: dict[str, int]) -> None:
        wanted = {str(k).upper(): v for k, v in speakers.items()}
        for segment in self.segments:
            if segment.id.upper() in wanted:
                segment.participant = wanted[segment.id.upper()]

    def merge_participant(self, source: int, target: int) -> None:
        """Relabels every line of one voice as another, keeping the
        source's name when the target has none (upstream semantics)."""
        if source == target:
            return
        for segment in self.segments:
            if segment.participant == source:
                segment.participant = target
        if self.participant_names is None:
            return
        names = dict(self.participant_names)
        name = names.pop(source, None)
        if name is not None and not (names.get(target) or "").strip():
            names[target] = name
        self.participant_names = names

    def rename_participant(self, participant: int, name: str) -> None:
        """Names a voice; a blank name clears it (upstream UI writes
        names through `participantNames`, blank meaning unnamed)."""
        names = dict(self.participant_names or {})
        cleaned = name.strip()
        if cleaned:
            names[participant] = cleaned
        else:
            names.pop(participant, None)
        self.participant_names = names or None

    def split_segment(self, segment_id: str, after_words: int) -> MeetingSegment | None:
        """Splits a line after `after_words` words into two consecutive
        segments (same voice, proportional start/duration). Returns the
        new second segment, or None when the split point is invalid."""
        for index, segment in enumerate(self.segments):
            if segment.id.upper() != str(segment_id).upper():
                continue
            words = segment.text.split()
            if not (0 < after_words < len(words)) or not segment.text.strip():
                return None
            first_text = " ".join(words[:after_words])
            rest_text = " ".join(words[after_words:])
            share = len(first_text) / max(1, len(segment.text))
            first_duration = segment.duration * share
            second = MeetingSegment(
                speaker=segment.speaker,
                start=segment.start + first_duration,
                duration=max(0.0, segment.duration - first_duration),
                text=rest_text, raw_text=segment.raw_text,
                participant=segment.participant,
            )
            segment.text = first_text
            segment.duration = first_duration
            self.segments.insert(index + 1, second)
            return second
        return None

    @property
    def transcript_segments(self) -> list[MeetingSegment]:
        return removing_echoes(self.segments)

    @property
    def transcript(self) -> str:
        return "\n".join(
            f"[{s.timestamp}] {s.label(self.participant_names)}: {s.text}"
            for s in self.transcript_segments
        )

    @property
    def summary_source_fingerprint(self) -> str:
        transcript = self.transcript
        source = f"{len(transcript.encode())}:{transcript}{len(self.notes.encode())}:{self.notes}"
        return hashlib.sha256(source.encode()).hexdigest()

    @property
    def summary_needs_update(self) -> bool:
        return (
            self.summary is not None
            and self.summary.source_fingerprint != self.summary_source_fingerprint
        )

    @property
    def markdown(self) -> str:
        return self.render_markdown()

    def render_markdown(self, locale_name: str | None = None) -> str:
        blocks = [f"# {self.display_title}", _format_long_date(self.created_at, locale_name)]
        if self.summary is not None:
            summary = self.summary
            if summary.overview:
                blocks.append(f"## Summary\n\n{summary.overview}")
            if summary.key_points:
                blocks.append("## Key points\n\n" + "\n".join(f"- {p}" for p in summary.key_points))
            if summary.decisions:
                blocks.append("## Decisions\n\n" + "\n".join(f"- {d}" for d in summary.decisions))
            if summary.action_items:
                blocks.append(
                    "## Action items\n\n" + "\n".join(
                        f"- [{'x' if a.is_done else ' '}] {a.text}"
                        for a in summary.action_items)
                )
        notes = self.notes.strip()
        if notes:
            blocks.append(f"## My notes\n\n{notes}")
        if self.segments:
            blocks.append(f"## Transcript\n\n{self.transcript}")
        return "\n\n".join(blocks) + "\n"

    def to_dict(self) -> dict:
        data = {
            "id": self.id,
            "title": self.title,
            "createdAt": _swift_seconds(self.created_at),
            "duration": self.duration,
            "notes": self.notes,
            "segments": [s.to_dict() for s in self.segments],
            "modelName": self.model_name,
            "language": self.language,
        }
        if self.summary is not None:
            data["summary"] = self.summary.to_dict()
        if self.participant_names is not None:
            data["participantNames"] = {str(k): v for k, v in self.participant_names.items()}
        if self.attendees is not None:
            data["attendees"] = self.attendees
        if self.event_id is not None:
            data["eventID"] = self.event_id
        if self.ask_thread is not None:
            data["askThread"] = self.ask_thread
        return data

    @classmethod
    def from_dict(cls, raw: dict) -> "Meeting":
        if not isinstance(raw, dict):
            raise ValueError("meeting is not an object")
        meeting_id = _clean_str(raw["id"], "id")
        uuid.UUID(meeting_id)
        names = raw.get("participantNames")
        participant_names = None
        if names is not None:
            if not isinstance(names, dict):
                raise ValueError("participantNames must be an object")
            participant_names = {}
            for k, v in names.items():
                try:
                    number = int(k)
                except (TypeError, ValueError) as exc:
                    raise ValueError("participantNames keys must be integers") from exc
                participant_names[number] = _clean_str(v, "participant name")
        attendees = raw.get("attendees")
        if attendees is not None:
            if not isinstance(attendees, list):
                raise ValueError("attendees must be an array")
            attendees = [_clean_str(a, "attendee") for a in attendees]
        event_id = raw.get("eventID")
        if event_id is not None:
            event_id = _clean_str(event_id, "eventID")
        ask_thread = raw.get("askThread")
        if ask_thread is not None and (
            not isinstance(ask_thread, list)
            or not all(isinstance(item, dict) for item in ask_thread)
        ):
            raise ValueError("askThread must be an array of objects")
        return cls(
            id=meeting_id.upper(),
            title=_clean_str(raw["title"], "title"),
            created_at=_clean_ts(raw["createdAt"], "createdAt"),
            duration=_clean_num(raw["duration"], "duration"),
            notes=_clean_str(raw["notes"], "notes"),
            summary=(
                MeetingSummary.from_dict(raw["summary"])
                if raw.get("summary") is not None else None
            ),
            segments=[MeetingSegment.from_dict(s) for s in _require_list(raw, "segments")],
            model_name=_clean_str(raw["modelName"], "modelName"),
            language=_clean_str(raw["language"], "language"),
            participant_names=participant_names,
            attendees=attendees,
            event_id=event_id,
            ask_thread=ask_thread,
        )

    def __eq__(self, other) -> bool:
        return isinstance(other, Meeting) and self.to_dict() == other.to_dict()


# --- echo removal (MeetingTranscript) ------------------------------------------

_ECHO_RUN = 3
_ECHO_GAP = 2
_FRAGMENT_WORDS = 3
_OVERLAP_SLACK = 3.0


def _words_with_spans(text: str) -> list[tuple[str, int, int]]:
    words = []
    start = None
    for i, ch in enumerate(text):
        if ch.isalpha() or ch.isdigit():
            if start is None:
                start = i
        elif start is not None:
            words.append((text[start:i], start, i))
            start = None
    if start is not None:
        words.append((text[start:], start, len(text)))
    return words


def _sounds(word: str, other: str) -> bool:
    if word == other:
        return True
    allowed = max(len(word), len(other)) // 4
    if min(len(word), len(other)) < 4 or abs(len(word) - len(other)) > allowed:
        return False
    previous = list(range(len(other) + 1))
    for i in range(1, len(word) + 1):
        current = [i] + [0] * len(other)
        for j in range(1, len(other) + 1):
            current[j] = min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1] + (0 if word[i - 1] == other[j - 1] else 1),
            )
        previous = current
    return previous[len(other)] <= allowed


def _fill_gaps(echo: list[bool]) -> None:
    start = 0
    while start < len(echo):
        if echo[start]:
            start += 1
            continue
        end = next((k for k in range(start, len(echo)) if echo[k]), len(echo))
        if start > 0 and end < len(echo) and end - start <= _ECHO_GAP:
            for index in range(start, end):
                echo[index] = True
        start = end


def _echo_mask(mine: list[str], heard: list[str]) -> list[bool]:
    echo = [False] * len(mine)
    if not heard or not mine:
        return echo
    if len(mine) * len(heard) > 300_000:
        # Fast path for very long segments: exact-ish matching blocks
        # instead of the full DP. Runs at or above the echo-run length
        # are marked; the gap fill below behaves as upstream.
        import difflib

        matcher = difflib.SequenceMatcher(None, mine, heard, autojunk=False)
        for a, _b, size in matcher.get_matching_blocks():
            if size >= _ECHO_RUN:
                for index in range(a, a + size):
                    echo[index] = True
        _fill_gaps(echo)
        return echo
    # Candidate pairs only: _sounds requires min length >= 4 and lengths
    # within max//4 of each other, so bucket heard words by length.
    by_length: dict[int, list[int]] = {}
    exact: dict[str, list[int]] = {}
    for j, word in enumerate(heard):
        by_length.setdefault(len(word), []).append(j)
        exact.setdefault(word, []).append(j)
    matches: list[set[int]] = []
    for word in mine:
        # Equal words always match (upstream _sounds), any length.
        found: set[int] = set(exact.get(word, ()))
        if len(word) >= 4:
            lo = max(4, len(word) - len(word) // 4 - 1)
            hi = len(word) + len(word) // 3 + 2
            for length in range(lo, hi + 1):
                for j in by_length.get(length, ()):  # exact share the cap
                    if _sounds(word, heard[j]):
                        found.add(j)
        matches.append(found)
    common = [[0] * (len(heard) + 1) for _ in range(len(mine) + 1)]
    for i in range(len(mine) - 1, -1, -1):
        row = common[i]
        below = common[i + 1]
        mine_matches = matches[i]
        for j in range(len(heard) - 1, -1, -1):
            row[j] = below[j + 1] + 1 if j in mine_matches else max(below[j], row[j + 1])
    runs: list[list[tuple[int, int]]] = []
    i = j = 0
    while i < len(mine) and j < len(heard):
        if j in matches[i]:
            if runs and runs[-1]:
                last_mine, last_heard = runs[-1][-1]
                if i - last_mine in (1, 2) and j - last_heard in (1, 2):
                    runs[-1].append((i, j))
                else:
                    runs.append([(i, j)])
            else:
                runs.append([(i, j)])
            i += 1
            j += 1
        elif common[i + 1][j] >= common[i][j + 1]:
            i += 1
        else:
            j += 1
    for run in runs:
        if len(run) < _ECHO_RUN:
            continue
        first_mine, first_heard = run[0]
        while first_mine > 0 and first_heard > 0 and (first_heard - 1) in matches[first_mine - 1]:
            first_mine -= 1
            first_heard -= 1
        for index in range(first_mine, run[-1][0] + 1):
            echo[index] = True
    _fill_gaps(echo)
    return echo


def removing_echoes(segments: list[MeetingSegment]) -> list[MeetingSegment]:
    """Cuts runs of remote words the microphone picked up while they
    played; drops Me segments left as fragments."""
    them_words = [
        (other, [w.lower() for w, _, _ in _words_with_spans(other.text)])
        for other in segments if other.speaker == "them"
    ]
    result: list[MeetingSegment] = []
    for segment in segments:
        if segment.speaker != "me":
            result.append(segment)
            continue
        tokens = _words_with_spans(segment.text)
        heard = [
            word
            for other, words in them_words
            if other.start < segment.start + segment.duration + _OVERLAP_SLACK
            and other.start + other.duration > segment.start - _OVERLAP_SLACK
            for word in words
        ]
        echo = _echo_mask([w.lower() for w, _, _ in tokens], heard)
        if not any(echo):
            result.append(segment)
            continue
        if echo.count(False) < _FRAGMENT_WORDS:
            continue
        text = ""
        position = 0
        for index, is_echo in enumerate(echo):
            if is_echo:
                text += segment.text[position:tokens[index][1]]
                position = tokens[index + 1][1] if index + 1 < len(tokens) else len(segment.text)
        text += segment.text[position:]
        trimmed = MeetingSegment(
            id=segment.id, speaker=segment.speaker, start=segment.start,
            duration=segment.duration, raw_text=segment.raw_text,
            participant=segment.participant,
            text=" ".join(text.split()),
        )
        result.append(trimmed)
    return result


# --- store ---------------------------------------------------------------------

class MeetingStore:
    """One JSON file per meeting in a folder (0700 dir, 0600 files).
    Unreadable or wrong-version files are reported and left untouched."""

    def __init__(self, directory: Path | None = None):
        self.directory = directory or (data_dir() / "Meetings")

    def url_for(self, meeting_id: str) -> Path:
        return self.directory / f"{meeting_id.upper()}.json"

    def load(self) -> tuple[list[Meeting], list[Path]]:
        try:
            entries = sorted(self.directory.iterdir(), key=lambda p: p.name)
        except OSError:
            return [], []
        meetings: list[Meeting] = []
        unreadable: list[Path] = []
        for entry in entries:
            if entry.suffix != ".json":
                continue
            try:
                wrapper = json.loads(
                    entry.read_text(encoding="utf-8"),
                    parse_constant=_reject_constant,
                )
                if not isinstance(wrapper, dict):
                    raise ValueError("wrapper is not an object")
                version = wrapper.get("version")
                meeting_raw = wrapper.get("meeting")
                if type(version) is not int or version != 1 or meeting_raw is None:
                    raise ValueError("unsupported version")
                meetings.append(Meeting.from_dict(meeting_raw))
            except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
                unreadable.append(entry)
        meetings.sort(key=lambda m: m.created_at, reverse=True)
        return meetings, unreadable

    def save(self, meeting: Meeting) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.directory, 0o700)
        except OSError:
            pass
        url = self.url_for(meeting.id)
        payload = json.dumps(
            {"version": 1, "meeting": meeting.to_dict()},
            indent=2, sort_keys=True, ensure_ascii=False,
        ) + "\n"
        tmp = url.with_name(url.name + f".tmp{os.getpid()}")
        tmp.write_text(payload, encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(url)
        return url

    def get(self, meeting_id: str) -> Meeting | None:
        """Loads one meeting by id, or None when absent/unreadable."""
        url = self.url_for(meeting_id)
        try:
            wrapper = json.loads(
                url.read_text(encoding="utf-8"), parse_constant=_reject_constant)
            if not isinstance(wrapper, dict) or wrapper.get("version") != 1:
                return None
            return Meeting.from_dict(wrapper["meeting"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            return None

    # `save` is the update path: it rewrites the meeting's own file atomically.
    update = save

    def delete(self, meeting_id: str) -> None:
        self.url_for(meeting_id).unlink(missing_ok=True)
