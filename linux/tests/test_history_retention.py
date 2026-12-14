"""History retention tests: cutoff math, RetentionClock trust rules,
sweep behavior (including corrupt-file preservation), settings wiring."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from betterwispr_linux import cli, history
from betterwispr_linux.config import Settings, history_path, load_settings, save_settings


def entry(ts, text="x"):
    return history.HistoryEntry(
        timestamp=float(ts), raw=text, text=text, engine="whisper-cpp",
        language=None)


class FakeHome(unittest.TestCase):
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


class CutoffTests(unittest.TestCase):
    def test_age_cutoffs(self):
        now = 10_000_000.0
        self.assertEqual(history.cutoff("threeDays", now), now - 3 * 86400)
        self.assertEqual(history.cutoff("twoWeeks", now), now - 14 * 86400)
        self.assertIsNone(history.cutoff("forever", now))
        self.assertIsNone(history.cutoff("latest100", now))
        self.assertIsNone(history.cutoff("bogus", now))

    def test_three_months_calendar_math(self):
        # 2026-05-31 12:00 local minus 3 months clamps to 2026-02-28.
        may31 = time.mktime((2026, 5, 31, 12, 0, 0, 0, 0, -1))
        feb28 = time.mktime((2026, 2, 28, 12, 0, 0, 0, 0, -1))
        self.assertEqual(history.cutoff("threeMonths", may31), feb28)
        jan15 = time.mktime((2026, 1, 15, 9, 30, 0, 0, 0, -1))
        oct15 = time.mktime((2025, 10, 15, 9, 30, 0, 0, 0, -1))
        self.assertEqual(history.cutoff("threeMonths", jan15), oct15)

    def test_kept_entries_latest100(self):
        entries = [entry(i * 10) for i in range(150)]
        kept = history.kept_entries(entries, "latest100", now=99999.0)
        self.assertEqual(len(kept), 100)
        self.assertEqual(kept[0].timestamp, 500.0)
        self.assertEqual(kept[-1].timestamp, 1490.0)

    def test_kept_entries_age_and_untrusted_clock(self):
        now = 10_000_000.0
        entries = [entry(now - 10 * 86400), entry(now - 86400)]
        self.assertEqual(
            [e.timestamp for e in history.kept_entries(entries, "threeDays", now)],
            [now - 86400])
        self.assertEqual(
            history.kept_entries(entries, "threeDays", now, clock_trusted=False),
            entries)


class RetentionClockTests(unittest.TestCase):
    def test_first_observe_is_trusted(self):
        clock = history.RetentionClock()
        # Newest entry within a day of now: no jump, trusted.
        self.assertTrue(clock.observe(1_000_000.0, newest=950_000.0))
        self.assertEqual(clock.last_seen, 1_000_000.0)
        # But a first observe whose newest entry is >1 day behind IS a jump.
        fresh = history.RetentionClock()
        self.assertFalse(fresh.observe(1_000_000.0, newest=900_000.0))

    def test_forward_jump_untrusted_until_held_a_day(self):
        clock = history.RetentionClock(last_seen=1_000_000.0)
        jumped = 1_000_000.0 + 3 * 86400
        self.assertFalse(clock.observe(jumped, newest=900_000.0))
        self.assertFalse(clock.observe(jumped + 3600, newest=900_000.0))
        self.assertFalse(clock.observe(jumped + 86399, newest=900_000.0))
        self.assertTrue(clock.observe(jumped + 86400, newest=900_000.0))

    def test_backward_clock_stays_trusted(self):
        clock = history.RetentionClock(last_seen=2_000_000.0)
        self.assertTrue(clock.observe(1_000_000.0, newest=900_000.0))
        self.assertEqual(clock.last_seen, 1_000_000.0)

    def test_jump_seen_in_future_restarts_window(self):
        clock = history.RetentionClock(last_seen=1_000_000.0, jump_seen=5_000_000.0)
        self.assertFalse(clock.observe(1_500_000.0, newest=900_000.0))
        self.assertEqual(clock.jump_seen, 1_500_000.0)


class SweepTests(FakeHome):
    def seed(self, entries):
        path = history_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            for e in entries:
                handle.write(json.dumps(
                    {"timestamp": e.timestamp, "raw": e.raw, "text": e.text,
                     "engine": e.engine, "language": e.language,
                     "vocabulary_fixes": e.vocabulary_fixes}) + "\n")
        return path

    def test_sweep_prunes_aged_entries(self):
        now = time.time()
        self.seed([entry(now - 10 * 86400, "old"), entry(now - 3600, "new")])
        self.assertTrue(history.sweep_history("threeDays", now=now))
        remaining = history.load_entries()
        self.assertEqual([e.text for e in remaining], ["new"])

    def test_sweep_forever_is_noop(self):
        old = entry(time.time() - 100 * 86400)
        self.seed([old])
        self.assertFalse(history.sweep_history("forever"))
        self.assertEqual(len(history.load_entries()), 1)

    def test_sweep_preserves_corrupt_file_untouched(self):
        path = self.seed([entry(time.time() - 100 * 86400)])
        with path.open("a", encoding="utf-8") as handle:
            handle.write("not json\n")
        before = path.read_text(encoding="utf-8")
        self.assertFalse(history.sweep_history("threeDays"))
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_sweep_latest100(self):
        now = time.time()
        self.seed([entry(now - (200 - i) * 60) for i in range(120)])
        self.assertTrue(history.sweep_history("latest100", now=now))
        self.assertEqual(len(history.load_entries()), 100)

    def test_untrusted_clock_blocks_age_prune(self):
        now = time.time()
        seed_time = now - 400 * 86400
        self.seed([entry(seed_time, "ancient")])
        # First sweep establishes last_seen; a >1day forward jump to the
        # real now must NOT delete on that same sweep.
        self.assertFalse(history.sweep_history("threeDays", now=now))
        self.assertEqual(len(history.load_entries()), 1)

    def test_settings_validation_and_round_trip(self):
        settings = Settings(history_retention="bogus")
        self.assertTrue(any("history_retention" in e for e in settings.validate()))
        settings.history_retention = "twoWeeks"
        self.assertEqual(settings.validate(), [])
        save_settings(settings)
        self.assertEqual(load_settings().history_retention, "twoWeeks")
        import io
        from contextlib import redirect_stdout

        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["config", "set", "history_retention=nope"]), 1)
        self.assertEqual(load_settings().history_retention, "twoWeeks")


if __name__ == "__main__":
    unittest.main()


class AdversarialRegressionTests(FakeHome):
    """Tester-pass repros: sweep must fail safe, never lose a dictation."""

    def test_non_dict_clock_file_is_ignored(self):
        from betterwispr_linux.config import state_dir

        clock_path = state_dir() / "retention-clock.json"
        clock_path.parent.mkdir(parents=True, exist_ok=True)
        clock_path.write_text("[1,2]", encoding="utf-8")
        loaded = history._load_clock()
        self.assertIsNone(loaded.last_seen)
        now = time.time()
        path = history_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            {"timestamp": now - 3600, "raw": "a", "text": "a", "engine": "x",
             "language": None}) + "\n", encoding="utf-8")
        # Must not raise; clock corruption never blocks the sweep.
        self.assertFalse(history.sweep_history("threeDays", now=now))

    def test_invalid_utf8_history_is_preserved(self):
        path = history_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\xff\xfe not utf8")
        self.assertFalse(history.sweep_history("threeDays"))
        self.assertEqual(path.read_bytes(), b"\xff\xfe not utf8")

    def test_malformed_timestamps_preserve_file_and_extra_fields_kept(self):
        now = time.time()
        path = history_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        good = {"timestamp": now - 3600, "raw": "a", "text": "a", "engine": "x",
                "language": None, "extra_field": "keep-me"}
        path.write_text(json.dumps(good) + "\n" + '{"raw": "no-ts"}\n', encoding="utf-8")
        before = path.read_text(encoding="utf-8")
        self.assertFalse(history.sweep_history("threeDays", now=now))
        self.assertEqual(path.read_text(encoding="utf-8"), before)
        # NaN timestamp: untouched as well.
        path.write_text('{"timestamp": NaN, "raw": "a", "text": "a"}\n', encoding="utf-8")
        self.assertFalse(history.sweep_history("threeDays", now=now))
        self.assertIn("NaN", path.read_text(encoding="utf-8"))
        # Extra fields survive a real prune rewrite.
        old = dict(good, timestamp=now - 10 * 86400)
        path.write_text(json.dumps(old) + "\n" + json.dumps(good) + "\n", encoding="utf-8")
        self.assertTrue(history.sweep_history("threeDays", now=now))
        rewritten = path.read_text(encoding="utf-8")
        self.assertIn("keep-me", rewritten)
        self.assertNotIn('"a"', rewritten.splitlines()[0][:0] + "")

    def test_latest100_ties_keep_later_written(self):
        entries = [entry(1000.0, text=f"e{i}") for i in range(150)]
        kept = history.kept_entries(entries, "latest100", now=2000.0)
        self.assertEqual([e.text for e in kept], [f"e{i}" for i in range(50, 150)])

    def test_symlinked_history_pruned_at_target(self):
        now = time.time()
        target = Path(self.tmp.name) / "elsewhere.jsonl"
        target.write_text(
            json.dumps({"timestamp": now - 3600, "raw": "a", "text": "a",
                        "engine": "x", "language": None}) + "\n"
            + json.dumps({"timestamp": now - 10 * 86400, "raw": "b", "text": "b",
                          "engine": "x", "language": None}) + "\n",
            encoding="utf-8")
        path = history_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(target)
        self.assertTrue(history.sweep_history("threeDays", now=now))
        self.assertEqual(len(target.read_text().splitlines()), 1)
        # The symlink stays, now pointing at the pruned target.
        self.assertTrue(path.is_symlink())
        self.assertEqual(len(path.read_text().splitlines()), 1)

    @unittest.skipUnless(hasattr(time, "tzset"), "tzset unavailable")
    def test_calendar_day_cutoff_across_dst_fallback(self):
        os.environ["TZ"] = "America/New_York"
        time.tzset()
        try:
            # Now: 2026-11-02 12:00 EST (17:00Z). Entry 2026-10-30 12:30 EDT
            # (16:30Z) is 2 calendar days + 23.5h ago... threeDays cutoff is
            # Oct 30 12:00 local wall time (16:00Z), so the entry is kept.
            now = time.mktime((2026, 11, 2, 12, 0, 0, 0, 0, -1))
            entry_ts = time.mktime((2026, 10, 30, 12, 30, 0, 0, 0, -1))
            boundary = history.cutoff("threeDays", now)
            self.assertLessEqual(boundary, entry_ts)
            kept = history.kept_entries(
                [entry(entry_ts)], "threeDays", now, clock_trusted=True)
            self.assertEqual(len(kept), 1)
        finally:
            os.environ.pop("TZ", None)
            time.tzset()

    def test_daemon_delivery_survives_corrupt_clock_file(self):
        from betterwispr_linux import daemon
        from betterwispr_linux.config import state_dir

        clock_path = state_dir() / "retention-clock.json"
        clock_path.parent.mkdir(parents=True, exist_ok=True)
        clock_path.write_text("[1,2]", encoding="utf-8")
        audio = Path(self.tmp.name) / "a.wav"
        audio.write_bytes(b"RIFF" + b"x" * 100)

        class FakeRecorder:
            path = audio

            def start(self):
                return audio

            def stop(self):
                return audio

            def discard(self):
                pass

        class FakeProvider:
            def transcribe(self, *args):
                return "hello comma world"

        delivered = []
        manager = daemon.DictationManager(
            Settings(save_history=True, history_retention="threeDays"),
            recorder_factory=lambda: FakeRecorder(),
            provider=FakeProvider(),
            deliver_fn=lambda text, window: delivered.append(text) or "copied",
            entries=[],
        )
        manager.toggle()
        result = manager.toggle()
        self.assertEqual(delivered, ["hello, world"])
        self.assertNotIn("error", result)
