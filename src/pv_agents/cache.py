"""A small SQLite cache for API responses.

Each response is stored as JSON under a hash of the request. Caching keeps us
under API rate limits and makes evaluation runs repeatable.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from pv_agents import config


def make_key(namespace: str, url: str, params: dict[str, Any]) -> str:
    """Build a stable key from the request. Callers must leave API keys out of ``params``."""
    payload = json.dumps([namespace, url, sorted(params.items())], default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


class ResponseCache:
    def __init__(self, path: Path | None = None, ttl_days: float | None = None):
        self.path = path or config.cache_dir() / "responses.sqlite"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.ttl_seconds = (config.cache_ttl_days() if ttl_days is None else ttl_days) * 86_400
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS responses ("
            " key TEXT PRIMARY KEY, namespace TEXT, stored_at REAL, body TEXT)"
        )
        self._conn.commit()

    def get(self, key: str) -> Any | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT stored_at, body FROM responses WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return None
        stored_at, body = row
        if time.time() - stored_at > self.ttl_seconds:
            return None
        return json.loads(body)

    def set(self, key: str, namespace: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO responses (key, namespace, stored_at, body) VALUES (?, ?, ?, ?)",
                (key, namespace, time.time(), json.dumps(value)),
            )
            self._conn.commit()

    def clear(self, namespace: str | None = None) -> None:
        with self._lock:
            if namespace is None:
                self._conn.execute("DELETE FROM responses")
            else:
                self._conn.execute("DELETE FROM responses WHERE namespace = ?", (namespace,))
            self._conn.commit()

    def close(self) -> None:
        self._conn.close()
