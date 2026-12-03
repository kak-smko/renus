from __future__ import annotations

import asyncio
import threading
import time
import uuid
from typing import Any

from renus.cache.base import BaseCache
from renus.cache.signing import dumps as _signed_dumps
from renus.cache.signing import loads as _signed_loads
from renus.config import Config


try:
    import redis as _redis_lib
except ImportError:
    _redis_lib = None


class RedisCache(BaseCache):
    driver = "redis"

    def __init__(self, prefix: str = "") -> None:
        super().__init__(prefix)
        if _redis_lib is None:
            raise RuntimeError(
                "The 'redis' cache driver requires the 'redis' package. "
                "Install it with: pip install redis"
            )
        self._rd = _get_client()

    async def connect(self) -> RedisCache:
        if self._rd is None:
            self._rd = _get_client()
        await asyncio.to_thread(self._rd.ping)
        return self

    async def disconnect(self) -> None:
        disconnect = getattr(self._rd, "close", None)
        if disconnect is not None:
            await asyncio.to_thread(disconnect)
        global _pool
        with _pool_lock:
            if _pool is not None:
                disconnect_pool = getattr(_pool, "disconnect", None)
                if disconnect_pool is not None:
                    await asyncio.to_thread(disconnect_pool)
                _pool = None
        self._rd = None

    def _client(self):
        if self._rd is None:
            self._rd = _get_client()
        return self._rd

    async def put(self, key: Any, value: Any, expire: int | None = 60) -> None:
        client = self._client()
        rid = self._id(key)
        blob = _signed_dumps(value)
        if expire is None or expire < 0:
            await asyncio.to_thread(client.set, rid, blob)
        else:
            await asyncio.to_thread(client.set, rid, blob, ex=expire)

    async def get(self, key: Any, default: Any = None) -> Any:
        client = self._client()
        rid = self._id(key)
        raw = await asyncio.to_thread(client.get, rid)
        if raw is None:
            return default
        try:
            return _signed_loads(raw)
        except ValueError:
            await self.delete(key)
            return default

    async def increment(self, key: Any, value: Any, expire: int | None = 60) -> Any:
        rid = self._id(key)
        token = await self._acquire_lock(rid)
        try:
            client = self._client()
            raw = await asyncio.to_thread(client.get, rid)
            if raw is None:
                new = value
            else:
                try:
                    new = _signed_loads(raw) + value
                except ValueError:
                    new = value
            blob = _signed_dumps(new)
            if expire is None or expire < 0:
                await asyncio.to_thread(client.set, rid, blob)
            else:
                await asyncio.to_thread(client.set, rid, blob, ex=expire)
            return new
        finally:
            await self._release_lock(rid, token)

    async def _acquire_lock(
        self, key: str, ttl_ms: int = 10000, timeout: float = 10.0
    ) -> str:
        lock_key = f"{key}:lock"
        token = uuid.uuid4().hex
        deadline = time.time() + timeout
        while time.time() < deadline:
            acquired = await asyncio.to_thread(
                self._client().set, lock_key, token, nx=True, px=ttl_ms
            )
            if acquired:
                return token
            await asyncio.sleep(0.01)
        raise TimeoutError(f"Could not acquire cache lock for key {key!r}")

    async def _release_lock(self, key: str, token: str) -> None:
        lock_key = f"{key}:lock"
        client = self._client()
        current = await asyncio.to_thread(client.get, lock_key)
        if current == token.encode() or current == token:
            await asyncio.to_thread(client.delete, lock_key)

    async def expire(self, key: Any, default: Any = None) -> int:
        ttl = await asyncio.to_thread(self._client().ttl, self._id(key))
        return -1 if ttl is None or ttl < 0 else ttl

    async def delete(self, key: Any) -> bool:
        return bool(await asyncio.to_thread(self._client().delete, self._id(key)))

    async def delete_expired(self) -> int:
        """Redis expires keys automatically."""
        return 0


_pool = None
_pool_lock = threading.RLock()


def _get_client():
    global _pool
    conf = Config("app")
    with _pool_lock:
        if _pool is None:
            kwargs: dict[str, Any] = {
                "host": conf.get("redis_host", "localhost"),
                "port": conf.get("redis_port", 6379),
                "db": conf.get("redis_db", 0),
                "decode_responses": False,
            }
            password = conf.get("redis_password")
            if password:
                kwargs["password"] = password
            username = conf.get("redis_username")
            if username:
                kwargs["username"] = username
            if conf.get("redis_ssl", False):
                kwargs["connection_class"] = _redis_lib.SSLConnection
                kwargs["ssl_cert_reqs"] = conf.get("redis_ssl_cert_reqs", "required")
            _pool = _redis_lib.ConnectionPool(**kwargs)
        return _redis_lib.Redis(connection_pool=_pool)
