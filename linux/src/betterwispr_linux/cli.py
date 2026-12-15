"""Command line. Mirrors the upstream CLI surface where it maps:
list-models, download-model (explicit only), transcribe-file.
Linux adds the session commands a desktop shortcut needs: serve, toggle,
cancel, status, plus doctor, history, config and setup.
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import audio, calendar_match, cleaner, daemon, dashboard, diarize, history, hotkey, meeting_capture, meeting_notes, output, pipeline, portal_hold, providers, system_checks, tray
from .meetings import Meeting, MeetingSegment, MeetingStore
from .failed import FailedDictationStore, enforce_retention
from .config import (
    Settings,
    config_dir,
    data_dir,
    load_settings,
    load_vocabulary,
    load_writing_modes,
    save_settings,
    save_writing_modes,
    settings_path,
    state_dir,
)
from .modes import CLEANUP_LEVELS as MODE_CLEANUP_LEVELS, WritingMode
from .styles import TONES
from .providers import MODEL_CATALOG, SpeechError
from .vocabulary import VocabularyEntry, apply as vocabulary_apply, hints

USAGE = """BetterWispr for Linux: local dictation, hold nothing, toggle a shortcut.

Commands:
  doctor                     Check recorders, engines, clipboard tools and permissions
  list-models                List whisper.cpp models download-model can install
  download-model NAME        Download a model into the data dir (the only download)
  transcribe-file PATH       Transcribe an audio file and print the cleaned text
  dictate-once               Record until Enter, then transcribe and deliver
  retry [PATH]               Transcribe the newest kept failed dictation
  serve [--hotkey hold]      Run the daemon (systemd user service or autostart)
  toggle                     Start dictation, or stop and deliver. Bind this to a shortcut
  cancel                     Discard the current recording
  status                     Show daemon state
  history [--limit N]        Print saved dictations (--clear deletes them)
  mcp                        Serve saved meetings over MCP on stdio (read-only)
  meeting [--title T] [--system-audio]  Record a meeting, transcribe it, save it
  config show                Print settings
  config set KEY=VALUE ...   Change settings (api keys are never stored here)
  modes list|add|remove|enable|disable  Manage writing modes (trigger words, cleanup, tone)
  meetings list|show|notes|ask|rename|assign|merge|rename-speaker|split|diarize|calendar|delete  Work on saved meetings
  dashboard [--port N]         Read-only local web view of saved meetings (loopback only)
  tray                         Desktop tray icon (needs PyGObject/AppIndicator)
  setup                      Write the systemd user unit and .desktop entries

