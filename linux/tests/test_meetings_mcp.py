"""Ported expectations from MCPServerTests.swift, MeetingTests.swift
(store round-trip, echo removal, fingerprint) adapted to the Linux
settings gate (`mcp_server` in settings.json)."""

import json
import os
import re
import sys
import tempfile
import time
import unittest
import uuid as _uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from betterwispr_linux import mcp
from betterwispr_linux.config import Settings, save_settings, settings_path
from betterwispr_linux.meetings import (
    ActionItem,
    Meeting,
    MeetingSegment,
    MeetingStore,
    MeetingSummary,
)


def seg(speaker, start, text, duration=2, participant=None):
    return MeetingSegment(
        speaker=speaker, start=start, duration=duration, text=text,
        raw_text=text, participant=participant)


def meeting_at(title, iso, duration=60, notes="", segments=None):
    created = datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    return Meeting(
        model_name="test", language="en", title=title, created_at=created,
        duration=duration, notes=notes, segments=segments or [])


class Workspace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old = os.environ.get("BETTERWISPR_LINUX_HOME")
        os.environ["BETTERWISPR_LINUX_HOME"] = str(self.root)
        self.store = MeetingStore(self.root / "Meetings")
        self.server = mcp.MCPServer(meetings=self.store)

    def tearDown(self):
        if self.old is None:
            os.environ.pop("BETTERWISPR_LINUX_HOME", None)
        else:
            os.environ["BETTERWISPR_LINUX_HOME"] = self.old
        self.tmp.cleanup()

    def connected(self, on):
        save_settings(Settings(mcp_server=on))

    def send(self, line):
        reply = self.server.reply(line)
        self.assertIsNotNone(reply)
        self.assertNotIn("\n", reply)
        return json.loads(reply)

    def call(self, tool, arguments=None):
        request = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                   "params": {"name": tool, "arguments": arguments or {}}}
        reply = self.send(json.dumps(request))
        result = reply["result"]
        return result["content"][0]["text"], result["isError"]


class ProtocolTests(Workspace):
    def test_initialize_negotiates_and_echoes_id(self):
        reply = self.send('{"jsonrpc":"2.0","id":"a1","method":"initialize","params":{"protocolVersion":"2025-06-18"}}')
        self.assertEqual(reply["id"], "a1")
        result = reply["result"]
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.assertEqual(sorted(result["capabilities"].keys()), ["tools"])
        self.assertEqual(result["serverInfo"]["name"], "betterwispr")
        future = self.send('{"jsonrpc":"2.0","id":2,"method":"initialize","params":{"protocolVersion":"2099-01-01"}}')["result"]
        self.assertEqual(future["protocolVersion"], "2025-11-25")

    def test_notifications_and_blank_get_no_reply_ping_answers(self):
        self.assertIsNone(self.server.reply('{"jsonrpc":"2.0","method":"notifications/initialized"}'))
        self.assertIsNone(self.server.reply("   "))
        ping = self.send('{"jsonrpc":"2.0","id":5,"method":"ping"}')
        self.assertEqual(ping["id"], 5)
        self.assertEqual(ping["result"], {})

    def test_tools_list(self):
        result = self.send('{"jsonrpc":"2.0","id":1,"method":"tools/list"}')["result"]
        by_name = {t["name"]: t for t in result["tools"]}
        self.assertEqual(sorted(by_name), ["get_meeting", "list_meetings", "search_meetings"])
        for tool in by_name.values():
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            self.assertEqual(tool["inputSchema"]["type"], "object")
        self.assertEqual(by_name["get_meeting"]["inputSchema"]["required"], ["id"])
        self.assertEqual(by_name["search_meetings"]["inputSchema"]["required"], ["query"])

    def test_protocol_error_codes(self):
        def code(line):
            return self.send(line).get("error", {}).get("code")

        malformed = self.send('{"jsonrpc":"2.0","id":1,"method":"')
        self.assertIsNone(malformed["id"])
        self.assertEqual(malformed["error"]["code"], -32700)
        self.assertEqual(code("[1,2]"), -32600)
        self.assertEqual(code('{"id":4,"method":"ping"}'), -32600)
        unknown = self.send('{"jsonrpc":"2.0","id":3,"method":"resources/list"}')
        self.assertEqual(unknown["id"], 3)
        self.assertEqual(unknown["error"]["code"], -32601)
        self.assertEqual(
            code('{"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"delete_meeting"}}'),
            -32602)


