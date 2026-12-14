"""Ported expectations from CoreTests.swift (correctionLearner*,
oneFixToRealParakeetOutput*) and CorrectionLearningTests.swift
(watcher edit/comparable), plus daemon clipboard-watch integration."""

import itertools
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from betterwispr_linux import correction_learner as learner
from betterwispr_linux import correction_watcher as watcher
from betterwispr_linux import daemon
from betterwispr_linux.config import Settings, load_vocabulary
from betterwispr_linux.vocabulary import VocabularyEntry, apply as vocab_apply


class LearnerTests(unittest.TestCase):
    def test_keeps_vocabulary_fixes_only(self):
        cases = [
            ("Thanks kumr, see you", "Thanks Kumar, see you",
             [learner.LearnedCorrection("kumr", "Kumar")]),
            ("try assist able today", "try Assistable today",
             [learner.LearnedCorrection("assist able", "Assistable")]),
            ("ask kv about it", "ask KV about it",
             [learner.LearnedCorrection("kv", "KV")]),
            ("why is it late", "what is it late", []),
            ("hello there", "hello there!", []),
            ("send the report today", "please call me tomorrow instead", []),
        ]
        for original, edited, expected in cases:
            self.assertEqual(learner.corrections(original, edited), expected,
                             f"{original!r} -> {edited!r}")

    def test_one_fix_to_real_output_corrects_next_dictation(self):
        heard = ("I dictate with better whisper and then paste it into cloud code. "
                 "Open the superbase dashboard and check the post hog events.")
        fixed = ("I dictate with BetterWispr and then paste it into Claude Code. "
                 "Open the Supabase dashboard and check the PostHog events.")
        learned = learner.corrections(heard, fixed)
        self.assertEqual([c.corrected for c in learned],
                         ["BetterWispr", "Claude Code", "Supabase", "PostHog"])
        entries = [VocabularyEntry(c.heard, c.corrected, learned=True) for c in learned]
        self.assertEqual(vocab_apply(entries, heard), fixed)
        self.assertEqual(
            vocab_apply(entries, "Store it in the cloud and review the code."),
            "Store it in the cloud and review the code.")

    def test_entries_for_dedupes_caps_and_common_heard(self):
        existing = [VocabularyEntry("kv", "KV")]
        candidates = [
            learner.LearnedCorrection("kv", "KV"),          # already known
            learner.LearnedCorrection("kumr", "Kumar"),      # learned
            learner.LearnedCorrection("the", "The"),         # common heard -> vocab-only
        ]
        added = learner.entries_for(candidates, existing)
        self.assertEqual(
            [(e.phrase, e.replacement, e.learned) for e in added],
            [("kumr", "Kumar", True), ("The", "", True)])
        many = [VocabularyEntry(f"w{i}", f"W{i}") for i in range(199)]
        one_more = learner.entries_for(
            [learner.LearnedCorrection("newx", "Newx")], many)
        self.assertEqual(len(one_more), 1)
        self.assertEqual(
            learner.entries_for([learner.LearnedCorrection("otherx", "Otherx")],
                                many + one_more), [])


class WatcherPureTests(unittest.TestCase):
    def test_edit_between_unique_anchors(self):
        before = "Dear team, as discussed earlier today: ping kv now. Thanks so much for the help, Sam"
        after = "Dear crew, as discussed earlier today: ping KV now. Thanks so much for the help, Samantha"
        self.assertEqual(watcher.edit("ping kv now", before, after), "ping KV now")
        self.assertIsNone(watcher.edit(
            "ping kv now", "Status update: ping kv now",
            "Status update: ping KV now. Status update: done"))
        self.assertIsNone(watcher.edit(
            "ping kv now", "ping kv now, see you soon",
            "ping KV now, see you soon, see you soon"))
        self.assertIsNone(watcher.edit(
            "ping kv now", "left ping kv now right", " right then left again"))

    def test_edit_missing_side_is_field_boundary(self):
        self.assertEqual(
            watcher.edit("ping kv now", "ping kv now and then reply to Sam",
                         "ping KV now and then reply to Sam"),
            "ping KV now")
        self.assertEqual(
            watcher.edit("ping kv now", "ping kv now and then reply to Sam",
                         "Hi, ping KV now and then reply to Sam"),
            "Hi, ping KV now")
        self.assertEqual(
            watcher.edit("ping kv now", "Reply to Sam: ping kv now",
                         "Reply to Sam: ping KV now"),
            "ping KV now")

    def test_comparable_normalization(self):
        field = watcher.comparable("  ping\u00a0kv\r\nnow\u200b\ufeff\u2028 \t\nthen cafe\u0301  ")
        self.assertEqual(field, "ping kv\nnow\n\nthen café")
        self.assertEqual(field[-1], "\u00e9")
        self.assertEqual(
            watcher.comparable("ping\u00a0kv now\r"),
            watcher.comparable("ping kv now"))

    def test_settled_text(self):
        settled = watcher.SettledText("a")
        self.assertIsNone(settled.observe("a"))
        self.assertIsNone(settled.observe("b"))
        self.assertIsNone(settled.observe("b"))
        self.assertIsNone(settled.observe("b"))
        self.assertIsNone(settled.observe("b"))
        self.assertEqual(settled.observe("b"), "b")
        emptying = watcher.SettledText("x")
        self.assertIsNone(emptying.observe(""))
        emptying.observe("x")
        self.assertEqual(emptying.observe(""), "x")


