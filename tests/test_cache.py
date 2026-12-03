import asyncio
import asyncio
import multiprocessing
import threading
import time
from unittest.mock import patch

import pytest
import pytest_asyncio

from renus.cache import Cache, DatabaseCache, FileCache, RedisCache, cache, get_backend


class _FakeRedis:

    def __init__(self):
        self.data = {}

    def ping(self):
        return True

    def close(self):
        return None

    def set(self, key, value, ex=None, nx=False, px=None):

        if not nx:
            self.data[key] = value if px is not None else (value, ex)
            return True

        if key in self.data:
            return False
        self.data[key] = value
        return True

    def get(self, key):
        entry = self.data.get(key)
        if entry is None:
            return None

        return entry[0] if isinstance(entry, tuple) else entry

    def ttl(self, key):
        if key not in self.data:
            return -2
        return self.data[key][1]

    def delete(self, key):
        return 1 if self.data.pop(key, None) is not None else 0

@pytest.fixture(autouse=True)
def isolated_db(tmp_path):
    from renus.cache import file as file_module

    db_path = tmp_path / "cache.sqlite"

    def fake_get(self, name, *default):
        if name == "cache_file_path":
            return str(db_path)
        return default[0] if default else None

    original_conn = file_module._conn
    file_module._conn = None
    Cache.clear_instances()
    try:
        with patch.object(file_module.Config, "get", fake_get):
            yield db_path
    finally:
        file_module._conn = original_conn
        Cache.clear_instances()

@pytest.fixture
def file_cache(isolated_db):
    return FileCache()

@pytest.fixture
def redis_cache(isolated_db):
    fake = _FakeRedis()
    with (
        patch("renus.cache.redis._redis_lib", new=object()),
        patch("renus.cache.redis._get_client", return_value=fake),
    ):
        yield RedisCache()

def _parallel_file_increment_worker(db_path, db_key, amount, count):
    from types import SimpleNamespace

    import renus.cache.file as file_module
    from renus.config.config import Config

    Config._cache["app"] = SimpleNamespace(cache_file_path=db_path)
    Cache.clear_instances()
    file_module._conn = None
    cache = Cache()

    async def increment_many():
        for _ in range(count):
            await cache.increment(db_key, amount, expire=60)

    asyncio.run(increment_many())

def _parallel_redis_increment(cache, key, amount, count):
    async def increment_many():
        for _ in range(count):
            await cache.increment(key, amount, expire=60)

    asyncio.run(increment_many())

class TestFileCache:
    @pytest.mark.asyncio
    async def test_put_and_get_round_trip(self, file_cache):
        await file_cache.put("k", {"a": 1, "b": [1, 2]}, expire=60)
        assert await file_cache.get("k") == {"a": 1, "b": [1, 2]}

    @pytest.mark.asyncio
    async def test_get_missing_returns_default(self, file_cache):
        assert await file_cache.get("missing", "fallback") == "fallback"
        assert await file_cache.get("missing") is None

    @pytest.mark.asyncio
    async def test_expired_value_returns_default_and_is_purged(self, file_cache):
        await file_cache.put("k", "v", expire=1)
        assert await file_cache.get("k") == "v"
        await asyncio.sleep(1.2)
        assert await file_cache.get("k") is None
        assert await file_cache.expire("k") == -1

    @pytest.mark.asyncio
    async def test_never_expire_entries_stay(self, file_cache):
        await file_cache.put("k", "keep", expire=-1)
        assert await file_cache.get("k") == "keep"
        assert await file_cache.expire("k") == -1

    @pytest.mark.asyncio
    async def test_ttl_is_positive_and_bounded(self, file_cache):
        await file_cache.put("k", "v", expire=10)
        ttl = await file_cache.expire("k")
        assert 0 < ttl <= 10

    @pytest.mark.asyncio
    async def test_increment_seeds_when_absent_and_adds_value(self, file_cache):
        assert await file_cache.increment("cnt", 5, expire=60) == 5
        assert await file_cache.increment("cnt", 5, expire=60) == 10
        assert await file_cache.increment("cnt", 5, expire=60) == 15
        assert await file_cache.get("cnt") == 15

    @pytest.mark.asyncio
    async def test_delete_removes_entry(self, file_cache):
        await file_cache.put("k", "v", expire=60)
        assert await file_cache.delete("k") is True
        assert await file_cache.get("k") is None

    @pytest.mark.asyncio
    async def test_delete_missing_returns_false(self, file_cache):
        assert await file_cache.delete("nope") is False

    @pytest.mark.asyncio
    async def test_delete_expired_only_removes_stale(self, file_cache):
        await file_cache.put("gone", 1, expire=-1)
        await file_cache.put("stale", 2, expire=1)
        await asyncio.sleep(1.2)
        removed = await file_cache.delete_expired()
        assert removed >= 1
        assert await file_cache.get("stale") is None
        assert await file_cache.get("gone") == 1

    @pytest.mark.asyncio
    async def test_prefix_isolates_keys(self, isolated_db):
        c1 = Cache(prefix="users:")
        c2 = Cache(prefix="tokens:")
        await c1.put("x", 1, expire=60)
        assert await c1.get("x") == 1
        assert await c2.get("x") is None