class GateTests(Workspace):
    def test_every_tool_refuses_until_enabled(self):
        secret = meeting_at("Acquisition talks", "2026-10-14T09:00:00Z", notes="Offer is 40 million")
        self.store.save(secret)
        calls = [("list_meetings", {}), ("get_meeting", {"id": secret.id}),
                 ("search_meetings", {"query": "offer"})]

        def expect_refused():
            for tool, args in calls:
                text, is_error = self.call(tool, args)
                self.assertTrue(is_error, tool)
                self.assertEqual(text, mcp.OFF_MESSAGE)
                self.assertNotIn("Acquisition", text)

        expect_refused()
        self.connected(False)
        expect_refused()
        settings_path().parent.mkdir(parents=True, exist_ok=True)
        settings_path().write_text("{", encoding="utf-8")
        expect_refused()
        self.connected(True)
        for tool, args in calls:
            text, is_error = self.call(tool, args)
            self.assertFalse(is_error, tool)
            self.assertIn("Acquisition talks", text)

    def test_legacy_settings_without_mcp_server_keep_it_off(self):
        path = settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"language":"auto","save_history":true}', encoding="utf-8")
        from betterwispr_linux.config import load_settings

        self.assertFalse(load_settings().mcp_server)


class ToolTests(Workspace):
    def setUp(self):
        super().setUp()
        self.connected(True)

    def test_list_newest_first_attendees_speakers_duration(self):
        standup = meeting_at("Standup", "2026-10-14T09:00:00Z", duration=1930, segments=[
            seg("them", 4, "Shipped it", participant=1),
            seg("them", 9, "Same", participant=2),
        ])
        standup.attendees = ["Debra Lee", "sam@example.com"]
        standup.participant_names = {1: "Debra"}
        self.store.save(standup)
        self.store.save(meeting_at("Kickoff", "2026-10-01T09:00:00Z"))
        text, err = self.call("list_meetings")
        self.assertFalse(err)
        self.assertTrue(text.startswith("Meetings 1-2 of 2, newest first."))
        self.assertLess(text.index("Standup"), text.index("Kickoff"))
        self.assertIn(f"id: {standup.id}", text)
        self.assertIn("duration: 0:32:10", text)
        self.assertIn("attendees: Debra Lee, sam@example.com", text)
        self.assertIn("speakers: Debra, Speaker 2", text)
        self.assertNotIn("More meetings remain", text)

    def test_date_filters(self):
        late = time.mktime((2026, 10, 14, 23, 30, 0, 0, 0, -1))
        self.store.save(meeting_at("Late call", "2026-10-14T09:00:00Z"))
        # Re-save with the local late-night creation time.
        late_meeting = meeting_at("Late call", "2026-10-14T09:00:00Z")
        late_meeting.created_at = late
        self.store.save(late_meeting)
        self.store.save(meeting_at("Kickoff", "2026-10-01T09:00:00Z"))
        text, _ = self.call("list_meetings", {"from": "2026-10-10", "to": "2026-10-14"})
        self.assertIn("Late call", text)
        self.assertNotIn("Kickoff", text)
        text, _ = self.call("list_meetings", {"to": "2026-10-13"})
        self.assertNotIn("Late call", text)
        text, _ = self.call("list_meetings", {"to": "2026-10-01T09:00:00Z"})
        self.assertIn("Kickoff", text)
        text, err = self.call("list_meetings", {"from": "last week"})
        self.assertTrue(err)
        self.assertTrue(text.startswith("from must be a date"))

    def test_list_paging(self):
        for day in range(51):
            m = Meeting(model_name="test", language="en", title=f"Sync {day}",
                        created_at=1_790_000_000 + day * 86400)
            self.store.save(m)
        first, _ = self.call("list_meetings")
        self.assertTrue(first.startswith("Meetings 1-50 of 51"))
        self.assertEqual(_continuation(first), 50)
        self.assertNotIn("title: Sync 0\n", first)
        last, _ = self.call("list_meetings", {"offset": 50})
        self.assertTrue(last.startswith("Meetings 51-51 of 51"))
        self.assertIn("title: Sync 0\n", last)
        self.assertIsNone(_continuation(last))
        _, err = self.call("list_meetings", {"offset": -1})
        self.assertTrue(err)
        _, err = self.call("list_meetings", {"offset": True})
        self.assertTrue(err)

    def test_get_meeting_content(self):
        review = meeting_at("Budget review", "2026-10-14T09:00:00Z", notes="Bring the deck", segments=[
            seg("me", 12, "Hello there"), seg("them", 75, "The budget is final", participant=1)])
        review.participant_names = {1: "Debra"}
        review.summary = MeetingSummary(
            overview="Budget approved.", key_points=["Costs fell"],
            decisions=["Ship in May"],
            action_items=[ActionItem(text="Send recap", is_done=True),
                          ActionItem(text="Book room")])
        self.store.save(review)
        text, err = self.call("get_meeting", {"id": review.id.lower()})
        self.assertFalse(err)
        for expected in ["title: Budget review", "Budget approved.", "- Costs fell",
                         "- Ship in May", "- [x] Send recap", "- [ ] Book room",
                         "Bring the deck", "[00:12] Me: Hello there",
                         "[01:15] Debra: The budget is final"]:
            self.assertIn(expected, text)
        self.assertIsNone(_continuation(text))
        text, err = self.call("get_meeting", {"id": str(_uuid.uuid4()).upper()})
        self.assertTrue(err)
        self.assertTrue(text.startswith("No saved meeting has id"))
        _, err = self.call("get_meeting", {"id": "standup"})
        self.assertTrue(err)
        _, err = self.call("get_meeting", {})
        self.assertTrue(err)

    def test_get_meeting_long_parts_resume(self):
        spoken = [f"Point {i} of the long quarterly planning discussion." for i in range(2000)]
        long = meeting_at("Offsite", "2026-10-14T09:00:00Z",
                          segments=[seg("them", i * 3, s) for i, s in enumerate(spoken)])
        self.store.save(long)
        received = []
        offset = 0
        parts = 0
        while True:
            text, err = self.call("get_meeting", {"id": long.id, "offset": offset})
            self.assertFalse(err)
            self.assertLess(len(text), 31_000)
            for line in text.split("\n"):
                if line.startswith("["):
                    received.append(line.split("] Them: ")[-1])
            parts += 1
            nxt = _continuation(text)
            if nxt is None:
                break
            self.assertGreater(nxt, offset)
            offset = nxt
            self.assertLess(parts, 20)
        self.assertGreater(parts, 1)
        self.assertEqual(received, spoken)
        _, err = self.call("get_meeting", {"id": long.id, "offset": 1_000_000})
        self.assertTrue(err)

    def test_search_case_accent_dates_and_resume(self):
        planning = meeting_at("Planning", "2026-10-14T09:00:00Z",
                              segments=[seg("them", 30, "We approved the café budget", participant=1)])
        review = meeting_at("Review", "2026-10-01T09:00:00Z", notes="Cafe budget needs a second look")
        self.store.save(planning)
        self.store.save(review)
        both, _ = self.call("search_meetings", {"query": "CAFE BUDGET"})
        self.assertTrue(both.startswith("Matches 1-2 of 2"))
        self.assertIn("Planning", both)
        self.assertIn("Review", both)
        recent, _ = self.call("search_meetings", {"query": "café budget", "from": "2026-10-10T00:00:00Z"})
        self.assertTrue(recent.startswith("Matches 1-1 of 1"))
        offset = _continuation(recent)
        self.assertIsNotNone(offset)
        context, _ = self.call("get_meeting", {"id": planning.id, "offset": offset})
        self.assertIn(f"from line {offset}.\n\n[00:30] Speaker 1: We approved the café budget", context)
        text, _ = self.call("search_meetings", {"query": "zebra"})
        self.assertEqual(text, 'No matches for "zebra".')
        _, err = self.call("search_meetings", {"query": "  "})
        self.assertTrue(err)

    def test_search_paging(self):
        retro = meeting_at("Retro", "2026-10-14T09:00:00Z",
                           segments=[seg("them", i * 5, f"Ticket {i} slipped") for i in range(60)])
        self.store.save(retro)
        first, _ = self.call("search_meetings", {"query": "slipped"})
        self.assertTrue(first.startswith("Matches 1-50 of 60"))
        self.assertIn("More matches remain. Call search_meetings again with offset 50", first)
        rest, _ = self.call("search_meetings", {"query": "slipped", "offset": 50})
        self.assertTrue(rest.startswith("Matches 51-60 of 60"))
        self.assertIn("Ticket 59 slipped", rest)
        self.assertNotIn("Ticket 0 slipped", rest)

    def test_unreadable_files_skipped_reported_never_rewritten(self):
        kept = meeting_at("Design crit", "2026-10-14T09:00:00Z", notes="Typography first")
        self.store.save(kept)
        directory = self.store.directory
        (directory / "broken.json").write_text("not json", encoding="utf-8")
        (directory / "future.json").write_text('{"version":2,"meeting":{"future":true}}', encoding="utf-8")
        before = {p.name: p.read_bytes() for p in directory.iterdir()}
        text, err = self.call("list_meetings")
        self.assertFalse(err)
        self.assertIn("Design crit", text)
        self.assertIn("Skipped 2 meeting files BetterWispr could not read.", text)
        text, _ = self.call("search_meetings", {"query": "typography"})
        self.assertIn("Skipped 2 meeting files", text)
        _, err = self.call("get_meeting", {"id": kept.id})
        self.assertFalse(err)
        after = {p.name: p.read_bytes() for p in directory.iterdir()}
        self.assertEqual(before, after)


