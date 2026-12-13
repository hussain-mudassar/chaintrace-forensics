"""SQLite response cache for Etherscan API V2 calls.

Entries are keyed by ``(endpoint, address, page)`` and store the raw JSON
payload together with the time it was written, so callers can apply a TTL.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

DEFAULT_CACHE_PATH = Path("data/cache.db")
# Used when the configured location is read-only (e.g. a serverless bundle on Vercel).
FALLBACK_CACHE_PATH = Path(tempfile.gettempdir()) / "cache.db"

log = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS responses (
    endpoint   TEXT    NOT NULL,
    address    TEXT    NOT NULL,
    page       INTEGER NOT NULL,
    payload    TEXT    NOT NULL,
    created_at REAL    NOT NULL,
    PRIMARY KEY (endpoint, address, page)
)
"""


class ResponseCache:
    """Persistent key/value cache for API responses with optional TTL."""

    def __init__(self, path: str | Path = DEFAULT_CACHE_PATH, ttl_seconds: float | None = None) -> None:
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        try:
            self.path, self._conn = self._open(Path(path))
        except (OSError, sqlite3.Error):
            if Path(path) == FALLBACK_CACHE_PATH:
                raise
            # Read-only filesystem: fall back to the temp dir (/tmp/cache.db on Linux).
            log.warning("cache path not writable; using %s", FALLBACK_CACHE_PATH)
            self.path, self._conn = self._open(FALLBACK_CACHE_PATH)

    @staticmethod
    def _open(path: Path) -> tuple[Path, sqlite3.Connection]:
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), check_same_thread=False)
        try:
            conn.execute(_SCHEMA)
            conn.commit()
        except sqlite3.Error:
            conn.close()
            raise
        return path, conn

    @staticmethod
    def _norm(address: str) -> str:
        return address.lower()

    def get(self, endpoint: str, address: str, page: int, ttl_seconds: float | None = None) -> Any | None:
        """Return the cached payload, or ``None`` if missing or expired."""
        ttl = self.ttl_seconds if ttl_seconds is None else ttl_seconds
        with self._lock:
            row = self._conn.execute(
                "SELECT payload, created_at FROM responses WHERE endpoint=? AND address=? AND page=?",
                (endpoint, self._norm(address), page),
            ).fetchone()
        if row is None:
            return None
        payload, created_at = row
        if ttl is not None and time.time() - created_at > ttl:
            return None
        return json.loads(payload)

    def set(self, endpoint: str, address: str, page: int, payload: Any) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO responses (endpoint, address, page, payload, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (endpoint, self._norm(address), page, json.dumps(payload, sort_keys=True), time.time()),
            )
            self._conn.commit()

    def purge_expired(self, ttl_seconds: float | None = None) -> int:
        """Delete entries older than the TTL; returns the number removed."""
        ttl = self.ttl_seconds if ttl_seconds is None else ttl_seconds
        if ttl is None:
            return 0
        with self._lock:
            cur = self._conn.execute("DELETE FROM responses WHERE created_at < ?", (time.time() - ttl,))
            self._conn.commit()
            return cur.rowcount

    def count(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM responses").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._conn.close()
