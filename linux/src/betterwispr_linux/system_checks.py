"""Optional-feature probes for `doctor`: evdev hold-to-talk access,
the GlobalShortcuts portal, and desktop notifications.

These are informational: hold-to-talk and the portal are opt-in
upgrades over the portable `toggle` desktop shortcut, so a missing
piece is reported with its remedy but never fails doctor. All probes
take injectable seams (environ, which, group list) so they are
testable without a Linux session.
"""

from __future__ import annotations

import glob
import os
import shutil


def input_group_gid(group_name: str = "input") -> int | None:
    try:
        import grp

        return grp.getgrnam(group_name).gr_gid
    except Exception:
        return None


def in_input_group(groups: list[int] | None = None) -> bool:
    gid = input_group_gid()
    if gid is None:
        return False
    if groups is None:
        try:
            groups = os.getgroups()
        except OSError:
            return False
    return gid in groups


def readable_input_devices(paths: list[str] | None = None) -> list[str]:
    if paths is None:
        paths = sorted(glob.glob("/dev/input/event*"))
    return [p for p in paths if os.access(p, os.R_OK)]


def portal_status(
    environ: dict | None = None,
    which=shutil.which,
    portal_dirs: list[str] | None = None,
) -> dict:
    """GlobalShortcuts-portal readiness: session bus, a D-Bus tool to
    talk to it (gdbus or busctl), and a portal backend that offers
    GlobalShortcuts. All three are needed before hold-to-talk via the
    portal can work; each missing piece is named in `missing`."""
    env = os.environ if environ is None else environ
    if portal_dirs is None:
        portal_dirs = [
            "/usr/share/xdg-desktop-portal/portals",
            os.path.join(env.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")),
                         "xdg-desktop-portal", "portals"),
        ]
    missing: list[str] = []
    bus = env.get("DBUS_SESSION_BUS_ADDRESS")
    if not bus:
        uid = os.getuid() if hasattr(os, "getuid") else None
        runtime_bus = f"/run/user/{uid}/bus" if uid is not None else ""
        if not (runtime_bus and os.path.exists(runtime_bus)):
            missing.append(
                "no session bus (DBUS_SESSION_BUS_ADDRESS is unset); "
                "the portal is reachable only inside a graphical session")
    tool = which("gdbus") or which("busctl")
    if not tool:
        missing.append("install gdbus (glib2) or busctl (systemd) to call the portal")
    backends = []
    for directory in portal_dirs:
        backends.extend(
            p for p in glob.glob(os.path.join(directory, "*globalshortcuts*"))
        )
    if not backends:
        missing.append(
            "no GlobalShortcuts portal backend found "
            "(looked for *globalshortcuts* in xdg-desktop-portal/portals); "
            "your compositor may not offer it yet")
    return {
        "ready": not missing,
        "tool": tool,
        "backends": backends,
        "missing": missing,
    }


def notify_status(which=shutil.which) -> dict:
    tool = which("notify-send")
    return {
        "ready": tool is not None,
        "tool": tool,
        "missing": [] if tool else [
            "install libnotify (notify-send) for tray/record notifications"],
    }


UDEV_RULE = """# /etc/udev/rules.d/99-betterwispr-input.rules
# Lets the local (seat) user read keyboard event devices for evdev
# hold-to-talk, without joining the `input` group (which can read
# every keystroke on the machine). Apply, then unplug/replug or reboot:
#   sudo udevadm control --reload rules && sudo udevadm trigger
KERNEL=="event*", SUBSYSTEM=="input", TAG+="uaccess"
"""
