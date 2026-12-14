"""Optional evdev hold-to-talk. Off by default.

Wayland compositors do not let apps grab the keyboard, so the portable
v1 path is a desktop shortcut running `betterwispr-linux toggle` (see
README). This module is the opt-in alternative: read one key directly
from /dev/input and start on press, stop on release. It needs read
access to /dev/input/event*, normally the `input` group, which can also
read every other keystroke on the machine. That trade-off is stated in
`listen` help and in docs/linux-port.md; nothing here grabs or swallows
the key, so the focused app still receives it.
"""

from __future__ import annotations

import glob
from typing import Callable


class HotkeyError(Exception):
    pass


def resolve_key_code(name: str, ecodes: dict) -> int:
    """Pure lookup so the name check is testable without evdev installed."""
    code = ecodes.get(name.upper())
    if not isinstance(code, int):
        raise HotkeyError(
            f"Unknown key name {name!r}. Use an evdev name such as KEY_RIGHTALT."
        )
    return code


def listen_hold(key_name: str, on_press: Callable, on_release: Callable) -> None:
    try:
        import evdev
    except ImportError as exc:
        raise HotkeyError(
            "evdev is not installed. Run: pip install evdev "
            "(hold-to-talk is optional; the toggle shortcut needs no extra package)."
        ) from exc
    code = resolve_key_code(key_name, _key_codes(evdev))
    devices = []
    for path in sorted(glob.glob("/dev/input/event*")):
        try:
            device = evdev.InputDevice(path)
        except OSError:
            continue  # no permission for this device; try the next
        if code in device.capabilities().get(evdev.ecodes.EV_KEY, []):
            devices.append(device)
    if not devices:
        raise HotkeyError(
            "No readable keyboard device in /dev/input. Hold-to-talk needs read "
            "access (usually the 'input' group, then re-login). The toggle "
            "shortcut from the README needs none of this."
        )
    import select

    held = False
    while True:
        readable, _, _ = select.select(devices, [], [], None)
        for device in readable:
            for event in device.read():
                if event.type != evdev.ecodes.EV_KEY or event.code != code:
                    continue
                if event.value == 1 and not held:  # key down
                    held = True
                    on_press()
                elif event.value == 0 and held:  # key up
                    held = False
                    on_release()


def _key_codes(evdev_module) -> dict:
    by_name = getattr(evdev_module.ecodes, "by_name", {})
    ev_key = by_name.get("EV_KEY", {})
    return ev_key if isinstance(ev_key, dict) else {}