def _continuation(text):
    match = re.search(r"offset (\d+)", text)
    return int(match.group(1)) if match else None


class StoreAndEchoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.directory = Path(self.tmp.name) / "Meetings"
        self.store = MeetingStore(self.directory)

    def tearDown(self):
        self.tmp.cleanup()

    def test_round_trip_newest_first_delete_and_perms(self):
        older = Meeting(model_name="test", language="en", title="Planning",
                        created_at=1000.0)
        older.insert(seg("them", 4, "Ship Friday"))
        older.summary = MeetingSummary(
            overview="Release plan",
            action_items=[ActionItem(text="Tag build", is_done=True)],
            generated_at=1500.0)
        newer = Meeting(model_name="test", language="en", created_at=2000.0,
                        notes="Ask about budget")
        self.store.save(older)
        self.store.save(newer)
        meetings, unreadable = self.store.load()
        self.assertEqual(meetings, [newer, older])
        self.assertEqual(unreadable, [])
        mode = oct(self.store.url_for(older.id).stat().st_mode)[-3:]
        self.assertEqual(mode, "600")
        self.store.delete(newer.id)
        self.assertEqual(self.store.load()[0], [older])

    def test_unreadable_reported_without_touching(self):
        kept = Meeting(model_name="test", language="en", title="Kept")
        self.store.save(kept)
        malformed = self.directory / f"{_uuid.uuid4()}.json"
        future = self.directory / f"{_uuid.uuid4()}.json"
        malformed.write_text('{"version": 1, "meeting": {"title": ', encoding="utf-8")
        future.write_text('{"version": 2}', encoding="utf-8")
        meetings, unreadable = self.store.load()
        self.assertEqual(meetings, [kept])
        self.assertEqual({p.name for p in unreadable}, {malformed.name, future.name})
        self.assertEqual(malformed.read_text(encoding="utf-8"),
                         '{"version": 1, "meeting": {"title": ')

    def test_swift_epoch_date_format_compat(self):
        # A file in exact upstream shape (dates as Swift-epoch numbers).
        m = Meeting(model_name="test", language="en", title="Epoch",
                    created_at=0.0)
        m.id = "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE"
        data = m.to_dict()
        self.assertEqual(data["createdAt"], -978307200.0)
        loaded = Meeting.from_dict(data)
        self.assertEqual(loaded.created_at, 0.0)
        self.assertEqual(loaded.id, m.id)

    def test_segments_sorted_and_echo_removal(self):
        phrase = "This is a synthetic meeting test. We agreed to launch on Friday."
        meeting = Meeting(model_name="test", language="en")
        for speaker, start, text in [
            ("me", 20.0, phrase.lower()), ("them", 19, phrase),
            ("me", 75, phrase), ("me", 22, "Yes, agreed."),
            ("them", 23, "Yes, agreed."),
        ]:
            meeting.insert(seg(speaker, start, text, duration=12))
        self.assertEqual([s.start for s in meeting.segments], [19, 20, 22, 23, 75])
        self.assertEqual(len(meeting.transcript_segments), 4)
        self.assertNotIn("[00:20] Me:", meeting.transcript)
        self.assertIn("[01:15] Me:", meeting.transcript)
        self.assertIn("[00:22] Me: Yes, agreed.", meeting.transcript)
        self.assertEqual(meeting.segments[1].raw_text, phrase.lower())

    def test_echo_trim_and_misheard(self):
        remote = "We should ship the new onboarding flow before the end of the month."
        meeting = Meeting(model_name="test", language="en")
        for speaker, start, text in [
            ("them", 10.0, remote),
            ("me", 9, "Sure. We should ship the new on boarding flow before the end of the month. I agree completely."),
            ("them", 30, "The budget is fixed at five hundred dollars."),
            ("me", 31, "Okay, the budget is fixed at five hundred dollars."),
            ("me", 90, remote),
        ]:
            meeting.insert(seg(speaker, start, text, duration=6))
        me_texts = [s.text for s in meeting.transcript_segments if s.speaker == "me"]
        self.assertEqual(me_texts, ["Sure. I agree completely.", remote])

        reply = "Sounds good, I will check the budget numbers tonight."
        m2 = Meeting(model_name="test", language="en")
        for speaker, start, text in [
            ("them", 40.0, "Great. I will ping marketing about the campage on budget today."),
            ("me", 43, "Campaign budget today."),
            ("me", 45, reply),
        ]:
            m2.insert(seg(speaker, start, text, duration=4))
        self.assertEqual(
            [s.text for s in m2.transcript_segments if s.speaker == "me"], [reply])

    def test_fingerprint_tracks_transcript_and_notes(self):
        meeting = Meeting(model_name="test", language="en", notes="Launch Friday.")
        meeting.insert(seg("them", 0, "Budget is fixed.", duration=2))
        meeting.summary = MeetingSummary(overview="Launch plan")
        meeting.summary.source_fingerprint = meeting.summary_source_fingerprint
        self.assertFalse(meeting.summary_needs_update)
        meeting.notes = "Correction: launch Monday, after QA."
        self.assertTrue(meeting.summary_needs_update)


if __name__ == "__main__":
    unittest.main()
