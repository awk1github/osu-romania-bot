from __future__ import annotations

import asyncio
import logging
import os
import time
import json

from typing import Any
from urllib.parse import quote
from collections import OrderedDict

import aiohttp
import rosu_pp_py


logger = logging.getLogger(__name__)

ACCESS_TOKEN: str | None = None
TOKEN_EXPIRES = 0.0
TOKEN_LOCK = asyncio.Lock()

BEATMAP_CACHE: OrderedDict[int, bytes] = OrderedDict()
BEATMAP_CACHE_LIMIT = 128

class OsuAPI:
    """Small asynchronous wrapper around the public osu! API v2."""

    BASE_URL = "https://osu.ppy.sh/api/v2"
    TOKEN_URL = "https://osu.ppy.sh/oauth/token"
    API_VERSION = "20220705"
    REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=20)

    SESSION: aiohttp.ClientSession | None = None
    SESSION_LOCK = asyncio.Lock()

    @classmethod
    async def get_session(cls) -> aiohttp.ClientSession:
        if cls.SESSION is not None and not cls.SESSION.closed:
            return cls.SESSION

        async with cls.SESSION_LOCK:
            if cls.SESSION is None or cls.SESSION.closed:
                connector = aiohttp.TCPConnector(
                    limit=100,
                    limit_per_host=5,
                    ttl_dns_cache=300,
                )

                cls.SESSION = aiohttp.ClientSession(
                    timeout=cls.REQUEST_TIMEOUT,
                    connector=connector,
                )

        return cls.SESSION

    @classmethod
    async def close_session(cls) -> None:
        if cls.SESSION is not None and not cls.SESSION.closed:
            await cls.SESSION.close()

        cls.SESSION = None

    @staticmethod
    async def get_access_token(force_refresh: bool = False) -> str | None:
        global ACCESS_TOKEN, TOKEN_EXPIRES

        if (
            not force_refresh
            and ACCESS_TOKEN
            and time.time() < TOKEN_EXPIRES
        ):
            return ACCESS_TOKEN

        async with TOKEN_LOCK:
            if (
                not force_refresh
                and ACCESS_TOKEN
                and time.time() < TOKEN_EXPIRES
            ):
                return ACCESS_TOKEN

            client_id = os.getenv("OSU_CLIENT_ID")
            client_secret = os.getenv("OSU_CLIENT_SECRET")

            if not client_id or not client_secret:
                logger.error(
                    "OSU_CLIENT_ID or OSU_CLIENT_SECRET is not configured."
                )
                return None

            payload = {
                "client_id": int(client_id),
                "client_secret": client_secret,
                "grant_type": "client_credentials",
                "scope": "public",
            }

            try:
                session = await OsuAPI.get_session()

                async with session.post(
                    OsuAPI.TOKEN_URL,
                    json=payload,
                ) as response:
                    if response.status != 200:
                        body = await response.text()
                        logger.error(
                            "osu! OAuth failed with HTTP %s: %s",
                            response.status,
                            body[:500],
                        )
                        return None

                    data = await response.json()

            except (aiohttp.ClientError, asyncio.TimeoutError):
                logger.exception("Failed to request an osu! OAuth token.")
                return None

            token = data.get("access_token")
            expires_in = data.get("expires_in")

            if not token or expires_in is None:
                logger.error("osu! OAuth returned an invalid token response.")
                return None

            ACCESS_TOKEN = str(token)
            TOKEN_EXPIRES = time.time() + float(expires_in) - 60

            return ACCESS_TOKEN

    @staticmethod
    async def api_get(
        endpoint: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> Any | None:
        """Send an authenticated GET request to osu! API v2."""

        endpoint = endpoint.lstrip("/")
        url = f"{OsuAPI.BASE_URL}/{endpoint}"

        for attempt in range(2):
            token = await OsuAPI.get_access_token(
                force_refresh=attempt == 1
            )

            if token is None:
                return None

            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "x-api-version": OsuAPI.API_VERSION,
            }

            try:
                session = await OsuAPI.get_session()

                async with session.get(
                    url,
                    headers=headers,
                    params=params,
                ) as response:
                        if response.status == 401 and attempt == 0:
                            continue

                        if response.status == 404:
                            return None

                        if response.status == 429:
                            retry_after = response.headers.get("Retry-After", "1")
                            try:
                                delay = min(float(retry_after), 10.0)
                            except ValueError:
                                delay = 1.0

                            logger.warning(
                                "osu! API rate limited %s; retrying in %.1fs.",
                                endpoint,
                                delay,
                            )
                            await asyncio.sleep(delay)
                            continue

                        if response.status != 200:
                            body = await response.text()
                            logger.error(
                                "osu! API GET %s failed with HTTP %s: %s",
                                endpoint,
                                response.status,
                                body[:500],
                            )
                            return None

                        return await response.json()

            except (aiohttp.ClientError, asyncio.TimeoutError):
                logger.exception("osu! API request failed: GET %s", endpoint)
                return None

        return None

    # USERS

    @staticmethod
    async def get_user(
        user: str | int,
        mode: str = "osu",
    ) -> dict[str, Any] | None:
        user_value = quote(str(user), safe="")
        data = await OsuAPI.api_get(
            f"users/{user_value}/{mode}",
            params={"key": "id" if isinstance(user, int) else "username"},
        )
        return data if isinstance(data, dict) else None

    # USER SCORES

    @staticmethod
    async def get_user_scores(
        user_id: int,
        score_type: str,
        *,
        mode: str = "osu",
        limit: int = 50,
        offset: int = 0,
        include_fails: bool = False,
        legacy_only: bool = False,
    ) -> list[dict[str, Any]]:
        if score_type not in {"best", "recent", "firsts", "pinned"}:
            raise ValueError(f"Unsupported score type: {score_type}")

        params: dict[str, Any] = {
            "mode": mode,
            "limit": max(1, min(int(limit), 100)),
            "offset": max(0, int(offset)),
            "legacy_only": int(legacy_only),
        }

        if score_type == "recent":
            params["include_fails"] = int(include_fails)

        data = await OsuAPI.api_get(
            f"users/{int(user_id)}/scores/{score_type}",
            params=params,
        )

        return data if isinstance(data, list) else []

    @staticmethod
    async def get_recent(
        user_id: int,
        *,
        mode: str = "osu",
        include_fails: bool = False,
    ) -> dict[str, Any] | None:
        scores = await OsuAPI.get_user_scores(
            user_id,
            "recent",
            mode=mode,
            limit=1,
            include_fails=include_fails,
        )
        return scores[0] if scores else None

    @staticmethod
    async def get_top(
        user_id: int,
        *,
        mode: str = "osu",
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        return await OsuAPI.get_user_scores(
            user_id,
            "best",
            mode=mode,
            limit=limit,
            offset=offset,
        )

    @staticmethod
    async def get_best(
        user_id: int,
        *,
        mode: str = "osu",
    ) -> dict[str, Any] | None:
        scores = await OsuAPI.get_top(user_id, mode=mode, limit=1)
        return scores[0] if scores else None

    @staticmethod
    async def get_firsts(
        user_id: int,
        *,
        mode: str = "osu",
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        return await OsuAPI.get_user_scores(
            user_id,
            "firsts",
            mode=mode,
            limit=limit,
            offset=offset,
        )

    @staticmethod
    async def get_pinned(
        user_id: int,
        *,
        mode: str = "osu",
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        return await OsuAPI.get_user_scores(
            user_id,
            "pinned",
            mode=mode,
            limit=limit,
            offset=offset,
        )

    @staticmethod
    async def get_score(
        score_id: int,
        *,
        ruleset: str = "osu",
    ) -> dict[str, Any] | None:
        data = await OsuAPI.api_get(
            f"scores/{ruleset}/{int(score_id)}"
        )

        if data is None:
            # Some score IDs are accepted by the ruleset-less route.
            data = await OsuAPI.api_get(f"scores/{int(score_id)}")

        return data if isinstance(data, dict) else None
    
    @staticmethod
    async def download_replay(
        score_id: int,
        legacy_score_id: int | None = None,
    ) -> tuple[bytes | None, str | None]:
        """Download a replay (.osr). Returns (bytes, None) or (None, reason).

        osu! only keeps online replays for the top 1000 of a beatmap's
        leaderboard (``has_replay`` on the score). The endpoint may refuse
        the bot's app token; the reason is returned so users get a clear
        message.
        """

        routes = [f"scores/{int(score_id)}/download"]

        if legacy_score_id:
            routes.append(f"scores/osu/{int(legacy_score_id)}/download")

        reason = "osu! did not return a replay for this score."

        for attempt in range(2):
            token = await OsuAPI.get_access_token(force_refresh=attempt == 1)

            if token is None:
                return None, "The bot could not authenticate with osu!."

            retry = False

            for route in routes:
                try:
                    session = await OsuAPI.get_session()

                    async with session.get(
                        f"{OsuAPI.BASE_URL}/{route}",
                        headers={
                            "Authorization": f"Bearer {token}",
                            "x-api-version": OsuAPI.API_VERSION,
                        },
                        timeout=aiohttp.ClientTimeout(total=30),
                    ) as response:
                        if response.status == 200:
                            data = await response.read()

                            if data:
                                return data, None

                        elif response.status == 401 and attempt == 0:
                            retry = True

                        elif response.status in (401, 403):
                            reason = (
                                "osu! refused to give the bot this replay "
                                "(replay downloads need extra permission)."
                            )

                        elif response.status == 404:
                            reason = (
                                "osu! no longer has this replay (only the "
                                "top 1000 of a map's leaderboard are kept)."
                            )

                        else:
                            logger.error(
                                "Replay download %s failed with HTTP %s",
                                route,
                                response.status,
                            )

                except (aiohttp.ClientError, asyncio.TimeoutError):
                    logger.exception("Replay download failed: %s", route)
                    reason = "osu! did not answer in time."

            if not retry:
                break

        return None, reason

    @staticmethod
    async def get_legacy_score(
        score_id: int,
        mode: str = "osu",
    ):
        return await OsuAPI.api_get(
            f"scores/{mode}/{score_id}"
        )

    @staticmethod
    async def get_beatmap_file(beatmap_id: int) -> bytes | None:
        if beatmap_id in BEATMAP_CACHE:
            BEATMAP_CACHE.move_to_end(beatmap_id)
            return BEATMAP_CACHE[beatmap_id]

        url = f"https://osu.ppy.sh/osu/{beatmap_id}"

        session = await OsuAPI.get_session()

        async with session.get(url) as response:
            if response.status != 200:
                return None

            data = await response.read()

        BEATMAP_CACHE[beatmap_id] = data

        if len(BEATMAP_CACHE) > BEATMAP_CACHE_LIMIT:
            BEATMAP_CACHE.popitem(last=False)

        return data

    @staticmethod
    def normalize_mods(mods: Any) -> list[dict[str, Any]]:
        """Return mods as [{"acronym": "DT", "settings": {...}}, ...]."""

        normalized: list[dict[str, Any]] = []

        for mod in mods or []:
            if isinstance(mod, str):
                normalized.append({"acronym": mod.upper()})

            elif isinstance(mod, dict) and mod.get("acronym"):
                item: dict[str, Any] = {
                    "acronym": str(mod["acronym"]).upper()
                }
                settings = mod.get("settings")

                if isinstance(settings, dict) and settings:
                    item["settings"] = settings

                normalized.append(item)

        return normalized

    @staticmethod
    def get_clock_rate(mods: list[dict[str, Any]]) -> float:
        """
        Speed multiplier of the play.

        DT/NC default to 1.5 and HT/DC to 0.75, but lazer lets the player
        pick a custom rate, which is stored in the mod's `speed_change`.
        """

        rate = 1.0

        for mod in mods:
            acronym = mod["acronym"]

            if acronym in ("DT", "NC"):
                rate = 1.5
            elif acronym in ("HT", "DC"):
                rate = 0.75
            else:
                continue

            custom = (mod.get("settings") or {}).get("speed_change")

            try:
                if custom is not None:
                    rate = float(custom)
            except (TypeError, ValueError):
                pass

        return max(0.5, min(2.0, rate))

    @staticmethod
    async def calculate_play_stats(
        score: dict[str, Any],
    ) -> dict[str, Any] | None:
        """
        Calculate everything the embed needs, with the real mods and
        clock rate applied:

        pp, fc_pp, ss_pp, stars, ar, od, cs, hp, bpm, clock_rate

        The result is also stored in score["_calc"] so the embed can pick
        it up without changing the callers.
        """
        beatmap = score.get("beatmap") or {}
        beatmap_id = beatmap.get("id") or score.get("beatmap_id")

        if beatmap_id is None:
            return None

        beatmap_bytes = await OsuAPI.get_beatmap_file(int(beatmap_id))
        if beatmap_bytes is None:
            return None

        mods = OsuAPI.normalize_mods(score.get("mods"))
        acronyms = {mod["acronym"] for mod in mods}
        clock_rate = OsuAPI.get_clock_rate(mods)

        # Classic/stable scores contain CL.
        # Scores without CL use lazer scoring.
        lazer = "CL" not in acronyms

        statistics = score.get("statistics") or {}

        def get_stat(*names: str) -> int:
            for name in names:
                value = statistics.get(name)

                if value is not None:
                    try:
                        return int(value)
                    except (TypeError, ValueError):
                        return 0

            return 0

        n300 = get_stat("great", "count_300")
        n100 = get_stat("ok", "count_100")
        n50 = get_stat("meh", "count_50")
        misses = get_stat("miss", "count_miss")

        combo = score.get("max_combo")

        if combo is None:
            combo = score.get("maximum_combo")

        try:
            combo = int(combo) if combo is not None else None
        except (TypeError, ValueError):
            combo = None

        # Lazer slider information (only meaningful with lazer scoring).
        slider_extras: dict[str, int] = {}

        if lazer:
            large_ticks = statistics.get("large_tick_hit")
            slider_ends = statistics.get("slider_tail_hit")

            if large_ticks is not None:
                slider_extras["large_tick_hits"] = int(large_ticks)

            if slider_ends is not None:
                slider_extras["slider_end_hits"] = int(slider_ends)

        api_bpm = beatmap.get("bpm")

        def calculate() -> dict[str, Any] | None:
            parsed_map = rosu_pp_py.Beatmap(bytes=beatmap_bytes)

            if parsed_map.is_suspicious():
                return None

            priority = rosu_pp_py.HitResultPriority.BestCase

            def build(cls, required: dict, optional: dict | None = None):
                # Optional kwargs may not exist in every rosu-pp-py
                # version, so fall back to the required ones.
                try:
                    return cls(**required, **(optional or {}))
                except TypeError:
                    logger.warning(
                        "%s rejected %s, retrying without them.",
                        cls.__name__,
                        list((optional or {}).keys()),
                    )
                    return cls(**required)

            def performance(optional: dict | None = None, **counts):
                return build(
                    rosu_pp_py.Performance,
                    {
                        "mods": mods,
                        "clock_rate": clock_rate,
                        "lazer": lazer,
                        "hitresult_priority": priority,
                        **counts,
                    },
                    optional,
                )

            # Difficulty with the real mods + clock rate.
            difficulty = build(
                rosu_pp_py.Difficulty,
                {"mods": mods, "clock_rate": clock_rate},
                {"lazer": lazer},
            ).calculate(parsed_map)

            # AR/OD/CS/HP after DT/HT/EZ/HR and the clock rate.
            attributes = rosu_pp_py.BeatmapAttributesBuilder(
                map=parsed_map,
                mods=mods,
                clock_rate=clock_rate,
            ).build()

            # Actual play.
            current_counts: dict[str, Any] = {
                "n300": n300,
                "n100": n100,
                "n50": n50,
                "misses": misses,
            }

            if combo is not None:
                current_counts["combo"] = combo

            current_pp = performance(
                slider_extras, **current_counts
            ).calculate(parsed_map).pp

            # IF FC: every miss becomes a 300, 100s/50s are kept and the
            # combo defaults to the map's max combo.
            fc_pp = performance(
                slider_extras,
                n300=n300 + misses,
                n100=n100,
                n50=n50,
                misses=0,
            ).calculate(parsed_map).pp

            # SS.
            ss_pp = performance(
                accuracy=100.0,
                misses=0,
            ).calculate(parsed_map).pp

            base_bpm = getattr(parsed_map, "bpm", None) or api_bpm

            try:
                bpm = float(base_bpm) * clock_rate
            except (TypeError, ValueError):
                bpm = None

            return {
                "pp": current_pp,
                "fc_pp": fc_pp,
                "ss_pp": ss_pp,
                "stars": difficulty.stars,
                "ar": attributes.ar,
                "od": attributes.od,
                "cs": attributes.cs,
                "hp": attributes.hp,
                "bpm": bpm,
                "clock_rate": clock_rate,
            }

        try:
            stats = await asyncio.to_thread(calculate)

        except Exception:
            logger.exception(
                "PP calculation failed for beatmap %s",
                beatmap_id,
            )
            return None

        if stats is not None:
            logger.debug(
                "beatmap %s mods=%s rate=%.2f stars=%.2f pp=%.2f "
                "fc=%.2f ss=%.2f",
                beatmap_id,
                [m["acronym"] for m in mods],
                clock_rate,
                stats["stars"],
                stats["pp"],
                stats["fc_pp"],
                stats["ss_pp"],
            )
            score["_calc"] = stats

        return stats

    @staticmethod
    async def calculate_pp_values(
        score: dict[str, Any],
    ) -> tuple[float | None, float | None, float | None]:
        """
        Returns (current_pp, fc_pp, ss_pp).

        Kept for existing callers; it also fills score["_calc"] with the
        DT-adjusted stats used by ScoreEmbed.recent().
        """
        stats = await OsuAPI.calculate_play_stats(score)

        if stats is None:
            return None, None, None

        return stats["pp"], stats["fc_pp"], stats["ss_pp"]

    @staticmethod
    async def calculate_fc_pp(score) -> float | None:
        """
        Compatibility wrapper for existing callers.
        """
        if isinstance(score, str):
            score = json.loads(score)

        _, fc_pp, _ = await OsuAPI.calculate_pp_values(score)

        return fc_pp

    # BEATMAPS

    @staticmethod
    async def get_beatmap(beatmap_id: int) -> dict[str, Any] | None:
        data = await OsuAPI.api_get(f"beatmaps/{int(beatmap_id)}")
        return data if isinstance(data, dict) else None

    @staticmethod
    async def get_beatmaps(
        beatmap_ids: list[int],
    ) -> dict[int, dict[str, Any]]:
        """Several beatmaps at once (the API takes up to 50 ids)."""

        found: dict[int, dict[str, Any]] = {}
        ids = list(dict.fromkeys(int(i) for i in beatmap_ids))

        for start in range(0, len(ids), 50):
            data = await OsuAPI.api_get(
                "beatmaps",
                params={"ids[]": ids[start : start + 50]},
            )

            if isinstance(data, dict):
                for beatmap in data.get("beatmaps") or []:
                    found[int(beatmap["id"])] = beatmap

        return found

    @staticmethod
    async def get_beatmapset(beatmapset_id: int) -> dict[str, Any] | None:
        data = await OsuAPI.api_get(
            f"beatmapsets/{int(beatmapset_id)}"
        )
        return data if isinstance(data, dict) else None

    @staticmethod
    async def get_user_beatmap_score(
        beatmap_id: int | str,
        user_id: int | str,
        *,
        ruleset: str = "osu",
        legacy_only: bool = False,
    ) -> dict[str, Any] | None:
        data = await OsuAPI.api_get(
            f"beatmaps/{int(beatmap_id)}/scores/users/{int(user_id)}",
            params={
                "ruleset": ruleset,
                "legacy_only": int(legacy_only),
            },
        )
        return data if isinstance(data, dict) else None

    @staticmethod
    async def enrich_score(
        score: dict[str, Any],
        *,
        include_user: bool = True,
        include_beatmap: bool = True,
        include_beatmapset: bool = True,
    ) -> dict[str, Any]:
        """Fill compact score relations with complete API objects."""

        enriched = dict(score)
        compact_beatmap = score.get("beatmap") or {}

        user_id = score.get("user_id") or (score.get("user") or {}).get("id")
        beatmap_id = score.get("beatmap_id") or compact_beatmap.get("id")
        beatmapset_id = compact_beatmap.get("beatmapset_id")

        if beatmapset_id is None:
            beatmapset_id = (score.get("beatmapset") or {}).get("id")

        jobs: list[tuple[str, Any]] = []

        if include_user and user_id is not None:
            jobs.append(("user", OsuAPI.get_user(int(user_id))))

        if include_beatmap and beatmap_id is not None:
            jobs.append(("beatmap", OsuAPI.get_beatmap(int(beatmap_id))))

        if include_beatmapset and beatmapset_id is not None:
            jobs.append(
                ("beatmapset", OsuAPI.get_beatmapset(int(beatmapset_id)))
            )

        if jobs:
            results = await asyncio.gather(
                *(job for _, job in jobs),
                return_exceptions=True,
            )

            for (key, _), result in zip(jobs, results):
                if isinstance(result, Exception):
                    logger.warning(
                        "Failed to enrich score relation %s: %r",
                        key,
                        result,
                    )
                    continue

                if result:
                    enriched[key] = result

        return enriched
