"""Desktop tray indicator (optional, PyGObject) and notifications.

The dictionary surface upstream shows as a recording "capsule" has no
standard-library equivalent on Linux, so this module provides the
portable pieces: a `notify-send` wrapper for recording-state messages,
and a status-tray icon when PyGObject + AppIndicator are installed.
Without them the tray is reported unavailable with the exact packages
to install; toggle dictation still works from the desktop shortcut.
The tray itself is not exercised by CI (no display there).
"""

from __future__ import annotations

import shutil
import subprocess


class TrayUnavailable(Exception):
    pass


def notify(title: str, message: str, *, runner=subprocess.run, which=shutil.which) -> bool:
    """Sends a desktop notification via notify-send; False when the
    tool is absent or the call fails. Never raises."""
    binary = which("notify-send")
    if not binary:
        return False
    try:
        result = runner([binary, title, message], check=False,
                        capture_output=True, timeout=10)
        return getattr(result, "returncode", 1) == 0
    except Exception:
        return False


def tray_available() -> tuple[bool, str]:
    try:
        import gi  # noqa: F401
    except Exception:
        return False, (
            "PyGObject is not installed. On Debian/Ubuntu: "
            "sudo apt install python3-gi gir1.2-appindicator3-0.1; "
            "on Fedora: sudo dnf install python3-gobject libappindicator-gtk3")
    try:
        gi.require_version("AppIndicator3", "0.1")
        from gi.repository import AppIndicator3  # noqa: F401
    except Exception:
        return False, (
            "AppIndicator3 is not available. Install gir1.2-appindicator3-0.1 "
            "(Debian/Ubuntu) or libappindicator-gtk3 (Fedora).")
    return True, ""


def run_tray() -> None:
    """Runs the tray icon loop. Raises TrayUnavailable with install
    guidance when the GTK stack is missing."""
    available, reason = tray_available()
    if not available:
        raise TrayUnavailable(reason)
    import gi

    from gi.repository import AppIndicator3, Gtk

    from . import daemon

    indicator = AppIndicator3.Indicator.new(
        "betterwispr-linux", "betterwispr-linux",
        AppIndicator3.IndicatorCategory.APPLICATION_STATUS)
    indicator.set_status(AppIndicator3.IndicatorStatus.ACTIVE)

    menu = Gtk.Menu()

    def on_toggle(_item):
        try:
            daemon.send_command("toggle", timeout=120)
        except OSError:
            notify("BetterWispr", "Daemon is not running.")

    def on_status(_item):
        try:
            state = daemon.send_command("status", timeout=5)
            notify("BetterWispr", f"State: {state.get('state', 'unknown')}")
        except OSError:
            notify("BetterWispr", "Daemon is not running.")

    toggle_item = Gtk.MenuItem(label="Toggle dictation")
    toggle_item.connect("activate", on_toggle)
    menu.append(toggle_item)
    status_item = Gtk.MenuItem(label="Show status")
    status_item.connect("activate", on_status)
    menu.append(status_item)
    quit_item = Gtk.MenuItem(label="Quit tray")
    quit_item.connect("activate", Gtk.main_quit)
    menu.append(quit_item)
    menu.show_all()
    indicator.set_menu(menu)
    Gtk.main()
