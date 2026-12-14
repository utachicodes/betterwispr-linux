"""Microphone capture to 16 kHz mono s16 WAV, the format whisper-cli wants.

Probe chain (first tool present wins): parecord (PulseAudio and
PipeWire-pulse) -> pw-record (PipeWire) -> arecord -> ffmpeg -f pulse.
Set BETTERWISPR_RECORDER or settings.record_device to override the device;
the tool choice stays a probe, the device is the user's. Stopping sends
SIGINT first so the recorder can finalise its WAV header, then SIGTERM,
then SIGKILL. Whether every recorder finalises cleanly on SIGINT is not
verified on real Linux hardware yet (research/betterwispr-linux-stack.md);
the WAV sanity check below fails loudly instead of transcribing garbage.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import time
import wave
from pathlib import Path


class RecorderError(Exception):
    pass


def recorder_command(tool: str, output: Path, device: str = "default") -> list[str]:
    if tool == "parecord":
        return [
            "parecord", f"--device={device if device != 'default' else '@DEFAULT_SOURCE@'}",
            "--format=s16le", "--rate=16000", "--channels=1",
            "--file-format=wav", str(output),
        ]
    if tool == "pw-record":
        # pw-record records the default source; record_device is not passed
        # (its --target flag takes a node id, not a portable device name).
        return ["pw-record", "--channels=1", "--rate=16000", str(output)]
    if tool == "arecord":
        return [
            "arecord", "-q", "-D", device, "-f", "S16_LE",
            "-r", "16000", "-c", "1", "-t", "wav", str(output),
        ]
    if tool == "ffmpeg":
        return [
            "ffmpeg", "-y", "-v", "error", "-f", "pulse", "-i", device,
            "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(output),
        ]
    raise RecorderError(f"Unknown recorder tool {tool!r}")


PROBE_ORDER = ("parecord", "pw-record", "arecord", "ffmpeg")


def pick_recorder(which=shutil.which) -> str:
    override = os.environ.get("BETTERWISPR_RECORDER")
    if override:
        if override in PROBE_ORDER and which(override):
            return override
        raise RecorderError(
            f"BETTERWISPR_RECORDER={override!r} is not an available recorder "
            f"(tried: {', '.join(PROBE_ORDER)})"
        )
    for tool in PROBE_ORDER:
        if which(tool):
            return tool
    raise RecorderError(
        "No audio recorder found. Install one of: pulseaudio-utils (parecord), "
        "pipewire, alsa-utils (arecord), or ffmpeg."
    )


def wav_seconds(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as handle:
            return handle.getnframes() / max(1, handle.getframerate())
    except (wave.Error, EOFError, OSError) as exc:
        raise RecorderError(f"Recording is not a readable WAV file: {exc}") from exc


class Recorder:
    """Records one dictation to a private temp WAV. Not reusable."""

    def __init__(self, directory: Path, device: str = "default", which=shutil.which,
                 popen=subprocess.Popen):
        self.path = directory / "dictation.wav"
        self.device = device
        self._which = which
        self._popen = popen
        self._process = None
        self.tool = ""

    def start(self) -> Path:
        if self._process is not None:
            raise RecorderError("Recorder is already running.")
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.path.parent, 0o700)
        except OSError:
            pass
        self.tool = pick_recorder(self._which)
        command = recorder_command(self.tool, self.path, self.device)
        self._process = self._popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return self.path

    def stop(self) -> Path:
        process, self._process = self._process, None
        if process is not None:
            try:
                process.send_signal(signal.SIGINT)
            except OSError:
                pass
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)
        if not self.path.is_file() or self.path.stat().st_size <= 44:
            raise RecorderError(
                "Recording produced no audio. Check the microphone "
                "(pactl list short sources) and try again."
            )
        if wav_seconds(self.path) <= 0:
            raise RecorderError(
                "Recording produced no audio. Check the microphone "
                "(pactl list short sources) and try again."
            )
        return self.path

    def discard(self) -> None:
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            process.kill()
            process.wait(timeout=2)
        try:
            self.path.unlink()
        except OSError:
            pass
        try:
            self.path.parent.rmdir()  # only succeeds when the temp dir is empty
        except OSError:
            pass
