"""Read-only MCP server over stdin/stdout. Ported from
Sources/BetterWisprCore/Integrations/MCPServer.swift.

Answers newline-delimited JSON-RPC 2.0: initialize, ping, tools/list and
tools/call for list_meetings, get_meeting and search_meetings over the
saved meetings folder. Every tool call first checks the `mcp_server`
setting; while it is off, no meeting is loaded and the reply is the
off message. Replies are bounded: at most 50 entries per page for
list/search and stops before 30,000 characters (always at least one
entry), with the offset that continues in the reply.

Deviations from upstream, documented: the gate is the Linux
`mcp_server` setting instead of the workspace file; the off message
names the Linux command instead of a Settings pane; the server version
is this package's version instead of a bundle version; character
counts are Python code points instead of Swift grapheme clusters;
replies are ASCII-escaped JSON (always safely encodable to stdout);
date-time arguments accept fractional seconds and naive local times
that upstream's formatter rejects (lenient reader, never corrupting).
"""

from __future__ import annotations

import json
import math
import re
import sys
import time
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .config import load_settings
from .meetings import Meeting, MeetingStore, label_of, one_line

PROTOCOL_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
OFF_MESSAGE = (
    "Connected apps is off. Turn it on with: "
    "betterwispr-linux config set mcp_server=true, then try again."
)
PAGE_SIZE = 50
CHARACTER_LIMIT = 30_000
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


class _RPCError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ToolFailure(Exception):
    pass


def _reject_constant(value: str):
    raise ValueError(f"invalid JSON constant {value}")


def _depth_exceeds(line: str, limit: int = 200) -> bool:
    """Bracket depth ignoring strings. json's own recursion limit varies
    by Python version (some parse thousands of nest levels fine); the
    protocol answer for pathological nesting is always a parse error."""
    depth = 0
    in_string = False
    escaped = False
    for ch in line:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > limit:
                return True
        elif ch in "]}":
            depth -= 1
    return False


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return "".join(ch for ch in decomposed if not unicodedata.category(ch).startswith("M"))


def _round_half_away(value: float) -> int:
    # Swift's Double.rounded() is half away from zero; Python round() is not.
    return math.floor(value + 0.5) if value >= 0 else math.ceil(value - 0.5)


def _iso_local(unix_ts: float) -> str:
    dt = datetime.fromtimestamp(unix_ts).astimezone()
    text = dt.isoformat(timespec="seconds")
    return text[:-6] + "Z" if text.endswith("+00:00") else text


class _Arguments:
    def __init__(self, values: dict):
        self.values = values if isinstance(values, dict) else {}

    def string(self, key: str) -> str | None:
        value = self.values.get(key)
        if value is None:
            return None
        if not isinstance(value, str):
            raise ToolFailure(f"{key} must be a string.")
        return value

    def offset(self) -> int:
        value = self.values.get("offset")
        if value is None:
            return 0
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ToolFailure("offset must be a whole number, 0 or more.")
        return value

    def start_filter(self):
        earliest = self._bound("from", exclusive_end=False)
        end = self._bound("to", exclusive_end=True)
        return lambda start: (
            (earliest is None or start >= earliest)
            and (end is None or start < end)
        )

    def _bound(self, key: str, exclusive_end: bool) -> float | None:
        text = self.string(key)
        if text is None:
            return None
        parsed = _parse_datetime(text)
        if parsed is not None:
            return parsed + 1 if exclusive_end else parsed
        day = _parse_local_day(text)
        if day is None:
            raise ToolFailure(
                f"{key} must be a date like 2026-10-14 or a date-time "
                "like 2026-10-14T09:00:00Z."
            )
        if exclusive_end:
            tm = time.localtime(day)
            return time.mktime(
                (tm.tm_year, tm.tm_mon, tm.tm_mday + 1, 0, 0, 0, 0, 0, -1))
        return day


def _parse_datetime(text: str) -> float | None:
    candidate = text.strip()
    if len(candidate) <= 10:
        return None  # date-only goes through the local-day path
    try:
        parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return time.mktime(parsed.timetuple()) + parsed.microsecond / 1e6
    return parsed.timestamp()


def _parse_local_day(text: str) -> float | None:
    try:
        parsed = datetime.strptime(text.strip(), "%Y-%m-%d")
    except ValueError:
        return None
    return time.mktime((parsed.year, parsed.month, parsed.day, 0, 0, 0, 0, 0, -1))


def _page(entries: list[str], offset: int, at_most: int):
    start = min(offset, len(entries))
    end = start
    size = 0
    while end < len(entries) and end - start < at_most:
        if end > start and size + len(entries[end]) > CHARACTER_LIMIT:
            break
        size += len(entries[end]) + 1
        end += 1
    return entries[start:end], (end if end < len(entries) else None)


