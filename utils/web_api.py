"""
JSON routes for the website (see web/ and utils/web_data.py).

Reading is public information. Results are calculated in a worker thread
and cached for a short time, so a busy website cannot slow the bot's
Discord commands down. Changes (utils/web_admin.py) need a login.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import os
from typing import Any, Awaitable, Callable

from aiohttp import web

from utils import circuit
from utils import scene_stats
from utils import web_admin, web_auth, web_data, web_server_info
from utils.web_cache import CACHE_SECONDS, cache, slow

log = logging.getLogger(__name__)

ALLOW_ORIGIN = os.getenv("WEB_ALLOW_ORIGIN", "*")

# How often the heavy results are rebuilt in the background.
REFRESH_SECONDS = 600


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


def api(handler: Callable[[web.Request], Awaitable[web.Response]]):
    """A failing route answers with JSON and leaves a traceback in the log."""

    @functools.wraps(handler)
    async def wrapped(request: web.Request) -> web.Response:
        try:
            return await handler(request)
        except web.HTTPException:
            raise
        except Exception as error:
            log.exception("website route %s failed", request.path)

            return web.json_response(
                {"error": "server error", "detail": f"{type(error).__name__}: {error}"[:300]},
                status=500,
                headers={"Access-Control-Allow-Origin": ALLOW_ORIGIN},
            )

    return wrapped


def _id(request: web.Request, key: str) -> int | None:
    try:
        return int(request.match_info[key])
    except ValueError:
        return None


# ---------------------------------------------------------------- builders

async def _circuit_build() -> circuit.Circuit:
    ranks = await asyncio.to_thread(scene_stats.known_ranks)

    return await asyncio.to_thread(circuit.compute, guild_id(), None, None, ranks)


async def _circuit() -> circuit.Circuit:
    return await slow.get("circuit", _circuit_build)


async def _leaderboard() -> dict[str, Any]:
    async def build() -> dict[str, Any]:
        return await asyncio.to_thread(web_data.leaderboard)

    return await slow.get("leaderboard", build)


# ------------------------------------------------------------------ routes

@api
async def circuit_overview(request: web.Request) -> web.Response:
    return reply(web_data.circuit_overview(await _circuit()))


@api
async def circuit_player(request: web.Request) -> web.Response:
    osu_id = _id(request, "osu_id")

    if osu_id is None:
        return reply({"error": "bad id"}, 400)

    payload = web_data.circuit_player(await _circuit(), osu_id)

    if payload is None:
        return reply({"error": "no circuit points for this player"}, 404)

    return reply(payload)


@api
async def circuit_rules(request: web.Request) -> web.Response:
    return reply(web_data.circuit_rules(circuit.load_rules()))


@api
async def tournaments(request: web.Request) -> web.Response:
    async def build() -> dict[str, Any]:
        return await asyncio.to_thread(web_data.tournaments, guild_id())

    return reply(await cache.get("tournaments", build))


@api
async def leaderboard(request: web.Request) -> web.Response:
    return reply(await _leaderboard())


@api
async def player(request: web.Request) -> web.Response:
    osu_id = _id(request, "osu_id")

    if osu_id is None:
        return reply({"error": "bad id"}, 400)

    async def build() -> dict[str, Any] | None:
        return await asyncio.to_thread(web_data.player, guild_id(), osu_id)

    payload = await slow.get(f"player:{osu_id}", build)

    if payload is None:
        return reply({"error": "unknown player"}, 404)

    return reply(payload)


@api
async def tournament(request: web.Request) -> web.Response:
    tid = _id(request, "tid")

    if tid is None:
        return reply({"error": "bad id"}, 400)

    async def build() -> dict[str, Any] | None:
        return await asyncio.to_thread(web_data.tournament, guild_id(), tid)

    payload = await cache.get(f"tournament:{tid}", build)

    if payload is None:
        return reply({"error": "unknown tournament"}, 404)

    return reply(payload)


@api
async def schedule(request: web.Request) -> web.Response:
    async def build() -> dict[str, Any]:
        return await asyncio.to_thread(web_data.schedule, guild_id())

    return reply(await cache.get("schedule", build))


@api
async def stats(request: web.Request) -> web.Response:
    async def build() -> dict[str, Any]:
        return await asyncio.to_thread(web_data.stats, guild_id())

    return reply(await cache.get("stats", build))


@api
async def news(request: web.Request) -> web.Response:
    async def build() -> dict[str, Any]:
        return await asyncio.to_thread(web_data.news, 30)

    return reply(await cache.get("news", build))


@api
async def mappools(request: web.Request) -> web.Response:
    async def build() -> dict[str, Any]:
        return await asyncio.to_thread(web_data.mappool_index, guild_id())

    return reply(await cache.get("mappools", build))


async def _titles(beatmap_ids: list[int]) -> dict[int, str]:
    from views.tournament import map_titles  # the bot's own cached lookup

    return await map_titles(beatmap_ids)


@api
async def mappool(request: web.Request) -> web.Response:
    tid = _id(request, "tid")

    if tid is None:
        return reply({"error": "bad id"}, 400)

    async def build() -> dict[str, Any] | None:
        data = await asyncio.to_thread(web_data.mappool, guild_id(), tid)

        if data is None:
            return None

        try:
            titles = await _titles([m["beatmap_id"] for m in data["maps"]])
        except Exception:
            log.warning("could not look up map titles", exc_info=True)
            titles = {}

        for item in data["maps"]:
            item["title"] = titles.get(item["beatmap_id"])

        return data

    payload = await slow.get(f"mappool:{tid}", build)

    if payload is None:
        return reply({"error": "unknown mappool"}, 404)

    return reply(payload)


@api
async def site_text(request: web.Request) -> web.Response:
    async def build() -> dict[str, Any]:
        return await asyncio.to_thread(web_data.site_text)

    response = reply(await cache.get("site_text", build))
    response.headers["Cache-Control"] = "no-cache"  # the owner sees a change at once

    return response


def _guild():
    bot = web_auth.bot

    return bot.get_guild(guild_id()) if bot else None


@api
async def server(request: web.Request) -> web.Response:
    async def build() -> dict[str, Any]:
        return await asyncio.to_thread(web_server_info.server, _guild())

    return reply(await cache.get("server", build))


@api
async def staff(request: web.Request) -> web.Response:
    async def build() -> dict[str, Any]:
        return await asyncio.to_thread(web_server_info.staff, _guild())

    return reply(await slow.get("staff", build))


# ------------------------------------------------------------------ warm-up

async def _refresh_forever() -> None:
    """Build the heavy results early and keep them fresh, so a visitor never
    waits for the skill fit."""

    while True:
        for name, build in (("leaderboard", _leaderboard), ("circuit", _circuit)):
            try:
                slow.values.pop(name, None)
                await build()
            except Exception:
                log.exception("could not prepare %s for the website", name)

        await asyncio.sleep(REFRESH_SECONDS)


async def _start(app: web.Application) -> None:
    app["web_warm"] = asyncio.create_task(_refresh_forever())


async def _stop(app: web.Application) -> None:
    app["web_warm"].cancel()


def register(app: web.Application, bot: Any = None) -> None:
    web_auth.register(app, bot)
    web_admin.register(app)

    app.router.add_get("/api/v1/circuit", circuit_overview)
    app.router.add_get("/api/v1/circuit/rules", circuit_rules)
    app.router.add_get("/api/v1/circuit/player/{osu_id}", circuit_player)
    app.router.add_get("/api/v1/tournaments", tournaments)
    app.router.add_get("/api/v1/leaderboard", leaderboard)
    app.router.add_get("/api/v1/player/{osu_id}", player)
    app.router.add_get("/api/v1/tournaments/{tid}", tournament)
    app.router.add_get("/api/v1/stats", stats)
    app.router.add_get("/api/v1/schedule", schedule)
    app.router.add_get("/api/v1/news", news)
    app.router.add_get("/api/v1/mappools", mappools)
    app.router.add_get("/api/v1/mappools/{tid}", mappool)
    app.router.add_get("/api/v1/server", server)
    app.router.add_get("/api/v1/staff", staff)
    app.router.add_get("/api/v1/site-text", site_text)
    app.on_startup.append(_start)
    app.on_cleanup.append(_stop)