class TestRedisCache:
    @pytest.mark.asyncio
    async def test_put_and_get_round_trip(self, redis_cache):
        await redis_cache.put("k", {"a": 1}, expire=60)
        assert await redis_cache.get("k") == {"a": 1}

    @pytest.mark.asyncio
    async def test_get_missing_returns_default(self, redis_cache):
        assert await redis_cache.get("missing", "d") == "d"
        assert await redis_cache.get("missing") is None

    @pytest.mark.asyncio
    async def test_ttl_and_never_expire(self, redis_cache):
        await redis_cache.put("ttl", "v", expire=10)
        assert await redis_cache.expire("ttl") == 10
        await redis_cache.put("forever", "v", expire=-1)
        assert await redis_cache.expire("forever") == -1

    @pytest.mark.asyncio
    async def test_increment_seeds_when_absent_and_adds_value(self, redis_cache):
        assert await redis_cache.increment("cnt", 5, expire=60) == 5
        assert await redis_cache.increment("cnt", 5, expire=60) == 10

    @pytest.mark.asyncio
    async def test_delete(self, redis_cache):
        await redis_cache.put("k", "v", expire=60)
        assert await redis_cache.delete("k") is True
        assert await redis_cache.get("k") is None

    @pytest.mark.asyncio
    async def test_delete_missing_returns_false(self, redis_cache):
        assert await redis_cache.delete("nope") is False

    @pytest.mark.asyncio
    async def test_connect_and_disconnect(self, redis_cache):
        await redis_cache.connect()
        assert redis_cache._rd is not None
        await redis_cache.disconnect()
        assert redis_cache._rd is None

    def test_requires_redis_package(self):
        with patch("renus.cache.redis._redis_lib", None):
            with pytest.raises(RuntimeError):
                RedisCache()

class TestDatabaseCache:
    @pytest_asyncio.fixture
    async def database_cache(self, isolated_db):
        from renus.db import Database, SQLiteAdapter

        database = Database(SQLiteAdapter({"database": str(isolated_db)}))

        def fake_get(self, name, *default):
            if name == "cacheDB":
                return database
            return default[0] if default else None

        with patch("renus.cache.database.Config.get", fake_get):
            Cache.clear_instances()
            cache = Cache(driver="database")
            assert isinstance(cache.backend, DatabaseCache)
            await cache.connect()
            yield cache
            await cache.disconnect()
            Cache.clear_instances()

    @pytest.mark.asyncio
    async def test_round_trip_ttl_and_delete(self, database_cache):
        await database_cache.put("payload", {"a": [1, 2]}, expire=30)
        assert await database_cache.get("payload") == {"a": [1, 2]}
        assert 0 < await database_cache.expire("payload") <= 30
        assert await database_cache.delete("payload") is True
        assert await database_cache.get("payload") is None

    @pytest.mark.asyncio
    async def test_increment_and_expired_entries(self, database_cache):
        assert await database_cache.increment("counter", 2) == 2
        assert await database_cache.increment("counter", 3) == 5
        await database_cache.put("expired", "value", expire=0)
        assert await database_cache.get("expired", "missing") == "missing"
        assert await database_cache.delete_expired() >= 0


class TestCacheFacade:
    def test_default_driver_is_file(self, isolated_db):
        cache = Cache()
        assert cache.driver == "file"
        assert isinstance(cache.backend, FileCache)

    def test_redis_driver_selects_redis_backend(self):
        with (
            patch("renus.cache.redis._redis_lib", new=object()),
            patch("renus.cache.redis._get_client", return_value=_FakeRedis()),
        ):
            cache = Cache(driver="redis")
            assert isinstance(cache.backend, RedisCache)

    def test_unknown_driver_raises(self):
        with pytest.raises(ValueError, match="Unknown cache driver"):
            Cache(driver="mongo")

    def test_get_backend_returns_file(self):
        assert isinstance(get_backend("file", "p:"), FileCache)

    def test_backends_are_reused_per_config(self):
        a = Cache(prefix="p")
        b = Cache(prefix="p")
        c = Cache(prefix="q")
        assert a.backend is b.backend
        assert a.backend is not c.backend

    @pytest.mark.asyncio
    async def test_connect_and_disconnect(self, isolated_db):
        cache = Cache()
        await cache.connect()
        from renus.cache import file as file_module

        assert file_module._conn is not None
        await cache.disconnect()
        assert file_module._conn is None

    @pytest.mark.asyncio
    async def test_connect_all_and_disconnect_all(self, isolated_db):
        cache = Cache(prefix="lifecycle")
        await Cache.connect_all()
        from renus.cache import file as file_module

        assert file_module._conn is not None
        await Cache.disconnect_all()
        assert file_module._conn is None
        assert cache.backend._conn is None

    @pytest.mark.asyncio
    async def test_async_put_get(self):
        cache = Cache()
        await cache.put("k", 42, expire=10)
        assert await cache.get("k") == 42

    @pytest.mark.asyncio
    async def test_async_increment_and_expire(self):
        cache = Cache()
        await cache.put("k", 1, expire=10)
        assert await cache.get("k") == 1
        assert await cache.increment("k", 5, expire=10) == 6
        assert await cache.increment("fresh", 5, expire=10) == 5
        assert 0 < await cache.expire("k") <= 10
        assert await cache.delete("k") is True

