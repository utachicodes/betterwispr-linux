"""Text delivery: clipboard first, synthetic Ctrl+V only where it works.

Mirrors the upstream rules in Integrations/TextOutput.swift as far as Linux
allows: never steal focus, never paste into a window that changed since
recording started (checked on X11 via xdotool getactivewindow; Wayland
apps cannot ask, so Wayland synthetic paste is opt-in via paste_mode),
and always leave the text recoverable from the clipboard.

Paste sends only the Ctrl+V chord, never the text itself: xdotool on X11,
wtype on wlroots compositors (it does not work on GNOME/KDE), ydotool
where /dev/uinput is granted. Everything else is clipboard-only delivery,
which is the universal fallback. See research/betterwispr-linux-stack.md.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from enum import Enum


class OutputResult(Enum):
    PASTED = "pasted"
    COPIED = "copied"
    COPIED_FOR_MANUAL_PASTE = "copied-for-manual-paste"


class OutputError(Exception):
    pass


@dataclass
class Session:
    is_wayland: bool


def detect_session(env: dict | None = None) -> Session:
    env = env if env is not None else os.environ
    # Presence of WAYLAND_DISPLAY means a Wayland session, even when DISPLAY
    # is also set for XWayland (GNOME/KDE do this). XWayland windows are not
    # the focused native surface, so xdotool paste must not be assumed.
    return Session(is_wayland=bool(env.get("WAYLAND_DISPLAY")))


def clipboard_tools(is_wayland: bool, which=shutil.which) -> tuple[list[str] | None, list[str] | None]:
    """(set_command, get_command) for the clipboard, or (None, None)."""
    if is_wayland:
        if which("wl-copy"):
            return ["wl-copy"], (["wl-paste", "-n"] if which("wl-paste") else None)
    else:
        if which("xclip"):
            return (["xclip", "-selection", "clipboard", "-i"],
                    ["xclip", "-selection", "clipboard", "-o"])
        if which("xsel"):
            return (["xsel", "--clipboard", "--input"],
                    ["xsel", "--clipboard", "--output"])
    # Last resorts across session types.
    if which("wl-copy"):
        return ["wl-copy"], (["wl-paste", "-n"] if which("wl-paste") else None)
    if which("xclip"):
        return (["xclip", "-selection", "clipboard", "-i"],
                ["xclip", "-selection", "clipboard", "-o"])
    return None, None


def paste_chord_command(is_wayland: bool, which=shutil.which) -> list[str] | None:
    if not is_wayland:
        if which("xdotool"):
            return ["xdotool", "key", "ctrl+v"]
        return None
    if which("ydotool"):
        return ["ydotool", "key", "ctrl+v"]
    if which("wtype"):
        return ["wtype", "-M", "ctrl", "v", "-m", "ctrl"]
    return None


def active_window(which=shutil.which, runner=subprocess.run) -> str | None:
    """X11 only. None means unknown, which callers treat as unverifiable."""
    if not which("xdotool"):
        return None
    try:
        result = runner(
            ["xdotool", "getactivewindow"], capture_output=True, text=True, timeout=2
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() or None if result.returncode == 0 else None


def _run_text(command: list[str], text: str | None, runner) -> bool:
    try:
        result = runner(
            command, input=text, capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _read_clipboard(command: list[str] | None, runner) -> str | None:
    if not command:
        return None
    try:
        result = runner(command, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def deliver(
    text: str,
    paste_mode: str = "auto",
    keeps_copy: bool = True,
    expected_window: str | None = None,
    env: dict | None = None,
    which=shutil.which,
    runner=subprocess.run,
    restore_delay: float = 0.75,
) -> OutputResult:
    """Delivers text. Raises OutputError only when even the clipboard fails."""
    session = detect_session(env)
    set_command, get_command = clipboard_tools(session.is_wayland, which)
    if set_command is None:
        raise OutputError(
            "No clipboard tool found. Install wl-clipboard (Wayland) or xclip/xsel (X11)."
        )

    previous = None if keeps_copy else _read_clipboard(get_command, runner)

    if not _run_text(set_command, text, runner):
        raise OutputError("Could not write to the clipboard.")

    wants_paste = paste_mode == "type" or (
        paste_mode == "auto" and not session.is_wayland
    )
    if not wants_paste:
        return OutputResult.COPIED

    chord = paste_chord_command(session.is_wayland, which)
    if chord is None:
        return OutputResult.COPIED_FOR_MANUAL_PASTE

    if not session.is_wayland and expected_window is not None:
        if active_window(which, runner) != expected_window:
            return OutputResult.COPIED_FOR_MANUAL_PASTE

    if not _run_text(chord, None, runner):
        return OutputResult.COPIED_FOR_MANUAL_PASTE

    if previous is not None:
        def restore() -> None:
            time.sleep(restore_delay)
            current = _read_clipboard(get_command, runner)
            if current == text:
                _run_text(set_command, previous, runner)

        threading.Thread(target=restore, daemon=True).start()
    return OutputResult.PASTED
