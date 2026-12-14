"""Failed-dictation retention. Ported from
Sources/BetterWisprCore/Persistence/FailedDictationStore.swift.

A dictation whose audio was recorded but couldn't be transcribed is kept
in a private folder (0700, files 0600) so it can be retried later with
whatever engine is selected then. At most 20 recordings, 1 GB total and
7 days old; the oldest go first, and the recording that just failed is
never pruned. Deleting only ever touches files inside the store folder.

Deviations from upstream: no backup-exclusion flag (no Linux-standard
equivalent for a user data dir) and no clock-trust age rule — the fixed
7-day limit always applies.
"""

from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from .config import data_dir

LIMIT = 20
MAXIMUM_AGE = 7 * 24 * 3600
MAXIMUM_BYTES = 1_000_000_000


def default_directory() -> Path:
    return data_dir() / "failed-dictations"


@dataclass(frozen=True)
class FailedDictation:
    url: Path
    created_at: float
    bytes: int


class FailedDictationStore:
    def __init__(self, directory: Path | None = None):
        self.directory = directory or default_directory()

    def keep(self, audio: Path, now: float | None = None) -> Path:
        """Copies the recording in, prunes beyond the limits, returns its path."""
        now = time.time() if now is None else now
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.directory, 0o700)
        except OSError:
            pass
        stamp = time.strftime("%Y-%m-%d at %H.%M.%S", time.localtime(now))
        ext = audio.suffix.lstrip(".") or "wav"
        url = self.directory / f"Dictation {stamp}.{ext}"
        suffix = 2
        while url.exists():
            url = self.directory / f"Dictation {stamp} {suffix}.{ext}"
            suffix += 1
        # Create private from the start and never leave a partial copy:
        # a truncated file at a kept-looking path would be retried forever.
        try:
            with open(audio, "rb") as source, os.fdopen(
                os.open(url, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
            ) as dest:
                shutil.copyfileobj(source, dest)
        except OSError:
            url.unlink(missing_ok=True)
            raise
        try:
            os.utime(url, (now, now))
        except OSError:
            pass
        self.prune(now=now, sparing=url)
        return url

    def list(self) -> list[FailedDictation]:
        """The kept recordings, newest first. Hidden files and subfolders
        are not recordings and are ignored."""
        if not self.directory.is_dir():
            return []
        items = []
        for entry in self.directory.iterdir():
            if entry.name.startswith(".") or entry.is_symlink():
                # Symlinks are not recordings we kept; following one could
                # transcribe (or delete through) a file outside the folder.
                continue
            try:
                stat = entry.stat()
            except OSError:
                continue
            if not entry.is_file():
                continue
            items.append(FailedDictation(
                url=self.directory / entry.name,
                created_at=stat.st_mtime,
                bytes=stat.st_size,
            ))
        # Name breaks same-mtime ties deterministically.
        return sorted(items, key=lambda d: (d.created_at, d.url.name), reverse=True)

    def remove(self, url: Path) -> None:
        """Deletes one kept recording; refuses anything outside the folder.

        Only the parent is resolved (as upstream): unlinking a symlink
        deletes the link itself, never its target, and a path whose parent
        is outside the folder is refused outright.
        """
        try:
            inside = Path(url).parent.resolve() == self.directory.resolve()
        except OSError:
            return
        if not inside:
            return
        try:
            Path(url).unlink(missing_ok=True)
        except OSError:
            pass

    def remove_all(self) -> None:
        for item in self.list():
            self.remove(item.url)
        if self.directory.is_dir():
            for entry in self.directory.iterdir():
                if entry.is_symlink():
                    entry.unlink(missing_ok=True)

    def prune(self, now: float | None = None, sparing: Path | None = None) -> None:
        """Enforces the limits oldest first; `sparing` (the newest clip
        just kept) survives everything, including the byte cap alone."""
        now = time.time() if now is None else now
        items = self.list()
        ordered = (
            [d for d in items if sparing is not None and d.url == sparing]
            + [d for d in items if sparing is None or d.url != sparing]
        )
        total = 0
        for index, item in enumerate(ordered):
            total += item.bytes
            if sparing is not None and item.url == sparing:
                continue
            expired = (now - item.created_at) > MAXIMUM_AGE
            if index >= LIMIT or expired or (index > 0 and total > MAXIMUM_BYTES):
                try:
                    item.url.unlink(missing_ok=True)
                except OSError:
                    pass


def enforce_retention(save_history: bool, directory: Path | None = None) -> None:
    """Launch/retry sweep: with history off, kept audio is deleted;
    otherwise age/count/size limits are enforced now, not at next keep."""
    store = FailedDictationStore(directory)
    if save_history:
        store.prune()
    else:
        store.remove_all()

