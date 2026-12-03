from __future__ import annotations

import asyncio
import functools
import json
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from renus.log import Log

from .matcher import is_due, matches
from .runner import run_with_retry, run_with_retry_async
from .state import Spec

_LAST_RUN_PATH = Path("storage/cache/schedule.json")
_LAST_RUN_LOCK = threading.RLock()


def _load_last_runs() -> dict[str, datetime]:
    with _LAST_RUN_LOCK:
        try:
            raw = json.loads(_LAST_RUN_PATH.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    if not isinstance(raw, dict):
        return {}

    last_runs = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        try:
            last_runs[key] = datetime.fromisoformat(value)
        except ValueError:
            continue
    return last_runs


def _save_last_runs(last_runs: dict[str, datetime]) -> None:
    with _LAST_RUN_LOCK:
        _LAST_RUN_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            key: value.isoformat()
            for key, value in last_runs.items()
            if isinstance(value, datetime)
        }
        temporary_path = _LAST_RUN_PATH.with_suffix(".json.tmp")
        temporary_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary_path.replace(_LAST_RUN_PATH)


class Schedule:
    """A fluent builder for defining and running scheduled jobs."""

    def __init__(self, timedelta: timedelta = timedelta()) -> None:
        """Initialize a schedule with a fresh spec and no registered jobs."""
        self._spec = Spec()
        self._job_list: dict[str, Callable[[], Any]] = {}
        self._last_run: dict[str, datetime] = _load_last_runs()
        self._locks: dict[str, threading.Lock] = {}
        self._timezone = UTC
        self._timedelta = timedelta

    def every(self, n: int = 1) -> Schedule:
        """Reset the spec and set the run interval to ``n`` units."""
        self._spec = Spec()
        self._spec.interval = n
        return self

    def weeks(self) -> Schedule:
        """Schedule jobs to run on a weekly basis."""
        self._spec.unit = "weeks"
        return self

    def days(self) -> Schedule:
        """Schedule jobs to run on a daily basis."""
        self._spec.unit = "days"
        return self

    def hours(self) -> Schedule:
        """Schedule jobs to run on an hourly basis."""
        self._spec.unit = "hours"
        return self

    def minutes(self) -> Schedule:
        """Schedule jobs to run on a per-minute basis."""
        self._spec.unit = "minutes"
        return self

    def seconds(self) -> Schedule:
        """Schedule jobs to run on a per-second basis."""
        self._spec.unit = "seconds"
        return self

    def max_try(self, n: int) -> Schedule:
        """Set the maximum run attempts for a job."""
        self._spec.max_try = n
        return self

    def at(
        self,
        day: str | None = None,
        hour: int | None = None,
        minute: int | None = None,
        secound: int | None = None,
    ) -> Schedule:
        """Target the job at specific day, hour, minute, and second."""
        self._spec.at.day = day
        self._spec.at.hour = hour
        self._spec.at.minute = minute
        self._spec.at.second = secound
        return self

    def forget(
        self,
        days: list | None = None,
        hours: list | None = None,
        minutes: list | None = None,
        seconds: list | None = None,
    ) -> Schedule:
        """Skip the job on the given days, hours, minutes, or seconds."""
        self._spec.forget.day = days
        self._spec.forget.hour = hours
        self._spec.forget.minute = minutes
        self._spec.forget.second = seconds
        return self

    def do(self, key: str, func: Callable, *args: Any, **kwargs: Any) -> None:
        """Register ``func`` as a job under ``key`` when it is due to run."""
        now = datetime.now(self._timezone)
        local_now = now + self._timedelta

        job_func = functools.partial(func, *args, **kwargs)
        try:
            functools.update_wrapper(job_func, func)
        except AttributeError:
            pass

        if (
            is_due(key, self._last_run, now, self._spec)
            and matches(self._spec, local_now)
        ):
            self._job_list[key] = job_func

    async def job(
        self,
        key: str,
        func: Callable[[], Any],
        parallel: bool = True,
    ) -> None:
        """Persist the run time and execute the job for ``key``."""
        now = datetime.now(self._timezone)
        self._last_run[key] = now
        await asyncio.to_thread(_save_last_runs,self._last_run)
        self._job_list.pop(key, None)
        lock = self._locks.setdefault(key, threading.Lock())
        if parallel:
            asyncio.create_task(
                self._run_job_async(
                    key, func, self._spec.max_try, now, lock, parallel=True
                )
            )
        else:
            await self._run_job_async(
                key, func, self._spec.max_try, now, lock, parallel=False
            )

    def _run_job(
        self,
        key: str,
        func: Callable[[], Any],
        max_try: int,
        now: datetime,
        lock: threading.Lock,
    ) -> None:
        with lock:
            try:
                run_with_retry(func, max_try=max_try, parallel=False)
                Log().info(f"schedule job {key} at: {now!s}")
            except Exception as exc:
                Log().error(f"schedule failed [{key}] at: {now!s} - {exc!s}")

    async def _run_job_async(
        self,
        key: str,
        func: Callable[[], Any],
        max_try: int,
        now: datetime,
        lock: threading.Lock,
        parallel: bool,
    ) -> None:
        await asyncio.to_thread(lock.acquire)
        try:
            await run_with_retry_async(func, max_try=max_try, parallel=parallel)
            Log().info(f"schedule job {key} at: {now!s}")
        except Exception as exc:
            Log().error(f"schedule failed [{key}] at: {now!s} - {exc!s}")
        finally:
            lock.release()

    async def run(self, parallel: bool = True) -> None:
        """Execute all registered jobs and wait for them to finish."""

        now = datetime.now(self._timezone)
        local_now = now + self._timedelta
        jobs = [
            (key, func)
            for key, func in self._job_list.items()
            if is_due(key, self._last_run, now, self._spec)
            and matches(self._spec, local_now)
        ]
        self._job_list.clear()
        for key, _ in jobs:
            self._last_run[key] = now
        if jobs:
            await asyncio.to_thread(_save_last_runs,self._last_run)

        async def execute(key: str, func: Callable[[], Any]) -> None:
            now = datetime.now(self._timezone)
            lock = self._locks.setdefault(key, threading.Lock())
            await self._run_job_async(
                key, func, self._spec.max_try, now, lock, parallel
            )

        if parallel:
            await asyncio.gather(*(execute(key, func) for key, func in jobs))
        else:
            for key, func in jobs:
                await execute(key, func)
