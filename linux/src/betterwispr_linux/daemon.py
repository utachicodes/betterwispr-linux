"""Dictation session state machine and its control socket.

The daemon owns at most one session at a time. Every start increments a
generation counter; a result whose generation was cancelled is dropped,
never delivered (the upstream rule: never paste a stale session result).

Control protocol (one JSON object per line over a Unix socket in
$XDG_RUNTIME_DIR/betterwispr-linux/daemon.sock):
  {"cmd": "toggle"} -> starts recording, or stops, transcribes and delivers
  {"cmd": "cancel"} -> discards the current recording
  {"cmd": "status"} -> {"state": "idle"|"recording", "generation": int}
Replies are one JSON object per line.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import audio as _audio
from . import correction_learner as _learner
from . import correction_watcher as _watcher
from . import history as _history
from . import output as _output
from . import pipeline as _pipeline
from .config import Settings, load_vocabulary, runtime_dir, save_vocabulary
from .providers import SpeechError, make_provider

SOCKET_NAME = "daemon.sock"


def socket_path() -> Path:
    return runtime_dir() / SOCKET_NAME


class DictationManager:
    def __init__(
        self,
        settings: Settings,
        recorder_factory=None,
        provider=None,
        deliver_fn=None,
        entries=None,
    ):
        self.settings = settings
        self._recorder_factory = recorder_factory or (
            lambda: _audio.Recorder(Path(tempfile.mkdtemp(prefix="betterwispr-")),
                                    device=settings.record_device)
        )
        self._provider = provider or make_provider(settings)
        self._deliver = deliver_fn or self._default_deliver
        self._entries = entries
        self._lock = threading.Lock()
        self._recorder = None
        self._generation = 0
        self._window: str | None = None
        self.last_result: dict | None = None
        # Clipboard correction watching (injectable for tests).
        self._clipboard_reader = None  # None = real clipboard tools
        self._watch_interval = 0.5
        self._watch_polls = 60
        self._watch_thread: threading.Thread | None = None
        self._watch_generation: int | None = None
        self.last_learned: list = []

    # -- state ---------------------------------------------------------------
    def status(self) -> dict:
        with self._lock:
            return {
                "state": "recording" if self._recorder is not None else "idle",
                "generation": self._generation,
            }

    def start(self) -> dict:
        with self._lock:
            if self._recorder is not None:
                return {"state": "recording", "generation": self._generation}
            self._generation += 1
            generation = self._generation
            recorder = self._recorder_factory()
            recorder.start()
            self._recorder = recorder
            self._window = _output.active_window()
            return {"state": "recording", "generation": generation}

    def cancel(self) -> dict:
        with self._lock:
            self._generation += 1
            recorder, self._recorder, self._window = self._recorder, None, None
        if recorder is not None:
            recorder.discard()
        return {"state": "idle", "generation": self._generation}

    def toggle(self) -> dict:
        if self.status()["state"] == "idle":
            try:
                return self.start()
            except Exception as exc:  # recorder errors are user-facing
                return {"state": "idle", "error": str(exc)}
        return self._finish()

    # -- finish ---------------------------------------------------------------
    def _default_deliver(self, text: str, expected_window: str | None) -> str:
        result = _output.deliver(
            text,
            paste_mode=self.settings.paste_mode,
            keeps_copy=self.settings.keeps_copy,
            expected_window=expected_window,
        )
        return result.value

    def _finish(self) -> dict:
        with self._lock:
            generation = self._generation
            recorder, self._recorder = self._recorder, None
            window, self._window = self._window, None
        if recorder is None:
            return {"state": "idle", "error": "not recording"}
        audio_path = None
        try:
            audio_path = recorder.stop()
            raw = self._provider.transcribe(
                audio_path,
                self.settings.engine_language(),
                _pipeline_hints(self._entries),
            )
        except (SpeechError, _audio.RecorderError, OSError, RuntimeError) as exc:
            with self._lock:
                stale = self._generation != generation
            if stale:
                # Cancelled while transcribing: never keep, never deliver.
                recorder.discard()
                return {"state": "idle", "error": "cancelled"}
            # Keep the audio for a later retry, as upstream does — only
            # while history is on, and only when there is audio to keep.
            kept = None
            keep_error = None
            candidate = audio_path or getattr(recorder, "path", None)
            if (
                self.settings.save_history
                and candidate is not None
                and Path(candidate).is_file()
                and Path(candidate).stat().st_size > 44
            ):
                try:
                    from .failed import FailedDictationStore

                    kept = str(FailedDictationStore().keep(Path(candidate)))
                except Exception as keep_exc:  # never mask the real error
                    keep_error = str(keep_exc)
            recorder.discard()
            result = {"state": "idle", "error": str(exc)}
            if kept:
                result["kept"] = kept
            if keep_error:
                result["keep_error"] = keep_error
            return result
        with self._lock:
            stale = self._generation != generation
        if stale:
            recorder.discard()
            return {"state": "idle", "error": "cancelled"}
        entries = self._entries if self._entries is not None else load_vocabulary()
        prepared = _pipeline.prepare(
            raw,
            language=self.settings.engine_language(),
            entries=entries,
            cleanup=self.settings.cleanup,
            digits=self.settings.digits,
            email_layout=self.settings.email_layout,
        )
        recorder.discard()
        if not prepared.text.strip():
            return {"state": "idle", "error": "Nothing was transcribed.", "text": ""}
        history_error = None
        if self.settings.save_history:
            try:
                _history.append_entry(_history.now_entry(
                    prepared.raw, prepared.text, self.settings.engine,
                    self.settings.engine_language(), prepared.vocabulary_fixes,
                ))
            except OSError as exc:
                # A history failure must not lose the dictation itself.
                history_error = f"could not save history: {exc}"
            else:
                try:
                    _history.sweep_history(self.settings.history_retention)
                except Exception:
                    pass  # a sweep failure must never lose delivery
        try:
            outcome = self._deliver(prepared.text, window)
        except (_output.OutputError, OSError) as exc:
            result = {"state": "idle", "error": f"delivery failed: {exc}",
                      "text": prepared.text}
            if history_error:
                result["error"] += f"; {history_error}"
            return result
        if self.settings.learn_corrections:
            self._start_clipboard_watch(prepared.text, generation)
        if history_error:
            return {"state": "idle", "error": history_error, "text": prepared.text,
                    "delivery": outcome}
        result = {
            "state": "idle", "text": prepared.text, "raw": prepared.raw,
            "delivery": outcome,
        }
        self.last_result = result
        return result


    # -- clipboard correction watching -------------------------------------
    # Linux adaptation of upstream's field watcher: after delivery, watch
    # the clipboard. If the user copies an edited version of the dictated
    # text back within the window, learn the fix into vocabulary.json.
    # A new dictation (generation bump) stops the previous watch.

    def _read_clipboard_text(self) -> str | None:
        if self._clipboard_reader is not None:
            return self._clipboard_reader()
        session = _output.detect_session()
        _set_cmd, get_cmd = _output.clipboard_tools(session.is_wayland)
        return _output._read_clipboard(get_cmd, subprocess.run)

    def _start_clipboard_watch(self, delivered_text: str, generation: int) -> None:
        if (
            self._watch_thread is not None
            and self._watch_thread.is_alive()
            and self._watch_generation == generation
        ):
            return
        self._watch_generation = generation
        thread = threading.Thread(
            target=self._watch_clipboard,
            args=(delivered_text, generation),
            daemon=True,
        )
        self._watch_thread = thread
        thread.start()

    def _watch_clipboard(self, delivered_text: str, generation: int) -> None:
        inserted = _watcher.comparable(delivered_text)
        if not inserted:
            return
        baseline: str | None = None
        settled = _watcher.SettledText("")
        for _ in range(self._watch_polls):
            with self._lock:
                if self._generation != generation:
                    return
            time.sleep(self._watch_interval)
            try:
                raw = self._read_clipboard_text()
            except Exception:
                raw = None
            if raw is None:
                continue
            value = _watcher.comparable(raw)
            if baseline is None:
                if inserted in value:
                    baseline = value
                    settled = _watcher.SettledText(value)
                continue
            if value == "":
                break
            settled_text = settled.observe(value)
            if settled_text is None or settled_text == baseline:
                continue
            edited = _watcher.edit(inserted, baseline, settled_text)
            if edited is not None and edited != inserted:
                self._learn(inserted, edited)
                inserted = edited
                baseline = settled_text

    def _learn(self, original: str, edited: str) -> None:
        candidates = _learner.corrections(original, edited)
        if not candidates:
            return
        # Never overwrite a vocabulary file we cannot read: a lenient load
        # would turn corruption into silent data loss on save.
        from .config import vocabulary_path

        path = vocabulary_path()
        if path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(raw, list):
                    return
            except (OSError, ValueError):
                return
        vocabulary = load_vocabulary()
        added = _learner.entries_for(candidates, vocabulary)
        if not added:
            return
        try:
            save_vocabulary(vocabulary + added)
        except OSError:
            return
        self.last_learned = added


def _pipeline_hints(entries) -> list[str]:
    from . import vocabulary as _vocabulary

    return _vocabulary.hints(entries if entries is not None else load_vocabulary())


# --- socket server / client ---------------------------------------------------

def _dispatch(manager: DictationManager, request: dict) -> dict:
    if not isinstance(request, dict):
        return {"state": "idle", "error": "request must be a JSON object"}
    cmd = request.get("cmd")
    if cmd == "toggle":
        return manager.toggle()
    if cmd == "cancel":
        return manager.cancel()
    if cmd == "status":
        return manager.status()
    return {"state": "idle", "error": f"unknown command {cmd!r}"}


def serve(manager: DictationManager, path: Path | None = None) -> None:
    path = path or socket_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.exists() and is_running(path):
        raise SystemExit(f"BetterWispr daemon is already running ({path}).")
    path.unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    server.listen(4)
    try:
        while True:
            conn, _ = server.accept()
            try:
                with conn:
                    data = b""
                    while not data.endswith(b"\n"):
                        chunk = conn.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                    if not data.strip():
                        continue  # liveness probe (is_running), not a command
                    try:
                        request = json.loads(data.decode("utf-8"))
                        reply = _dispatch(manager, request)
                    except (ValueError, UnicodeDecodeError) as exc:
                        reply = {"state": "idle", "error": f"bad request: {exc}"}
                    except Exception as exc:  # a handler bug must not kill the daemon
                        reply = {"state": "idle", "error": f"internal error: {exc}"}
                    conn.sendall((json.dumps(reply, ensure_ascii=False) + "\n").encode())
            except OSError:
                continue  # a vanished client must never kill the daemon
    finally:
        server.close()
        path.unlink(missing_ok=True)


def is_running(path: Path | None = None) -> bool:
    path = path or socket_path()
    if not path.exists():
        return False
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        probe.connect(str(path))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def send_command(cmd: str, path: Path | None = None, timeout: float = 120) -> dict:
    path = path or socket_path()
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(timeout)
    client.connect(str(path))
    with client:
        client.sendall((json.dumps({"cmd": cmd}) + "\n").encode())
        data = b""
        while not data.endswith(b"\n"):
            chunk = client.recv(4096)
            if not chunk:
                break
            data += chunk
    return json.loads(data.decode("utf-8"))
