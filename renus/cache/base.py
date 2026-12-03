from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from renus.cache.utils import hash_key


class BaseCache(ABC):
    driver: str | None = None

    def __init__(self, prefix: str = "") -> None:
        """Initialize the cache backend with a key prefix."""
        self._prefix = prefix

    def _id(self, key: Any) -> str:
        return f"{self._prefix}{hash_key(key)}"

    async def connect(self) -> BaseCache:
        """Open or validate the backend connection."""
        return self

    async def disconnect(self) -> None:
        """Release backend resources."""

    @abstractmethod
    async def put(self, key: Any, value: Any, expire: int | None = 60) -> None:
        """Store ``value`` under ``key`` for ``expire`` seconds."""
        raise NotImplementedError

    @abstractmethod
    async def get(self, key: Any, default: Any = None) -> Any:
        """Return ``key``'s value, or ``default`` if missing or expired."""
        raise NotImplementedError

    @abstractmethod
    async def increment(self, key: Any, value: Any, expire: int | None = 60) -> Any:
        """Add ``value`` to the existing value and return the new total."""
        raise NotImplementedError

    @abstractmethod
    async def expire(self, key: Any, default: Any = None) -> int:
        """Return remaining TTL in seconds, or ``-1`` if unset or expired."""
        raise NotImplementedError

    @abstractmethod
    async def delete(self, key: Any) -> bool:
        """Delete ``key`` and return whether it existed."""
        raise NotImplementedError

    @abstractmethod
    async def delete_expired(self) -> int:
        """Remove expired entries and return the number removed."""
        raise NotImplementedError
