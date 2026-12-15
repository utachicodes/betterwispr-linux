"""Hold-to-talk through the XDG GlobalShortcuts portal.

Wayland compositors will not let an app read the keyboard directly,
but newer ones expose global shortcuts through
`org.freedesktop.portal.GlobalShortcuts`: the app creates a session,
binds a shortcut id, the user confirms it in the compositor's dialog,
and the portal then emits ShortcutActivated/ShortcutDeactivated
signals while the key is held. This module drives that portal with
the `gdbus` command-line tool (no D-Bus library is in the standard
library) and parses its monitor output.

The pure parts (argument construction, handle parsing, monitor-line
parsing) are unit-tested; the live flow needs a graphical session
with a GlobalShortcuts backend and cannot be exercised in CI, so it
is reported plainly rather than claimed verified. When the portal is
unavailable, `listen_hold_portal` raises PortalHoldError naming each
missing piece (see `system_checks.portal_status`), and the portable
fallback remains a desktop shortcut running `betterwispr-linux toggle`.
"""

from __future__ import annotations

import re
import shutil
import subprocess

from . import system_checks

PORTAL_DEST = "org.freedesktop.xdg.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
PORTAL_INTERFACE = "org.freedesktop.portal.GlobalShortcuts"
DEFAULT_SHORTCUT_ID = "betterwispr_hold"

_OBJECTPATH = re.compile(r"objectpath\s+'([^']+)'")


class PortalHoldError(Exception):
    pass


def parse_handles(stdout: str) -> tuple[str, str]:
    """Extracts (request_handle, session_handle) from a gdbus reply,
    telling them apart by their `/session/` path segment."""
    paths = _OBJECTPATH.findall(stdout)
    session = next((p for p in paths if "/session/" in p), None)
    request = next((p for p in paths if "/session/" not in p), None)
    if session is None or request is None:
        raise PortalHoldError(
            f"could not read portal handles from gdbus reply: {stdout.strip()!r}")
    return request, session


def create_session_argv(gdbus: str = "gdbus", token: str = "betterwispr1") -> list[str]:
    return [
        gdbus, "call", "--session",
        "--dest", PORTAL_DEST,
        "--object-path", PORTAL_PATH,
        "--method", f"{PORTAL_INTERFACE}.CreateSession",
        "@a{sv} {'handle_token': <'" + token + "'>}",
    ]


def bind_shortcuts_argv(session_handle: str, shortcut_id: str = DEFAULT_SHORTCUT_ID,
                        gdbus: str = "gdbus") -> list[str]:
    shortcuts = (
        "[('" + shortcut_id + "', {'description': <'Hold to talk'>})]"
    )
    return [
        gdbus, "call", "--session",
        "--dest", PORTAL_DEST,
        "--object-path", PORTAL_PATH,
        "--method", f"{PORTAL_INTERFACE}.BindShortcuts",
        f"('{session_handle}', '', @a(sa{{ss}}) {shortcuts}, @a{{sv}} {{}})",
    ]


def monitor_argv(gdbus: str = "gdbus") -> list[str]:
    return [
        gdbus, "monitor", "--session",
        "--dest", PORTAL_DEST,
        "--object-path", PORTAL_PATH,
    ]


def parse_monitor_line(line: str, shortcut_id: str = DEFAULT_SHORTCUT_ID) -> str | None:
    """Maps one `gdbus monitor` line to 'activated'/'deactivated' for
    our shortcut, or None for anything else. gdbus prints the signal
    name and the string arguments; both must match."""
    if shortcut_id not in line:
        return None
    if "ShortcutActivated" in line:
        return "activated"
    if "ShortcutDeactivated" in line:
        return "deactivated"
    return None


def _run_text(argv: list[str], runner) -> str:
    try:
        result = runner(argv, capture_output=True, text=True, timeout=30)
    except Exception as exc:
        raise PortalHoldError(f"portal call failed ({' '.join(argv[:2])}...): {exc}") from exc
    output = (getattr(result, "stdout", "") or "") + (getattr(result, "stderr", "") or "")
    if getattr(result, "returncode", 1) != 0:
        raise PortalHoldError(
            f"portal call failed: {output.strip() or 'exit ' + str(result.returncode)}")
    return getattr(result, "stdout", "") or ""


def listen_hold_portal(shortcut_id: str, on_press, on_release, *,
                       runner=subprocess.run, popen=subprocess.Popen,
                       which=shutil.which, ready_check=system_checks.portal_status) -> None:
    """Binds the shortcut through the portal and dispatches hold events
    until the monitor stream ends. Raises PortalHoldError when the
    portal is not usable here."""
    status = ready_check()
    if not status["ready"]:
        raise PortalHoldError(
            "GlobalShortcuts portal unavailable: " + "; ".join(status["missing"]))
    gdbus = which("gdbus")
    if not gdbus:
        raise PortalHoldError(
            "gdbus not found; install glib2 (gdbus) to use the GlobalShortcuts portal")
    _request, session = parse_handles(
        _run_text(create_session_argv(gdbus), runner))
    _run_text(bind_shortcuts_argv(session, shortcut_id, gdbus), runner)
    print("BetterWispr: portal shortcut bound; approve it in your "
          "compositor's dialog if one appears.", flush=True)
    try:
        process = popen(monitor_argv(gdbus), stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL, text=True)
    except OSError as exc:
        raise PortalHoldError(f"could not start portal monitor: {exc}") from exc
    held = False
    assert process.stdout is not None
    for line in process.stdout:
        event = parse_monitor_line(line, shortcut_id)
        if event == "activated" and not held:
            held = True
            on_press()
        elif event == "deactivated" and held:
            held = False
            on_release()
    if held:
        on_release()