class FakeRecorder:
    def start(self):
        return Path("/tmp/f.wav")

    def stop(self):
        return Path("/tmp/f.wav")

    def discard(self):
        pass


class FakeProvider:
    def transcribe(self, *args):
        return "ask cloud about it"


class ClipboardWatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.environ.get("BETTERWISPR_LINUX_HOME")
        os.environ["BETTERWISPR_LINUX_HOME"] = self.tmp.name

    def tearDown(self):
        if self.old is None:
            os.environ.pop("BETTERWISPR_LINUX_HOME", None)
        else:
            os.environ["BETTERWISPR_LINUX_HOME"] = self.old
        self.tmp.cleanup()

    def make_manager(self, clipboard_values, learn=True):
        sequence = itertools.chain(clipboard_values, itertools.repeat(clipboard_values[-1]))
        manager = daemon.DictationManager(
            Settings(save_history=False, learn_corrections=learn),
            recorder_factory=lambda: FakeRecorder(),
            provider=FakeProvider(),
            deliver_fn=lambda text, window: "copied",
            entries=[],
        )
        manager._clipboard_reader = lambda: next(sequence)
        manager._watch_interval = 0.001
        manager._watch_polls = 40
        return manager

    def test_learns_from_edited_clipboard_copy(self):
        # Delivered text is "ask cloud about it"; the user edits it in the
        # field, copies the edited sentence back, and it settles.
        manager = self.make_manager([
            "ask cloud about it",
            "ask cloud about it",
            "ask Claude about it",
            "ask Claude about it",
            "ask Claude about it",
            "ask Claude about it",
            "ask Claude about it",
            "ask Claude about it",
        ])
        manager.toggle()
        result = manager.toggle()
        self.assertEqual(result["text"], "ask cloud about it")
        deadline = time.time() + 5
        while time.time() < deadline and not manager.last_learned:
            time.sleep(0.01)
        self.assertEqual(
            [(e.phrase, e.replacement) for e in manager.last_learned],
            [("cloud", "Claude")])
        self.assertEqual(
            [(e.phrase, e.replacement, e.learned) for e in load_vocabulary()],
            [("cloud", "Claude", True)])

    def test_no_learning_when_disabled(self):
        manager = self.make_manager([
            "ask cloud about it", "ask Claude about it", "ask Claude about it",
            "ask Claude about it", "ask Claude about it", "ask Claude about it",
            "ask Claude about it",
        ], learn=False)
        manager.toggle()
        manager.toggle()
        time.sleep(0.2)
        self.assertEqual(manager.last_learned, [])
        self.assertEqual(load_vocabulary(), [])


if __name__ == "__main__":
    unittest.main()


class FollowUpRegressionTests(unittest.TestCase):
    def test_tokenize_keeps_combining_marks(self):
        self.assertEqual(learner.tokenize("हिंदी"), ["हिंदी"])

    def test_raising_clipboard_reader_does_not_kill_watch(self):
        import tempfile as _tf

        tmp = _tf.TemporaryDirectory()
        old = os.environ.get("BETTERWISPR_LINUX_HOME")
        os.environ["BETTERWISPR_LINUX_HOME"] = tmp.name
        try:
            calls = {"n": 0}

            def flaky():
                calls["n"] += 1
                if calls["n"] < 3:
                    raise RuntimeError("clipboard tool exploded")
                return "ask Claude about it"

            manager = daemon.DictationManager(
                Settings(save_history=False, learn_corrections=True),
                recorder_factory=lambda: FakeRecorder(),
                provider=FakeProvider(),
                deliver_fn=lambda text, window: "copied",
                entries=[],
            )
            manager._clipboard_reader = flaky
            manager._watch_interval = 0.001
            manager._watch_polls = 40
            manager.toggle()
            manager.toggle()
            deadline = time.time() + 5
            while time.time() < deadline and not manager.last_learned:
                time.sleep(0.01)
            # Baseline never formed (delivered text never observed), so
            # nothing learned — but the watch did not die on the raises.
            self.assertGreaterEqual(calls["n"], 3)
            self.assertEqual(manager.last_learned, [])
        finally:
            if old is None:
                os.environ.pop("BETTERWISPR_LINUX_HOME", None)
            else:
                os.environ["BETTERWISPR_LINUX_HOME"] = old
            tmp.cleanup()
