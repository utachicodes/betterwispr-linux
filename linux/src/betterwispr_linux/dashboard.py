"""Read-only local web dashboard over saved meetings and history.

The Linux build has no GUI toolkit (standard library only), so this
is the visible surface: a loopback HTTP server (`ThreadingHTTPServer`)
that renders saved meetings and dictation history as HTML and exposes
the same data as JSON under `/api/`. It binds 127.0.0.1 only, rejects
non-loopback Host headers (DNS-rebinding guard), and has no mutating
endpoints. It is not reachable from the network.
"""

from __future__ import annotations

import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import history as _history
from .meetings import MeetingStore

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _host_ok(host_header: str | None) -> bool:
    if not host_header:
        return True
    host = host_header.strip().lower()
    if host.startswith("["):
        host = host[1:].split("]", 1)[0]
    else:
        host = host.split(":", 1)[0]
    return host in LOOPBACK_HOSTS


def make_server(host: str = "127.0.0.1", port: int = 8765,
                store: MeetingStore | None = None,
                history_path: Path | None = None) -> ThreadingHTTPServer:
    if host not in LOOPBACK_HOSTS:
        raise ValueError(
            f"dashboard binds loopback only (got {host!r}); "
            "refusing to expose meetings on the network")
    store = store or MeetingStore()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep the terminal quiet
            pass

        def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, payload, status: int = 200) -> None:
            self._send(json.dumps(payload, ensure_ascii=False).encode(),
                       "application/json; charset=utf-8", status)

        def _html(self, page: str, status: int = 200) -> None:
            self._send(page.encode(), "text/html; charset=utf-8", status)

        def do_GET(self) -> None:  # noqa: N802 (http.server naming)
            if not _host_ok(self.headers.get("Host")):
                self._json({"error": "non-loopback Host rejected"}, 403)
                return
            path = urlparse(self.path).path.rstrip("/") or "/"
            if path == "/api/status":
                self._json({"ok": True, "service": "betterwispr-linux-dashboard"})
                return
            if path == "/api/meetings":
                meetings, _unreadable = store.load()
                self._json([_summary(m) for m in meetings])
                return
            if path.startswith("/api/meetings/"):
                meeting_id = path[len("/api/meetings/"):]
                meeting = store.get(meeting_id)
                if meeting is None:
                    self._json({"error": "no such meeting"}, 404)
                    return
                self._json(meeting.to_dict())
                return
            if path == "/api/history":
                entries = _history.load_entries(history_path, limit=100)
                self._json([
                    {"timestamp": e.timestamp, "raw": e.raw, "text": e.text,
                     "engine": e.engine, "language": e.language,
                     "vocabulary_fixes": e.vocabulary_fixes}
                    for e in entries
                ])
                return
            if path == "/":
                self._html(_index_page(store))
                return
            if path.startswith("/meeting/"):
                meeting_id = path[len("/meeting/"):]
                meeting = store.get(meeting_id)
                if meeting is None:
                    self._html(_page("Not found", "<p>No such meeting.</p>"), 404)
                    return
                self._html(_meeting_page(meeting))
                return
            self._json({"error": "not found"}, 404)

    return ThreadingHTTPServer((host, port), Handler)


def _summary(meeting) -> dict:
    return {
        "id": meeting.id,
        "title": meeting.display_title,
        "created_at": meeting.created_at,
        "duration": meeting.duration,
        "segments": len(meeting.segments),
        "participants": meeting.participants,
        "has_summary": meeting.summary is not None,
    }


def _page(title: str, body: str) -> str:
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        f"<title>{html.escape(title)}</title>"
        "<style>body{font-family:system-ui,sans-serif;margin:2rem auto;max-width:52rem;padding:0 1rem}"
        "pre{white-space:pre-wrap;background:#f6f6f4;padding:1rem;border-radius:8px}"
        "table{border-collapse:collapse}td,th{border:1px solid #ddd;padding:.3rem .6rem}</style>"
        f"</head><body>{body}</body></html>"
    )


def _index_page(store: MeetingStore) -> str:
    meetings, unreadable = store.load()
    rows = "".join(
        "<tr><td>{when}</td><td><a href=\"/meeting/{id}\">{title}</a></td>"
        "<td>{segments}</td></tr>".format(
            when=html.escape(meeting.render_markdown().splitlines()[1]),
            id=html.escape(meeting.id),
            title=html.escape(meeting.display_title),
            segments=len(meeting.segments),
        )
        for meeting in meetings
    )
    note = (
        f"<p>{len(unreadable)} saved meeting(s) could not be read and were left untouched.</p>"
        if unreadable else ""
    )
    body = (
        "<h1>BetterWispr meetings</h1>"
        "<p>Read-only local dashboard. Nothing here can be changed or deleted.</p>"
        + note
        + (f"<table><tr><th>Date</th><th>Title</th><th>Segments</th></tr>{rows}</table>"
           if rows else "<p>No saved meetings yet.</p>")
    )
    return _page("BetterWispr meetings", body)


def _meeting_page(meeting) -> str:
    rows = "".join(
        "<tr><td>{ts}</td><td>{who}</td><td>{text}</td></tr>".format(
            ts=html.escape(segment.timestamp),
            who=html.escape(segment.label(meeting.participant_names)),
            text=html.escape(segment.text),
        )
        for segment in meeting.transcript_segments
    )
    body = (
        f"<p><a href=\"/\">All meetings</a></p>"
        f"<h1>{html.escape(meeting.display_title)}</h1>"
        f"<pre>{html.escape(meeting.markdown)}</pre>"
        f"<h2>Transcript</h2><table>{rows}</table>"
    )
    return _page(meeting.display_title, body)


def serve(host: str = "127.0.0.1", port: int = 8765) -> None:
    server = make_server(host, port)
    bound_host, bound_port = server.server_address[:2]
    print(f"BetterWispr dashboard: http://{bound_host}:{bound_port}/ (Ctrl-C to stop)")
    try:
        server.serve_forever()
    finally:
        server.server_close()
