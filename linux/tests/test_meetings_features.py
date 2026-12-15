import json
import os
import tempfile
import unittest

from betterwispr_linux import calendar_match, diarize, meeting_notes
from betterwispr_linux.meetings import (
    Meeting,
    MeetingSegment,
    MeetingStore,
    _format_abbreviated_date,
    _format_long_date,
)

# 2026-11-18T10:55:00Z
EPOCH = 1794999300.0


def make_meeting(**kwargs):
    kwargs.setdefault("created_at", EPOCH)
    kwargs.setdefault("duration", 10.0)
    meeting = Meeting(model_name="test", language="en", **kwargs)
    meeting.segments = [
        MeetingSegment(speaker="me", start=0, duration=5,
                       text="we agreed to ship friday and the budget is approved",
                       raw_text="we agreed"),
        MeetingSegment(speaker="them", start=5, duration=5,
                       text="i will send the slides tomorrow morning",
                       raw_text="i will send"),
    ]
    return meeting


class LocaleDateTests(unittest.TestCase):
    def test_english_long_date(self):
        # Local time depends on the machine zone; assert shape, not zone.
        text = _format_long_date(EPOCH, "en_US")
        self.assertTrue(text.endswith(("AM", "PM")), text)
        self.assertIn(", 2026 at ", text)
        self.assertIn("November 18, 2026", text.replace("18, 2026", "18, 2026") if "November" in text else text)

    def test_german_pattern(self):
        text = _format_long_date(EPOCH, "de_DE")
        self.assertTrue(text.startswith("18."), text)
        self.assertIn(" um ", text)

    def test_abbreviated_en(self):
        text = _format_abbreviated_date(EPOCH, "en_US")
        self.assertIn("2026", text)
        self.assertTrue(text.rstrip().endswith(("AM", "PM")), text)

    def test_unknown_locale_falls_back_to_english_pattern(self):
        text = _format_long_date(EPOCH, "xx_YY")
        self.assertIn(", 2026 at ", text)


class SpeakerMutationTests(unittest.TestCase):
    def test_assign_and_number(self):
        meeting = make_meeting()
        first = meeting.segments[0]
        self.assertTrue(meeting.assign_segment(first.id.lower(), 2))
        self.assertEqual(first.participant, 2)
        self.assertFalse(meeting.assign_segment("nope", 1))
        meeting.number_speakers({meeting.segments[1].id: 3})
        self.assertEqual(meeting.segments[1].participant, 3)
        self.assertEqual(meeting.participants, [2, 3])

    def test_merge_keeps_source_name_when_target_unnamed(self):
        meeting = make_meeting()
        meeting.rename_participant(1, "Priya")
        meeting.segments[1].participant = 1
        meeting.merge_participant(1, 2)
        self.assertEqual(meeting.segments[1].participant, 2)
        self.assertEqual(meeting.participant_names, {2: "Priya"})

    def test_merge_does_not_clobber_existing_target_name(self):
        meeting = make_meeting()
        meeting.rename_participant(1, "Priya")
        meeting.rename_participant(2, "Sam")
        meeting.merge_participant(1, 2)
        self.assertEqual(meeting.participant_names, {2: "Sam"})

    def test_rename_blank_clears_and_next_participant_skips_used(self):
        meeting = make_meeting()
        meeting.rename_participant(1, "Priya")
        meeting.rename_participant(3, "Kim")
        self.assertEqual(meeting.next_participant, 2)
        meeting.rename_participant(1, "  ")
        self.assertEqual(meeting.named_participants, {3})
        self.assertEqual(meeting.next_participant, 1)

    def test_unused_attendees_dedupes_case_insensitively(self):
        meeting = make_meeting(attendees=["Priya", "priya ", "Sam", ""])
        meeting.rename_participant(1, "PRIYA")
        self.assertEqual(meeting.unused_attendees, ["Sam"])

    def test_split_segment_proportions_and_guards(self):
        meeting = make_meeting()
        segment = meeting.segments[1]
        second = meeting.split_segment(segment.id, 3)
        self.assertIsNotNone(second)
        self.assertEqual(segment.text, "i will send")
        self.assertEqual(second.text, "the slides tomorrow morning")
        self.assertEqual(second.speaker, "them")
        self.assertGreater(second.start, segment.start)
        self.assertIsNone(meeting.split_segment(segment.id, 0))
        self.assertIsNone(meeting.split_segment(segment.id, 99))
        self.assertIsNone(meeting.split_segment("missing", 1))

    def test_has_content(self):
        meeting = Meeting(model_name="t", language="en")
        self.assertFalse(meeting.has_content)
        meeting.notes = "thought"
        self.assertTrue(meeting.has_content)


class StoreGetTests(unittest.TestCase):
    def test_get_round_trip_and_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = MeetingStore(directory=__import__("pathlib").Path(tmp))
            meeting = make_meeting(title="Sync")
            store.save(meeting)
            loaded = store.get(meeting.id.lower())
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded.title, "Sync")
            self.assertIsNone(store.get("00000000-0000-0000-0000-000000000000"))