def _header(meeting: Meeting) -> str:
    seconds = max(0, _round_half_away(meeting.duration))
    speakers = [label_of(p, meeting.participant_names) for p in meeting.participants]
    lines = [
        f"id: {meeting.id}",
        f"title: {one_line(meeting.display_title)}",
        f"date: {_iso_local(meeting.created_at)}",
        f"duration: {seconds // 3600}:{(seconds // 60) % 60:02d}:{seconds % 60:02d}",
    ]
    attendees = meeting.attendees or []
    listed = [one_line(a) for a in attendees if a]
    if listed:
        lines.append("attendees: " + ", ".join(listed))
    if speakers:
        lines.append("speakers: " + ", ".join(speakers))
    return "\n".join(lines)


def _document(meeting: Meeting) -> list[str]:
    return (_header(meeting) + "\n\n" + meeting.markdown).split("\n")


def _offset_schema(description: str) -> dict:
    return {"type": "integer", "minimum": 0, "description": description}


def _tool_definitions() -> list[dict]:
    dates = {
        "from": {"type": "string", "description": "Earliest meeting start to include, as YYYY-MM-DD in local time or an ISO 8601 date-time."},
        "to": {"type": "string", "description": "Latest meeting start to include, as YYYY-MM-DD (the whole day counts) or an ISO 8601 date-time."},
    }
    tools = [
        {
            "name": "list_meetings",
            "title": "List meetings",
            "description": f"Lists saved meetings newest first with id, title, start date, duration, calendar attendees and speakers. Returns up to {PAGE_SIZE} at a time; the reply says which offset continues the list.",
            "inputSchema": {
                "type": "object",
                "properties": {**dates, "offset": _offset_schema("How many matching meetings to skip.")},
                "required": [],
            },
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
        },
        {
            "name": "get_meeting",
            "title": "Get meeting",
            "description": "Returns one meeting's summary, key points, decisions, action items, the user's own notes and the transcript with speaker names and timestamps. Long meetings come in parts; the reply says which offset continues it.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "The meeting id from list_meetings or search_meetings."},
                    "offset": _offset_schema("The line to start from, as given by a previous reply or a search match."),
                },
                "required": ["id"],
            },
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
        },
        {
            "name": "search_meetings",
            "title": "Search meetings",
            "description": f"Finds lines in saved meetings that contain the query, ignoring case and accents. Searches titles, attendees, summaries, action items, the user's notes and transcripts. Returns up to {PAGE_SIZE} matches at a time; the reply says which offset continues the list.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    **dates,
                    "query": {"type": "string", "description": "Text to find, matched as a whole phrase."},
                    "offset": _offset_schema("How many matches to skip."),
                },
                "required": ["query"],
            },
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
        },
    ]
    return tools


