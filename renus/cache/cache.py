from __future__ import annotations

import functools
import threading
from typing import Any

from renus.cache.base import BaseCache
from renus.cache.database import DatabaseCache
from renus.cache.file import FileCache
from renus.cache.redis import RedisCache
from renus.cache.utils import hash_key
from renus.config import Config


_DRIVERS = {
    "file": FileCache,
    "redis": RedisCache,
    "database": DatabaseCache,
}
_MISSING = object()


def get_backend(driver: str, prefix: str) -> BaseCache:
    """Return the cache backend instance for the given driver and prefix."""
    klass = _DRIVERS.get((driver or "").lower())
    if klass is None:
        drivers = ", ".join(sorted(_DRIVERS))
        raise ValueError(f"Unknown cache driver: {driver!r}. Available drivers: {drivers}")
    return klass(prefix)


class Cache:
    _instances: dict[tuple[str, str], BaseCache] = {}
    _instance_lock = threading.RLock()

    def __init__(self, prefix: str = "", driver: str | None = None) -> None:
        """Resolve and bind the cache backend."""
        self.driver = (driver or Config("app").get("cacheDriver", "file") or "file").lower()
        self._prefix = prefix
        self._backend = self._get_backend(self.driver, prefix)

    @classmethod
    def _get_backend(cls, driver: str, prefix: str) -> BaseCache:
        key = (driver, prefix)
        with cls._instance_lock:
            backend = cls._instances.get(key)
            if backend is None:
                backend = get_backend(driver, prefix)
                cls._instances[key] = backend
            return backend

    async def connect(self) -> Cache:
        await self._backend.connect()
        return self

    async def disconnect(self) -> None:
        await self._backend.disconnect()

    @classmethod
    async def connect_all(cls) -> None:
        """Connect the configured default backend and all cached backends."""
        default = cls()
        await default.connect()
        with cls._instance_lock:
            backends = list(dict.fromkeys(cls._instances.values()))
        for backend in backends:
            await backend.connect()

    @classmethod
    async def disconnect_all(cls) -> None:
        """Disconnect every backend currently held by the cache registry."""
        with cls._instance_lock:
            backends = list(dict.fromkeys(cls._instances.values()))
        for backend in reversed(backends):
            await backend.disconnect()

    @classmethod
    def clear_instances(cls) -> None:
        with cls._instance_lock:
            cls._instances.clear()

    @property
    def backend(self) -> BaseCache:
        return self._backend

    async def put(self, key: Any, value: Any, expire: int | None = 60) -> None:
        """Store ``value`` under ``key`` with a TTL."""
        await self._backend.put(key, value, expire)

    async def get(self, key: Any, default: Any = None) -> Any:
        """Return ``key``'s value, or ``default`` if missing or expired."""
        return await self._backend.get(key, default)

    async def increment(self, key: Any, value: Any, expire: int | None = 60) -> Any:
        """Add ``value`` to the existing value and return the new total."""
        return await self._backend.increment(key, value, expire)

    async def expire(self, key: Any, default: Any = None) -> int:
        """Return remaining TTL in seconds, or ``-1`` if unset or expired."""
        return await self._backend.expire(key, default)

    async def delete(self, key: Any) -> bool:
        """Delete ``key`` and return whether it existed."""
        return await self._backend.delete(key)

    async def delete_expired(self) -> int:
        """Remove expired entries and return the number removed."""
        return await self._backend.delete_expired()


def cache(ttl: int, prefix: str = ""):
    """Decorate an async function to cache its result for ``ttl`` seconds."""

    def decorate(func):
        name = func.__name__
        filename = func.__code__.co_filename

        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            key = prefix + filename + name
            for arg in args:
                key += hash_key(arg)
            if kwargs:
                key += hash_key(sorted(kwargs.items()))

            cache_instance = Cache()
            cached = await cache_instance.get(key, _MISSING)
            if cached is not _MISSING:
                return cached

            result = await func(*args, **kwargs)
            await cache_instance.put(key, result, ttl)
            return result

        return wrapper

    return decorate