class ChunkingTests(unittest.TestCase):
    def test_chunks_pack_by_budget_with_labels(self):
        meeting = make_meeting()
        chunks = meeting_notes.chunks_of_segments(
            meeting.segments, meeting.participant_names, budget=40)
        self.assertTrue(chunks)
        self.assertTrue(all(len(c) <= 40 or " " not in c for c in chunks))
        self.assertIn("Me: ", chunks[0])

    def test_notes_chunks_of_text(self):
        chunks = meeting_notes.chunks_of_text("one two three four five", budget=12)
        self.assertEqual(" ".join(chunks).split(), "one two three four five".split())


def fake_notes_transport(system, user, timeout):
    if "answer questions" in system:
        return "You agreed to ship Friday [1] and the slides come tomorrow [2][99]."
    return json.dumps({
        "title": "Friday Ship Plan",
        "overview": "The team agreed to ship Friday. The budget was approved.",
        "keyPoints": ["Ship Friday"],
        "decisions": ["Ship on Friday"],
        "actionItems": ["Send the slides tomorrow", "No action items were assigned"],
    })


class NotesGenerationTests(unittest.TestCase):
    def test_generate_filters_filler_and_sets_fingerprint(self):
        meeting = make_meeting()
        title, summary = meeting_notes.generate_notes(
            meeting, fake_notes_transport, model_name="m")
        self.assertEqual(title, "Friday Ship Plan")
        self.assertEqual([a.text for a in summary.action_items], ["Send the slides tomorrow"])
        self.assertEqual(summary.model_name, "m")
        self.assertEqual(summary.source_fingerprint, meeting.summary_source_fingerprint)
        self.assertFalse(meeting.summary_needs_update)

    def test_nothing_to_summarize(self):
        empty = Meeting(model_name="t", language="en")
        with self.assertRaises(meeting_notes.NotesError):
            meeting_notes.generate_notes(empty, fake_notes_transport)

    def test_unreadable_reply_raises(self):
        meeting = make_meeting()
        with self.assertRaises(meeting_notes.NotesError):
            meeting_notes.generate_notes(meeting, lambda s, u, t: "not json at all here")

    def test_fenced_json_reply_accepted(self):
        meeting = make_meeting()
        def transport(system, user, timeout):
            return "```json\n" + fake_notes_transport(system, user, timeout) + "\n```"
        title, _summary = meeting_notes.generate_notes(meeting, transport)
        self.assertEqual(title, "Friday Ship Plan")


class AskTests(unittest.TestCase):
    def test_citations_drop_out_of_range_numbers(self):
        meeting = make_meeting()
        answer = meeting_notes.ask_question(
            "when do we ship?", [meeting], fake_notes_transport, model_name="m")
        self.assertIn("[1]", answer["text"])
        self.assertIn("[2]", answer["text"])
        self.assertNotIn("99", answer["text"])
        self.assertEqual([c["number"] for c in answer["citations"]], [1, 2])

    def test_sources_include_thoughts_and_rank_relevant_first(self):
        meeting = make_meeting()
        meeting.notes = "ask finance about the budget approval"
        sources = meeting_notes.ask_sources("budget approval", [meeting], budget=10000)
        texts = [s["text"] for s in sources]
        self.assertIn("ask finance about the budget approval", texts)
        self.assertEqual(len(sources), 3)

    def test_nothing_to_ask(self):
        empty = Meeting(model_name="t", language="en")
        with self.assertRaises(meeting_notes.NotesError):
            meeting_notes.ask_question("anything?", [empty], fake_notes_transport)

    def test_append_exchange_stores_upstream_shape(self):
        meeting = make_meeting()
        answer = meeting_notes.ask_question("when?", [meeting], fake_notes_transport)
        exchange = meeting_notes.append_exchange(meeting, "when?", answer)
        self.assertEqual(exchange["question"], "when?")
        self.assertEqual(exchange["answer"]["citations"][0]["line"]["label"], "00:00 Me")
        self.assertEqual(len(meeting.ask_thread), 1)

    def test_catch_up_keeps_recent_lines_only(self):
        meeting = make_meeting()
        meeting.notes = "private thought"
        recent = meeting_notes.catch_up(meeting, elapsed=9.0)
        self.assertEqual(recent.notes, "")
        self.assertTrue(all(s.start + s.duration > 9.0 - 300 for s in recent.segments))


