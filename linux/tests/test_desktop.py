import http.client
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

from betterwispr_linux import dashboard, system_checks, tray
from betterwispr_linux.meetings import Meeting, MeetingSegment, MeetingStore


class SystemCheckTests(unittest.TestCase):
    def test_in_input_group_with_injected_gid(self):
        original = system_checks.input_group_gid
        system_checks.input_group_gid = lambda name="input": 42
        try:
            self.assertTrue(system_checks.in_input_group(groups=[1, 42]))
            self.assertFalse(system_checks.in_input_group(groups=[1, 2]))
        finally:
            system_checks.input_group_gid = original

    def test_readable_input_devices_filters_by_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            present = Path(tmp) / "event0"
            present.write_text("", encoding="utf-8")
            missing = Path(tmp) / "event9"
            self.assertEqual(
                system_checks.readable_input_devices([str(present), str(missing)]),
                [str(present)],
            )

    def test_portal_status_names_each_missing_piece(self):
        from unittest import mock

        # A CI runner may have /run/user/<uid>/bus even with an empty
        # environ; force the fallback off so all three pieces are missing.
        with mock.patch.object(os.path, "exists", return_value=False):
            status = system_checks.portal_status(
                environ={},
                which=lambda name: None,
                portal_dirs=["/nonexistent-portals"],
            )
        self.assertFalse(status["ready"])
        joined = " ".join(status["missing"])
        self.assertIn("session bus", joined)
        self.assertIn("gdbus", joined)
        self.assertIn("GlobalShortcuts", joined)

    def test_portal_status_ready_when_all_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "gnome.globalshortcuts.portal").write_text("", encoding="utf-8")
            status = system_checks.portal_status(
                environ={"DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/bus"},
                which=lambda name: "/usr/bin/gdbus" if name == "gdbus" else None,
                portal_dirs=[tmp],
            )
            self.assertTrue(status["ready"], status["missing"])
            self.assertEqual(status["tool"], "/usr/bin/gdbus")

    def test_notify_status(self):
        self.assertFalse(system_checks.notify_status(which=lambda n: None)["ready"])
        ready = system_checks.notify_status(which=lambda n: "/usr/bin/notify-send")
        self.assertTrue(ready["ready"])

    def test_udev_rule_uses_uaccess_not_input_group(self):
        self.assertIn('TAG+="uaccess"', system_checks.UDEV_RULE)
        self.assertNotIn('GROUP="input"', system_checks.UDEV_RULE)


class NotifyTests(unittest.TestCase):
    def test_notify_absent_binary_returns_false(self):
        self.assertFalse(tray.notify("t", "m", which=lambda n: None))

    def test_notify_runs_command_and_reports_failure(self):
        calls = []

        class Result:
            returncode = 0

        def runner(args, **kwargs):
            calls.append(args)
            return Result()

        self.assertTrue(tray.notify("Title", "Body", runner=runner,
                                    which=lambda n: "/bin/notify-send"))
        self.assertEqual(calls, [["/bin/notify-send", "Title", "Body"]])

        class FailResult:
            returncode = 1

        self.assertFalse(tray.notify("T", "B", runner=lambda a, **k: FailResult(),
                                     which=lambda n: "/bin/notify-send"))

    def test_tray_available_shape(self):
        available, reason = tray.tray_available()
        self.assertIsInstance(available, bool)
        if not available:
            self.assertTrue(reason)


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        meeting = Meeting(model_name="t", language="en",
                          title="<script>alert(1)</script> Sync",
                          created_at=1794999600.0, duration=5.0)
        meeting.segments = [MeetingSegment(
            speaker="me", start=0, duration=5, text="hello <b>world</b>",
            raw_text="hello")]
        self.meeting_id = meeting.id
        self.store = MeetingStore(directory=Path(self.tmp.name) / "Meetings")
        self.store.save(meeting)
        self.server = dashboard.make_server(
            "127.0.0.1", 0, store=self.store,
            history_path=Path(self.tmp.name) / "history.jsonl")
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def get(self, path, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Host": host} if host else {}
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        body = response.read().decode("utf-8")
        conn.close()
        return response.status, body

    def test_status_and_meetings_api(self):
        status, body = self.get("/api/status")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])
        status, body = self.get("/api/meetings")
        self.assertEqual(status, 200)
        meetings = json.loads(body)
        self.assertEqual(len(meetings), 1)
        self.assertEqual(meetings[0]["id"], self.meeting_id)
        status, body = self.get(f"/api/meetings/{self.meeting_id}")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["id"], self.meeting_id)

    def test_index_and_meeting_page_escape_html(self):
        status, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertIn("&lt;script&gt;", body)
        status, body = self.get(f"/meeting/{self.meeting_id}")
        self.assertEqual(status, 200)
        self.assertIn("hello &lt;b&gt;world&lt;/b&gt;", body)

    def test_unknown_paths_404(self):
        self.assertEqual(self.get("/nope")[0], 404)
        self.assertEqual(self.get("/meeting/00000000-0000-0000-0000-000000000000")[0], 404)
        self.assertEqual(self.get("/api/meetings/nope")[0], 404)

    def test_non_loopback_host_rejected(self):
        status = self.get("/api/status", host="evil.example.com")[0]
        self.assertEqual(status, 403)

    def test_non_loopback_bind_refused(self):
        with self.assertRaises(ValueError):
            dashboard.make_server("0.0.0.0", 0)


