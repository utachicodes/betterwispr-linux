"""Local history: one JSON line per dictation, raw and final kept distinct.

Stored under XDG data (~/.local/share/betterwispr-linux/history.jsonl),
folder 0700, file 0600. Turning history off deletes stored entries, as on
upstream. Nothing here is ever uploaded.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import history_path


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
