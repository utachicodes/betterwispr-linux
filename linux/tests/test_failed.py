"""Failed-dictation store and retry tests. Expectations mirror upstream
FailedDictationTests behaviors (limits, sparing, confinement, perms)."""

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from betterwispr_linux import cli, daemon, failed, providers
from betterwispr_linux.config import Settings
from betterwispr_linux.failed import FailedDictationStore


class FakeHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old = os.environ.get("BETTERWISPR_LINUX_HOME")
        os.environ["BETTERWISPR_LINUX_HOME"] = str(self.root)
        self.store_dir = self.root / "data" / "betterwispr-linux" / "failed-dictations"
        self.store = FailedDictationStore(self.store_dir)

    def tearDown(self):
        if self.old is None:
            os.environ.pop("BETTERWISPR_LINUX_HOME", None)
        else:
            os.environ["BETTERWISPR_LINUX_HOME"] = self.old
        self.tmp.cleanup()

    def source(self, name="clip.wav", data=b"RIFF" + b"x" * 100):
        path = self.root / name
        path.write_bytes(data)
        return path


class StoreTests(FakeHome):
    def test_keep_list_newest_first_and_perms(self):
        import time as _time

        first = self.store.keep(self.source("a.wav"), now=1_000_000)
        second = self.store.keep(self.source("b.wav"), now=1_000_100)
        items = self.store.list()
        self.assertEqual([i.url for i in items], [second, first])
        self.assertEqual(oct(self.store_dir.stat().st_mode)[-3:], "700")
        self.assertEqual(oct(first.stat().st_mode)[-3:], "600")
        stamp = _time.strftime("%Y-%m-%d at %H.%M.%S", _time.localtime(1_000_000))
        self.assertEqual(first.name, f"Dictation {stamp}.wav")

    def test_keep_collision_suffixes(self):
        one = self.store.keep(self.source("a.wav"), now=1_000_000)
        two = self.store.keep(self.source("b.wav"), now=1_000_000)
        self.assertNotEqual(one, two)
        self.assertTrue(two.name.endswith(" 2.wav"))

    def test_prune_expires_old_and_enforces_count(self):
        now = 10_000_000
        for i in range(21):
            self.store.keep(self.source(f"c{i}.wav"), now=now - i * 100)
        urls = [d.url for d in self.store.list()]
        self.assertEqual(len(urls), 20)  # oldest pruned
        self.assertNotIn(urls[-1].name, ["Dictation 1970-01-01 at 00.00.00.wav"])
        # Age expiry removes everything older than 7 days except sparing.
        keep_me = self.store.keep(self.source("new.wav"), now=now)
        self.store.prune(now=now + failed.MAXIMUM_AGE + 1, sparing=keep_me)
        self.assertEqual([d.url for d in self.store.list()], [keep_me])

    def test_prune_byte_cap_spares_just_failed(self):
        now = 5_000_000
        old = self.store.keep(self.source("old.wav", b"x" * 600), now=now - 100)
        new = self.store.keep(self.source("new.wav", b"y" * 600), now=now)
        with mock.patch.object(failed, "MAXIMUM_BYTES", 1000):
            self.store.prune(now=now, sparing=new)
        self.assertTrue(new.exists())
        self.assertFalse(old.exists())

    def test_prune_byte_cap_never_evicts_just_failed_alone(self):
        now = 5_000_000
        big = self.store.keep(self.source("big.wav", b"z" * 2000), now=now)
        with mock.patch.object(failed, "MAXIMUM_BYTES", 1000):
            self.store.prune(now=now, sparing=big)
        self.assertTrue(big.exists())

    def test_remove_is_confined_to_folder(self):
        kept = self.store.keep(self.source("a.wav"), now=1_000_000)
        outside = self.source("outside.wav")
        self.store.remove(outside)
        self.assertTrue(outside.exists())
        self.store.remove(self.store_dir / ".." / "outside.wav")
        self.assertTrue(outside.exists())
        self.store.remove(kept)
        self.assertFalse(kept.exists())

    def test_remove_all_leaves_subfolders_and_hidden_files(self):
        kept = self.store.keep(self.source("a.wav"), now=1_000_000)
        sub = self.store_dir / "sub"
        sub.mkdir(exist_ok=True)
        (sub / "inner.wav").write_bytes(b"x")
        hidden = self.store_dir / ".hidden"
        hidden.write_bytes(b"x")
        self.assertEqual([d.url for d in self.store.list()], [kept])
        self.store.remove_all()
        self.assertFalse(kept.exists())
        self.assertTrue((sub / "inner.wav").exists())
        self.assertTrue(hidden.exists())


class FakeRecorder:
    def __init__(self, path):
        self.path = path

    def start(self):
        return self.path

    def stop(self):
        return self.path

    def discard(self):
        pass


class BoomProvider:
    def transcribe(self, *args):
        raise providers.SpeechError("model unavailable")


