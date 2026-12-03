# Caching

Renus provides an async caching layer for storing values with a time-to-live (TTL). It supports **file** (an embedded SQLite database), **redis**, and **database** backends behind a common `Cache` facade.

Caching appears in two places in Renus:

- **Route-level response caching** — a `cache` TTL on a `GET`/`HEAD` route caches the full response and replays it on later requests.
- **The `Cache` API** — a general-purpose key/value store you can use anywhere in your application.

## Route-level response caching

Pass a TTL in seconds to the `cache` argument when registering a `GET` (or `HEAD`) route:

```python
from renus.app import App

app = App()

@app.get('/slow-report', cache=60)
async def report():
    ...  # expensive work, run at most once every 60 seconds
```

The same works with the `Router` fluent API:

```python
from renus.router import Router

r = Router()
r.get('/slow-report', None, report, None, 60)
```

Cached responses are keyed by `request.path` (the request path only) and stored in the configured cache backend. On a cache hit the stored response is returned and annotated with an `r-cache: ok` header so you can see when a response was served from cache. See [Routing](/docs/development/routing.md) and [Application](/docs/development/app.md) for the full signature of the `cache` argument.

> Route caching only applies to `GET` and `HEAD` methods.

The endpoint-level lookup happens inside `build_endpoint` in `renus/app/handlers.py`, so middlewares still run *around* the cached dispatch. See [Middlewares](/docs/development/middlewares.md).

## Backends

The default driver is `file`. You can select a driver with the `cacheDriver` config value or the `Cache(..., driver=...)` argument. Available drivers are `file`, `redis`, and `database`.

| Driver | Name | Notes |
| ------ | ---- | ----- |
| `file`     | `"file"`     | Embedded SQLite cache stored on disk. Bundled, no extra dependency. |
| `redis`    | `"redis"`    | Redis-backed cache. Requires the optional `redis` package. |
| `database` | `"database"` | Stores cache entries through Renus `Database`. Requires `cacheDB` in `config.app`. |

## The `Cache` API

Cache operations are asynchronous. Await the regular method names in async code:

```python
from renus.cache import Cache

cache = Cache()

async def greet():
    # Store for 60 seconds (default TTL).
    await cache.put('greeting', 'hello')

    # Returns the fallback if missing or expired.
    return await cache.get('greeting', 'fallback')
```

`Cache` resolves a backend once and caches the instance. `Cache(prefix, driver)` lets you namespace keys:

```python
shared = Cache('billing:')          # file backend by default
counts = Cache('billing:', 'redis') # same prefix, redis backend
```

### Methods

All cache operations are async and delegate to the selected backend. The file and Redis backends offload their blocking storage operations; the database backend uses async database operations directly.

| Method | Description |
| ------ | ----------- |
| `put(key, value, expire=60)` | Store `value` under `key` for `expire` seconds. `expire < 0` / `None` stores forever. |
| `get(key, default=None)` | Return the value for `key`, or `default` if missing or expired. |
| `increment(key, value, expire=60)` | Add `value` to the existing value and return the new total. |
| `expire(key, default=None)` | Return the remaining TTL in seconds, or `-1` if the key is unset or has no TTL. |
| `delete(key)` | Delete `key`; returns `True` if it existed. |
| `delete_expired()` | Remove expired entries and return the number removed. A no-op on Redis. |

```python
from renus.cache import Cache

cache = Cache()

@app.get('/hits')
async def hits():
    total = await cache.increment('site:hits', 1)
    return JsonResponse({"visits": total})
```

### Selecting a driver

Pass `driver="file"`, `driver="redis"`, or `driver="database"` to `Cache`, or set the `cacheDriver` config key in the `app` config. The database driver requires `cacheDB` to be a configured `renus.db.Database` instance. See [Config](/docs/configuration/config.md) for how to set config values.

```python
from renus.cache import Cache

cache = Cache(driver='redis')
```

### `get_backend`

Gets a backend instance directly for a driver name and prefix:

```python
from renus.cache import get_backend

backend = get_backend('file', 'prefix:')
```

An unknown driver name raises `ValueError` listing the available drivers.

## Caching a function with `cache`

`cache` decorates an async function so its result is cached for a number of seconds:

```python
from renus.cache import cache

@cache(300)
async def expensive_lookup(product_id):
    ...  # computed once per 300 seconds
```

The cached key is derived from the function's file path, function name, and any string/number/collection arguments passed in. Args that are not hashable-cacheable are ignored when building the key.

## The file backend

The `file` backend stores pickled values in a single SQLite table. It is safe to use across threads and uses WAL mode with `busy_timeout`. `increment` is atomic against concurrency using `BEGIN IMMEDIATE`, retrying briefly if the database is locked.

Its database file path comes from the `cache_file_path` config value (default `storage/cache/cache.sqlite`).

## The database backend

The `database` backend uses the Renus async database API and requires a `Database` instance in `config.app` as `cacheDB`:

```python
# config/app.py
from renus.db import Database, SQLiteAdapter

cacheDriver = "database"
cacheDB = Database(SQLiteAdapter({"database": "storage/cache/cache-db.sqlite"}))
```

The backend creates its `renus_cache_entries` table or collection when connected. The configured database instance is used directly, so coordinate its connection lifecycle if the application shares it with other components. If `cacheDB` is missing, selecting this driver raises `ConfigurationError`.

## The redis backend

The `redis` backend requires the optional `redis` package:

```
pip install redis
```

Selecting the `redis` driver without the package installed raises `RuntimeError`. When using Redis, expired keys are cleaned up by Redis itself, so `delete_expired()` is a no-op.

The client uses a shared connection pool configured from the `app` config:

| Config key   | Default       |
| ------------ | ------------- |
| `redis_host` | `localhost`   |
| `redis_port` | `6379`        |
| `redis_db`   | `0`           |

`increment` on Redis is protected by a short-lived lock key with an expiry token to avoid lost updates.

## Keys

Every stored key is namespaced by the prefix and hashed with SHA-3 (`hash_key` in `renus/cache/utils.py`), so keys never collide on the raw string and are safe to use in any backend.
