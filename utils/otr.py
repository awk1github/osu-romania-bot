"""
o!TR (osu! Tournament Rating) as a source of tournament history.

o!TR keeps the matches of thousands of osu! tournaments. From it the
bot can learn which tournaments a Romanian player took part in
(`GET /players/{id}/tournaments`) and get a whole tournament, with its
matches, maps and scores, in one request (`GET /tournaments/{id}`).

What o!TR does not know: stage names (Round of 16...), the size of the
bracket, or team names other than those in the lobby titles. A sheet
import of the same tournament adds those later.

Nothing here imports discord. The API is not stable, so everything
that touches its response shape is in this file.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import aiohttp

from utils import tournaments as db
from utils.tournament_import import (
    HOME_COUNTRY,
    QUALIFIERS,
    MatchSummary,
    summarize_match,
)

BASE_URL = "https://otr.stagec.net/api"

# VerificationStatus: 0 none, 1 pre-rejected, 2 pre-verified,
# 3 rejected, 4 verified.
VERIFIED = (2, 4)
STATUS_NAMES = {
    0: "unverified",
    1: "pre-rejected",
    2: "pre-verified",
    3: "rejected",
    4: "verified",
}

OSU_RULESET = 0


class OtrError(Exception):
    """Something went wrong talking to o!TR (the message is for admins)."""


# --------------------------------------------------
# CLIENT
# --------------------------------------------------

Fetch = Callable[[str, dict[str, Any] | None], Awaitable[Any]]


class OtrClient:
    """
    A small, polite client: one request at a time, a pause between
    requests, and a wait when o!TR asks for one (HTTP 429).
    """

    def __init__(
        self,
        api_key: str,
        *,
        min_interval: float = 0.6,
        fetch: Fetch | None = None,
    ) -> None:
        self.api_key = api_key
        self.min_interval = min_interval
        self._fetch = fetch
        self._last = 0.0
        self.requests = 0

    async def get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """The JSON of a GET, or None when o!TR says 404."""

        wait = self.min_interval - (time.monotonic() - self._last)

        if wait > 0:
            await asyncio.sleep(wait)

        try:
            self.requests += 1

            if self._fetch is not None:
                return await self._fetch(path, params)

            return await self._request(path, params)
        finally:
            self._last = time.monotonic()

    async def _request(
        self,
        path: str,
        params: dict[str, Any] | None,
    ) -> Any:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
        }
        timeout = aiohttp.ClientTimeout(total=60)

        for attempt in range(5):
            try:
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.get(
                        f"{BASE_URL}{path}",
                        params=params,
                        headers=headers,
                    ) as response:
                        status = response.status

                        if status == 200:
                            return await response.json()

                        if status == 404:
                            return None

                        if status in (401, 403):
                            raise OtrError(
                                "o!TR rejected the API key (HTTP "
                                f"{status}). Check `OTR_API_KEY`."
                            )

                        if status == 429:
                            try:
                                delay = float(
                                    response.headers.get("Retry-After", 15)
                                )
                            except ValueError:
                                delay = 15.0

                            await asyncio.sleep(min(delay, 120) + 1)
                            continue

                        if status >= 500:
                            await asyncio.sleep(3 * (attempt + 1))
                            continue

                        raise OtrError(
                            f"o!TR answered HTTP {status} for {path}."
                        )

            except (aiohttp.ClientError, asyncio.TimeoutError):
                await asyncio.sleep(3 * (attempt + 1))

        raise OtrError(f"o!TR did not answer for {path} (tried 5 times).")

    async def player_tournaments(self, osu_id: int) -> list[dict[str, Any]]:
        data = await self.get(
            f"/players/{osu_id}/tournaments",
            {"keyType": "osu", "ruleset": OSU_RULESET},
        )

        return data if isinstance(data, list) else []

    async def tournament(self, otr_id: int) -> dict[str, Any] | None:
        data = await self.get(f"/tournaments/{otr_id}")

        return data if isinstance(data, dict) else None

    async def match(self, otr_match_id: int) -> dict[str, Any] | None:
        data = await self.get(f"/matches/{otr_match_id}")

        return data if isinstance(data, dict) else None

    async def fill_matches(
        self,
        detail: dict[str, Any],
        limit: int = 150,
    ) -> int:
        """
        If the tournament came without the maps of its matches, fetch
        them one by one. Returns how many matches were fetched.
        """

        matches = detail.get("matches") or []

        if not matches:
            return 0

        has_scores = any(
            game.get("scores")
            for match in matches
            for game in (match.get("games") or [])
        )

        # Scores only name o!TR player ids: without a player list
        # nobody can be matched to an osu! account.
        if has_scores and _players_of(detail):
            return 0

        fetched = 0

        for index, match in enumerate(matches[:limit]):
            if match.get("id") is None:
                continue

            full = await self.match(int(match["id"]))

            if full:
                matches[index] = full
                fetched += 1

        return fetched


def describe(detail: dict[str, Any]) -> str:
    """Counts of what a tournament response held, for diagnosing."""

    matches = detail.get("matches") or []
    games = sum(len(m.get("games") or []) for m in matches)

    scores = sum(
        len(g.get("scores") or [])
        for m in matches
        for g in (m.get("games") or [])
    )

    return (
        f"{len(matches)} matches, {games} maps, {scores} scores, "
        f"{len(_players_of(detail))} players"
    )


def game_fields(detail: dict[str, Any]) -> str:
    """
    The fields o!TR gives a game and how often the flag-like ones
    (warmup, verification, rejection) take each value: shows whether
    o!TR marks warmups, without guessing field names.
    """

    from collections import Counter

    keys: set[str] = set()
    tallies: dict[str, Counter] = {}

    for match in detail.get("matches") or []:
        for game in match.get("games") or []:
            keys |= set(game)

            for key, value in game.items():
                lowered = key.lower()

                if any(
                    word in lowered
                    for word in ("warm", "verif", "reject", "pool")
                ) and not isinstance(value, (dict, list)):
                    tallies.setdefault(key, Counter())[str(value)] += 1

    if not keys:
        return ""

    text = "fields: " + ", ".join(sorted(keys)[:30])

    for key, counter in sorted(tallies.items()):
        values = ", ".join(
            f"{value}×{count}" for value, count in counter.most_common(6)
        )
        text += f" · {key}: {values}"

    return text


# --------------------------------------------------
# DISCOVERY
# --------------------------------------------------

@dataclass(slots=True)
class OtrTournament:
    otr_id: int
    name: str
    abbreviation: str
    forum_url: str | None
    rank_min: int | None
    lobby_size: int
    start_time: str | None
    end_time: str | None
    verification: int
    ruleset: int
    # Romanian players (osu ids) known to have played in it.
    players: set[int] = field(default_factory=set)

    @property
    def verified(self) -> bool:
        return self.verification in VERIFIED


def parse_list_item(item: dict[str, Any]) -> OtrTournament | None:
    """A tournament from a list response, or None if it is unusable."""

    try:
        otr_id = int(item["id"])
        name = str(item["name"]).strip()
    except (KeyError, TypeError, ValueError):
        return None

    if not name:
        return None

    lower = item.get("rankRangeLowerBound")

    return OtrTournament(
        otr_id=otr_id,
        name=name,
        abbreviation=str(item.get("abbreviation") or ""),
        forum_url=item.get("forumUrl") or None,
        rank_min=lower if isinstance(lower, int) and lower > 1 else None,
        lobby_size=max(1, int(item.get("lobbySize") or 1)),
        start_time=item.get("startTime"),
        end_time=item.get("endTime"),
        verification=int(item.get("verificationStatus") or 0),
        ruleset=int(item.get("ruleset") or 0),
    )


async def discover(
    client: OtrClient,
    player_ids: list[int],
    progress: Callable[[int, int], Awaitable[None]] | None = None,
) -> tuple[dict[int, OtrTournament], int]:
    """
    Ask o!TR for the tournaments of every player. Returns
    ({o!TR tournament id: tournament}, players that had any).
    """

    found: dict[int, OtrTournament] = {}
    with_history = 0

    for index, osu_id in enumerate(player_ids, start=1):
        items = await client.player_tournaments(osu_id)

        if items:
            with_history += 1

        for item in items:
            parsed = parse_list_item(item)

            if parsed is None or parsed.ruleset != OSU_RULESET:
                continue

            tournament = found.setdefault(parsed.otr_id, parsed)
            tournament.players.add(osu_id)

        if progress and index % 15 == 0:
            await progress(index, len(player_ids))

    return found, with_history


# --------------------------------------------------
# CONVERSION
# --------------------------------------------------

# Mod bits, in the order osu! writes them (HD before DT -> "HDDT").
_MOD_BITS = (
    (1, "NF"), (2, "EZ"), (4, "TD"), (8, "HD"), (16, "HR"), (32, "SD"),
    (64, "DT"), (128, "RX"), (256, "HT"), (512, "NC"), (1024, "FL"),
    (4096, "SO"), (8192, "AP"), (16384, "PF"),
)


def mods_from_mask(mask: int | None) -> list[str]:
    """Mod acronyms of an osu! mod bitmask (NC replaces DT, PF replaces SD)."""

    if not mask:
        return []

    mods = [name for bit, name in _MOD_BITS if mask & bit]

    if "NC" in mods and "DT" in mods:
        mods.remove("DT")

    if "PF" in mods and "SD" in mods:
        mods.remove("SD")

    return mods


def _mods(mask: int | None, lazer: Any) -> list[str]:
    if isinstance(lazer, list) and lazer:
        names = [
            str(mod.get("acronym") if isinstance(mod, dict) else mod)
            for mod in lazer
        ]

        return [name.upper() for name in names if name and name != "None"]

    return mods_from_mask(mask)


_TEAM_TYPES = {0: "head-to-head", 1: "tag-coop", 2: "team-vs", 3: "tag-team-vs"}
_TEAMS = {1: "blue", 2: "red"}


def _players_of(tournament: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """o!TR player id -> player, from everywhere the response has them."""

    players: dict[int, dict[str, Any]] = {}

    def add(player: Any) -> None:
        if isinstance(player, dict) and player.get("id") is not None:
            players.setdefault(int(player["id"]), player)

    for match in tournament.get("matches") or []:
        for player in match.get("players") or []:
            add(player)

    for stat in tournament.get("playerTournamentStats") or []:
        add((stat or {}).get("player"))

    return players


def match_to_osu_data(
    match: dict[str, Any],
    players: dict[int, dict[str, Any]],
    romanian: set[int],
) -> dict[str, Any]:
    """
    One o!TR match in the shape of an osu! API match, so the same
    reader (`summarize_match`) works out sides, winners and points.

    `romanian` are osu ids known to be Romanian: o!TR may not give
    the country of every player.
    """

    users: dict[int, dict[str, Any]] = {}
    events = []

    def user_for(otr_player_id: int) -> int | None:
        player = players.get(otr_player_id)

        if not player or player.get("osuId") is None:
            return None

        osu_id = int(player["osuId"])
        country = player.get("country") or (
            HOME_COUNTRY if osu_id in romanian else None
        )
        users.setdefault(
            osu_id,
            {
                "id": osu_id,
                "username": player.get("username") or str(osu_id),
                "country_code": country,
            },
        )

        return osu_id

    for index, game in enumerate(match.get("games") or [], start=1):
        beatmap = game.get("beatmap") or {}
        beatmap_id = beatmap.get("osuId")

        if not beatmap_id or game.get("ruleset", OSU_RULESET) != OSU_RULESET:
            continue

        scores = []

        for score in game.get("scores") or []:
            osu_id = user_for(score.get("playerId"))

            if osu_id is None:
                continue

            scores.append(
                {
                    "user_id": osu_id,
                    "score": score.get("score") or score.get("rawScore") or 0,
                    "accuracy": score.get("accuracy"),
                    "mods": _mods(score.get("mods"), score.get("lazerMods")),
                    "match": {
                        "team": _TEAMS.get(score.get("team")),
                        "pass": bool(score.get("pass", True)),
                    },
                }
            )

        events.append(
            {
                "id": index,
                "game": {
                    "id": game.get("osuId") or game.get("id"),
                    "beatmap_id": beatmap_id,
                    "mode_int": 0,
                    "team_type": _TEAM_TYPES.get(
                        game.get("teamType"), "head-to-head"
                    ),
                    "mods": _mods(game.get("mods"), game.get("lazerMods")),
                    "start_time": game.get("startTime"),
                    # a finished game has an end time
                    "end_time": game.get("endTime") or game.get("startTime"),
                    "scores": scores,
                },
            }
        )

    # Players o!TR lists for the match but who did not score keep
    # their country for the "is Romanian" check.
    for player in match.get("players") or []:
        user_for(player.get("id"))

    return {
        "match": {
            "id": match.get("osuId"),
            "name": match.get("name") or "",
            "start_time": match.get("startTime"),
        },
        "users": list(users.values()),
        "events": events,
    }


def to_summaries(
    tournament: dict[str, Any],
    romanian: set[int],
) -> list[MatchSummary]:
    """Every usable match of an o!TR tournament, as MatchSummary rows."""

    players = _players_of(tournament)
    summaries = []

    for match in tournament.get("matches") or []:
        # Matches o!TR rejected are not tournament matches.
        if match.get("verificationStatus") in (1, 3):
            continue

        if not match.get("osuId"):
            continue

        data = match_to_osu_data(match, players, romanian)
        summary = summarize_match(
            data,
            stage="Matches",
            known_ids=frozenset(romanian),
            keep_all=True,
        )

        if summary is None:
            continue

        summary.mp_id = int(match["osuId"])

        if summary.kind == "qualifier":
            summary.stage = QUALIFIERS

        summaries.append(summary)

    return summaries


# --------------------------------------------------
# DATABASE
# --------------------------------------------------

def romanian_player_ids() -> list[int]:
    """Players to look up: linked members, the players list, and anyone
    already seen as Romanian in stored tournament matches."""

    with db.connect() as connection:
        rows = connection.execute(
            """
            SELECT osu_id FROM osu_accounts
            UNION
            SELECT osu_id FROM osu_counties
            UNION
            SELECT osu_id FROM tournament_match_players
            WHERE country_code = ?
            UNION
            SELECT osu_id FROM tournament_entries
            """,
            (HOME_COUNTRY,),
        ).fetchall()

    foreign = db.foreign_ids()

    return sorted(
        row["osu_id"] for row in rows if row["osu_id"] not in foreign
    )


def save_catalog(found: dict[int, OtrTournament]) -> None:
    """Remember what discovery found (keeping which are imported)."""

    with db.connect() as connection:
        for item in found.values():
            connection.execute(
                """
                INSERT INTO otr_catalog (
                    otr_id, name, abbreviation, forum_url, rank_min,
                    lobby_size, start_time, end_time, verification,
                    ro_players, players
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(otr_id) DO UPDATE SET
                    name = excluded.name,
                    abbreviation = excluded.abbreviation,
                    forum_url = excluded.forum_url,
                    rank_min = excluded.rank_min,
                    lobby_size = excluded.lobby_size,
                    start_time = excluded.start_time,
                    end_time = excluded.end_time,
                    verification = excluded.verification,
                    ro_players = excluded.ro_players,
                    players = excluded.players
                """,
                (
                    item.otr_id,
                    item.name,
                    item.abbreviation,
                    item.forum_url,
                    item.rank_min,
                    item.lobby_size,
                    item.start_time,
                    item.end_time,
                    item.verification,
                    len(item.players),
                    ",".join(str(p) for p in sorted(item.players)),
                ),
            )

        connection.commit()


def catalog(
    *,
    only_new: bool = False,
    verified_only: bool = True,
    limit: int | None = None,
) -> list[Any]:
    """Catalog rows, newest tournament first."""

    query = "SELECT * FROM otr_catalog WHERE 1 = 1"
    params: list[Any] = []

    if only_new:
        query += " AND tournament_id IS NULL"

    if verified_only:
        query += " AND verification IN (2, 4)"

    query += " ORDER BY COALESCE(start_time, '') DESC, otr_id DESC"

    if limit:
        query += " LIMIT ?"
        params.append(limit)

    with db.connect() as connection:
        return connection.execute(query, params).fetchall()


def link_catalog(otr_id: int, tournament_id: int) -> None:
    with db.connect() as connection:
        connection.execute(
            "UPDATE otr_catalog SET tournament_id = ? WHERE otr_id = ?",
            (tournament_id, otr_id),
        )
        connection.execute(
            "UPDATE tournaments SET otr_id = ? WHERE id = ?",
            (otr_id, tournament_id),
        )
        connection.commit()


def tournaments_with_matches(
    guild_id: int,
    mp_ids: list[int],
) -> list[Any]:
    """The stored tournaments that have any of these matches."""

    found: dict[int, Any] = {}

    with db.connect() as connection:
        for start in range(0, len(mp_ids), 500):
            chunk = mp_ids[start : start + 500]
            marks = ",".join("?" for _ in chunk)

            for row in connection.execute(
                f"""
                SELECT DISTINCT t.id, t.name, t.series, t.imported
                FROM tournament_matches m
                JOIN tournaments t ON t.id = m.tournament_id
                WHERE t.guild_id = ? AND m.mp_id IN ({marks})
                """,
                (guild_id, *chunk),
            ).fetchall():
                found[row["id"]] = row

    return sorted(found.values(), key=lambda row: row["id"])


def tournament_with_matches(
    guild_id: int,
    mp_ids: list[int],
) -> int | None:
    """An already stored tournament that has any of these matches."""

    rows = tournaments_with_matches(guild_id, mp_ids)

    return rows[0]["id"] if rows else None


def sync_one(
    guild_id: int,
    created_by: int,
    item: Any,
    detail: dict[str, Any],
    romanian: set[int],
) -> tuple[str, int | None, dict[str, Any] | None]:
    """
    Store one tournament from o!TR. Returns (outcome, tournament id,
    store stats): 'new', 'linked' (its matches are already stored,
    e.g. from a sheet), or 'empty' (no usable matches).
    """

    # Imported here: tournament_import needs this module's neighbours.
    from utils import tournament_import as importer

    summaries = to_summaries(detail, romanian)

    if not summaries:
        return "empty", None, None

    existing = tournament_with_matches(
        guild_id,
        [summary.mp_id for summary in summaries],
    )

    if existing is not None:
        link_catalog(item["otr_id"], existing)

        return "linked", existing, None

    tournament_id = importer.create_imported(
        guild_id,
        _unique_name(guild_id, item["name"], item["abbreviation"]),
        "",
        created_by,
        forum_url=item["forum_url"],
        rank_min=item["rank_min"],
        team_size=item["lobby_size"],
    )
    link_catalog(item["otr_id"], tournament_id)

    counts: dict[str, int] = {}

    for summary in summaries:
        counts[summary.stage] = counts.get(summary.stage, 0) + 1

    stats = importer.store_matches(
        tournament_id,
        summaries,
        counts,
        None,
        None,
        None,
        False,
    )

    return "new", tournament_id, stats


def _unique_name(guild_id: int, name: str, abbreviation: str) -> str:
    """The tournament's name, made distinct if one with it exists."""

    from utils import tournament_import as importer

    if importer.find_imported(guild_id, name) is None:
        return name

    if abbreviation:
        candidate = f"{name} ({abbreviation})"

        if importer.find_imported(guild_id, candidate) is None:
            return candidate

    number = 2

    while importer.find_imported(guild_id, f"{name} #{number}") is not None:
        number += 1

    return f"{name} #{number}"
