"""Adversarial regression tests for the meetings+MCP port.

Each test pins behavior required by the upstream Swift contracts
(MeetingStore decode strictness, MCPServer gate) or by the Linux
port's own stated invariants. Several FAIL against the current
uncommitted port; that is the point — they prove the findings in
the adversarial report and must go green with the fix, not be
weakened.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from betterwispr_linux import mcp
from betterwispr_linux.config import settings_path
from betterwispr_linux.meetings import (
    Meeting,
    MeetingSegment,
    MeetingStore,
    one_line,
    removing_echoes,
)


def seg(speaker, start, text, duration=5, participant=None):
    return MeetingSegment(
        speaker=speaker, start=start, duration=duration, text=text,
        raw_text=text, participant=participant)


class AdversarialWorkspace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old = os.environ.get("BETTERWISPR_LINUX_HOME")
        os.environ["BETTERWISPR_LINUX_HOME"] = str(self.root)
        self.store = MeetingStore(self.root / "Meetings")
        self.store.directory.mkdir(parents=True)

    def tearDown(self):
        if self.old is None:
            os.environ.pop("BETTERWISPR_LINUX_HOME", None)
        else:
            os.environ["BETTERWISPR_LINUX_HOME"] = self.old
        self.tmp.cleanup()

    def write_meeting(self, mutate=None, raw=None, name="AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE.json"):
        path = self.store.directory / name
        if raw is not None:
            path.write_text(raw, encoding="utf-8")
        else:
            m = Meeting(model_name="test", language="en", title="Kept",
                        created_at=1792000000.0, duration=60, notes="n")
            wrapper = {"version": 1, "meeting": m.to_dict()}
            if mutate:
                mutate(wrapper)
            path.write_text(json.dumps(wrapper), encoding="utf-8")
        return path

    def list_text(self, server=None):
        server = server or mcp.MCPServer(meetings=self.store, enabled=lambda: True)
        reply = server.reply(
            '{"jsonrpc":"2.0","id":1,"method":"tools/call",'
            '"params":{"name":"list_meetings","arguments":{}}}')
        self.assertIsNotNone(reply)
        return json.loads(reply)["result"]["content"][0]["text"]


class GateTypeConfusionTests(AdversarialWorkspace):
    def test_mcp_server_string_true_stays_off(self):
        # The gate must require a JSON bool. A string "true" in
        # settings.json is junk-typed data and must keep the safe
        # default (off), even from a hand-edited file.
        self.store.save(Meeting(model_name="t", language="en", title="SecretTitle",
                                 created_at=1792000000.0))
        path = settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        for raw in ('{"mcp_server":"true"}', '{"mcp_server":"TRUE"}'):
            with self.subTest(raw=raw):
                path.write_text(raw, encoding="utf-8")
                server = mcp.MCPServer(meetings=self.store)  # real settings gate
                reply = server.reply(
                    '{"jsonrpc":"2.0","id":1,"method":"tools/call",'
                    '"params":{"name":"list_meetings","arguments":{}}}')
                text = json.loads(reply)["result"]["content"][0]["text"]
                self.assertEqual(text, mcp.OFF_MESSAGE)
                self.assertNotIn("SecretTitle", text)


class CorruptFileMustNotCrashTests(AdversarialWorkspace):
    def test_participant_names_wrong_type_is_unreadable_not_crash(self):
        self.write_meeting(lambda w: w["meeting"].update(participantNames="Debra"))
        self.write_meeting(lambda w: w["meeting"].update(participantNames=[1, 2]),
                           name="BBBBBBBB-BBBB-CCCC-DDDD-EEEEEEEEEEEE.json")
        meetings, unreadable = self.store.load()  # must not raise
        self.assertEqual(meetings, [])
        self.assertEqual(len(unreadable), 2)
        text = self.list_text()
        self.assertIn("Skipped 2 meeting files", text)

    def test_unreadable_meetings_dir_returns_empty_not_crash(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root ignores permission bits")
        os.chmod(self.store.directory, 0)
        try:
            self.assertEqual(self.store.load(), ([], []))
        finally:
            os.chmod(self.store.directory, 0o700)

    def test_directory_named_json_is_reported_unreadable(self):
        # Upstream MeetingStore counts a .json directory as
        # unreadable (Data(contentsOf:) fails); it must not vanish.
        (self.store.directory / "dir.json").mkdir()
        meetings, unreadable = self.store.load()
        self.assertEqual(meetings, [])
        self.assertEqual([p.name for p in unreadable], ["dir.json"])

    def test_deeply_nested_meeting_file_is_unreadable_not_crash(self):
        deep = "[" * 3000 + "]" * 3000
        self.write_meeting(raw=(
            '{"version":1,"meeting":{"id":"AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE",'
            '"title":"Deep","createdAt":0,"duration":1,"notes":"","segments":[],'
            '"modelName":"t","language":"en","askThread":' + deep + "}}"))
        meetings, unreadable = self.store.load()  # must not raise RecursionError
        self.assertEqual(meetings, [])
        self.assertEqual(len(unreadable), 1)


class StrictDecodeTests(AdversarialWorkspace):
    """Files Swift's Codable decode rejects must be unreadable here,
    not silently coerced (title 123 -> '123', null -> 'None', ...)."""

    def assert_unreadable(self, mutate=None, raw=None):
        self.write_meeting(mutate=mutate, raw=raw)
        meetings, unreadable = self.store.load()
        self.assertEqual(meetings, [])
        self.assertEqual(len(unreadable), 1)
        self.assertIn("Skipped 1 meeting file", self.list_text())

    def test_title_wrong_types(self):
        self.assert_unreadable(lambda w: w["meeting"].update(title=123))
        self.assert_unreadable(lambda w: w["meeting"].update(title=None))

    def test_duration_string(self):
        self.assert_unreadable(lambda w: w["meeting"].update(duration="60"))

    def test_created_at_bool(self):
        self.assert_unreadable(lambda w: w["meeting"].update(createdAt=True))

    def test_created_at_huge_is_unreadable_not_later_crash(self):
        # Swift-epoch 1e12 (~year 33689) cannot be rendered by the
        # Linux datetime path; it must be reported at load, not
        # crash list_meetings with "year 33689 is out of range".
        self.assert_unreadable(lambda w: w["meeting"].update(createdAt=1e12))

    def test_participant_wrong_types(self):
        base_seg = {"id": "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE", "speaker": "them",
                    "start": 0, "duration": 1, "text": "x", "rawText": "x"}
        self.assert_unreadable(lambda w: w["meeting"].update(
            segments=[{**base_seg, "participant": "2"}]))
        self.assert_unreadable(lambda w: w["meeting"].update(
            segments=[{**base_seg, "participant": 1.9}]))

    def test_is_done_string_false_is_not_true(self):
        # bool("false") is True in Python — a string here silently
        # flips the checkbox. Swift Bool decode rejects it.
        self.assert_unreadable(lambda w: w["meeting"].update(summary={
            "overview": "o", "keyPoints": [], "decisions": [],
            "actionItems": [{"id": "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE",
                             "text": "t", "isDone": "false"}],
            "generatedAt": 0}))

    def test_summary_missing_required_arrays(self):
        self.assert_unreadable(lambda w: w["meeting"].update(summary={
            "overview": "o", "generatedAt": 0}))

    def test_version_true_is_not_version_1(self):
        self.assert_unreadable(lambda w: w.update(version=True))

    def test_nan_and_infinity_tokens_are_unreadable(self):
        # Python's json accepts NaN/Infinity by default; Swift's
        # JSONSerialization rejects them. They must not load and
        # then crash header rendering (round(NaN), fromtimestamp(inf)).
        self.assert_unreadable(raw=(
            '{"version":1,"meeting":{"id":"AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE",'
            '"title":"Nan","createdAt":0,"duration":NaN,"notes":"","segments":[],'
            '"modelName":"t","language":"en"}}'))
        self.assert_unreadable(raw=(
            '{"version":1,"meeting":{"id":"AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE",'
            '"title":"Inf","createdAt":Infinity,"duration":1,"notes":"",'
            '"segments":[],"modelName":"t","language":"en"}}'))

    def test_lone_surrogate_title_is_unreadable(self):
        # Swift Codable rejects unpaired surrogates; accepting one
        # makes serve_stdio die on stdout.encode().
        self.assert_unreadable(raw=(
            '{"version":1,"meeting":{"id":"AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE",'
            '"title":"\\ud800bad","createdAt":0,"duration":1,"notes":"",'
            '"segments":[],"modelName":"t","language":"en"}}'))


class ProtocolRobustnessTests(AdversarialWorkspace):
    def test_deeply_nested_line_is_parse_error_not_crash(self):
        server = mcp.MCPServer(meetings=self.store, enabled=lambda: True)
        reply = server.reply("[" * 5000 + "]" * 5000)  # must not raise
        self.assertIsNotNone(reply)
        parsed = json.loads(reply)
        self.assertEqual(parsed["error"]["code"], -32700)
        self.assertIsNone(parsed["id"])

    def test_surrogate_id_reply_is_stdout_encodable(self):
        server = mcp.MCPServer(meetings=self.store, enabled=lambda: True)
        reply = server.reply('{"jsonrpc":"2.0","id":"\\ud800","method":"ping"}')
        if reply is not None:
            reply.encode("utf-8")  # serve_stdio writes text to stdout


class ParityDetailTests(AdversarialWorkspace):
    def test_duration_rounds_half_away_from_zero_like_swift(self):
        # Swift Int(duration.rounded()): 0.5 -> 1, 2.5 -> 3.
        # Python round() is banker's rounding: 0.5 -> 0, 2.5 -> 2.
        m = Meeting(model_name="t", language="en", title="Half",
                    created_at=1792000000.0, duration=2.5)
        self.store.save(m)
        self.assertIn("duration: 0:00:03", self.list_text())

    def test_one_line_collapses_blank_lines_like_swift(self):
        # Swift split(whereSeparator: \.isNewline) omits empties.
        self.assertEqual(one_line("a\n\nb"), "a b")
        self.assertEqual(one_line("\nHello\n"), "Hello")


class EchoParityTests(unittest.TestCase):
    def test_upstream_first_word_also_appears_earlier(self):
        # Ported from MeetingTests.meetingTrimsTheWholeEchoWhen-
        # ItsFirstWordAlsoAppearsEarlier (not in the first port pass).
        segs = [
            seg("them", 1.2, "Let's go over the launch plan for next week."),
            seg("them", 8.8, "The design review is done and engineering signed off on Tuesday."),
            seg("me", 8.2, "The design review is done and it's a good idea."),
        ]
        self.assertEqual(
            [s.text for s in removing_echoes(segs) if s.speaker == "me"],
            ["it's a good idea."])


if __name__ == "__main__":
    unittest.main()
