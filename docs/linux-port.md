# Linux design and port notes

This fork builds BetterWispr for Linux in `linux/`, based on the upstream
project under `Sources/`. This document states what maps, what does not, and
what is still unverified, so nobody has to guess. Research behind the
platform choices: `research/betterwispr-linux-stack.md` in the workspace
(2026-12-14), with per-claim source URLs.

## Why a new implementation instead of compiling the Swift app

The upstream Swift package is platform-specific by construction (see
`docs/architecture.md`: "Core includes platform frameworks where needed; it
is not a promise of Linux/iOS portability"). The app target is
SwiftUI/AppKit; the speech engines are CoreML (WhisperKit, FluidAudio
Parakeet/Cohere); capture is AVFoundation/CoreAudio including private
process taps; delivery is Accessibility/Carbon; updates are Sparkle; keys
live in Keychain. Swift on Linux has none of these frameworks. What does
port is the deterministic core, and that is exactly what `linux/` ports,
test for test.

## Mapping

| Upstream (`Sources/`) | Linux (`linux/src/betterwispr_linux/`) | Status |
|---|---|---|
| `Transcription/TranscriptCleaner.swift` | `cleaner.py` | Ported. Language detection for automatic mode is a documented word-list heuristic instead of NaturalLanguage; undetectable counts as English, as in Swift. |
| `Transcription/SpokenNumbers.swift` | `numbers.py` | Ported, including Indian grouping and anchors. |
| `Transcription/VoiceCommands.swift` | `commands.py` | Ported. |
| `Transcription/LocalizedSpokenNumbers.swift` | `localized_numbers.py` | Ported with hand-built lexicons for pt/es/fr/de/it/ru/pl (upstream learns words from the system spell-out formatter; Python stdlib has none). Unsupported languages unchanged. Compound de/it words segmented instead of spell-back verified. Separated French forms merged before reading (upstream converts "soixante et onze" to "60 et 11"). |
| `Transcription/CorrectionLearner.swift` (+ rules-only decision mapping from `CorrectionReviewer.swift`) | `correction_learner.py`, `correction_watcher.py` | Ported. No LLM reviewer (upstream itself falls back to rules-only decisions); the field watcher becomes a clipboard watcher after delivery (copy your edited dictation back within ~25 s). |
| `Transcription/EmailDictation.swift` | `email.py` | Ported. Letter class approximated (`[^\W\d_]` for `\p{L}`: letters/marks plus `'’.-`, no digits or underscores). Settings toggle `email_layout`. |
| `Transcription/VocabularyProcessor.swift` + `VocabularyEntry` | `vocabulary.py` | Ported. Boundary class approximates Swift's letter/mark/number/underscore (Devanagari range added; other combining marks are approximated). |
| Pipeline order in `AppModel.transcribe` (cleaner → vocab commands → voice commands → email layout → final vocabulary) | `pipeline.py` | Ported for the Light path. `cleanup=none` still applies commands, as upstream. Writing modes, Chinese script conversion, format mode and the LLM "medium" polish are not in v1. |
| `Speech/SpeechProvider.swift` protocol (prepare(download:) never downloads; explicit selection authorizes the network) | `providers.py` | Same contract. Engines: whisper-cpp (default), faster-whisper (optional), api (explicit only, key from env). No fallback between engines. |
| `Speech/WhisperKitProvider.swift` (CoreML) | whisper.cpp `whisper-cli` subprocess | Replacement, not a port. Long CLI flags (`--output-txt`) per upstream issue #2926; output file verified. |
| `Integrations/TextOutput.swift` (guarded paste, clipboard fallback, session guards) | `output.py` | Same rules, weaker tools. Clipboard first; synthetic Ctrl+V only (xdotool X11, wtype wlroots, ydotool uinput). Clipboard restored after paste when `keeps_copy=false`. |
| Carbon global shortcut (hold/toggle) | Desktop shortcut → `betterwispr-linux toggle`; optional evdev hold (`serve --hotkey hold`) | Toggle is the portable path. Hold needs the `input` group. |
| `Audio/AudioRecorder.swift` (AVFoundation) | `audio.py` probe chain: parecord → pw-record → arecord → ffmpeg, 16 kHz mono s16 WAV | Replacement. Stop sends SIGINT, then SIGTERM, then SIGKILL. |
| `Persistence/` stores (0700/0600, never overwrite unreadable) | `config.py` + `history.py` (XDG dirs) | Same permissions discipline. History is JSONL; raw and final kept distinct. Retention (`HistoryRetention` + clock-trust guard) ported in `history.py`, state in the XDG state dir. |
| `Persistence/FailedDictationStore.swift` | `failed.py` + CLI `retry` | Ported: 20 files / 7 days / 1 GB, oldest first, just-failed spared, folder-confined deletes. No backup-exclusion flag or clock-trust rule (documented in module). Kept only while history is on; retry uses the currently selected engine. |
| `Domain/Meeting.swift` + `Persistence/MeetingStore.swift` | `meetings.py` | Ported, upstream-file compatible (Swift-epoch JSON dates, version-1 wrapper). Markdown dates fixed English instead of current locale; speaker-management mutations/grouping not ported. |
| `Integrations/MCPServer.swift` | `mcp.py` + CLI `mcp` | Ported. Gate is the `mcp_server` setting; off message names the Linux command. Reader over saved files; capture is the `meeting` command (post-hoc v1). |
| `Audio/MeetingRecorder.swift` (ChunkPolicy + chunk writer analysis) | `meeting_capture.py` + CLI `meeting` | Ported policy/gate/speech detection. Post-hoc chunking after recording stops (upstream transcribes live); mic + optional parecord monitor capture, transcribed serially, saved via MeetingStore. No speaker diarization, summaries, calendar or live progress in v1. |
| App lifecycle, capsule, dashboard (SwiftUI) | CLI + daemon socket in `$XDG_RUNTIME_DIR` | No GUI in v1. `setup` writes a systemd user service and `.desktop` entries. |

## Not ported in v1 (roadmap, no fake claims)

- GUI/tray app and onboarding.
- Parakeet and Cohere engines (CoreML-only upstream; Linux candidates:
  Parakeet v2 via sherpa-onnx int8, English-only, ~622 MB encoder —
  research §1c, not verified for v3).
- Meeting capture v2: live chunk transcription while recording,
  speaker diarization, summaries/notes models, calendar naming, Ask.
  v1 records whole files (mic, plus other apps' audio via the
  PulseAudio/PipeWire monitor source), chunks them after the fact with
  the upstream policy, transcribes, and saves.
- Chinese script conversion, writing styles/modes.
- GlobalShortcuts portal hold-to-talk (compositor support varies;
  reliability not verified).
- Live preview / streaming partials.

## Not verified on real Linux hardware yet

1. Microphone recording end to end on a distro desktop (probe-chain WAV
   finalisation on SIGINT per recorder).
2. Synthetic paste behaviour per compositor (expected: clipboard-only on
   GNOME/KDE Wayland by design).
3. `graphical-session.target` availability across desktop environments
   for the systemd unit; the XDG autostart entry is the fallback.
4. Real CPU timings for `ggml-base` whisper.cpp on low-spec machines.
   No timing numbers are claimed anywhere in this fork until measured.

## Rules carried over from upstream

- Built-in transcription is local and the default. An API engine is used
  only when explicitly selected; it is never a fallback.
- Models download only through the explicit `download-model` command.
  Loading an installed model never touches the network.
- API keys are never stored in settings or history. Read from the
  environment variable named in settings.
- A cancelled or stale session result is never delivered. The daemon
  drops results whose generation was cancelled.
- If paste cannot safely reach the focused app, the text stays on the
  clipboard. Focus is never stolen.
- Raw and corrected transcripts stay distinct.
- No invented accuracy claims, benchmarks or manual-test results: a
  thing is "verified" only where a test or CI run is linked.