if __name__ == "__main__":
    unittest.main()


class PortalHoldTests(unittest.TestCase):
    def test_parse_handles_both_orders(self):
        from betterwispr_linux import portal_hold

        out = ("(objectpath '/org/freedesktop/portal/desktop/request/1/abc', "
               "objectpath '/org/freedesktop/portal/desktop/session/1/def')")
        request, session = portal_hold.parse_handles(out)
        self.assertIn("/request/", request)
        self.assertIn("/session/", session)
        reversed_out = ("(objectpath '/org/freedesktop/portal/desktop/session/1/def', "
                        "objectpath '/org/freedesktop/portal/desktop/request/1/abc')")
        self.assertEqual(portal_hold.parse_handles(reversed_out), (request, session))

    def test_parse_handles_rejects_garbage(self):
        from betterwispr_linux import portal_hold

        with self.assertRaises(portal_hold.PortalHoldError):
            portal_hold.parse_handles("no handles here")

    def test_argv_builders_target_portal_interface(self):
        from betterwispr_linux import portal_hold

        create = portal_hold.create_session_argv("/usr/bin/gdbus")
        self.assertIn("org.freedesktop.portal.GlobalShortcuts.CreateSession", create)
        bind = portal_hold.bind_shortcuts_argv("/session/1/x", "my_key", "/usr/bin/gdbus")
        joined = " ".join(bind)
        self.assertIn("BindShortcuts", joined)
        self.assertIn("/session/1/x", joined)
        self.assertIn("my_key", joined)
        self.assertIn("monitor", portal_hold.monitor_argv())

    def test_parse_monitor_line(self):
        from betterwispr_linux import portal_hold

        on = "signal org.freedesktop.portal.GlobalShortcuts.ShortcutActivated (o '/session/1', s 'betterwispr_hold', t 5, a{sv} {})"
        off = "signal org.freedesktop.portal.GlobalShortcuts.ShortcutDeactivated (o '/session/1', s 'betterwispr_hold', t 6, a{sv} {})"
        other = "signal org.freedesktop.portal.GlobalShortcuts.ShortcutActivated (o '/session/1', s 'other_app', t 5, a{sv} {})"
        self.assertEqual(portal_hold.parse_monitor_line(on), "activated")
        self.assertEqual(portal_hold.parse_monitor_line(off), "deactivated")
        self.assertIsNone(portal_hold.parse_monitor_line(other))
        self.assertIsNone(portal_hold.parse_monitor_line("unrelated noise"))

    def test_listen_flow_dispatches_hold_once(self):
        import io

        from betterwispr_linux import portal_hold

        class Result:
            returncode = 0
            stdout = ("(objectpath '/org/freedesktop/portal/desktop/request/1/a', "
                      "objectpath '/org/freedesktop/portal/desktop/session/1/b')")
            stderr = ""

        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            return Result()

        lines = io.StringIO(
            "signal x.ShortcutActivated (s 'betterwispr_hold')\n"
            "signal x.ShortcutActivated (s 'betterwispr_hold')\n"
            "noise\n"
            "signal x.ShortcutDeactivated (s 'betterwispr_hold')\n"
        )

        class FakePopen:
            def __init__(self, argv, **kwargs):
                self.stdout = lines

        events = []
        portal_hold.listen_hold_portal(
            "betterwispr_hold",
            lambda: events.append("press"),
            lambda: events.append("release"),
            runner=runner, popen=FakePopen,
            which=lambda name: "/usr/bin/gdbus",
            ready_check=lambda: {"ready": True, "missing": []},
        )
        self.assertEqual(events, ["press", "release"])
        self.assertEqual(len(calls), 2)

    def test_listen_refuses_when_portal_unready(self):
        from betterwispr_linux import portal_hold

        with self.assertRaises(portal_hold.PortalHoldError) as ctx:
            portal_hold.listen_hold_portal(
                "betterwispr_hold", lambda: None, lambda: None,
                ready_check=lambda: {"ready": False, "missing": ["no session bus"]})
        self.assertIn("no session bus", str(ctx.exception))
