"""Post-hoc speaker numbering over a saved meeting.

Upstream diarization runs CoreML speaker models on-device
(`SpeakerDetection.swift`); the Linux build is standard-library only
and ships no voice models, so this module does the portable half:
given voice turns for a meeting's segments (from any diarizer the
user ran, supplied as JSON), it assigns speaker numbers with
upstream's rules — the microphone voice heard longest (or the one
matching `my_voice`) stays "Me", every other voice is numbered by
first appearance, and a voice keeps a number it already had on most
of its lines. It never invents turns: segments without turns keep
their current labels.

Turns JSON: a list of objects, each either
`{"segmentId": "<uuid>", "voice": "A", "start": 0.0, "end": 1.5}`
(start/end relative to the segment, optional) or the short form
`{"segmentId": "<uuid>", "voice": "A"}` for a whole-segment voice.
Alternatively `{"segment": 3, "voice": "A"}` uses the segment index.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict

from .meetings import Meeting


def parse_turns(text: str, meeting: Meeting) -> dict[str, list[tuple[str, float, float]]]:
    """Parses turns JSON into {segment id: [(voice, start, end), ...]}."""
    try:
        raw = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"turns file is not valid JSON: {exc}") from exc
    if not isinstance(raw, list):
        raise ValueError("turns file must be a JSON array")
    by_id = {s.id.upper(): s for s in meeting.segments}
    turns: dict[str, list[tuple[str, float, float]]] = defaultdict(list)
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValueError("each turn must be an object")
        voice = entry.get("voice") or entry.get("speaker")
        if not isinstance(voice, str) or not voice.strip():
            raise ValueError("each turn needs a non-empty voice")
        segment_id = entry.get("segmentId") or entry.get("id") or entry.get("segment_id")
        segment = None
        if isinstance(segment_id, str) and segment_id.upper() in by_id:
            segment = by_id[segment_id.upper()]
        elif isinstance(entry.get("segment"), int) and not isinstance(entry.get("segment"), bool):
            index = entry["segment"]
            if 0 <= index < len(meeting.segments):
                segment = meeting.segments[index]
        if segment is None:
            raise ValueError(f"turn references unknown segment {segment_id or entry.get('segment')!r}")
        start = entry.get("start", 0.0)
        end = entry.get("end", segment.duration)
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
            raise ValueError("turn start/end must be numbers")
        turns[segment.id.upper()].append((voice.strip(), float(start), float(end)))
    return dict(turns)


def _majority_voice(pieces: list[tuple[str, float, float]]) -> str:
    totals: dict[str, float] = defaultdict(float)
    for voice, start, end in pieces:
        totals[voice] += max(0.0, end - start)
    return max(totals.items(), key=lambda kv: (kv[1], ))[0] if totals else pieces[0][0]


def assign_voices(
    meeting: Meeting,
    turns: dict[str, list[tuple[str, float, float]]],
    *,
    my_voice: str | None = None,
) -> dict[str, int | None]:
    """Numbers the meeting's voices from `turns`; returns voice -> number
    (None for the voice that stays "Me"). Mutates the meeting."""
    # Voice heard longest on the microphone segments (after echo removal,
    # as upstream) is Me, unless my_voice names another heard voice.
    heard: dict[str, float] = defaultdict(float)
    segment_voice: dict[str, str] = {}
    for segment in meeting.transcript_segments:
        pieces = turns.get(segment.id.upper())
        if not pieces:
            continue
        voice = _majority_voice(pieces)
        segment_voice[segment.id.upper()] = voice
        if segment.speaker == "me":
            for v, start, end in pieces:
                if v == voice:
                    heard[v] += max(0.0, end - start)
    me = None
    if my_voice and my_voice in heard:
        me = my_voice
    elif heard:
        me = max(heard.items(), key=lambda kv: (kv[1], kv[0]))[0]

    # A voice keeps the number most of its lines already carry.
    existing: dict[str, Counter] = defaultdict(Counter)
    for segment in meeting.segments:
        voice = segment_voice.get(segment.id.upper())
        if voice and segment.participant is not None:
            existing[voice][segment.participant] += 1

    mapping: dict[str, int | None] = {}
    used_numbers = set(meeting.named_participants)
    next_number = meeting.next_participant

    def allocate() -> int:
        nonlocal next_number
        while next_number in used_numbers:
            next_number += 1
        used_numbers.add(next_number)
        number = next_number
        next_number += 1
        return number

    for segment in meeting.segments:
        voice = segment_voice.get(segment.id.upper())
        if voice is None:
            continue
        if voice == me:
            # The Me voice stays unnumbered on every track.
            segment.participant = None
            mapping[voice] = None
            continue
        if voice not in mapping:
            kept = existing[voice].most_common(1)
            if kept and kept[0][0] not in used_numbers:
                mapping[voice] = kept[0][0]
                used_numbers.add(kept[0][0])
            else:
                # Numbered by first appearance; allocate() skips
                # named/reserved numbers.
                mapping[voice] = allocate()
        segment.participant = mapping[voice]
    return mapping
