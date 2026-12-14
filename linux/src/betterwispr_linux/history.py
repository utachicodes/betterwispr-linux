"""Local history: one JSON line per dictation, raw and final kept distinct.

Stored under XDG data (~/.local/share/betterwispr-linux/history.jsonl),
folder 0700, file 0600. Turning history off deletes stored entries, as on
upstream. Nothing here is ever uploaded.

Retention mirrors upstream `HistoryRetention`: forever (default),
latest100, threeDays, twoWeeks, threeMonths. Age limits refuse to act
while the clock is untrusted — a forward jump of over a day stays
untrusted until it has held for a day (`RetentionClock`, state in the
XDG state dir) — so a wrong system clock cannot delete saved dictations.
A history file with any unparsable line is never rewritten by a sweep.
"""

from __future__ import annotations

import calendar as _calendar
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import history_path, state_dir

RETENTIONS = ("forever", "latest100", "threeDays", "twoWeeks", "threeMonths")


@dataclass(frozen=True)
class HistoryEntry:
    timestamp: float
    raw: str
    text: str
    engine: str
    language: str | None
    vocabulary_fixes: int = 0


def append_entry(entry: HistoryEntry, path: Path | None = None) -> None:
    path = path or history_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    line = json.dumps(asdict(entry), ensure_ascii=False)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load_entries(path: Path | None = None, limit: int | None = None) -> list[HistoryEntry]:
    path = path or history_path()
    if not path.is_file():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            raw = json.loads(line)
            entries.append(HistoryEntry(
                timestamp=float(raw.get("timestamp", 0)),
                raw=str(raw.get("raw", "")),
                text=str(raw.get("text", "")),
                engine=str(raw.get("engine", "")),
                language=raw.get("language"),
                vocabulary_fixes=int(raw.get("vocabulary_fixes", 0)),
            ))
        except (ValueError, TypeError):
            continue  # a corrupt line is skipped, never fatal
    if limit is not None:
        entries = entries[-limit:] if limit > 0 else []
    return entries


def clear(path: Path | None = None) -> bool:
    path = path or history_path()
    if not path.exists():
        return True  # already clear
    try:
        path.unlink()
        return True
    except OSError:
        return False


def now_entry(raw: str, text: str, engine: str, language: str | None,
              fixes: int = 0) -> HistoryEntry:
    return HistoryEntry(
        timestamp=time.time(), raw=raw, text=text, engine=engine,
        language=language, vocabulary_fixes=fixes,
    )


def cutoff(retention: str, now: float) -> float | None:
    """The oldest timestamp this retention keeps, or None for no age limit."""
    if retention == "threeDays":
        return _days_ago(now, 3)
    if retention == "twoWeeks":
        return _days_ago(now, 14)
    if retention == "threeMonths":
        return _months_ago(now, 3)
    return None


def _days_ago(now: float, days: int) -> float:
    """Calendar days ago, preserving wall-clock time across DST (upstream
    uses Calendar day arithmetic, not 86400-second spans)."""
    tm = time.localtime(now)
    return time.mktime(
        (tm.tm_year, tm.tm_mon, tm.tm_mday - days,
         tm.tm_hour, tm.tm_min, tm.tm_sec, 0, 0, -1))


def _months_ago(now: float, months: int) -> float:
    tm = time.localtime(now)
    total = (tm.tm_year * 12 + (tm.tm_mon - 1)) - months
    year, month0 = divmod(total, 12)
    month = month0 + 1
    day = min(tm.tm_mday, _calendar.monthrange(year, month)[1])
    return time.mktime((year, month, day, tm.tm_hour, tm.tm_min, tm.tm_sec, 0, 0, -1))


