from __future__ import annotations

import asyncio
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from renus.cache.base import BaseCache
from renus.cache.signing import dumps as _signed_dumps
from renus.cache.signing import loads as _signed_loads
from renus.config import Config


_MAX_BUSY_RETRIES = 3

_conn: sqlite3.Connection | None = None
_conn_lock = threading.RLock()
_db_lock = threading.RLock()


class FileCache(BaseCache):
    driver = "file"

    def __init__(self, prefix: str = "") -> None:
        super().__init__(prefix)
        self._conn: sqlite3.Connection | None = None

    async def connect(self) -> FileCache:
        self._conn = await asyncio.to_thread(_get_connection)
        return self

    async def disconnect(self) -> None:
        global _conn
        with _conn_lock:
            if _conn is not None:
                await asyncio.to_thread(_conn.close)
                _conn = None
        self._conn = None

    def _connection(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = _get_connection()
        return self._conn

    async def put(self, key: Any, value: Any, expire: int | None = 60) -> None:
        await asyncio.to_thread(self._put, key, value, expire)

    def _put(self, key: Any, value: Any, expire: int | None) -> None:
        expires = -1.0 if expire is None or expire < 0 else time.time() + expire
        blob = _signed_dumps(value)
        with _db_lock:
            conn = self._connection()
            conn.execute(
                "INSERT INTO entries(key, value, expires) VALUES(?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, expires=excluded.expires",
                (self._id(key), blob, expires),
            )
            conn.commit()

    async def get(self, key: Any, default: Any = None) -> Any:
        return await asyncio.to_thread(self._get, key, default)

    def _get(self, key: Any, default: Any = None) -> Any:
        rid = self._id(key)
        with _db_lock:
            row = self._connection().execute(
                "SELECT value, expires FROM entries WHERE key=?", (rid,)
            ).fetchone()
        if row is None:
            return default
        blob, expires = row
        if expires != -1 and expires < time.time():
            self._delete(key)
            return default
        try:
            return _signed_loads(blob)
        except ValueError:
            self._delete(key)
            return default

    async def increment(self, key: Any, value: Any, expire: int | None = 60) -> Any:
        return await asyncio.to_thread(self._increment, key, value, expire)

    def _increment(self, key: Any, value: Any, expire: int | None) -> Any:
        rid = self._id(key)
        expires = -1.0 if expire is None or expire < 0 else time.time() + expire

        for attempt in range(_MAX_BUSY_RETRIES + 1):
            try:
                with _db_lock:
                    conn = self._connection()
                    conn.execute("BEGIN IMMEDIATE")
                    new = value
                    try:
                        row = conn.execute(
                            "SELECT value FROM entries WHERE key=?", (rid,)
                        ).fetchone()
                        if row is not None:
                            try:
                                new = _signed_loads(row[0]) + value
                            except ValueError:
                                new = value
                        conn.execute(
                            "INSERT INTO entries(key, value, expires) VALUES(?, ?, ?) "
                            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, expires=excluded.expires",
                            (rid, _signed_dumps(new), expires),
                        )
                        conn.commit()
                    except BaseException:
                        conn.rollback()
                        raise
                return new
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc) or attempt == _MAX_BUSY_RETRIES:
                    raise
                time.sleep(0.05 * (attempt + 1))
        raise RuntimeError("Cache increment retries exhausted")

    async def expire(self, key: Any, default: Any = None) -> int:
        return await asyncio.to_thread(self._expire, key)

    def _expire(self, key: Any) -> int:
        rid = self._id(key)
        with _db_lock:
            row = self._connection().execute(
                "SELECT expires FROM entries WHERE key=?", (rid,)
            ).fetchone()
        if row is None or row[0] == -1:
            return -1
        return max(-1, int(row[0] - time.time()))

    async def delete(self, key: Any) -> bool:
        return await asyncio.to_thread(self._delete, key)

    def _delete(self, key: Any) -> bool:
        with _db_lock:
            conn = self._connection()
            cur = conn.execute("DELETE FROM entries WHERE key=?", (self._id(key),))
            conn.commit()
            return cur.rowcount > 0

    async def delete_expired(self) -> int:
        return await asyncio.to_thread(self._delete_expired)

    def _delete_expired(self) -> int:
        with _db_lock:
            conn = self._connection()
            cur = conn.execute(
                "DELETE FROM entries WHERE expires != -1 AND expires < ?",
                (time.time(),),
            )
            conn.commit()
        from renus.log import Log

        removed = cur.rowcount
        Log().info(f"delete_expired (file) success: {removed} entries")
        return removed


def _get_connection() -> sqlite3.Connection:
    global _conn
    with _conn_lock:
        if _conn is None:
            path = Path(Config("app").get("cache_file_path", "storage/cache/cache.sqlite"))
            path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(path), check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS entries ("
                "key TEXT PRIMARY KEY, "
                "value BLOB NOT NULL, "
                "expires REAL NOT NULL)"
            )
            conn.commit()
            _conn = conn
        return _conn
