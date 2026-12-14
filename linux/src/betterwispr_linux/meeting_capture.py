"""Meeting chunking and capture. Ported from upstream
MeetingRecorder.swift's ChunkPolicy and MeetingChunkWriter analysis.

Upstream transcribes chunk files while recording. Linux v1 records the
whole meeting first, then cuts chunks from the finished WAV files with
the same policy and silence gate, transcribes them in start order, and
saves one Meeting. Live transcription during recording, speaker
diarization, summaries and calendar naming are not ported yet.

Chunking analysis (post-hoc, slice by slice, same constants as upstream):
20 ms slices; a slice is speech when its RMS is at or above
max(threshold, noise_floor * 10^(10/20)), where the noise floor is the
20th percentile of the last 500 slices (only once 150 slices = 3 s have
been seen). A chunk rotates at the synthesized boundaries when the
policy says so: at 20 s, or after 3 s with 0.6 s of trailing silence.
A chunk has speech when at least 0.3 s of it is active and it lasts at
least 0.5 s; speechless chunks are discarded by the caller, unread.
"""

from __future__ import annotations

import math
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path


class MeetingCaptureError(Exception):
    pass


@dataclass(frozen=True)
class ChunkPolicy:
    minimum: float = 3.0
    maximum: float = 20.0
    pause: float = 0.6

    def should_rotate(self, duration: float, trailing_silence: float) -> bool:
        return duration >= self.maximum or (
            duration >= self.minimum and trailing_silence >= self.pause
        )


@dataclass
class MeetingAudioChunk:
    url: Path
    speaker: str  # "me" | "them"
    start: float
    duration: float
    has_speech: bool


def read_wav_samples(path: Path) -> tuple[array, int]:
    try:
        with wave.open(str(path), "rb") as handle:
            if handle.getsampwidth() != 2 or handle.getnchannels() != 1:
                raise MeetingCaptureError(
                    "Meeting recording is not mono 16-bit WAV; "
                    "check the recorder settings."
                )
            rate = handle.getframerate()
            if rate <= 0:
                raise MeetingCaptureError("WAV file has no valid sample rate.")
            frames = handle.readframes(handle.getnframes())
    except (wave.Error, EOFError, OSError) as exc:
        raise MeetingCaptureError(f"Recording is not a readable WAV file: {exc}") from exc
    if len(frames) % 2:
        raise MeetingCaptureError(
            "Recording is truncated (partial sample at end of WAV file).")
    samples = array("h")
    try:
        samples.frombytes(frames)
    except ValueError as exc:
        raise MeetingCaptureError(
            "Recording is truncated (partial sample at end of WAV file).") from exc
    if sys_byteorder_is_big_endian():
        samples.byteswap()
    return samples, rate


def sys_byteorder_is_big_endian() -> bool:
    import sys

    return sys.byteorder == "big"


def write_wav_samples(path: Path, samples: array, rate: int) -> None:
    data = samples
    if sys_byteorder_is_big_endian():
        data = array("h", samples)
        data.byteswap()
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(data.tobytes())


def _slice_rms(samples: array, start: int, count: int) -> float:
    if count <= 0:
        return 0.0
    total = 0
    for value in samples[start:start + count]:
        total += value * value
    return math.sqrt(total / count) / 32768.0


def chunk_wav(
    source: Path,
    speaker: str,
    output_dir: Path,
    threshold: float = 0.002,
    policy: ChunkPolicy = ChunkPolicy(),
) -> list[MeetingAudioChunk]:
    """Cuts one mono WAV recording into policy chunks in `output_dir`."""
    output_dir.mkdir(parents=True, exist_ok=True)
    samples, rate = read_wav_samples(source)
    slice_frames = max(1, int(rate * 0.02))
    gate_threshold = threshold if math.isfinite(threshold) and threshold > 0 else 0.002
    speech_over_noise = 10 ** (10 / 20)

    chunks: list[MeetingAudioChunk] = []
    recent_levels: list[float] = []
    frames_in_chunk = 0
    active_frames = 0
    silent_frames = 0
    chunk_start_frame = 0
    index = 0

    def noise_floor() -> float:
        if len(recent_levels) < 150:
            return 0.0
        return sorted(recent_levels)[len(recent_levels) // 5]

    def close_chunk(end_frame: int) -> None:
        nonlocal frames_in_chunk, active_frames, silent_frames, chunk_start_frame
        duration = frames_in_chunk / rate
        if frames_in_chunk > 0:
            start_seconds = chunk_start_frame / rate
            url = output_dir / f"{speaker}-{start_seconds:.2f}.wav"
            suffix = 2
            stem = url.stem
            while url.exists():
                url = output_dir / f"{stem} ({suffix}).wav"
                suffix += 1
            write_wav_samples(
                url, samples[chunk_start_frame:end_frame], rate)
            chunks.append(MeetingAudioChunk(
                url=url,
                speaker=speaker,
                start=start_seconds,
                duration=duration,
                has_speech=(active_frames / rate) >= 0.3 and duration >= 0.5,
            ))
        frames_in_chunk = 0
        active_frames = 0
        silent_frames = 0
        chunk_start_frame = end_frame

    while index < len(samples):
        count = min(slice_frames, len(samples) - index)
        rms = _slice_rms(samples, index, count)
        gate = max(gate_threshold, noise_floor() * speech_over_noise)
        recent_levels.append(rms)
        if len(recent_levels) > 500:
            del recent_levels[:len(recent_levels) - 500]
        frames_in_chunk += count
        if rms >= gate:
            active_frames += count
            silent_frames = 0
        else:
            silent_frames += count
        index += count
        if policy.should_rotate(
            frames_in_chunk / rate, silent_frames / rate
        ):
            close_chunk(index)
    close_chunk(len(samples))
    return chunks
