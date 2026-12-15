"""CLI tests with a fake whisper-cli binary on PATH. No network, no mic."""

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from betterwispr_linux import cli
from betterwispr_linux.config import data_dir, models_dir, settings_path

FAKE_WHISPER = '''#!/usr/bin/env python3
import json, sys
from pathlib import Path
args = sys.argv[1:]
prefix = args[args.index("-of") + 1]
Path(prefix + ".argv.json").write_text(json.dumps(args))
Path(prefix + ".txt").write_text("hello comma world", encoding="utf-8")
'''


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old_home = os.environ.get("BETTERWISPR_LINUX_HOME")
        self.old_path = os.environ.get("PATH", "")
        os.environ["BETTERWISPR_LINUX_HOME"] = str(self.root)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "whisper-cli"
        fake.write_text(FAKE_WHISPER, encoding="utf-8")
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        os.environ["PATH"] = f"{bin_dir}:{self.old_path}"
        models_dir().mkdir(parents=True, exist_ok=True)
        (models_dir() / "ggml-base.bin").write_bytes(b"fake model")
        self.wav = self.root / "clip.wav"
        self.wav.write_bytes(b"RIFFfake")

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("BETTERWISPR_LINUX_HOME", None)
        else:
            os.environ["BETTERWISPR_LINUX_HOME"] = self.old_home
        os.environ["PATH"] = self.old_path
        self.tmp.cleanup()

    def test_transcribe_file_cleans_and_prints(self):
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["transcribe-file", str(self.wav), "--language", "en"])
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().strip(), "hello, world")

    def test_transcribe_file_raw_and_missing_file(self):
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["transcribe-file", str(self.wav), "--raw"])
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().strip(), "hello comma world")
        self.assertEqual(cli.main(["transcribe-file", str(self.root / "nope.wav")]), 1)

    def test_list_models_and_unknown_download(self):
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(["list-models"]), 0)
        self.assertIn("base", out.getvalue())
        self.assertEqual(cli.main(["download-model", "no-such-model"]), 1)
        self.assertFalse((models_dir() / "ggml-no-such-model.bin").exists())

    def test_config_set_show_and_bad_key(self):
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(["config", "set", "language=es", "cleanup=none"]), 0)
        self.assertTrue(settings_path().is_file())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["config", "show"]), 0)
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        self.assertEqual((data["language"], data["cleanup"]), ("es", "none"))
        self.assertEqual(cli.main(["config", "set", "api_key=sk-1234"]), 1)

    def test_history_clear_on_empty(self):
        import io
        from contextlib import redirect_stdout

        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["history"]), 0)
            self.assertEqual(cli.main(["history", "--clear"]), 0)

    def test_setup_dry_run_writes_nothing(self):
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(["setup", "--dry-run"]), 0)
        self.assertIn("betterwispr-linux.service", out.getvalue())
        self.assertFalse((data_dir() / "applications").exists())


if __name__ == "__main__":
    unittest.main()


class SetupIconTests(unittest.TestCase):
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

    def test_setup_writes_icon_into_hicolor_theme(self):
        import io
        from contextlib import redirect_stdout

        from betterwispr_linux.config import data_dir

        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["setup"]), 0)
        icon = data_dir() / "icons" / "hicolor" / "scalable" / "apps" / "betterwispr-linux.svg"
        self.assertTrue(icon.is_file())
        self.assertIn("<svg", icon.read_text(encoding="utf-8"))
        desktop = data_dir() / "applications" / "org.betterwispr.linux.desktop"
        self.assertIn("Icon=betterwispr-linux", desktop.read_text(encoding="utf-8"))


class ModesCliTests(unittest.TestCase):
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

    def test_add_list_disable_remove(self):
        import io
        from contextlib import redirect_stdout

        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["modes", "add", "Casual", "--trigger", "casual", "--tone", "casual"]), 0)
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli.main(["modes", "list"]), 0)
            self.assertIn("Casual [on]", out.getvalue())
            self.assertEqual(cli.main(["modes", "disable", "Casual"]), 0)
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli.main(["modes", "list"]), 0)
            self.assertIn("Casual [off]", out.getvalue())
            self.assertEqual(cli.main(["modes", "remove", "Casual"]), 0)
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli.main(["modes", "list"]), 0)
            self.assertIn("No writing modes", out.getvalue())

    def test_add_rejects_unknown_tone(self):
        import io
        from contextlib import redirect_stderr

        # argparse choices reject bad tones before our handler runs.
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                cli.main(["modes", "add", "Loud", "--tone", "shouty"])
