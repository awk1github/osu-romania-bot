"""
Read-only JSON routes for the website (see web/ and utils/web_data.py).

Everything is public information. Results are calculated in a worker
thread and cached for a short time, so a busy website cannot slow the
bot's Discord commands down.
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Awaitable, Callable

from aiohttp import web

from utils import circuit
from utils import scene_stats
from utils import web_data

CACHE_SECONDS = int(os.getenv("WEB_CACHE_SECONDS", "60"))
ALLOW_ORIGIN = os.getenv("WEB_ALLOW_ORIGIN", "*")


class Cache:
    """Keeps one value per key for a short time; one calculation at a time."""

    def __init__(self, seconds: int) -> None:
        self.seconds = seconds
        self.values: dict[str, tuple[float, Any]] = {}
        self.locks: dict[str, asyncio.Lock] = {}

    async def get(self, key: str, build: Callable[[], Awaitable[Any]]) -> Any:
        hit = self.values.get(key)

        if hit and time.monotonic() - hit[0] < self.seconds:
            return hit[1]

        lock = self.locks.setdefault(key, asyncio.Lock())

        async with lock:
            hit = self.values.get(key)

            if hit and time.monotonic() - hit[0] < self.seconds:
                return hit[1]

            value = await build()
            self.values[key] = (time.monotonic(), value)

            return value


cache = Cache(CACHE_SECONDS)


def guild_id() -> int:
    return int(os.getenv("GUILD_ID", "0") or 0)


def reply(payload: Any, status: int = 200) -> web.Response:
    return web.json_response(
        payload,
        status=status,
        headers={
            "Cache-Control": f"public, max-age={CACHE_SECONDS}",
            "Access-Control-Allow-Origin": ALLOW_ORIGIN,
        },
    )


async def _circuit() -> circuit.Circuit:
    async def build() -> circuit.Circuit:
        ranks = await asyncio.to_thread(scene_stats.known_ranks)

        return await asyncio.to_thread(
            circuit.compute, guild_id(), None, None, ranks
        )

    return await cache.get("circuit", build)


async def circuit_overview(request: web.Request) -> web.Response:
    data = await _circuit()

    return reply(web_data.circuit_overview(data))


async def circuit_player(request: web.Request) -> web.Response:
    try:
        osu_id = int(request.match_info["osu_id"])
    except ValueError:
        return reply({"error": "bad id"}, 400)

    payload = web_data.circuit_player(await _circuit(), osu_id)

    if payload is None:
        return reply({"error": "no circuit points for this player"}, 404)

    return reply(payload)


async def circuit_rules(request: web.Request) -> web.Response:
    return reply(web_data.circuit_rules(circuit.load_rules()))


async def tournaments(request: web.Request) -> web.Response:
    async def build() -> dict[str, Any]:
        return await asyncio.to_thread(web_data.tournaments, guild_id())

    return reply(await cache.get("tournaments", build))


def register(app: web.Application) -> None:
    app.router.add_get("/api/v1/circuit", circuit_overview)
    app.router.add_get("/api/v1/circuit/rules", circuit_rules)
    app.router.add_get("/api/v1/circuit/player/{osu_id}", circuit_player)
    app.router.add_get("/api/v1/tournaments", tournaments)
