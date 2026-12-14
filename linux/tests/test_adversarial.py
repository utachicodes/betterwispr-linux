"""Adversarial regression tests (tester pass, feat/linux-port-v1).

Each test encodes the documented invariant; several FAIL against the
current production code on purpose — they are the repro for the bugs
reported alongside this file. Fix production code, not these tests.
"""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from betterwispr_linux import cleaner, cli, daemon, output, providers  # noqa: E402
from betterwispr_linux.config import Settings, history_path, settings_path  # noqa: E402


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


class ConfigBoolTests(FakeHome):
    def test_config_set_bool_saves_real_bool_and_rejects_junk(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["config", "set", "save_history=false"]), 0)
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        self.assertIs(data["save_history"], False)  # not the truthy string "false"
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["config", "set", "digits=maybe"]), 1)
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        self.assertIs(data["digits"], True)  # rejected value must not be saved


class DoctorTests(FakeHome):
    def test_doctor_names_unknown_engine(self):
        settings_path().parent.mkdir(parents=True, exist_ok=True)
        settings_path().write_text(json.dumps({"engine": "bogus-engine"}), encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["doctor"])
        self.assertEqual(code, 1)
        self.assertIn("bogus-engine", out.getvalue())


class SessionDetectionTests(unittest.TestCase):
    def test_wayland_with_xwayland_display_is_wayland(self):
        # GNOME/KDE set both WAYLAND_DISPLAY and DISPLAY (XWayland).
        env = {"WAYLAND_DISPLAY": "wayland-1", "DISPLAY": ":0"}
        self.assertTrue(output.detect_session(env).is_wayland)

    def test_wayland_auto_never_sends_xdotool_chord(self):
        log = []

        def fake_run(command, input=None, capture_output=False, text=False, timeout=None):
            log.append(list(command))
            return type("R", (), {"returncode": 0, "stdout": "123\n", "stderr": ""})()

        which = lambda n: f"/usr/bin/{n}" if n in ("wl-copy", "wl-paste", "xdotool", "wtype") else None
        result = output.deliver(
            "hi", paste_mode="auto",
            env={"WAYLAND_DISPLAY": "wayland-1", "DISPLAY": ":0"},
            which=which, runner=fake_run)
        self.assertEqual(result, output.OutputResult.COPIED)
        self.assertFalse(any("xdotool" in " ".join(c) for c in log))


class FakeRecorder:
    def start(self):
        return Path("/tmp/f.wav")

    def stop(self):
        return Path("/tmp/f.wav")

    def discard(self):
        pass


class FakeProvider:
    def transcribe(self, path, language, vocabulary):
        return "hello comma world"


class DaemonRobustnessTests(FakeHome):
    def make_manager(self, provider=None, deliver=None):
        return daemon.DictationManager(
            Settings(save_history=False),
            recorder_factory=lambda: FakeRecorder(),
            provider=provider or FakeProvider(),
            deliver_fn=deliver or (lambda text, window: "copied"),
            entries=[],
        )

    def test_malformed_non_dict_request_is_error_not_crash(self):
        reply = daemon._dispatch(self.make_manager(), [])
        self.assertIn("error", reply)

    def test_delivery_failure_returns_error_dict_not_raise(self):
        def boom(text, window):
            raise output.OutputError("no clipboard tool")

        manager = self.make_manager(deliver=boom)
        manager.toggle()
        result = manager.toggle()  # must surface {"error": ...}, never kill serve()
        self.assertIn("error", result)
        self.assertIn("clipboard", result["error"])

    def test_provider_oserror_returns_error_dict_not_raise(self):
        class Vanished:
            def transcribe(self, *args):
                raise FileNotFoundError("whisper-cli vanished")

        manager = self.make_manager(provider=Vanished())
        manager.toggle()
        self.assertIn("error", manager.toggle())

    def test_second_finish_without_recording_does_not_assert(self):
        manager = self.make_manager()
        manager.toggle()
        self.assertEqual(manager._finish()["text"], "hello, world")
        self.assertIn("error", manager._finish())  # AssertionError today


class ProviderRobustnessTests(FakeHome):
    def test_api_malformed_json_is_speech_error(self):
        class FakeResp:
            def read(self):
                return b"not json"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        os.environ["BW_TEST_KEY"] = "secret"
        self.addCleanup(lambda: os.environ.pop("BW_TEST_KEY", None))
        wav = Path(self.tmp.name) / "a.wav"
        wav.write_bytes(b"RIFF")
        api = providers.ApiSpeechProvider(
            Settings(engine="api", api_endpoint="https://x.invalid/v1", api_key_env="BW_TEST_KEY"),
            opener=lambda req, timeout=None: FakeResp())
        with self.assertRaises(providers.SpeechError):
            api.transcribe(wav, "en", [])

    def test_whisper_cpp_absolute_missing_binary_fails_prepare(self):
        models = Path(self.tmp.name) / "models"
        models.mkdir()
        (models / "ggml-base.bin").write_bytes(b"fake")
        provider = providers.WhisperCppProvider(
            Settings(model="ggml-base.bin", whisper_cpp_bin="/nonexistent/whisper-cli-xyz"),
            which=lambda name: "/usr/bin/whisper-cli", models=models)
        with self.assertRaises(providers.SpeechError):
            provider.prepare()

    def test_failed_download_leaves_no_partial_model(self):
        class BadResp:
            def __init__(self):
                self.calls = 0

            def read(self, size=-1):
                self.calls += 1
                if self.calls == 1:
                    return b"partial-model-bytes"
                raise OSError("connection dropped mid-download")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        dest = Path(self.tmp.name) / "models"
        with self.assertRaises((OSError, providers.SpeechError)):
            providers.download_model(
                "base", destination=dest,
                opener=lambda url, timeout=None: BadResp())
        # A truncated file at the final path looks "installed" to prepare().
        self.assertFalse((dest / "ggml-base.bin").exists())


class HistoryCliTests(FakeHome):
    def test_history_clear_failure_is_not_reported_as_cleared(self):
        history_path().mkdir(parents=True)  # unlink() will fail on a directory
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = cli.main(["history", "--clear"])
        self.assertNotEqual(code, 0)


class CleanerScriptTests(unittest.TestCase):
    def test_arabic_is_not_treated_as_english(self):
        text = "uh مرحبا بالعالم"
        self.assertEqual(cleaner.clean(text, None), text)


if __name__ == "__main__":
    unittest.main()
