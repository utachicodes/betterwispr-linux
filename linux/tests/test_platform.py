"""Config, providers, audio commands, output delivery, daemon session,
history and pipeline tests. Platform tools are faked; nothing here needs
a Linux desktop, a microphone or a network."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from betterwispr_linux import audio, daemon, history, output, pipeline, providers
from betterwispr_linux.config import Settings, load_settings, load_vocabulary, save_settings
from betterwispr_linux.vocabulary import VocabularyEntry, apply as vocab_apply


class VocabWholeWordTests(unittest.TestCase):
    def test_whole_words_no_cascade_literal_replacement(self):
        entries = [
            VocabularyEntry("better whisper", "BetterWispr"),
            VocabularyEntry("BetterWispr", "wrong"),
            VocabularyEntry("café", "Café"),
            VocabularyEntry("cat", "$1\\dog"),
        ]
        self.assertEqual(
            vocab_apply(entries, "better whisper at café, not cafés. cat scatter"),
            "BetterWispr at Café, not cafés. $1\\dog scatter")

    def test_unicode_boundary_script(self):
        self.assertEqual(
            vocab_apply([VocabularyEntry("ह", "wrong")], "हिंदी"), "हिंदी")


class PipelineTests(unittest.TestCase):
    def test_order_and_raw_distinct(self):
        entries = [VocabularyEntry("Coma", "comma"),
                   VocabularyEntry("better whisper", "BetterWispr")]
        prepared = pipeline.prepare(
            "uh better whisper, Coma, ship it", language="en", entries=entries)
        self.assertEqual(prepared.raw, "uh better whisper, Coma, ship it")
        self.assertEqual(prepared.text, "BetterWispr, ship it")
        self.assertEqual(prepared.vocabulary_fixes, 2)

    def test_cleanup_none_still_applies_commands(self):
        prepared = pipeline.prepare("hello comma world", language="auto", cleanup="none")
        self.assertEqual(prepared.text, "hello, world")

    def test_explicit_non_english_skips_voice_commands_but_localizes_numbers(self):
        # Voice commands are English-only, but localized spoken numbers
        # still apply for an explicit non-English language (upstream order).
        prepared = pipeline.prepare("zwei Katzen, bitte", language="de")
        self.assertEqual(prepared.text, "2 Katzen, bitte")


class FakeHome:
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


class ConfigTests(FakeHome, unittest.TestCase):
    def test_round_trip_and_defaults(self):
        settings = Settings()
        self.assertEqual(settings.engine, "whisper-cpp")
        settings.language = "es"
        settings.cleanup = "none"
        save_settings(settings)
        loaded = load_settings()
        self.assertEqual((loaded.language, loaded.cleanup, loaded.engine),
                         ("es", "none", "whisper-cpp"))

    def test_corrupt_settings_fall_back_to_defaults(self):
        from betterwispr_linux.config import settings_path
        settings_path().parent.mkdir(parents=True, exist_ok=True)
        settings_path().write_text("not json", encoding="utf-8")
        self.assertEqual(load_settings().engine, "whisper-cpp")

    def test_api_needs_endpoint_and_validate(self):
        settings = Settings(engine="api")
        self.assertTrue(any("api_endpoint" in e for e in settings.validate()))
        settings.api_endpoint = "https://example.invalid/v1/audio/transcriptions"
        self.assertEqual(settings.validate(), [])

    def test_engine_language(self):
        self.assertIsNone(Settings(language="auto").engine_language())
        self.assertEqual(Settings(language="pt-BR").engine_language(), "pt")

    def test_vocabulary_file(self):
        from betterwispr_linux.config import vocabulary_path
        vocabulary_path().parent.mkdir(parents=True, exist_ok=True)
        vocabulary_path().write_text(json.dumps(
            [{"phrase": "Coma", "replacement": "comma"}, {"bad": 1}, "x"]), encoding="utf-8")
        self.assertEqual(load_vocabulary(), [VocabularyEntry("Coma", "comma")])


class WhisperCppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.models = Path(self.tmp.name) / "models"
        self.models.mkdir()
        (self.models / "ggml-base.bin").write_bytes(b"fake")
        self.settings = Settings(model="ggml-base.bin")

    def tearDown(self):
        self.tmp.cleanup()

    def test_command_shape(self):
        provider = providers.WhisperCppProvider(
            self.settings, which=lambda name: "/usr/bin/whisper-cli", models=self.models)
        command = provider.build_command(
            Path("/tmp/a.wav"), None, ["BetterWispr"], Path("/tmp/out"))
        self.assertIn("--output-txt", command)
        self.assertIn("--no-timestamps", command)
        self.assertNotIn("-otxt", command)
        self.assertEqual(command[command.index("-l") + 1], "auto")
        self.assertEqual(command[command.index("-p") + 1], "BetterWispr")
        self.assertEqual(command[command.index("-m") + 1], str(self.models / "ggml-base.bin"))

    def test_prepare_missing_model_never_downloads(self):
        settings = Settings(model="ggml-small.en.bin")
        calls = []
        provider = providers.WhisperCppProvider(
            settings, runner=lambda *a, **k: calls.append(a),
            which=lambda name: "/usr/bin/whisper-cli", models=self.models)
        with self.assertRaises(providers.ModelNotInstalled):
            provider.prepare(download=False)
        self.assertEqual(calls, [])

    def test_transcribe_reads_txt_output(self):
        def fake_run(command, **kwargs):
            prefix = Path(command[command.index("-of") + 1])
            prefix.with_suffix(".txt").write_text("hello comma world\n", encoding="utf-8")
            return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        provider = providers.WhisperCppProvider(
            self.settings, runner=fake_run,
            which=lambda name: "/usr/bin/whisper-cli", models=self.models)
        self.assertEqual(
            provider.transcribe(Path("/tmp/a.wav"), "en", []), "hello comma world")

    def test_transcribe_failure_is_error_not_fallback(self):
        def fake_run(command, **kwargs):
            return type("R", (), {"returncode": 1, "stdout": "", "stderr": "boom"})()

        provider = providers.WhisperCppProvider(
            self.settings, runner=fake_run,
            which=lambda name: "/usr/bin/whisper-cli", models=self.models)
        with self.assertRaises(providers.SpeechError):
            provider.transcribe(Path("/tmp/a.wav"), "en", [])


class ApiProviderTests(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.get("BW_TEST_KEY")
        os.environ["BW_TEST_KEY"] = "secret"

    def tearDown(self):
        if self.old is None:
            os.environ.pop("BW_TEST_KEY", None)
        else:
            os.environ["BW_TEST_KEY"] = self.old

    def test_request_and_key_from_env(self):
        captured = {}

        class FakeResponse:
            def read(self):
                return json.dumps({"text": " hi there "}).encode()

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def opener(request, timeout=None):
            captured["request"] = request
            return FakeResponse()

        settings = Settings(
            engine="api",
            api_endpoint="https://example.invalid/v1/audio/transcriptions",
            api_key_env="BW_TEST_KEY",
        )
        provider = providers.ApiSpeechProvider(settings, opener=opener)
        with tempfile.NamedTemporaryFile(suffix=".wav") as handle:
            handle.write(b"RIFFfake")
            handle.flush()
            self.assertEqual(provider.transcribe(Path(handle.name), "en", []), "hi there")
        request = captured["request"]
        self.assertEqual(request.headers["Authorization"], "Bearer secret")
        self.assertIn(b"whisper-1", request.data)

    def test_missing_key_fails_before_any_request(self):
        os.environ.pop("BW_TEST_KEY")
        calls = []
        settings = Settings(engine="api", api_endpoint="https://x.invalid",
                            api_key_env="BW_TEST_KEY")
        provider = providers.ApiSpeechProvider(settings, opener=lambda *a, **k: calls.append(a))
        with self.assertRaises(providers.SpeechError):
            provider.prepare()
        self.assertEqual(calls, [])


class AudioCommandTests(unittest.TestCase):
    def test_probe_chain_shapes(self):
        out = Path("/tmp/rec.wav")
        for tool in ("parecord", "pw-record", "arecord", "ffmpeg"):
            command = audio.recorder_command(tool, out)
            self.assertTrue(any("16000" in part for part in command), command)
            self.assertEqual(command[-1], str(out))

    def test_pick_recorder_first_present_and_override(self):
        self.assertEqual(audio.pick_recorder(which=lambda n: "/bin/arecord" if n == "arecord" else None),
                         "arecord")
        with self.assertRaises(audio.RecorderError):
            audio.pick_recorder(which=lambda n: None)


class FakeClipboard:
    """Stateful fake runner: clipboard dict + chord/window log."""

    def __init__(self, clip="old", window="123"):
        self.clip = clip
        self.window = window
        self.log = []

    def __call__(self, command, input=None, capture_output=False, text=False, timeout=None):
        self.log.append((list(command), input))
        result = type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
        joined = " ".join(command)
        if "getactivewindow" in joined:
            result.stdout = self.window + "\n"
        elif "wl-paste" in joined or "-o" in command or "--clipboard --output" in joined:
            result.stdout = self.clip
        elif "wl-copy" in joined or "xclip" in joined or "xsel --clipboard --input" in joined:
            self.clip = input or ""
        return result


def which_from(*names):
    return lambda name: f"/usr/bin/{name}" if name in names else None


class OutputTests(unittest.TestCase):
    def test_wayland_auto_is_clipboard_only(self):
        fake = FakeClipboard()
        result = output.deliver(
            "hello", paste_mode="auto", env={"WAYLAND_DISPLAY": "wayland-0"},
            which=which_from("wl-copy", "wl-paste", "wtype"), runner=fake)
        self.assertEqual(result, output.OutputResult.COPIED)
        self.assertEqual(fake.clip, "hello")
        self.assertFalse(any("wtype" in " ".join(c) for c, _ in fake.log))

    def test_wayland_type_opt_in_sends_chord(self):
        fake = FakeClipboard()
        result = output.deliver(
            "hello", paste_mode="type", env={"WAYLAND_DISPLAY": "wayland-0"},
            which=which_from("wl-copy", "wtype"), runner=fake)
        self.assertEqual(result, output.OutputResult.PASTED)
        self.assertTrue(any("wtype" in " ".join(c) for c, _ in fake.log))

    def test_x11_paste_when_window_matches(self):
        fake = FakeClipboard(window="123")
        result = output.deliver(
            "hello", paste_mode="auto", expected_window="123",
            env={"DISPLAY": ":0"},
            which=which_from("xclip", "xdotool"), runner=fake)
        self.assertEqual(result, output.OutputResult.PASTED)
        self.assertTrue(any("xdotool" in " ".join(c) and "ctrl+v" in " ".join(c) for c, _ in fake.log))

    def test_x11_window_changed_falls_back_to_clipboard(self):
        fake = FakeClipboard(window="999")
        result = output.deliver(
            "hello", paste_mode="auto", expected_window="123",
            env={"DISPLAY": ":0"},
            which=which_from("xclip", "xdotool"), runner=fake)
        self.assertEqual(result, output.OutputResult.COPIED_FOR_MANUAL_PASTE)
        self.assertEqual(fake.clip, "hello")
        self.assertFalse(any("ctrl+v" in " ".join(c) for c, _ in fake.log))

    def test_clipboard_restored_after_paste_when_not_keeps_copy(self):
        fake = FakeClipboard(clip="old text", window="123")
        result = output.deliver(
            "new text", paste_mode="auto", keeps_copy=False, expected_window="123",
            env={"DISPLAY": ":0"}, which=which_from("xclip", "xdotool"),
            runner=fake, restore_delay=0.05)
        self.assertEqual(result, output.OutputResult.PASTED)
        time.sleep(0.3)
        self.assertEqual(fake.clip, "old text")

    def test_no_clipboard_tool_is_error(self):
        with self.assertRaises(output.OutputError):
            output.deliver("hello", env={"DISPLAY": ":0"},
                           which=which_from(), runner=FakeClipboard())


class FakeRecorder:
    def __init__(self):
        self.started = False
        self.discarded = False

    def start(self):
        self.started = True
        return Path("/tmp/fake.wav")

    def stop(self):
        return Path("/tmp/fake.wav")

    def discard(self):
        self.discarded = True


class FakeProvider:
    def __init__(self, text="hello comma world", during=None):
        self.text = text
        self.during = during

    def transcribe(self, path, language, vocabulary):
        if self.during:
            self.during()
        return self.text


class DaemonTests(FakeHome, unittest.TestCase):
    def make_manager(self, provider=None):
        delivered = {}
        holder = {}

        def make_recorder():
            recorder = FakeRecorder()
            holder["recorder"] = recorder
            return recorder

        def deliver(text, window):
            delivered["text"] = text
            return "copied"

        manager = daemon.DictationManager(
            Settings(save_history=True),
            recorder_factory=make_recorder,
            provider=provider or FakeProvider(),
            deliver_fn=deliver,
            entries=[],
        )
        return manager, delivered, holder

    def test_toggle_round_trip_delivers_cleaned_and_saves_history(self):
        manager, delivered, _holder = self.make_manager()
        self.assertEqual(manager.toggle()["state"], "recording")
        result = manager.toggle()
        self.assertEqual(result["text"], "hello, world")
        self.assertEqual(delivered["text"], "hello, world")
        entries = history.load_entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual((entries[0].raw, entries[0].text),
                         ("hello comma world", "hello, world"))

    def test_cancel_during_transcription_drops_result(self):
        holder = {}
        manager, delivered, rec_holder = self.make_manager()
        provider = FakeProvider(during=lambda: manager.cancel())
        manager._provider = provider
        manager.toggle()
        result = manager.toggle()
        self.assertIn("error", result)
        self.assertEqual(delivered, {})

    def test_cancel_discards_recording(self):
        manager, delivered, holder = self.make_manager()
        manager.toggle()
        manager.cancel()
        self.assertTrue(holder["recorder"].discarded)
        self.assertEqual(manager.status()["state"], "idle")
        self.assertEqual(delivered, {})

    def test_provider_error_never_delivers(self):
        class Boom:
            def transcribe(self, *a):
                raise providers.SpeechError("no model")

        manager, delivered, _holder = self.make_manager(provider=Boom())
        manager.toggle()
        result = manager.toggle()
        self.assertIn("no model", result["error"])
        self.assertEqual(delivered, {})


class SocketTests(FakeHome, unittest.TestCase):
    def test_toggle_over_real_socket(self):
        import threading

        delivered = {}
        manager = daemon.DictationManager(
            Settings(save_history=False),
            recorder_factory=lambda: FakeRecorder(),
            provider=FakeProvider(),
            deliver_fn=lambda text, window: delivered.update(text=text) or "copied",
            entries=[],
        )

        def run_server():
            try:
                daemon.serve(manager)
            except SystemExit:
                pass

        thread = threading.Thread(target=run_server, daemon=True)
        thread.start()
        deadline = time.monotonic() + 5
        while not daemon.is_running() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(daemon.is_running())
        self.assertEqual(daemon.send_command("status")["state"], "idle")
        self.assertEqual(daemon.send_command("toggle")["state"], "recording")
        reply = daemon.send_command("toggle")
        self.assertEqual(reply["text"], "hello, world")
        self.assertEqual(delivered["text"], "hello, world")
        self.assertEqual(daemon.send_command("nonsense").get("error") is not None, True)


class HistoryTests(FakeHome, unittest.TestCase):
    def test_append_load_clear_and_corrupt_line(self):
        entry = history.now_entry("raw, uh", "raw", "whisper-cpp", None)
        history.append_entry(entry)
        from betterwispr_linux.config import history_path
        with history_path().open("a", encoding="utf-8") as handle:
            handle.write("not json\n")
        loaded = history.load_entries()
        self.assertEqual(len(loaded), 1)
        self.assertEqual(oct(history_path().stat().st_mode)[-3:], "600")
        self.assertTrue(history.clear())
        self.assertEqual(history.load_entries(), [])


if __name__ == "__main__":
    unittest.main()
