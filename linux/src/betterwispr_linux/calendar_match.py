"""Calendar-invite naming for saved meetings, from an .ics file.

Upstream reads the Mac calendar through EventKit and names a meeting
after the event it overlaps. Linux has no portable calendar API, so
this module parses iCalendar (RFC 5545) files with the standard
library and applies the same idea: the event overlapping the
meeting's recording window supplies the title (when the meeting has
none), the attendee list, and the event id. Parsing is deliberately
small: VEVENT blocks, SUMMARY, UID, DTSTART/DTEND (date, floating,
or UTC), DURATION, and ATTENDEE common names. Recurrence expansion
is out of scope; a recurring event contributes its first occurrence.
"""

from __future__ import annotations

import datetime as _dt
import re

from .meetings import Meeting

NEAREST_WINDOW = 6 * 3600  # seconds; nearest-event fallback window


def _unfold(text: str) -> list[str]:
    lines = []
    for raw in re.split(r"\r\n|\r|\n", text):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw:
            lines.append(raw)
    return lines


def _parse_dt(value: str) -> float | None:
    value = value.strip()
    try:
        if len(value) == 8:  # YYYYMMDD (all-day)
            parsed = _dt.datetime.strptime(value, "%Y%m%d").replace(
                tzinfo=_dt.timezone.utc)
        elif value.endswith("Z"):
            parsed = _dt.datetime.strptime(value[:-1], "%Y%m%dT%H%M%S").replace(
                tzinfo=_dt.timezone.utc)
        else:
            parsed = _dt.datetime.strptime(value, "%Y%m%dT%H%M%S")
            parsed = parsed.replace(tzinfo=_dt.timezone.utc)
    except ValueError:
        return None
    return parsed.timestamp()


def _parse_duration(value: str) -> float | None:
    match = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value.strip())
    if not match:
        return None
    days, hours, minutes, seconds = (int(g) if g else 0 for g in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _unescape(text: str) -> str:
    return (text.replace("\\n", "\n").replace("\\, ", ",").replace("\\,", ",")
            .replace("\\;", ";").replace("\\\\", "\\"))


def parse_events(text: str) -> list[dict]:
    """Parses VEVENTs into dicts: uid, title, start, end, attendees."""
    events = []
    current: dict | None = None
    for line in _unfold(text):
        if line == "BEGIN:VEVENT":
            current = {"uid": "", "title": "", "start": None, "end": None,
                       "duration": None, "attendees": []}
            continue
        if line == "END:VEVENT":
            if current is not None and current["start"] is not None:
                if current["end"] is None:
                    span = current["duration"]
                    current["end"] = current["start"] + (span if span is not None else 0.0)
                events.append(current)
            current = None
            continue
        if current is None or ":" not in line:
            continue
        head, value = line.split(":", 1)
        name = head.split(";", 1)[0].upper()
        params = head[len(name):]
        if name == "SUMMARY":
            current["title"] = _unescape(value.strip())
        elif name == "UID":
            current["uid"] = value.strip()
        elif name == "DTSTART":
            current["start"] = _parse_dt(value)
        elif name == "DTEND":
            current["end"] = _parse_dt(value)
        elif name == "DURATION":
            current["duration"] = _parse_duration(value)
        elif name == "ATTENDEE":
            cn = re.search(r'(?i)CN="?([^";]+)"?', params)
            attendee = cn.group(1).strip() if cn else value.strip()
            attendee = re.sub(r"(?i)^mailto:", "", attendee)
            if attendee:
                current["attendees"].append(attendee)
    return events


def match_event(meeting: Meeting, events: list[dict]) -> dict | None:
    """The event overlapping the recording window (latest start wins),
    else the nearest event within NEAREST_WINDOW, else None."""
    start = meeting.created_at
    end = start + max(0.0, meeting.duration)
    overlapping = [
        e for e in events
        if e["start"] is not None and e["start"] < end and e["end"] > start
    ]
    if overlapping:
        return max(overlapping, key=lambda e: e["start"])
    best = None
    best_gap = None
    for event in events:
        if event["start"] is None:
            continue
        gap = 0.0 if start <= event["start"] <= end else min(
            abs(event["start"] - start), abs(event["start"] - end))
        if best_gap is None or gap < best_gap:
            best, best_gap = event, gap
    return best if best_gap is not None and best_gap <= NEAREST_WINDOW else None


def apply_event(meeting: Meeting, ics_text: str, *, overwrite_title: bool = False) -> dict | None:
    """Names `meeting` from the matching invite in `ics_text`.

    Sets the title only when the meeting has none (unless
    `overwrite_title`), plus attendees and event id. Returns the
    matched event, or None when nothing matches.
    """
    event = match_event(meeting, parse_events(ics_text))
    if event is None:
        return None
    if event["title"] and (overwrite_title or not meeting.title.strip()):
        meeting.title = event["title"]
    if event["attendees"]:
        meeting.attendees = list(event["attendees"])
    if event["uid"]:
        meeting.event_id = event["uid"]
    return event
