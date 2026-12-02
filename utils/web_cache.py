"""Short-lived caches shared by the website's routes."""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Awaitable, Callable

from dotenv import load_dotenv

load_dotenv()

CACHE_SECONDS = int(os.getenv("WEB_CACHE_SECONDS", "60"))


class Cache:
    """Keeps one value per key for a short time; one calculation at a time."""

    def __init__(self, seconds: int) -> None:
        self.seconds = seconds
        self.values: dict[str, tuple[float, Any]] = {}
        self.locks: dict[str, asyncio.Lock] = {}

    def fresh(self, key: str) -> tuple[bool, Any]:
        hit = self.values.get(key)

        if hit and time.monotonic() - hit[0] < self.seconds:
            return True, hit[1]

        return False, None

    def put(self, key: str, value: Any) -> None:
        if len(self.values) >= 2000:  # ids come from visitors: keep it bounded
            self.values.clear()
            self.locks.clear()

        self.values[key] = (time.monotonic(), value)

    async def get(self, key: str, build: Callable[[], Awaitable[Any]]) -> Any:
        ok, value = self.fresh(key)

        if ok:
            return value

        lock = self.locks.setdefault(key, asyncio.Lock())

        async with lock:
            ok, value = self.fresh(key)

            if ok:
                return value

            value = await build()
            self.put(key, value)

            return value

    def clear(self) -> None:
        self.values.clear()


cache = Cache(CACHE_SECONDS)
# The skill fit is heavy: keep its results longer.
slow = Cache(max(CACHE_SECONDS, 300))


def invalidate() -> None:
    """After an edit from the website: show the change at once."""

    cache.clear()
    slow.clear()
