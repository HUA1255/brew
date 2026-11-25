"""Cookie store for Xiaohongshu: a small write-mostly file with hot reload.

The file lives outside ``settings.env`` so a cookie upload takes effect
immediately instead of requiring a service restart::

    # source=guest|uploaded
    # updated_at=<ISO-8601>
    a1=...; web_session=...

Only ``source`` (and the cookie header itself) are ever used by the resolver;
no endpoint returns the contents. ``read()`` re-stats the file on every call,
so an upload or an external edit is picked up without recreating the store.

Derived from XHS-Downloader (https://github.com/JoeanAmier/XHS-Downloader)
Copyright (C) JoeanAmier and contributors.
Licensed under the GNU General Public License v3.0.
Upstream commit: e4fc8a61630bbe59c5002e1461302ff90eb1172b
Modified for Brew; see THIRD_PARTY_NOTICES.md.
"""

from __future__ import annotations

import os
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, cast

CookieSource = Literal["absent", "guest", "uploaded"]
MAX_COOKIE_BYTES = 64 * 1024


@dataclass(frozen=True)
class StoredCookies:
    """The cookie header plus non-secret metadata about where it came from."""

    cookie: str | None = None
    source: CookieSource = "absent"
    updated_at: str | None = None


def parse_cookie_text(text: str) -> StoredCookies:
    """Parse the on-disk format; unknown markers fall back to ``guest``."""
    source: CookieSource | None = None
    updated_at: str | None = None
    parts: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            key, separator, value = line[1:].strip().partition("=")
            if not separator:
                continue
            key = key.strip().lower()
            value = value.strip()
            if key == "source" and value in ("guest", "uploaded"):
                source = cast(CookieSource, value)
            elif key == "updated_at" and value:
                updated_at = value
            continue
        parts.append(line)

    cookie = "; ".join(part for part in parts if part)
    if not cookie or "=" not in cookie:
        return StoredCookies()
    return StoredCookies(
        cookie=cookie,
        source=source or "guest",
        updated_at=updated_at,
    )


class CookieStore:
    """A thread-safe cookie file reader that notices external changes."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._cached: StoredCookies | None = None
        self._stamp: tuple[int, int, int] | None = None

    def _file_stamp(self) -> tuple[int, int, int] | None:
        try:
            stat = self.path.stat()
        except OSError:
            return None
        return (stat.st_mtime_ns, stat.st_size, getattr(stat, "st_ino", 0))

    def _read_locked(self) -> StoredCookies:
        stamp = self._file_stamp()
        if stamp is None:
            self._cached = StoredCookies()
            self._stamp = None
            return self._cached
        if self._cached is not None and stamp == self._stamp:
            return self._cached
        try:
            text = self.path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            self._cached = StoredCookies()
            self._stamp = None
            return self._cached
        self._cached = parse_cookie_text(text)
        self._stamp = stamp
        return self._cached

    def read(self) -> StoredCookies:
        """Return the current cookie state, reloading when the file changed."""
        with self._lock:
            return self._read_locked()

    def _write_locked(self, cookie: str, source: CookieSource) -> StoredCookies:
        cookie = cookie.strip()
        updated_at = datetime.now(timezone.utc).isoformat()
        text = f"# source={source}\n# updated_at={updated_at}\n{cookie}\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        except BaseException:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
        self._cached = StoredCookies(
            cookie=cookie, source=source, updated_at=updated_at
        )
        self._stamp = self._file_stamp()
        return self._cached

    def save_guest(self, cookie: str) -> StoredCookies:
        """Store an acquired guest cookie unless an uploaded one is present."""
        with self._lock:
            current = self._read_locked()
            if current.source == "uploaded":
                return current
            return self._write_locked(cookie, "guest")

    def save_uploaded(self, cookie: str) -> StoredCookies:
        """Store a user-supplied cookie; only this path may set ``uploaded``."""
        with self._lock:
            return self._write_locked(cookie, "uploaded")

    @property
    def source(self) -> CookieSource:
        return self.read().source