class MCPServer:
    def __init__(self, meetings: MeetingStore | None = None, enabled=None):
        """`enabled` is a zero-arg callable returning the gate setting;
        None means read it from settings on every call."""
        self.meetings = meetings or MeetingStore()
        self._enabled = enabled

    def serve_stdio(self) -> None:
        # Invalid UTF-8 bytes become replacement characters and a parse
        # error reply; one bad line never ends the session.
        for raw_line in sys.stdin.buffer:
            reply = self.reply(raw_line.decode("utf-8", errors="replace"))
            if reply is not None:
                sys.stdout.write(reply + "\n")
                sys.stdout.flush()

    def reply(self, line: str) -> str | None:
        if not line.strip():
            return None
        if _depth_exceeds(line):
            return self._encode(None, error=_RPCError(-32700, "Parse error"))
        try:
            message = json.loads(line, parse_constant=_reject_constant)
        except (ValueError, RecursionError):
            return self._encode(None, error=_RPCError(-32700, "Parse error"))
        if (
            not isinstance(message, dict)
            or message.get("jsonrpc") != "2.0"
            or not isinstance(message.get("method"), str)
        ):
            bad_id = message.get("id") if isinstance(message, dict) else None
            return self._encode(bad_id, error=_RPCError(-32600, "Invalid request"))
        if "id" not in message:
            return None  # notification
        method = message["method"]
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        request_id = message["id"]
        if method == "initialize":
            return self._encode(request_id, result=self._initialize(params))
        if method == "ping":
            return self._encode(request_id, result={})
        if method == "tools/list":
            return self._encode(request_id, result={"tools": _tool_definitions()})
        if method == "tools/call":
            try:
                return self._encode(request_id, result=self._call(params))
            except _RPCError as error:
                return self._encode(request_id, error=error)
        return self._encode(
            request_id, error=_RPCError(-32601, f"Method not found: {method}"))

    def _initialize(self, params: dict) -> dict:
        requested = params.get("protocolVersion")
        version = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {}},
            "serverInfo": {
                "name": "betterwispr",
                "title": "BetterWispr",
                "version": __version__,
            },
            "instructions": "Read-only access to the meeting notes saved by BetterWispr. Find a meeting with list_meetings or search_meetings, then read it with get_meeting.",
        }

    def _is_enabled(self) -> bool:
        if self._enabled is not None:
            return bool(self._enabled())
        try:
            return load_settings().mcp_server is True
        except Exception:
            return False

    def _call(self, params: dict) -> dict:
        name = params.get("name")
        if name not in ("list_meetings", "get_meeting", "search_meetings"):
            shown = name if isinstance(name, str) else "none"
            raise _RPCError(-32602, f"Unknown tool: {shown}")
        if not self._is_enabled():
            return {"content": [{"type": "text", "text": OFF_MESSAGE}], "isError": True}
        arguments = _Arguments(params.get("arguments") if isinstance(params.get("arguments"), dict) else {})
        try:
            text = self._run(name, arguments)
        except ToolFailure as failure:
            return {"content": [{"type": "text", "text": str(failure)}], "isError": True}
        return {"content": [{"type": "text", "text": text}], "isError": False}

    def _run(self, tool: str, arguments: _Arguments) -> str:
        meetings, unreadable = self.meetings.load()
        skipped = (
            []
            if not unreadable
            else [f"Skipped {len(unreadable)} meeting file{'s' if len(unreadable) != 1 else ''} BetterWispr could not read."]
        )
        if tool == "list_meetings":
            in_range = arguments.start_filter()
            offset = arguments.offset()
            matching = [m for m in meetings if in_range(m.created_at)]
            shown, nxt = _page([_header(m) for m in matching], offset, PAGE_SIZE)
            if not matching:
                heading = "No meetings found."
            elif not shown:
                heading = f"Offset {offset} is past the last of {len(matching)} meetings."
            else:
                heading = f"Meetings {offset + 1}-{offset + len(shown)} of {len(matching)}, newest first."
            more = (
                [f"More meetings remain. Call list_meetings again with offset {nxt} and the same from and to."]
                if nxt is not None else []
            )
            return "\n\n".join([heading, *shown, *more, *skipped])
        if tool == "get_meeting":
            text = arguments.string("id")
            if text is None or not _UUID_RE.match(text.strip()):
                raise ToolFailure("id must be a meeting id from list_meetings or search_meetings.")
            wanted = text.strip().upper()
            meeting = next((m for m in meetings if m.id.upper() == wanted), None)
            if meeting is None:
                raise ToolFailure(
                    f"No saved meeting has id {wanted}. Find ids with list_meetings or search_meetings.")
            offset = arguments.offset()
            lines = _document(meeting)
            if offset >= len(lines):
                raise ToolFailure(
                    f"offset {offset} is past the end of this meeting, which has {len(lines)} lines.")
            shown, nxt = _page(lines, offset, len(lines) + 1)
            resumed = [f"Meeting {wanted}, from line {offset}.", ""] if offset > 0 else []
            more = (
                ["", f"This meeting continues. Call get_meeting again with id {wanted} and offset {nxt}."]
                if nxt is not None else []
            )
            return "\n".join([*resumed, *shown, *more])
        # search_meetings
        query = arguments.string("query")
        if query is None or not query.strip():
            raise ToolFailure("query must be the text to find.")
        query = query.strip()
        in_range = arguments.start_filter()
        offset = arguments.offset()
        folded_query = _fold(query)
        matches: list[str] = []
        for meeting in meetings:
            if not in_range(meeting.created_at):
                continue
            source = (
                f"{one_line(meeting.display_title)}, {_iso_local(meeting.created_at)}, "
                f"id {meeting.id.upper()}"
            )
            for line_no, line in enumerate(_document(meeting)):
                if line.startswith("#"):
                    continue
                if folded_query in _fold(line):
                    matches.append(f"{source}, offset {line_no}\n{line}")
        shown, nxt = _page(matches, offset, PAGE_SIZE)
        if not matches:
            heading = f'No matches for "{query}".'
        elif not shown:
            heading = f"Offset {offset} is past the last of {len(matches)} matches."
        else:
            heading = (
                f'Matches {offset + 1}-{offset + len(shown)} of {len(matches)} for "{query}". '
                "Call get_meeting with a match's id and offset to read on from it."
            )
        more = (
            [f"More matches remain. Call search_meetings again with offset {nxt} and the same query, from and to."]
            if nxt is not None else []
        )
        return "\n\n".join([heading, *shown, *more, *skipped])

    @staticmethod
    def _encode(message_id, result=None, error: _RPCError | None = None) -> str:
        reply: dict = {"jsonrpc": "2.0", "id": message_id}
        if error is not None:
            reply["error"] = {"code": error.code, "message": error.message}
        else:
            reply["result"] = result
        return json.dumps(reply, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
