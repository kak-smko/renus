from __future__ import annotations

import asyncio
import time
from typing import Any, cast

from renus.cache.base import BaseCache
from renus.cache.signing import dumps as _signed_dumps
from renus.cache.signing import loads as _signed_loads
from renus.config import Config


_cache_entry_model: type | None = None


def _get_entry_model() -> type:
    """Load the ORM model lazily to avoid the response/cache import cycle."""
    global _cache_entry_model
    if _cache_entry_model is None:
        from renus.db import DatabaseField, Field, Model

        class CacheEntry(Model):
            id: str = Field(database=DatabaseField(primary_key=True))
            value: bytes
            expires: float

            class Meta:
                table = "renus_cache_entries"

        _cache_entry_model = CacheEntry
    return _cache_entry_model


def _get_database() -> Any:
    from renus.db import ConfigurationError, Database

    configured = Config("app").get("cacheDB")
    if configured is None:
        raise ConfigurationError(
            "Database cache driver requires 'cacheDB' to be configured in Config('app')"
        )
    if not isinstance(configured, Database):
        raise TypeError("Config('app').cacheDB must be a renus.db.Database instance")
    return configured


def _expiration(expire: int | None) -> float:
    return -1.0 if expire is None or expire < 0 else time.time() + expire


class DatabaseCache(BaseCache):
    """Async-only cache backend persisted through a Renus database repository."""

    driver = "database"

    def __init__(self, prefix: str = "") -> None:
        super().__init__(prefix)
        self.database = _get_database()
        self._initialized = False
        self._initialize_lock = asyncio.Lock()

    async def _ensure_initialized(self) -> None:
        async with self._initialize_lock:
            if not self._initialized:
                await self.database.connect()
                await self.database.create_schema([_get_entry_model()])
                self._initialized = True

    async def connect(self):
        await self._ensure_initialized()
        return self

    async def disconnect(self):
        async with self._initialize_lock:
            if self._initialized:
                await self.database.disconnect()
                self._initialized = False

    async def put(self, key, value, expire: int | None = 60) -> None:
        await self._ensure_initialized()
        model = _get_entry_model()
        repository = self.database.repository(model)
        key_id = self._id(key)
        blob = _signed_dumps(value)
        expires = _expiration(expire)

        updated = await repository.update(
            model.id == key_id,
            values={"value": blob, "expires": expires},
        )
        if updated:
            return

        from renus.db import DuplicateKeyError

        try:
            await repository.create(model(id=key_id, value=blob, expires=expires))
        except DuplicateKeyError:
            await repository.update(
                model.id == key_id,
                values={"value": blob, "expires": expires},
            )

    async def get(self, key, default=None) -> Any:
        await self._ensure_initialized()
        model = _get_entry_model()
        repository = self.database.repository(model)
        key_id = self._id(key)
        entry = await repository.query(model.id == key_id).first()
        if entry is None:
            return default
        if entry.expires != -1 and entry.expires < time.time():
            await repository.delete(model.id == key_id)
            return default
        try:
            return _signed_loads(entry.value)
        except ValueError:
            await repository.delete(model.id == key_id)
            return default

    async def increment(self, key, value, expire: int | None = 60):
        await self._ensure_initialized()
        model = _get_entry_model()
        repository = self.database.repository(model)
        key_id = self._id(key)
        expires = _expiration(expire)
        new_value = value

        async with self.database.transaction():
            entry = await repository.query(model.id == key_id).first()
            if entry is not None and (entry.expires == -1 or entry.expires >= time.time()):
                try:
                    new_value = _signed_loads(entry.value) + value
                except ValueError:
                    new_value = value

            updated = await repository.update(
                model.id == key_id,
                values={"value": _signed_dumps(new_value), "expires": expires},
            )
            if updated:
                return new_value

            from renus.db import DuplicateKeyError

            try:
                await repository.create(
                    model(
                        id=key_id,
                        value=_signed_dumps(new_value),
                        expires=expires,
                    )
                )
            except DuplicateKeyError:
                entry = await repository.query(model.id == key_id).first()
                if entry is None:
                    raise
                try:
                    new_value = _signed_loads(entry.value) + value
                except ValueError:
                    new_value = value
                await repository.update(
                    model.id == key_id,
                    values={"value": _signed_dumps(new_value), "expires": expires},
                )
        return new_value

    async def expire(self, key, default=None):
        await self._ensure_initialized()
        model = _get_entry_model()
        repository = self.database.repository(model)
        key_id = self._id(key)
        entry = await repository.query(model.id == key_id).first()
        if entry is None or entry.expires == -1:
            return -1
        return max(-1, int(entry.expires - time.time()))

    async def delete(self, key):
        await self._ensure_initialized()
        model = _get_entry_model()
        repository = self.database.repository(model)
        return await repository.delete(model.id == self._id(key)) > 0

    async def delete_expired(self):
        await self._ensure_initialized()
        model = _get_entry_model()
        repository = self.database.repository(model)
        expired = (model.expires != -1) & (model.expires < time.time())
        return await repository.delete(expired)


