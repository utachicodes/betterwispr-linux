"""Meeting capture tests: chunk policy, silence gating, CLI recording
flow with fake recorders, cancel/failure paths."""

import io
import os
import sys
import tempfile
import unittest
from array import array
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from betterwispr_linux import cli, meeting_capture
from betterwispr_linux.config import Settings, load_settings
from betterwispr_linux.meeting_capture import ChunkPolicy, chunk_wav, write_wav_samples
from betterwispr_linux.meetings import MeetingStore


def wav_file(directory: Path, name: str, segments) -> Path:
    samples = array("h")
    for seconds, amplitude in segments:
        samples.extend([amplitude] * int(seconds * 16000))
    path = directory / name
    write_wav_samples(path, samples, 16000)
    return path


class ChunkPolicyTests(unittest.TestCase):
    def test_upstream_boundaries(self):
        policy = ChunkPolicy()
        self.assertFalse(policy.should_rotate(2.9, 5))
        self.assertFalse(policy.should_rotate(3, 0.5))
        self.assertTrue(policy.should_rotate(3, 0.6))
        self.assertTrue(policy.should_rotate(20, 0))


class ChunkingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_speech_bursts_rotate_on_pause(self):
        src = wav_file(self.root, "m.wav", [(2, 12000), (1, 0), (2, 12000), (1, 0), (2, 12000)])
        chunks = chunk_wav(src, "me", self.root / "out")
        self.assertEqual(
            [(round(c.start), round(c.duration), c.has_speech) for c in chunks],
            [(0, 3, True), (3, 3, True), (6, 2, True)])

    def test_silence_chunks_have_no_speech(self):
        src = wav_file(self.root, "s.wav", [(2, 12000), (23, 0)])
        chunks = chunk_wav(src, "them", self.root / "out")
        self.assertTrue(chunks[0].has_speech)
        self.assertTrue(all(not c.has_speech for c in chunks[1:]))
        self.assertGreaterEqual(len(chunks), 3)

    def test_short_blip_is_not_speech(self):
        src = wav_file(self.root, "b.wav", [(0.2, 12000), (2, 0)])
        chunks = chunk_wav(src, "me", self.root / "out")
        self.assertTrue(chunks)
        self.assertFalse(chunks[0].has_speech)

    def test_non_wav_rejected(self):
        bad = self.root / "bad.wav"
        bad.write_bytes(b"not a wav file at all")
        with self.assertRaises(meeting_capture.MeetingCaptureError):
            chunk_wav(bad, "me", self.root / "out")

    def test_truncated_wav_mid_frame_rejected_as_capture_error(self):
        # Regression: a WAV cut mid-frame left an odd trailing byte and
        # array.frombytes raised a bare ValueError past the CLI handler.
        src = wav_file(self.root, "cut.wav", [(1, 12000)])
        data = src.read_bytes()
        src.write_bytes(data[:-1001])
        with self.assertRaises(meeting_capture.MeetingCaptureError):
            chunk_wav(src, "me", self.root / "out")


class FakeRecorder:
    tool = "parecord"

    def __init__(self, wav_path):
        self.path = wav_path
        self.discarded = False

    def start(self):
        return self.path

    def stop(self):
        return self.path

    def discard(self):
        self.discarded = True


class FakeProvider:
    def __init__(self, text="hello from the meeting"):
        self.text = text
        self.calls = []

    def prepare(self, download=False):
        pass

    def transcribe(self, path, language, vocabulary):
        self.calls.append(Path(path).name)
        return self.text


class MeetingCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old = os.environ.get("BETTERWISPR_LINUX_HOME")
        os.environ["BETTERWISPR_LINUX_HOME"] = str(self.root)
        self.mic_wav = wav_file(self.root, "mic.wav", [(2, 12000), (1, 0), (2, 12000)])
        self.mon_wav = wav_file(self.root, "mon.wav", [(1, 12000), (4, 0)])

    def tearDown(self):
        if self.old is None:
            os.environ.pop("BETTERWISPR_LINUX_HOME", None)
        else:
            os.environ["BETTERWISPR_LINUX_HOME"] = self.old
        self.tmp.cleanup()

    def run_meeting(self, provider, system_audio=False, input_fn=lambda: None, title="Standup"):
        args = cli.build_parser().parse_args(
            ["meeting", "--title", title] + (["--system-audio"] if system_audio else []))
        made = []

        def factory(device, directory):
            made.append(device)
            recorder = FakeRecorder(self.mon_wav if device == "@DEFAULT_MONITOR@" else self.mic_wav)
            return recorder

        with mock.patch.object(cli.providers, "make_provider", return_value=provider):
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                code = cli._cmd_meeting(
                    args, Settings(), recorder_factory=factory, input_fn=input_fn)
        return code, out.getvalue(), made

    def test_meeting_saves_mic_only_by_default(self):
        provider = FakeProvider()
        code, out, made = self.run_meeting(provider)
        self.assertEqual(code, 0)
        self.assertNotIn("@DEFAULT_MONITOR@", made)
        meetings, unreadable = MeetingStore().load()
        self.assertEqual(unreadable, [])
        self.assertEqual(len(meetings), 1)
        meeting = meetings[0]
        self.assertEqual(meeting.title, "Standup")
        self.assertEqual([s.speaker for s in meeting.segments], ["me", "me"])
        self.assertTrue(all(s.text for s in meeting.segments))
        self.assertEqual(meeting.duration, 5.0)
        self.assertIn("Standup", out)

    def test_meeting_with_system_audio_merges_speakers_by_start(self):
        # Mic stays silent for the first chunk, so the monitor's first
        # speech chunk genuinely starts the meeting.
        self.mic_wav = wav_file(self.root, "mic-delayed.wav", [(3, 0), (2, 12000)])
        provider = FakeProvider()
        code, _out, made = self.run_meeting(provider, system_audio=True)
        self.assertEqual(code, 0)
        self.assertIn("@DEFAULT_MONITOR@", made)
        meetings, _ = MeetingStore().load()
        speakers = [s.speaker for s in meetings[0].segments]
        self.assertEqual(speakers[0], "them")
        self.assertTrue(all(s == "me" for s in speakers[1:]))

    def test_cancel_discards_and_saves_nothing(self):
        def interrupt():
            raise KeyboardInterrupt

        code, _out, _made = self.run_meeting(FakeProvider(), input_fn=interrupt)
        self.assertEqual(code, 130)
        self.assertEqual(MeetingStore().load(), ([], []))

    def test_chunk_transcription_failure_skips_chunk_not_meeting(self):
        class FlakyProvider(FakeProvider):
            def transcribe(self, path, language, vocabulary):
                self.calls.append(Path(path).name)
                if len(self.calls) == 1:
                    raise cli.providers.SpeechError("chunk boom")
                return self.text

        code, _out, _made = self.run_meeting(FlakyProvider())
        self.assertEqual(code, 0)
        meetings, _ = MeetingStore().load()
        self.assertEqual(len(meetings[0].segments), 1)

    def test_config_set_silence_threshold_round_trips(self):
        # Regression: the float setting was stored as a string by
        # `config set` and Settings.validate() crashed with TypeError.
        args = cli.build_parser().parse_args(
            ["config", "set", "silence_threshold=0.01"])
        with redirect_stdout(io.StringIO()):
            code = cli._cmd_config(args, Settings())
        self.assertEqual(code, 0)
        self.assertEqual(load_settings().silence_threshold, 0.01)

    def test_no_speech_saves_nothing(self):
        self.mic_wav = wav_file(self.root, "quiet.wav", [(3, 0)])
        code, _out, _made = self.run_meeting(FakeProvider())
        self.assertEqual(code, 1)
        self.assertEqual(MeetingStore().load(), ([], []))


if __name__ == "__main__":
    unittest.main()