class DiarizeTests(unittest.TestCase):
    def test_assign_voices_me_stays_unnumbered_others_numbered(self):
        meeting = make_meeting()
        turns = diarize.parse_turns(json.dumps([
            {"segment": 0, "voice": "me-voice"},
            {"segment": 1, "voice": "priya-voice"},
        ]), meeting)
        mapping = diarize.assign_voices(meeting, turns)
        self.assertIsNone(mapping["me-voice"])
        self.assertEqual(mapping["priya-voice"], 1)
        self.assertIsNone(meeting.segments[0].participant)
        self.assertEqual(meeting.segments[1].label(meeting.participant_names), "Speaker 1")

    def test_named_number_is_not_reused_for_new_voice(self):
        meeting = make_meeting()
        meeting.rename_participant(1, "Existing")
        turns = diarize.parse_turns(json.dumps([
            {"segment": 1, "voice": "new-voice"},
        ]), meeting)
        mapping = diarize.assign_voices(meeting, turns)
        self.assertEqual(mapping["new-voice"], 2)

    def test_existing_number_kept_when_majority(self):
        meeting = make_meeting()
        meeting.segments[1].participant = 4
        turns = diarize.parse_turns(json.dumps([
            {"segmentId": meeting.segments[1].id, "voice": "v"},
        ]), meeting)
        mapping = diarize.assign_voices(meeting, turns)
        self.assertEqual(mapping["v"], 4)

    def test_my_voice_overrides_longest(self):
        meeting = make_meeting()
        meeting.segments.append(MeetingSegment(
            speaker="me", start=10, duration=30, text="longer mic line here",
            raw_text="longer"))
        turns = diarize.parse_turns(json.dumps([
            {"segment": 0, "voice": "short-me"},
            {"segment": 2, "voice": "long-me"},
            {"segment": 1, "voice": "other"},
        ]), meeting)
        mapping = diarize.assign_voices(meeting, turns, my_voice="short-me")
        self.assertIsNone(mapping["short-me"])
        self.assertIsNotNone(mapping["long-me"])

    def test_parse_turns_rejects_unknown_segment(self):
        meeting = make_meeting()
        with self.assertRaises(ValueError):
            diarize.parse_turns('[{"segment": 99, "voice": "x"}]', meeting)


ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:evt-1@example.com
SUMMARY:Weekly Sync
DTSTART:20261118T105500Z
DTEND:20261118T111500Z
ATTENDEE;CN=Priya Shah:mailto:priya@example.com
ATTENDEE:mailto:bob@example.com
END:VEVENT
BEGIN:VEVENT
UID:evt-2@example.com
SUMMARY:Other Meeting
DTSTART:20261120T090000
DURATION:PT1H
END:VEVENT
END:VCALENDAR
"""


class CalendarTests(unittest.TestCase):
    def test_parse_events(self):
        events = calendar_match.parse_events(ICS)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["title"], "Weekly Sync")
        self.assertEqual(events[0]["attendees"], ["Priya Shah", "bob@example.com"])
        self.assertEqual(events[1]["end"] - events[1]["start"], 3600)

    def test_overlapping_event_names_meeting(self):
        meeting = make_meeting(created_at=EPOCH + 600, duration=600)
        event = calendar_match.apply_event(meeting, ICS)
        self.assertIsNotNone(event)
        self.assertEqual(meeting.title, "Weekly Sync")
        self.assertEqual(meeting.event_id, "evt-1@example.com")
        self.assertEqual(meeting.attendees, ["Priya Shah", "bob@example.com"])

    def test_existing_title_kept_unless_overwrite(self):
        meeting = make_meeting(created_at=EPOCH + 600, duration=600, title="Mine")
        calendar_match.apply_event(meeting, ICS)
        self.assertEqual(meeting.title, "Mine")
        calendar_match.apply_event(meeting, ICS, overwrite_title=True)
        self.assertEqual(meeting.title, "Weekly Sync")

    def test_no_match_far_away(self):
        meeting = make_meeting(created_at=EPOCH + 30 * 86400, duration=10)
        self.assertIsNone(calendar_match.apply_event(meeting, ICS))


class MeetingsCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.environ.get("BETTERWISPR_LINUX_HOME")
        os.environ["BETTERWISPR_LINUX_HOME"] = self.tmp.name
        from betterwispr_linux import cli  # noqa: F401  (import after env set is fine either way)
        self.cli = cli
        meeting = make_meeting(title="Sync")
        self.meeting_id = meeting.id
        MeetingStore().save(meeting)

    def tearDown(self):
        if self.old is None:
            os.environ.pop("BETTERWISPR_LINUX_HOME", None)
        else:
            os.environ["BETTERWISPR_LINUX_HOME"] = self.old
        self.tmp.cleanup()

    def test_notes_without_endpoint_fails_cleanly(self):
        import io
        from contextlib import redirect_stderr
        err = io.StringIO()
        with redirect_stderr(err):
            code = self.cli.main(["meetings", "notes", self.meeting_id])
        self.assertEqual(code, 1)
        self.assertIn("no notes endpoint", err.getvalue())

    def test_rename_speaker_assign_and_show_round_trip(self):
        import io
        from contextlib import redirect_stdout
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.cli.main(
                ["meetings", "rename-speaker", self.meeting_id, "1", "Priya", "Shah"]), 0)
            self.assertEqual(self.cli.main(
                ["meetings", "assign", self.meeting_id, "1", "1"]), 0)
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(self.cli.main(["meetings", "show", self.meeting_id]), 0)
        self.assertIn("Priya Shah:", out.getvalue())

    def test_delete_removes_meeting(self):
        import io
        from contextlib import redirect_stdout
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.cli.main(["meetings", "delete", self.meeting_id]), 0)
        self.assertIsNone(MeetingStore().get(self.meeting_id))


if __name__ == "__main__":
    unittest.main()