@dataclass
class RetentionClock:
    """Remembers when retention last read the clock, so a date set far
    ahead can't delete saved dictations (upstream RetentionClock)."""

    last_seen: float | None = None
    jump_seen: float | None = None

    def observe(self, now: float, newest: float | None) -> bool:
        window = 86400
        last = self.last_seen if self.last_seen is not None else newest
        if last is not None and now - last > window:
            if self.jump_seen is None or self.jump_seen > now:
                self.jump_seen = now
                return False
            if now - self.jump_seen < window:
                return False
        self.last_seen = now
        self.jump_seen = None
        return True


def _clock_path() -> Path:
    return state_dir() / "retention-clock.json"


def _load_clock() -> RetentionClock:
    path = _clock_path()
    if not path.is_file():
        return RetentionClock()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return RetentionClock()
        return RetentionClock(
            last_seen=float(raw["last_seen"]) if raw.get("last_seen") is not None else None,
            jump_seen=float(raw["jump_seen"]) if raw.get("jump_seen") is not None else None,
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return RetentionClock()


def _save_clock(clock: RetentionClock) -> None:
    path = _clock_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(
        {"last_seen": clock.last_seen, "jump_seen": clock.jump_seen}), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)


def kept_entries(entries: list[HistoryEntry], retention: str, now: float,
                 clock_trusted: bool = True) -> list[HistoryEntry]:
    """Entries surviving retention, in file (oldest-first) order."""
    if retention == "latest100":
        # Newest first; equal timestamps keep the later-written entries
        # (file order is insertion order), matching upstream prefix(100)
        # over newest-first history.
        indexed = sorted(enumerate(entries),
                         key=lambda p: (p[1].timestamp, p[0]), reverse=True)[:100]
        keep_idx = {i for i, _ in indexed}
        return [e for i, e in enumerate(entries) if i in keep_idx]
    boundary = cutoff(retention, now)
    if not clock_trusted or boundary is None:
        return entries
    return [e for e in entries if e.timestamp >= boundary]


def sweep_history(retention: str, path: Path | None = None, now: float | None = None) -> bool:
    """Applies retention now. Returns True when the file was rewritten.

    Fail-safe by design: an unreadable file, any unparsable line, a
    non-dict line, or a missing/non-finite timestamp leaves the file
    completely untouched, and clock persistence is best-effort. A
    symlinked history file is pruned at its target, where appends go.
    Surviving lines are rewritten from their original objects, so extra
    fields are preserved.
    """
    if retention not in RETENTIONS or retention == "forever":
        return False
    path = path or history_path()
    if not path.is_file():
        return False
    now = time.time() if now is None else now
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    entries: list[HistoryEntry] = []
    raws: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            if not isinstance(raw, dict):
                return False
            stamp = raw.get("timestamp")
            if (
                not isinstance(stamp, (int, float))
                or isinstance(stamp, bool)
                or stamp != stamp  # NaN
                or stamp in (float("inf"), float("-inf"))
            ):
                return False
            entries.append(HistoryEntry(
                timestamp=float(stamp),
                raw=str(raw.get("raw", "")),
                text=str(raw.get("text", "")),
                engine=str(raw.get("engine", "")),
                language=raw.get("language"),
                vocabulary_fixes=int(raw.get("vocabulary_fixes", 0)),
            ))
            raws.append(raw)
        except (ValueError, TypeError, AttributeError):
            return False  # corrupt line: preserve the file as-is
    clock = _load_clock()
    newest = max((e.timestamp for e in entries), default=None)
    trusted = clock.observe(now, newest)
    try:
        _save_clock(clock)
    except OSError:
        pass  # clock state is best-effort; the decision above still holds
    survivors = kept_entries(entries, retention, now, clock_trusted=trusted)
    if len(survivors) == len(entries):
        return False
    keep_ids = {id(e) for e in survivors}
    write_path = path.resolve()  # prune the symlink target, where appends go
    tmp = write_path.with_name(write_path.name + f".tmp{os.getpid()}")
    with tmp.open("w", encoding="utf-8") as handle:
        for entry, raw in zip(entries, raws):
            if id(entry) in keep_ids:
                handle.write(json.dumps(raw, ensure_ascii=False) + "\n")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(write_path)
    return True