class DaemonKeepTests(FakeHome):
    def make_manager(self, save_history=True):
        audio = self.source()
        return daemon.DictationManager(
            Settings(save_history=save_history),
            recorder_factory=lambda: FakeRecorder(audio),
            provider=BoomProvider(),
            deliver_fn=lambda text, window: "copied",
            entries=[],
        )

    def test_failure_keeps_recording_when_history_on(self):
        manager = self.make_manager(save_history=True)
        manager.toggle()
        result = manager.toggle()
        self.assertIn("error", result)
        self.assertIn("kept", result)
        self.assertTrue(Path(result["kept"]).is_file())
        self.assertEqual(len(self.store.list()), 1)

    def test_failure_keeps_nothing_when_history_off(self):
        manager = self.make_manager(save_history=False)
        manager.toggle()
        result = manager.toggle()
        self.assertIn("error", result)
        self.assertNotIn("kept", result)
        self.assertEqual(self.store.list(), [])


class FakeOkProvider:
    def prepare(self, download=False):
        pass

    def transcribe(self, *args):
        return "hello comma world"


class RetryTests(FakeHome):
    def test_retry_transcribes_delivers_and_removes(self):
        import time as _time

        kept = self.store.keep(self.source(), now=_time.time())
        delivered = {}
        with mock.patch.object(cli.providers, "make_provider",
                               return_value=FakeOkProvider()), \
             mock.patch.object(cli.output, "deliver",
                               side_effect=lambda text, **kw: delivered.update(text=text) or _Result()):
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                code = cli.main(["retry"])
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().strip(), "hello, world")
        self.assertEqual(delivered["text"], "hello, world")
        self.assertFalse(kept.exists())
        self.assertEqual(self.store.list(), [])

    def test_retry_failure_keeps_recording(self):
        import time as _time

        kept = self.store.keep(self.source(), now=_time.time())

        class Boom:
            def prepare(self, download=False):
                pass

            def transcribe(self, *args):
                raise providers.SpeechError("still no model")

        with mock.patch.object(cli.providers, "make_provider", return_value=Boom()):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                code = cli.main(["retry"])
        self.assertEqual(code, 1)
        self.assertTrue(kept.exists())

    def test_retry_without_kept_recording_fails_cleanly(self):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["retry"]), 1)

    def test_history_clear_also_removes_kept(self):
        self.store.keep(self.source(), now=1_000_000)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["history", "--clear"]), 0)
        self.assertEqual(self.store.list(), [])


class SymlinkAndCopyTests(FakeHome):
    def test_symlink_in_store_is_not_listed_or_followed(self):
        outside = self.source("outside.wav")
        self.store_dir.mkdir(parents=True, exist_ok=True)
        link = self.store_dir / "link.wav"
        link.symlink_to(outside)
        self.assertEqual(self.store.list(), [])
        self.store.remove_all()
        self.assertTrue(outside.exists())  # target untouched
        self.assertFalse(link.exists())  # the link itself is removed

    def test_remove_through_outside_symlink_is_refused(self):
        kept = self.store.keep(self.source("a.wav"), now=1_000_000)
        outside_dir = self.root / "elsewhere"
        outside_dir.mkdir()
        link = outside_dir / "link.wav"
        link.symlink_to(kept)
        self.store.remove(link)
        self.assertTrue(link.exists())
        self.assertTrue(kept.exists())

    def test_partial_copy_failure_leaves_nothing(self):
        src = self.source("a.wav")

        def boom_copy(source, dest, length=0):
            dest.write(b"partial")
            raise OSError("no space left")

        with mock.patch.object(failed.shutil, "copyfileobj", boom_copy):
            with self.assertRaises(OSError):
                self.store.keep(src, now=1_000_000)
        self.assertEqual(self.store.list(), [])
        # Nothing world-readable was left behind either.
        leftovers = list(self.store_dir.iterdir()) if self.store_dir.exists() else []
        self.assertEqual(leftovers, [])


class CancelKeepTests(FakeHome):
    def test_cancel_then_provider_failure_keeps_nothing(self):
        audio = self.source()
        holder = {}

        class CancelThenBoom:
            def transcribe(self, *args):
                holder["manager"].cancel()
                raise providers.SpeechError("boom")

        manager = daemon.DictationManager(
            Settings(save_history=True),
            recorder_factory=lambda: FakeRecorder(audio),
            provider=CancelThenBoom(),
            deliver_fn=lambda text, window: "copied",
            entries=[],
        )
        holder["manager"] = manager
        manager.toggle()
        result = manager.toggle()
        self.assertEqual(result.get("error"), "cancelled")
        self.assertNotIn("kept", result)
        self.assertEqual(self.store.list(), [])


class RetentionSweepTests(FakeHome):
    def test_retry_sweeps_aged_recording(self):
        import time as _time

        aged = self.store.keep(self.source(), now=_time.time() - failed.MAXIMUM_AGE - 10)
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = cli.main(["retry"])
        self.assertEqual(code, 1)
        self.assertFalse(aged.exists())

    def test_retry_with_history_off_sweeps_and_refuses(self):
        kept = self.store.keep(self.source(), now=1_000_000)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["config", "set", "save_history=false"]), 0)
        self.assertFalse(kept.exists())  # config-off hook already swept
        kept2 = self.store.keep(self.source("b.wav"), now=1_000_000)
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["retry"]), 1)
        self.assertFalse(kept2.exists())  # retry sweep removed it


class _Result:
    value = "copied"


if __name__ == "__main__":
    unittest.main()