Engines: whisper-cpp (default, local), faster-whisper (local, optional pip
package), api (only when you set engine=api; audio goes to your endpoint).
No engine ever falls back to another.
Run with --help on a command for its options.
"""


def _fail(message: str) -> int:
    print(f"BetterWispr: {message}", file=sys.stderr)
    return 1


def _sweep_quiet(settings: Settings) -> None:
    """Retention sweep that can never kill the command it rides along with."""
    try:
        history.sweep_history(settings.history_retention)
    except Exception as exc:
        print(f"BetterWispr: history retention sweep skipped: {exc}", file=sys.stderr)


def _model_override(settings: Settings, model: str | None) -> Settings:
    if not model:
        return settings
    override = dataclasses.replace(settings)
    if "/" in model or model.endswith(".bin"):
        override.model = model
    else:
        override.model = f"ggml-{model}.bin"
    return override


def _cmd_doctor(settings: Settings) -> int:
    problems = 0

    def line(ok: bool, label: str, remedy: str = "") -> None:
        nonlocal problems
        if not ok:
            problems += 1
        print(f"{'ok      ' if ok else 'missing '}{label}" + ("" if ok else f"\n        {remedy}"))

    line(sys.version_info >= (3, 9), f"Python {sys.version.split()[0]}")
    try:
        tool = audio.pick_recorder()
        line(True, f"Recorder: {tool}")
    except audio.RecorderError as exc:
        line(False, "Recorder: none found", str(exc))

    provider_ready = False
    if settings.engine == "whisper-cpp":
        probe = providers.WhisperCppProvider(settings)
        binary = probe.binary()
        line(binary is not None, f"whisper.cpp binary: {binary or 'not found'}",
             "Install whisper-cli (build whisper.cpp or your distro package), "
             "or set engine=faster-whisper.")
        model_ok = probe.model_path().is_file()
        line(model_ok, f"Model: {probe.model_path()}",
             f"Run: betterwispr-linux download-model {settings.model.removeprefix('ggml-').removesuffix('.bin')}")
        provider_ready = binary is not None and model_ok
    elif settings.engine == "faster-whisper":
        try:
            providers.FasterWhisperProvider(settings).prepare()
            line(True, f"faster-whisper: model {settings.faster_whisper_model} cached locally")
            provider_ready = True
        except SpeechError as exc:
            line(False, "faster-whisper: not ready", str(exc))
    elif settings.engine == "api":
        line(bool(settings.api_endpoint), "API endpoint configured",
             "Set api_endpoint in config (audio is sent there).")
        line(bool(os.environ.get(settings.api_key_env)),
             f"API key env var {settings.api_key_env} is set",
             f"Export {settings.api_key_env} in your shell/systemd environment.")
        provider_ready = bool(settings.api_endpoint and os.environ.get(settings.api_key_env))
    else:
        line(False, f"Engine: {settings.engine} (unknown)",
             "Choose whisper-cpp, faster-whisper or api in settings.")

    session = output.detect_session()
    set_cmd, _get_cmd = output.clipboard_tools(session.is_wayland)
    line(set_cmd is not None,
         f"Clipboard tool ({'Wayland' if session.is_wayland else 'X11'} session)",
         "Install wl-clipboard (Wayland) or xclip/xsel (X11).")
    chord = output.paste_chord_command(session.is_wayland)
    print(f"info    {'Synthetic Ctrl+V: ' + ' '.join(chord) if chord else 'Synthetic Ctrl+V: unavailable, clipboard-only delivery'}")
    if settings.paste_mode == "auto" and session.is_wayland:
        print("info    paste_mode=auto on Wayland copies to the clipboard only; "
              "set paste_mode=type to try synthetic Ctrl+V where supported.")
    socket_dir = daemon.socket_path().parent
    try:
        socket_dir.mkdir(parents=True, exist_ok=True)
        probe = socket_dir / ".doctor-probe"
        probe.write_text("", encoding="utf-8")
        probe.unlink(missing_ok=True)
        line(True, f"Daemon socket dir writable: {socket_dir}")
    except OSError as exc:
        line(False, f"Daemon socket dir writable: {socket_dir}", str(exc))
    def optional(ok: bool, label: str, remedy: str = "") -> None:
        # Optional upgrades never fail doctor; they are reported with remedies.
        print(f"{'ok      ' if ok else 'info    '}{label}" + ("" if ok else f"\n        {remedy}"))

    devices = system_checks.readable_input_devices()
    grouped = system_checks.in_input_group()
    optional(bool(devices), "Evdev hold-to-talk: readable input device"
             if devices else "Evdev hold-to-talk: no readable /dev/input/event* device",
             "Join the `input` group and re-login, or install the uaccess udev rule "
             "(see system_checks.UDEV_RULE in docs/linux-port.md). The toggle "
             "shortcut needs neither.")
    if devices and not grouped:
        print("info    (readable via ACL/uaccess rather than the input group; hold-to-talk can work)")
    portal = system_checks.portal_status()
    optional(portal["ready"], "GlobalShortcuts portal (hold-to-talk without evdev)"
             if portal["ready"] else "GlobalShortcuts portal: not usable here",
             "; ".join(portal["missing"]))
    notify = system_checks.notify_status()
    optional(notify["ready"], "Desktop notifications (notify-send)" if notify["ready"]
             else "Desktop notifications: notify-send not found",
             "; ".join(notify["missing"]))
    if problems:
        print(f"\ndoctor: {problems} problem(s). Dictation needs a recorder, a ready engine and a clipboard tool.")
        return 1
    print("\ndoctor: ready." if provider_ready else "\ndoctor: tools present, but the selected engine is not ready (see above).")
    return 0 if provider_ready else 1


def _cmd_transcribe_file(args, settings: Settings) -> int:
    path = Path(args.path).expanduser()
    if not path.is_file():
        return _fail(f"No such audio file: {path}")
    if args.cleanup not in (None, "none", "light"):
        return _fail("--cleanup must be none or light")
    settings = _model_override(settings, args.model)
    if args.engine:
        settings = dataclasses.replace(settings, engine=args.engine)
    errors = settings.validate()
    if errors:
        return _fail("; ".join(errors))
    entries = load_vocabulary()
    given = [v.strip() for v in (args.vocabulary or "").split(",") if v.strip()]
    try:
        provider = providers.make_provider(settings)
        provider.prepare()
        started = time.monotonic()
        raw = provider.transcribe(path, settings.engine_language(), given + hints(entries))
    except SpeechError as exc:
        return _fail(str(exc))
    if args.raw:
        print(raw)
    else:
        prepared = pipeline.prepare_with_settings(
            raw, settings, entries, cleanup=args.cleanup or None)
        print(prepared.text)
    print(f"Completed in {time.monotonic() - started:.1f}s.", file=sys.stderr)
    return 0


def _cmd_dictate_once(settings: Settings) -> int:
    enforce_retention(settings.save_history)
    _sweep_quiet(settings)
    manager = daemon.DictationManager(settings, entries=load_vocabulary())
    try:
        started = manager.start()
    except Exception as exc:
        return _fail(str(exc))
    if "error" in started:
        return _fail(started["error"])
    print("Recording. Press Enter to stop, Ctrl-C to cancel.", file=sys.stderr)
    try:
        input()
    except KeyboardInterrupt:
        manager.cancel()
        print("Cancelled. Nothing was transcribed or delivered.", file=sys.stderr)
        return 130
    except EOFError:
        pass
    result = manager.toggle()
    if "error" in result:
        return _fail(result["error"])
    print(result.get("text", ""))
    print(f"Delivered: {result.get('delivery')}.", file=sys.stderr)
    return 0


def _spawn_daemon() -> Path:
    state_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
    log_path = state_dir() / "daemon.log"
    log = open(log_path, "ab")
    subprocess.Popen(
        [sys.executable, "-m", "betterwispr_linux", "serve"],
        stdin=subprocess.DEVNULL, stdout=log, stderr=log,
        start_new_session=True, close_fds=True,
    )
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if daemon.is_running():
            return daemon.socket_path()
        time.sleep(0.1)
    raise SystemExit(_fail("Daemon did not start. See ~/.local/state/betterwispr-linux/daemon.log"))


def _cmd_toggle(settings: Settings, cmd: str) -> int:
    if cmd == "toggle" and not daemon.is_running():
        _spawn_daemon()
    try:
        reply = daemon.send_command(cmd)
    except OSError as exc:
        return _fail(f"Daemon is not running ({exc}). Start it with: betterwispr-linux serve")
    if "error" in reply:
        return _fail(reply["error"])
    if cmd == "toggle" and reply.get("state") == "idle" and "text" in reply:
        print(reply["text"])
        print(f"Delivered: {reply.get('delivery')}.", file=sys.stderr)
    elif cmd == "toggle":
        print("Recording.", file=sys.stderr)
    else:
        print(reply)
    return 0


def _cmd_serve(args, settings: Settings) -> int:
    enforce_retention(settings.save_history)
    _sweep_quiet(settings)
    manager = daemon.DictationManager(settings, entries=load_vocabulary())
    if args.hotkey in ("hold", "portal"):
        def on_press() -> None:
            manager.start()

        def on_release() -> None:
            if manager.status()["state"] == "recording":
                manager.toggle()

        def watch() -> None:
            try:
                if args.hotkey == "portal":
                    portal_hold.listen_hold_portal(
                        portal_hold.DEFAULT_SHORTCUT_ID, on_press, on_release)
                else:
                    hotkey.listen_hold(settings.hotkey_key, on_press, on_release)
            except (hotkey.HotkeyError, portal_hold.PortalHoldError) as exc:
                print(f"BetterWispr: hold-to-talk disabled: {exc}", file=sys.stderr)

        import threading
        threading.Thread(target=watch, daemon=True).start()
        if args.hotkey == "portal":
            print("Hold-to-talk via the GlobalShortcuts portal (approve the shortcut in your compositor).", file=sys.stderr)
        else:
            print(f"Hold-to-talk on {settings.hotkey_key} (needs /dev/input access).", file=sys.stderr)
    try:
        daemon.serve(manager)
    except KeyboardInterrupt:
        return 0
    return 0


def _cmd_meeting(args, settings: Settings, recorder_factory=None, input_fn=input) -> int:
    """Record mic (and optionally other apps' audio), chunk it with the
    upstream policy, transcribe chunks in start order, save one Meeting.
    Transcription happens after recording stops (no live chunks yet)."""
    import tempfile as _tempfile
    import time as _time

    if recorder_factory is None:
        def recorder_factory(device, directory):
            return audio.Recorder(directory, device=device)

    errors = settings.validate()
    if errors:
        return _fail("; ".join(errors))
    # Preflight the engine BEFORE recording: a missing model must be
    # reported now, not after a long meeting's audio is discarded.
    try:
        provider = providers.make_provider(settings)
        provider.prepare()
    except (SpeechError, OSError, RuntimeError) as exc:
        return _fail(str(exc))
    started_at = _time.time()
    workdir = Path(_tempfile.mkdtemp(prefix="betterwispr-meeting-"))
    recorders = []
    try:
        mic_dir = workdir / "mic"
        mic = recorder_factory(settings.record_device, mic_dir)
        try:
            mic.start()
        except Exception as exc:
            return _fail(f"Could not start recording: {exc}")
        recorders.append(("me", mic))
        system_audio_note = None
        if args.system_audio:
            tool = getattr(mic, "tool", "") or audio.pick_recorder()
            if tool != "parecord":
                system_audio_note = (
                    "system audio needs parecord (PulseAudio/PipeWire-pulse); "
                    "recording microphone only"
                )
            else:
                try:
                    mon_dir = workdir / "monitor"
                    monitor = recorder_factory("@DEFAULT_MONITOR@", mon_dir)
                    monitor.start()
                    recorders.append(("them", monitor))
                except Exception as exc:
                    system_audio_note = (
                        f"system audio unavailable ({exc}); microphone only"
                    )
        print("Recording meeting. Press Enter to stop, Ctrl-C to cancel.", file=sys.stderr)
        if system_audio_note:
            print(f"BetterWispr: {system_audio_note}", file=sys.stderr)
        try:
            input_fn()
        except KeyboardInterrupt:
            for _speaker, recorder in recorders:
                try:
                    recorder.discard()
                except Exception:
                    pass
            print("Cancelled. Nothing was saved.", file=sys.stderr)
            return 130
        except EOFError:
            pass

        chunks = []
        for speaker, recorder in recorders:
            try:
                wav_path = recorder.stop()
            except (audio.RecorderError, OSError, RuntimeError) as exc:
                if speaker == "them":
                    print(f"BetterWispr: system audio stopped early ({exc}); "
                          "keeping microphone only.", file=sys.stderr)
                    continue
                return _fail(str(exc))
            try:
                chunks += meeting_capture.chunk_wav(
                    wav_path, speaker, workdir / "chunks",
                    threshold=settings.silence_threshold)
            except meeting_capture.MeetingCaptureError as exc:
                if speaker == "them":
                    print(f"BetterWispr: system audio unreadable ({exc}); "
                          "keeping microphone only.", file=sys.stderr)
                    continue
                return _fail(str(exc))
        for _speaker, recorder in recorders:
            recorder.discard()
        if not chunks:
            return _fail("Nothing was recorded.")

        entries = load_vocabulary()
        meeting = Meeting(
            model_name=settings.engine, language=settings.engine_language() or "auto",
            title=args.title or "", created_at=started_at, duration=0.0)
        silent_skipped = 0
        for chunk in sorted(chunks, key=lambda c: c.start):
            if not chunk.has_speech:
                silent_skipped += 1
                continue
            try:
                raw = provider.transcribe(
                    chunk.url, settings.engine_language(), hints(entries))
            except (SpeechError, OSError, RuntimeError, ValueError) as exc:
                print(f"BetterWispr: skipped chunk at {chunk.start:.0f}s: {exc}",
                      file=sys.stderr)
                continue
            text = vocabulary_apply(entries, cleaner.clean(raw, settings.engine_language()))
            if text:
                meeting.insert(MeetingSegment(
                    speaker=chunk.speaker, start=chunk.start,
                    duration=chunk.duration, text=text, raw_text=raw))
        if silent_skipped:
            print(f"BetterWispr: skipped {silent_skipped} chunk(s) with no "
                  "detected speech.", file=sys.stderr)
        meeting.duration = max(
            (s.start + s.duration for s in meeting.segments), default=0.0)
        if not meeting.segments:
            return _fail("Nothing was transcribed; no meeting saved.")
        try:
            url = MeetingStore().save(meeting)
        except OSError as exc:
            return _fail(f"Could not save the meeting: {exc}")
        print(f"Saved meeting {meeting.id} to {url}", file=sys.stderr)
        print(meeting.markdown)
        return 0
    except KeyboardInterrupt:
        for _speaker, recorder in recorders:
            try:
                recorder.discard()
            except Exception:
                pass
        print("Cancelled. Nothing was saved.", file=sys.stderr)
        return 130
    finally:
        # Never leave a recorder process running into a deleted directory
        # (e.g. an early return after the monitor recorder started).
        for _speaker, recorder in recorders:
            try:
                recorder.discard()
            except Exception:
                pass
        import shutil as _shutil

        _shutil.rmtree(workdir, ignore_errors=True)


def _cmd_retry(args, settings: Settings) -> int:
    store = FailedDictationStore()
    # Retention is enforced now, not only at the next keep: aged-out or
    # history-off recordings are swept before anything is picked.
    enforce_retention(settings.save_history)
    if args.path:
        target = Path(args.path).expanduser()
    else:
        items = store.list()
        target = items[0].url if items else None
    if target is None or not target.is_file():
        return _fail(
            "No kept failed dictation to retry. Failed recordings are kept "
            "only while history is on."
        )
    entries = load_vocabulary()
    try:
        provider = providers.make_provider(settings)
        provider.prepare()
        raw = provider.transcribe(
            target, settings.engine_language(), hints(entries))
    except (SpeechError, OSError, RuntimeError) as exc:
        return _fail(str(exc))
    prepared = pipeline.prepare_with_settings(raw, settings, entries)
    if not prepared.text.strip():
        return _fail("Nothing was transcribed. The kept recording stays for another try.")
    try:
        outcome = output.deliver(
            prepared.text, paste_mode=settings.paste_mode,
            keeps_copy=settings.keeps_copy)
    except (output.OutputError, OSError, RuntimeError) as exc:
        return _fail(str(exc))
    if settings.save_history:
        try:
            history.append_entry(history.now_entry(
                prepared.raw, prepared.text, settings.engine,
                settings.engine_language(), prepared.vocabulary_fixes))
            _sweep_quiet(settings)
        except OSError as exc:
            print(f"BetterWispr: delivered, but history could not be saved: {exc}",
                  file=sys.stderr)
    store.remove(target)  # no-op unless the file lives in the store
    print(prepared.text)
    print(f"Delivered: {outcome.value}.", file=sys.stderr)
    return 0


def _cmd_history(args) -> int:
    if args.clear:
        if not history.clear():
            print("BetterWispr: could not clear history (see the history file).",
                  file=sys.stderr)
            return 1
        FailedDictationStore().remove_all()
        print("History cleared.")
        return 0
    from .config import load_settings as _load_settings

    _sweep_quiet(_load_settings())
    entries = history.load_entries(limit=args.limit)
    for entry in reversed(entries):
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry.timestamp))
        print(f"{when}  [{entry.engine}]  {entry.text}")
    if not entries:
        print("No dictations saved.")
    return 0


def _cmd_modes(args) -> int:
    modes = load_writing_modes()
    if args.action == "list":
        if not modes:
            print("No writing modes. Add one with: modes add NAME [--trigger WORD ...]")
            return 0
        for mode in modes:
            triggers = ", ".join(mode.trigger_words) or "-"
            state = "on" if mode.is_enabled else "off"
            print(f"{mode.name} [{state}] triggers: {triggers} cleanup: {mode.cleanup or 'inherit'} tone: {mode.tone or 'inherit'}")
        return 0
    if args.action == "add":
        if args.cleanup and args.cleanup not in MODE_CLEANUP_LEVELS:
            return _fail(f"--cleanup must be one of {', '.join(MODE_CLEANUP_LEVELS)}")
        if args.tone and args.tone not in TONES:
            return _fail(f"--tone must be one of {', '.join(TONES)}")
        mode = WritingMode(
            name=args.name,
            is_enabled=not args.disabled,
            apps=args.app or [],
            websites=args.website or [],
            trigger_words=args.trigger or [],
            cleanup=args.cleanup,
            tone=args.tone,
            instructions=(args.instructions or "")[: WritingMode.INSTRUCTION_LIMIT],
        )
        modes.append(mode)
        save_writing_modes(modes)
        print(f"Added writing mode {mode.name!r}.")
        return 0
    target = args.name or ""
    found = [m for m in modes if m.name == target or m.id == target]
    if not found:
        return _fail(f"No writing mode named or identified {target!r}.")
    if args.action == "remove":
        modes = [m for m in modes if m not in found]
        save_writing_modes(modes)
        print(f"Removed {len(found)} writing mode(s).")
        return 0
    for mode in found:
        mode.is_enabled = args.action == "enable"
    save_writing_modes(modes)
    print(f"{'Enabled' if args.action == 'enable' else 'Disabled'} {len(found)} writing mode(s).")
    return 0


def _cmd_meetings(args, settings: Settings) -> int:
    store = MeetingStore()
    action = args.action
    if action == "list":
        meetings, unreadable = store.load()
        if unreadable:
            print(f"BetterWispr: {len(unreadable)} saved meeting(s) could not be read and were left untouched.", file=sys.stderr)
        if not meetings:
            print("No saved meetings.")
            return 0
        for meeting in meetings:
            speakers = ", ".join(
                meeting.participant_names.get(p, "").strip() or f"Speaker {p}"
                for p in meeting.participants)
            print(f"{meeting.id}  {meeting.display_title!r}  {len(meeting.segments)} segment(s)"
                  + (f"  speakers: {speakers}" if speakers else ""))
        return 0

    def load_one() -> Meeting | None:
        meeting = store.get(args.meeting_id or "")
        if meeting is None:
            print(f"BetterWispr: no readable meeting {args.meeting_id!r}.", file=sys.stderr)
        return meeting

    def save(meeting: Meeting) -> int:
        try:
            store.save(meeting)
        except OSError as exc:
            return _fail(f"could not save the meeting: {exc}")
        return 0

    def segment_of(meeting: Meeting, ref: str):
        ref = ref or ""
        for segment in meeting.segments:
            if segment.id.upper() == ref.upper():
                return segment
        try:
            index = int(ref)
        except ValueError:
            return None
        return meeting.segments[index] if 0 <= index < len(meeting.segments) else None

    if action == "delete":
        meeting = load_one()
        if meeting is None:
            return 1
        store.delete(meeting.id)
        print(f"Deleted meeting {meeting.id}.")
        return 0

    meeting = load_one()
    if meeting is None:
        return 1
    if action == "show":
        print(meeting.markdown)
        return 0
    if action == "rename":
        meeting.title = " ".join(args.rest).strip()
        return save(meeting)
    if action == "assign":
        if len(args.rest) < 2:
            return _fail("usage: meetings assign ID SEGMENT PARTICIPANT (- = plain Me/Them)")
        segment = segment_of(meeting, args.rest[0])
        if segment is None:
            return _fail(f"no segment {args.rest[0]!r} in this meeting")
        participant = None if args.rest[1] in ("-", "none") else int(args.rest[1])
        segment.participant = participant
        return save(meeting)
    if action == "merge":
        if len(args.rest) < 2:
            return _fail("usage: meetings merge ID SOURCE TARGET")
        meeting.merge_participant(int(args.rest[0]), int(args.rest[1]))
        return save(meeting)
    if action == "rename-speaker":
        if len(args.rest) < 2:
            return _fail("usage: meetings rename-speaker ID NUMBER NAME WORDS...")
        meeting.rename_participant(int(args.rest[0]), " ".join(args.rest[1:]))
        return save(meeting)
    if action == "split":
        if len(args.rest) < 2:
            return _fail("usage: meetings split ID SEGMENT AFTER_WORDS")
        segment = segment_of(meeting, args.rest[0])
        if segment is None:
            return _fail(f"no segment {args.rest[0]!r} in this meeting")
        if meeting.split_segment(segment.id, int(args.rest[1])) is None:
            return _fail("split point must be inside the segment's words")
        return save(meeting)
    if action == "diarize":
        try:
            turns = diarize.parse_turns(Path(args.file).read_text(encoding="utf-8"), meeting)
        except (OSError, ValueError) as exc:
            return _fail(str(exc))
        mapping = diarize.assign_voices(meeting, turns, my_voice=args.my_voice or None)
        code = save(meeting)
        if code == 0:
            for voice in sorted(mapping):
                label = '"Me"' if mapping[voice] is None else f"Speaker {mapping[voice]}"
                print(f"Voice {voice!r} -> {label}")
        return code
    if action == "calendar":
        try:
            text = Path(args.file).read_text(encoding="utf-8")
        except OSError as exc:
            return _fail(str(exc))
        event = calendar_match.apply_event(meeting, text, overwrite_title=args.overwrite_title)
        if event is None:
            return _fail("no calendar event matches this meeting's recording window")
        code = save(meeting)
        if code == 0:
            print(f"Matched calendar event {event['title']!r}.")
        return code
    if action in ("notes", "ask"):
        transport = meeting_notes.transport_for_notes(settings)
        if transport is None:
            return _fail(
                "no notes endpoint configured; set notes_endpoint/notes_model "
                "(or polish_endpoint/polish_model) with `config set`")
        model_name = settings.notes_model or settings.polish_model
        try:
            if action == "notes":
                title, summary = meeting_notes.generate_notes(
                    meeting, transport, model_name=model_name)
                if title and not meeting.title.strip():
                    meeting.title = title
                meeting.summary = summary
                code = save(meeting)
                if code == 0:
                    print(meeting.markdown)
                return code
            question = " ".join(args.rest).strip()
            answer = meeting_notes.ask_question(question, [meeting], transport, model_name=model_name)
            meeting_notes.append_exchange(meeting, question, answer)
            code = save(meeting)
            if code == 0:
                print(answer["text"])
                for citation in answer["citations"]:
                    line = citation["line"]
                    print(f"  [{citation['number']}] {line['label']}: {line['text']}")
            return code
        except meeting_notes.NotesError as exc:
            return _fail(str(exc))
    return _fail(f"unknown meetings action {action!r}")


def _cmd_config(args, settings: Settings) -> int:
    if args.action == "set":
        fields = {f.name: f.type for f in dataclasses.fields(Settings)}
        for item in args.pairs:
            key, sep, value = item.partition("=")
            if not sep or key not in fields:
                return _fail(f"Usage: config set KEY=VALUE (unknown or malformed: {item!r})")
            if fields[key] in (bool, "bool"):  # future annotations make it "bool"
                if value.lower() not in ("true", "false"):
                    return _fail(f"{key} must be true or false")
                setattr(settings, key, value.lower() == "true")
            elif fields[key] in (float, "float"):
                try:
                    setattr(settings, key, float(value))
                except ValueError:
                    return _fail(f"{key} must be a number")
            else:
                setattr(settings, key, value)
        errors = settings.validate()
        if errors:
            return _fail("; ".join(errors))
        save_settings(settings)
        if any(item.partition("=")[0] == "save_history"
               and item.partition("=")[2].lower() == "false"
               for item in args.pairs):
            # Turning history off deletes kept failed recordings too.
            FailedDictationStore().remove_all()
        if any(item.partition("=")[0] == "history_retention" for item in args.pairs):
            _sweep_quiet(settings)
        print(f"Saved {settings_path()}")
        return 0
    import json
    print(json.dumps(dataclasses.asdict(settings), indent=2))
    print(f"# Settings file: {settings_path()}", file=sys.stderr)
    return 0


_SYSTEMD_UNIT = """[Unit]
Description=BetterWispr Linux dictation daemon
After=graphical-session.target
PartOf=graphical-session.target

[Service]
ExecStart={python} -m betterwispr_linux serve
Restart=on-failure

[Install]
WantedBy=graphical-session.target
"""

_DESKTOP = """[Desktop Entry]
Type=Application
Name=BetterWispr Linux
Comment=Local dictation: toggle recording from your desktop shortcut
Exec={python} -m betterwispr_linux serve
Icon=betterwispr-linux
Terminal=false
Categories=Utility;Accessibility;
Actions=Toggle;

[Desktop Action Toggle]
Name=Toggle dictation
Exec={python} -m betterwispr_linux toggle
"""


def _cmd_setup(args) -> int:
    python = sys.executable
    unit = _SYSTEMD_UNIT.format(python=python)
    desktop = _DESKTOP.format(python=python)
    targets = [
        (config_dir() / "systemd" / "user" / "betterwispr-linux.service", unit),
        (data_dir() / "applications" / "org.betterwispr.linux.desktop", desktop),
        (config_dir() / "autostart" / "org.betterwispr.linux.desktop", desktop),
    ]
    icon_source = Path(__file__).with_name("betterwispr-linux.svg")
    if icon_source.is_file():
        targets.append((
            data_dir() / "icons" / "hicolor" / "scalable" / "apps" / "betterwispr-linux.svg",
            icon_source.read_text(encoding="utf-8"),
        ))
    for path, content in targets:
        if args.dry_run:
            print(f"--- {path}\n{content}")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            print(f"Wrote {path}")
    if not args.dry_run:
        print("\nEnable with one of:")
        print("  systemctl --user daemon-reload && systemctl --user enable --now betterwispr-linux.service")
        print("  # or log out and back in (the autostart entry starts the daemon)")
        print("Then bind a desktop shortcut to: betterwispr-linux toggle")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="betterwispr-linux", description="Local dictation for Linux.")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("doctor", help="check tools and permissions")
    sub.add_parser("list-models", help="list downloadable whisper.cpp models")
    p = sub.add_parser("download-model", help="download a model (explicit network action)")
    p.add_argument("name")

    p = sub.add_parser("transcribe-file", help="transcribe an audio file")
    p.add_argument("path")
    p.add_argument("--model", help="catalog name (base), file name (ggml-base.bin) or path")
    p.add_argument("--engine", choices=("whisper-cpp", "faster-whisper", "api"))
    p.add_argument("--language", help="language code, or auto")
    p.add_argument("--vocabulary", help='comma-separated hint terms, e.g. "BetterWispr,Kubernetes"')
    p.add_argument("--cleanup", choices=("none", "light"))
    p.add_argument("--raw", action="store_true", help="print the raw transcript")

    sub.add_parser("dictate-once", help="record in this terminal until Enter")
    p = sub.add_parser("retry", help="transcribe the newest kept failed dictation, or PATH")
    p.add_argument("path", nargs="?")
    p = sub.add_parser("serve", help="run the dictation daemon")
    p.add_argument("--hotkey", choices=("toggle", "hold", "portal"), default="toggle",
                   help="toggle: desktop shortcut runs `toggle`. hold: evdev key (needs input group). portal: GlobalShortcuts portal (needs a compositor backend)")
    sub.add_parser("toggle", help="start, or stop and deliver. Bind a desktop shortcut to this")
    sub.add_parser("mcp", help="serve saved meetings over MCP (stdio); needs config set mcp_server=true")
    p = sub.add_parser("meeting", help="record a meeting, transcribe it, and save it")
    p.add_argument("--title", default="")
    p.add_argument("--system-audio", action="store_true",
                   help="also record other apps' audio (parecord monitor source)")
    sub.add_parser("cancel", help="discard the current recording")
    sub.add_parser("status", help="show daemon state")

    p = sub.add_parser("history", help="print saved dictations")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--clear", action="store_true")

    p = sub.add_parser("config", help="show or change settings")
    p.add_argument("action", choices=("show", "set"), nargs="?", default="show")
    p.add_argument("pairs", nargs="*", help="KEY=VALUE pairs for set")

    pm = sub.add_parser("modes", help="list or change writing modes")
    pm.add_argument("action", choices=("list", "add", "remove", "enable", "disable"), nargs="?", default="list")
    pm.add_argument("name", nargs="?", help="mode name (add/remove/enable/disable)")
    pm.add_argument("--trigger", action="append", help="spoken trigger word (repeatable)")
    pm.add_argument("--app", action="append", help="desktop app id this mode applies to (repeatable)")
    pm.add_argument("--website", action="append", help="website host/path this mode applies to (repeatable)")
    pm.add_argument("--cleanup", choices=MODE_CLEANUP_LEVELS)
    pm.add_argument("--tone", choices=TONES)
    pm.add_argument("--instructions", help="extra Medium polish instructions")
    pm.add_argument("--disabled", action="store_true", help="create disabled")

    pmt = sub.add_parser("meetings", help="work on saved meetings")
    pmt.add_argument("action", choices=("list", "show", "notes", "ask", "rename", "assign",
                                        "merge", "rename-speaker", "split", "diarize",
                                        "calendar", "delete"), nargs="?", default="list")
    pmt.add_argument("meeting_id", nargs="?", help="meeting id (from `meetings list`)")
    pmt.add_argument("rest", nargs="*", help="action arguments: title words (rename), "
                   "SEGMENT PARTICIPANT (assign; PARTICIPANT=- means plain Me/Them), "
                   "SOURCE TARGET (merge), NUMBER NAME... (rename-speaker), "
                   "SEGMENT AFTER_WORDS (split), question words (ask)")
    pmt.add_argument("--file", help="turns JSON (diarize) or .ics file (calendar)")
    pmt.add_argument("--my-voice", help="voice label that is you (diarize)")
    pmt.add_argument("--overwrite-title", action="store_true", help="replace the meeting title (calendar)")

    p = sub.add_parser("dashboard", help="read-only local web view of saved meetings (loopback only)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)

    sub.add_parser("tray", help="desktop tray icon (needs PyGObject/AppIndicator)")

    p = sub.add_parser("setup", help="write systemd user unit and .desktop entries")
    p.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv in (["--help"], ["-h"], ["help"]):
        print(USAGE)
        return 0
    args = build_parser().parse_args(argv)
    settings = load_settings()
    if args.command == "doctor":
        return _cmd_doctor(settings)
    if args.command == "list-models":
        for name, size in MODEL_CATALOG.items():
            print(f"{name}\tggml-{name}.bin\t{size}")
        return 0
    if args.command == "download-model":
        if settings.engine == "faster-whisper":
            provider = providers.FasterWhisperProvider(
                dataclasses.replace(settings, faster_whisper_model=args.name))
            try:
                provider.prepare(download=True)
            except SpeechError as exc:
                return _fail(str(exc))
            print(f"Downloaded faster-whisper model {args.name} to {provider._resolve(False)}")
            return 0
        try:
            target = providers.download_model(args.name)
        except (SpeechError, OSError) as exc:
            return _fail(str(exc))
        print(f"Installed {args.name} at {target}")
        return 0
    if args.command == "transcribe-file":
        if args.language:
            settings = dataclasses.replace(settings, language=args.language)
        return _cmd_transcribe_file(args, settings)
    if args.command == "dictate-once":
        return _cmd_dictate_once(settings)
    if args.command == "retry":
        return _cmd_retry(args, settings)
    if args.command == "serve":
        return _cmd_serve(args, settings)
    if args.command in ("toggle", "cancel", "status"):
        return _cmd_toggle(settings, args.command)
    if args.command == "history":
        return _cmd_history(args)
    if args.command == "meeting":
        return _cmd_meeting(args, settings)
    if args.command == "mcp":
        from .mcp import MCPServer

        MCPServer().serve_stdio()
        return 0
    if args.command == "modes":
        return _cmd_modes(args)
    if args.command == "meetings":
        return _cmd_meetings(args, settings)
    if args.command == "dashboard":
        try:
            dashboard.serve(args.host, args.port)
        except (ValueError, OSError) as exc:
            return _fail(str(exc))
        return 0
    if args.command == "tray":
        try:
            tray.run_tray()
        except tray.TrayUnavailable as exc:
            return _fail(str(exc))
        return 0
    if args.command == "config":
        return _cmd_config(args, settings)
    if args.command == "setup":
        return _cmd_setup(args)
    print(USAGE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