class TestCacheFunc:
    @pytest.mark.asyncio
    async def test_caches_result_across_calls(self):
        calls = []

        @cache(60)
        async def add(a, b):
            calls.append((a, b))
            return a + b

        assert await add(1, 2) == 3
        assert await add(1, 2) == 3
        assert len(calls) == 1

    @pytest.mark.asyncio
    async def test_distinct_args_are_not_cached_together(self):
        calls = []

        @cache(60)
        async def double(x):
            calls.append(x)
            return x * 2

        assert await double(1) == 2
        assert await double(2) == 4
        assert len(calls) == 2

class TestSignedSerialization:
    @pytest.mark.asyncio
    async def test_tampered_entry_returns_default(self, file_cache):
        from renus.cache import file as file_module

        await file_cache.put("k", {"a": 1}, expire=60)
        rid = file_cache._id("k")
        conn = file_cache._connection()
        row = conn.execute("SELECT value FROM entries WHERE key=?", (rid,)).fetchone()
        blob = bytearray(row[0])
        blob[-1] ^= 0xFF
        conn.execute("UPDATE entries SET value=? WHERE key=?", (bytes(blob), rid))
        conn.commit()
        assert await file_cache.get("k") is None

    @pytest.mark.asyncio
    async def test_unsigned_legacy_entry_returns_default_and_is_purged(self, file_cache):
        import pickle as _pickle

        from renus.cache import file as file_module

        await file_cache.put("k", "v", expire=60)
        rid = file_cache._id("k")
        conn = file_cache._connection()
        conn.execute(
            "UPDATE entries SET value=? WHERE key=?", (_pickle.dumps("evil"), rid)
        )
        conn.commit()
        assert await file_cache.get("k") is None
        assert conn.execute("SELECT value FROM entries WHERE key=?", (rid,)).fetchone() is None

    @pytest.mark.asyncio
    async def test_increment_over_unsigned_entry_resets_counter(self, file_cache):
        import pickle as _pickle

        from renus.cache import file as file_module

        await file_cache.put("cnt", 5, expire=60)
        rid = file_cache._id("cnt")
        conn = file_cache._connection()
        conn.execute(
            "UPDATE entries SET value=? WHERE key=?", (_pickle.dumps(999), rid)
        )
        conn.commit()
        assert await file_cache.increment("cnt", 3, expire=60) == 3
        assert await file_cache.get("cnt") == 3

    @pytest.mark.asyncio
    async def test_corrupt_redis_entry_returns_default(self, redis_cache):
        await redis_cache.put("k", "v", expire=60)
        redis_cache._rd.data[redis_cache._id("k")] = b"not-a-signed-blob"
        assert await redis_cache.get("k") is None

    @pytest.mark.asyncio
    async def test_tampered_redis_entry_returns_default(self, redis_cache):
        await redis_cache.put("k", {"a": 1}, expire=60)
        rid = redis_cache._id("k")
        entry = redis_cache._rd.data[rid]
        blob = bytearray(entry[0] if isinstance(entry, tuple) else entry)
        blob[-1] ^= 0xFF
        redis_cache._rd.data[rid] = bytes(blob)
        assert await redis_cache.get("k") is None


class TestConcurrency:
    @pytest.mark.asyncio
    async def test_file_increment_atomic_across_threads(self, file_cache):
        n_threads, per = 8, 100
        threads = [
            threading.Thread(target=_parallel_redis_increment, args=(file_cache, "k", 1, per))
            for _ in range(n_threads)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert await file_cache.get("k") == n_threads * per

    @pytest.mark.asyncio
    async def test_redis_increment_atomic_across_threads(self, redis_cache):
        n_threads, per = 8, 100
        threads = [
            threading.Thread(target=_parallel_redis_increment, args=(redis_cache, "k", 2, per))
            for _ in range(n_threads)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert await redis_cache.get("k") == n_threads * per * 2

    @pytest.mark.asyncio
    async def test_file_increment_atomic_across_processes(self, isolated_db):
        n_proc, per, amount = 4, 50, 1
        cache = Cache()
        await cache.delete("k")

        ctx = multiprocessing.get_context("spawn")
        procs = [
            ctx.Process(
                target=_parallel_file_increment_worker,
                args=(str(isolated_db), "k", amount, per),
            )
            for _ in range(n_proc)
        ]
        for p in procs:
            p.start()
        for p in procs:
            p.join()

        assert all(p.exitcode == 0 for p in procs), [p.exitcode for p in procs]

        assert await cache.get("k") == n_proc * per * amount
