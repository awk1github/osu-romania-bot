"""
Importing tournaments that were not hosted through the bot.

A tournament's public Google Sheet lists its mp links. The links are
read from the sheet, every match is fetched from the osu! API, and the
matches with Romanian players are stored as tournament history.

Nothing in this module imports discord.
"""

from __future__ import annotations

import asyncio
import math
import re
import sqlite3
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import NamedTuple
from datetime import datetime, timezone
from typing import Any

import aiohttp

from utils import tournaments as db

MATCH_LINK = re.compile(
    r"osu\.ppy\.sh/(?:community/matches|mp)/(\d+)",
    re.IGNORECASE,
)
SHEET_URL = re.compile(r"docs\.google\.com/spreadsheets/d/([\w-]+)")

# Players of this country count as "Romanian" in imported matches.
HOME_COUNTRY = "RO"

# Safety limits for one import.
MAX_MATCHES = 400
MAX_EVENT_PAGES = 30

TITLE_TEAMS = re.compile(
    r"\(([^()]+)\)\s*vs\.?\s*\(([^()]+)\)",
    re.IGNORECASE,
)


class SheetImportError(ValueError):
    """A problem the person running the import can understand."""


# --------------------------------------------------
# LINKS
# --------------------------------------------------

def parse_sheet_id(url: str) -> str:
    match = SHEET_URL.search(url or "")

    if not match:
        raise SheetImportError(
            "That is not a Google Sheets link. It should look like "
            "`https://docs.google.com/spreadsheets/d/.../edit`."
        )

    return match.group(1)


def extract_match_ids(text: str | None) -> list[int]:
    """Every match id in a piece of text, in order. A cell can hold
    several links."""

    if not text:
        return []

    return [int(found) for found in MATCH_LINK.findall(text)]


class FoundLink(NamedTuple):
    tab: str
    stage: str
    match_id: int


# ---- stages ----------------------------------------------------------

QUALIFIERS = "Qualifiers"

_STAGE_FIXED = [
    (re.compile(r"grand\s*-?\s*finals?|gf"), "Grand Finals", 90),
    (re.compile(r"finals?"), "Finals", 80),
    (re.compile(r"semi\s*-?\s*finals?|sf"), "Semifinals", 70),
    (re.compile(r"quarter\s*-?\s*finals?|qf"), "Quarterfinals", 60),
    (re.compile(r"qualifiers?|quals?"), QUALIFIERS, 10),
    (re.compile(r"group\s*stage|groups?"), "Group Stage", 30),
    (
        re.compile(r"play\s*-?\s*ins?|play\s*-?\s*offs?"),
        "Play-ins",
        40,
    ),
    # A bare "Loser" cell is a column value (double elimination
    # sheets mark each match Winner/Loser), not a stage heading.
    (
        re.compile(r"(?:losers?|lower)\s*(?:bracket|stage|round)"),
        "Loser Bracket",
        40,
    ),
]
_STAGE_ROUND = re.compile(
    r"(?:round\s*of|ro|top)\s*-?\s*(\d{1,3})"
)
_STAGE_FILLER = re.compile(r"\b(?:stage|bracket|round|matches)\b")


def normalize_stage(text: str | None) -> tuple[str, int] | None:
    """
    Recognise a stage heading: 'Round of 16', 'RO16', 'Quarterfinals',
    'GRAND FINALS'... Returns (canonical name, rank), where a higher
    rank is a later stage. Only a cell that is *just* a stage name
    counts, so a team called 'Finals Fighters' is not mistaken for one.
    """

    if not text or len(text) > 40:
        return None

    cleaned = re.sub(r"[^a-z0-9 \-]", " ", text.lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    if not cleaned:
        return None

    round_match = _STAGE_ROUND.fullmatch(cleaned)

    if round_match:
        size = int(round_match.group(1))

        if size >= 2:
            # Round of 8 ranks with the quarterfinals, 4 with the
            # semifinals, and so on.
            return f"Round of {size}", round(66 - 2 * math.log2(size))

        return None

    for pattern, name, rank in _STAGE_FIXED:
        if pattern.fullmatch(cleaned):
            return name, rank

    # 'Winners bracket', 'Main stage'... : strip filler and retry
    # once for headings like 'Semifinals bracket'.
    stripped = _STAGE_FILLER.sub("", cleaned).strip()

    if stripped and stripped != cleaned:
        for pattern, name, rank in _STAGE_FIXED:
            if pattern.fullmatch(stripped):
                return name, rank

    return None


def stage_rank(stage: str | None) -> int:
    found = normalize_stage(stage)

    return found[1] if found else 0


def links_from_cells(
    tabs: Iterable[tuple[str, Iterable[str | None]]],
) -> list[FoundLink]:
    """
    Find match ids in a sheet.

    `tabs` is (tab name, cell texts in reading order: row by row,
    left to right). A cell can contribute several strings (its
    visible text, its hyperlink target, its formula). Returns each id
    once, in order, with its tab and its stage: the last stage heading
    seen before it on that tab, or the tab name when the tab has none.
    """

    seen: set[int] = set()
    found: list[FoundLink] = []

    for tab, texts in tabs:
        stage = None

        if is_qualifier_tab(tab):
            stage = QUALIFIERS

        for text in texts:
            heading = normalize_stage(text)

            if heading:
                stage = heading[0]

            for match_id in extract_match_ids(text):
                if match_id not in seen:
                    seen.add(match_id)
                    found.append(
                        FoundLink(tab, stage or tab, match_id)
                    )

    return found


def links_from_grid(payload: dict[str, Any]) -> list[FoundLink]:
    """Parse a Google Sheets API response (includeGridData=true)."""

    tabs = []

    for sheet in payload.get("sheets") or []:
        title = (sheet.get("properties") or {}).get("title", "?")
        cells = []

        for data in sheet.get("data") or []:
            for row in data.get("rowData") or []:
                for cell in row.get("values") or []:
                    entered = cell.get("userEnteredValue") or {}
                    # Visible text first, so a heading in the same cell
                    # as a link applies to it.
                    cells.extend(
                        [
                            cell.get("formattedValue"),
                            entered.get("stringValue"),
                            entered.get("formulaValue"),
                            cell.get("hyperlink"),
                        ]
                    )

        tabs.append((title, cells))

    return links_from_cells(tabs)


async def read_sheet(
    sheet_id: str,
    api_key: str,
) -> tuple[str, list[FoundLink]]:
    """Download a public sheet and return (title, [(tab, match id)])."""

    url = f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}"
    params = {
        "includeGridData": "true",
        "fields": (
            "properties.title,"
            "sheets(properties.title,data(rowData(values("
            "formattedValue,hyperlink,userEnteredValue))))"
        ),
        "key": api_key,
    }

    timeout = aiohttp.ClientTimeout(total=90)

    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, params=params) as response:
                if response.status in (403, 404):
                    raise SheetImportError(
                        "I could not read that sheet. Make sure it is "
                        "shared as **Anyone with the link can view** "
                        "and that the Google API key is valid."
                    )

                if response.status != 200:
                    raise SheetImportError(
                        f"Google answered with HTTP {response.status}."
                    )

                payload = await response.json()

    except (aiohttp.ClientError, asyncio.TimeoutError) as error:
        raise SheetImportError(
            f"Could not reach Google Sheets ({type(error).__name__})."
        ) from error

    title = (payload.get("properties") or {}).get("title", "Imported")

    return title, links_from_grid(payload)


# --------------------------------------------------
# MATCH DATA
# --------------------------------------------------

@dataclass(slots=True)
class ScoreRow:
    osu_id: int
    score: int
    accuracy: float | None
    mods: str
    team: str
    passed: bool


@dataclass(slots=True)
class GameRow:
    game_id: int
    beatmap_id: int
    mods: str
    winner: str | None
    played_at: str | None
    scores: list[ScoreRow] = field(default_factory=list)


@dataclass(slots=True)
class PlayerRow:
    osu_id: int
    username: str
    country: str | None
    side: str | None


@dataclass(slots=True)
class MatchSummary:
    mp_id: int
    name: str
    stage: str
    kind: str
    played_at: str | None
    team_a: str | None
    team_b: str | None
    points_a: int | None
    points_b: int | None
    players: list[PlayerRow]
    games: list[GameRow]


def _mods_text(mods: Any) -> str:
    """'HDDT' from ['HD', 'DT'] or [{'acronym': 'HD'}, ...]."""

    if not mods:
        return ""

    parts = []

    for mod in mods:
        if isinstance(mod, dict):
            mod = mod.get("acronym")

        if mod:
            parts.append(str(mod).upper())

    return "".join(parts)


def _truthy(value: Any, default: bool = True) -> bool:
    if value is None:
        return default

    return bool(value)


def _score_passed(score: dict[str, Any]) -> bool:
    match_info = score.get("match") or {}

    if "pass" in match_info:
        return _truthy(match_info["pass"])

    return _truthy(score.get("passed"))


async def fetch_match(
    match_id: int,
    api_get: Callable[..., Awaitable[Any]],
) -> dict[str, Any] | None:
    """
    Fetch a whole match. The API returns the latest events first
    (at most 100), so older events are fetched page by page.
    """

    data = await api_get(
        f"matches/{match_id}",
        params={"limit": 100},
    )

    if not data:
        return None

    events = {event["id"]: event for event in data.get("events") or []}
    users = {user["id"]: user for user in data.get("users") or []}
    first_event = data.get("first_event_id")

    for _ in range(MAX_EVENT_PAGES):
        if not events or first_event is None:
            break

        oldest = min(events)

        if oldest <= first_event:
            break

        page = await api_get(
            f"matches/{match_id}",
            params={"before": oldest, "limit": 100},
        )

        new_events = {
            event["id"]: event
            for event in (page or {}).get("events") or []
        }

        if not new_events or min(new_events) >= oldest:
            break

        events.update(new_events)

        for user in (page or {}).get("users") or []:
            users.setdefault(user["id"], user)

    data["events"] = [events[key] for key in sorted(events)]
    data["users"] = list(users.values())

    return data


def summarize_match(
    data: dict[str, Any],
    *,
    stage: str,
    qualifier: bool = False,
    known_ids: set[int] | frozenset[int] = frozenset(),
) -> MatchSummary | None:
    """
    Turn raw API data into a MatchSummary, or None when the match is
    not worth keeping (no maps played, not osu!standard, or no
    Romanian player took part).
    """

    info = data.get("match") or {}
    users = {user["id"]: user for user in data.get("users") or []}

    games: list[GameRow] = []
    team_types: set[str] = set()

    for event in data.get("events") or []:
        game = event.get("game")

        if not game or not game.get("end_time"):
            continue

        mode = game.get("mode_int", game.get("mode"))

        if mode not in (None, 0, "osu"):
            continue

        scores = []

        for raw in game.get("scores") or []:
            user_id = raw.get("user_id")

            if user_id is None:
                continue

            scores.append(
                ScoreRow(
                    osu_id=int(user_id),
                    score=int(raw.get("score") or 0),
                    accuracy=raw.get("accuracy"),
                    mods=_mods_text(raw.get("mods")),
                    team=str((raw.get("match") or {}).get("team") or ""),
                    passed=_score_passed(raw),
                )
            )

        if not scores:
            continue

        team_types.add(str(game.get("team_type") or ""))

        beatmap_id = game.get("beatmap_id") or (
            game.get("beatmap") or {}
        ).get("id")

        if not beatmap_id:
            continue

        games.append(
            GameRow(
                game_id=int(game["id"]),
                beatmap_id=int(beatmap_id),
                mods=_mods_text(game.get("mods")),
                winner=None,
                played_at=game.get("start_time"),
                scores=scores,
            )
        )

    if not games:
        return None

    team_mode = any(
        team_type in ("team-vs", "tag-team-vs")
        for team_type in team_types
    )

    # ---- who played, and on which side ----------------------------

    sides: dict[int, str | None] = {}

    if team_mode:
        for game in games:
            for row in game.scores:
                if row.team == "red":
                    sides[row.osu_id] = "a"
                elif row.team == "blue":
                    sides[row.osu_id] = "b"
                else:
                    sides.setdefault(row.osu_id, None)
    else:
        order: list[int] = []

        for game in games:
            for row in game.scores:
                if row.osu_id not in order:
                    order.append(row.osu_id)

        # Only a lobby with exactly two players has a winner.
        for index, osu_id in enumerate(order):
            sides[osu_id] = (
                ("a", "b")[index] if len(order) == 2 else None
            )

    is_qualifier = qualifier or (
        not team_mode and len(sides) != 2
    )

    # ---- game winners and match points ----------------------------

    points = {"a": 0, "b": 0}

    if not is_qualifier:
        for game in games:
            totals = {"a": 0, "b": 0}
            present = set()

            # If the data says nobody passed (a quirk of some
            # lobbies), count every score instead of none.
            counted = [row for row in game.scores if row.passed] or (
                game.scores
            )

            for row in counted:
                side = sides.get(row.osu_id)

                if side:
                    totals[side] += row.score
                    present.add(side)

            if present == {"a", "b"} and totals["a"] != totals["b"]:
                game.winner = "a" if totals["a"] > totals["b"] else "b"
                points[game.winner] += 1

    # No game had a decided winner (sides unknown, or only one side
    # scored): the result is unknown, not 0-0.
    if not is_qualifier and not any(game.winner for game in games):
        points = {"a": None, "b": None}

    # ---- people ---------------------------------------------------

    scorers = {row.osu_id for game in games for row in game.scores}

    players = []

    for osu_id in sorted(scorers):
        user = users.get(osu_id) or {}

        players.append(
            PlayerRow(
                osu_id=osu_id,
                username=str(user.get("username") or osu_id),
                country=user.get("country_code")
                or (user.get("country") or {}).get("code"),
                side=None if is_qualifier else sides.get(osu_id),
            )
        )

    if not any(
        player.country == HOME_COUNTRY or player.osu_id in known_ids
        for player in players
    ):
        return None

    # ---- names ----------------------------------------------------

    name = str(info.get("name") or "")
    team_a = team_b = None

    if not is_qualifier:
        titled = TITLE_TEAMS.search(name)

        if titled:
            team_a = titled.group(1).strip()
            team_b = titled.group(2).strip()
        elif not team_mode:
            by_side = {p.side: p.username for p in players}
            team_a, team_b = by_side.get("a"), by_side.get("b")

    return MatchSummary(
        mp_id=int(info.get("id") or 0),
        name=name,
        stage=stage,
        kind="qualifier" if is_qualifier else "match",
        played_at=info.get("start_time"),
        team_a=team_a,
        team_b=team_b,
        points_a=None if is_qualifier else points["a"],
        points_b=None if is_qualifier else points["b"],
        players=players,
        games=games,
    )


def known_player_ids() -> set[int]:
    """osu! ids of linked members and the Romanian players list."""

    with db.connect() as connection:
        rows = connection.execute(
            """
            SELECT osu_id FROM osu_accounts
            UNION
            SELECT osu_id FROM osu_counties
            """
        ).fetchall()

    return {row["osu_id"] for row in rows}


def explain_match(
    data: dict[str, Any],
    known_ids: set[int] | frozenset[int] = frozenset(),
) -> list[str]:
    """
    A readable account of how a match is read, to find out why a
    match was skipped or why a result looks wrong.
    """

    info = data.get("match") or {}
    users = {user["id"]: user for user in data.get("users") or []}
    events = data.get("events") or []

    lines = [
        f"**{info.get('name') or '(no name)'}** — {len(events)} events, "
        f"{len(users)} users"
    ]

    games = [event["game"] for event in events if event.get("game")]
    finished = [game for game in games if game.get("end_time")]

    lines.append(
        f"Games: {len(games)} ({len(finished)} finished)"
    )

    countries: set[str] = set()

    for game in finished[:12]:
        parts = []

        for raw in (game.get("scores") or [])[:10]:
            user = users.get(raw.get("user_id")) or {}
            country = user.get("country_code") or "?"
            countries.add(country)
            team = (raw.get("match") or {}).get("team") or "-"
            failed = "" if _score_passed(raw) else " (failed)"

            parts.append(
                f"{user.get('username', raw.get('user_id'))}"
                f" [{country}] {team} {raw.get('score')}{failed}"
            )

        lines.append(
            f"• `{game.get('team_type')}` "
            f"mode `{game.get('mode_int', game.get('mode'))}` "
            f"map {game.get('beatmap_id')}: " + "; ".join(parts)
        )

    if len(finished) > 12:
        lines.append(f"… and {len(finished) - 12} more games")

    summary = summarize_match(
        data,
        stage="inspect",
        known_ids=known_ids,
    )

    if summary is None:
        if not finished:
            reason = "no finished games"
        elif HOME_COUNTRY not in countries and not known_ids:
            reason = (
                "no Romanian player scored (countries seen: "
                f"{', '.join(sorted(countries)) or 'none'})"
            )
        else:
            reason = (
                "no player who scored is Romanian or known to the "
                "bot, or the games are not osu!standard"
            )

        lines.append(f"**Result: skipped — {reason}.**")
    else:
        result = (
            "unknown"
            if summary.points_a is None
            else f"{summary.points_a}-{summary.points_b}"
        )
        lines.append(
            f"**Result: kept** as `{summary.kind}`, score {result}, "
            f"teams {summary.team_a or '?'} vs {summary.team_b or '?'}."
        )

    return lines


def is_qualifier_tab(tab: str) -> bool:
    return "qual" in tab.lower()


# --------------------------------------------------
# DATABASE
# --------------------------------------------------

def find_imported(guild_id: int, name: str) -> sqlite3.Row | None:
    with db.connect() as connection:
        return connection.execute(
            """
            SELECT *
            FROM tournaments
            WHERE guild_id = ?
              AND imported = 1
              AND LOWER(name) = LOWER(?)
            """,
            (guild_id, name.strip()),
        ).fetchone()


def create_imported(
    guild_id: int,
    name: str,
    sheet_url: str,
    created_by: int,
) -> int:
    now = datetime.now(timezone.utc)

    tournament_id = db.create_tournament(
        db.NewTournament(
            guild_id=guild_id,
            name=name.strip(),
            format="Imported",
            team_size=1,
            rank_min=None,
            rank_max=None,
            beginner_friendly=False,
            registration_deadline=now,
            start_date=None,
            forum_url=None,
            sheet_url=sheet_url,
            signup_url=None,
            created_by=created_by,
            status="finished",
        )
    )

    with db.connect() as connection:
        connection.execute(
            "UPDATE tournaments SET imported = 1 WHERE id = ?",
            (tournament_id,),
        )
        connection.commit()

    return tournament_id


def estimate_teams(stage_counts: dict[str, int]) -> int | None:
    """
    Size of the main bracket, from the stage names in the sheet:
    'Round of 32' means 32 teams, a sheet that starts at the
    quarterfinals has 8, and so on. A field with a play-in or loser
    bracket in front is bigger than this; pass the real size to the
    import in that case.
    """

    sizes = []

    for stage in stage_counts:
        found = normalize_stage(stage)

        if not found:
            continue

        name = found[0]

        if name.startswith("Round of "):
            sizes.append(int(name.removeprefix("Round of ")))
        elif name == "Quarterfinals":
            sizes.append(8)
        elif name == "Semifinals":
            sizes.append(4)
        elif name in ("Finals", "Grand Finals"):
            sizes.append(2)

    return max(sizes) if sizes else None


def store_matches(
    tournament_id: int,
    summaries: list[MatchSummary],
    stage_counts: dict[str, int] | None = None,
    teams: int | None = None,
) -> dict[str, Any]:
    """
    Save matches (replacing any earlier copy of the same match), add
    the Romanian players to the lineup, and fix up the tournament's
    dates and team size. Returns counts.
    """

    stats: dict[str, Any] = {
        "matches": 0,
        "games": 0,
        "players": 0,
        "teams": None,
        "teams_estimated": False,
    }

    with db.connect() as connection:
        for match in summaries:
            connection.execute(
                """
                DELETE FROM tournament_matches
                WHERE tournament_id = ? AND mp_id = ?
                """,
                (tournament_id, match.mp_id),
            )

            cursor = connection.execute(
                """
                INSERT INTO tournament_matches (
                    tournament_id, mp_id, stage, played_at, name,
                    kind, team_a, team_b, points_a, points_b
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tournament_id,
                    match.mp_id,
                    match.stage,
                    match.played_at,
                    match.name,
                    match.kind,
                    match.team_a,
                    match.team_b,
                    match.points_a,
                    match.points_b,
                ),
            )
            match_id = cursor.lastrowid
            stats["matches"] += 1

            for player in match.players:
                connection.execute(
                    """
                    INSERT INTO tournament_match_players (
                        match_id, osu_id, osu_username,
                        country_code, side
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        match_id,
                        player.osu_id,
                        player.username,
                        player.country,
                        player.side,
                    ),
                )

            for game in match.games:
                connection.execute(
                    """
                    INSERT OR REPLACE INTO tournament_match_games (
                        match_id, game_id, beatmap_id,
                        mods, winner, played_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        match_id,
                        game.game_id,
                        game.beatmap_id,
                        game.mods,
                        game.winner,
                        game.played_at,
                    ),
                )
                stats["games"] += 1

                for row in game.scores:
                    connection.execute(
                        """
                        INSERT OR REPLACE INTO
                            tournament_match_scores (
                            match_id, game_id, beatmap_id, osu_id,
                            score, accuracy, mods, team, passed
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            match_id,
                            game.game_id,
                            game.beatmap_id,
                            row.osu_id,
                            row.score,
                            row.accuracy,
                            row.mods,
                            row.team,
                            int(row.passed),
                        ),
                    )

            # Romanian players join the lineup.
            for player in match.players:
                if player.country != HOME_COUNTRY:
                    continue

                team = None

                if player.side == "a":
                    team = match.team_a
                elif player.side == "b":
                    team = match.team_b

                connection.execute(
                    """
                    INSERT INTO tournament_entries (
                        tournament_id, osu_id, osu_username,
                        team_name, sort_order
                    )
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(tournament_id, osu_id) DO UPDATE SET
                        osu_username = excluded.osu_username,
                        team_name = COALESCE(
                            tournament_entries.team_name,
                            excluded.team_name
                        )
                    """,
                    (
                        tournament_id,
                        player.osu_id,
                        player.username,
                        team,
                        0,
                    ),
                )

        if stage_counts is not None:
            connection.execute(
                "DELETE FROM tournament_stages WHERE tournament_id = ?",
                (tournament_id,),
            )
            connection.executemany(
                """
                INSERT INTO tournament_stages (
                    tournament_id, stage, matches
                )
                VALUES (?, ?, ?)
                """,
                [
                    (tournament_id, stage, count)
                    for stage, count in stage_counts.items()
                ],
            )

        _set_results(connection, tournament_id, stage_counts or {})

        size = teams
        stats["teams_estimated"] = size is None

        if size is None and stage_counts:
            size = estimate_teams(stage_counts)

        if size is not None:
            connection.execute(
                "UPDATE tournaments SET teams = ? WHERE id = ?",
                (size, tournament_id),
            )

        stats["teams"] = size

        connection.execute(
            """
            UPDATE tournaments
            SET start_date = (
                    SELECT MIN(played_at)
                    FROM tournament_matches
                    WHERE tournament_id = ?
                ),
                registration_deadline = COALESCE((
                    SELECT MIN(played_at)
                    FROM tournament_matches
                    WHERE tournament_id = ?
                ), registration_deadline)
            WHERE id = ?
            """,
            (tournament_id, tournament_id, tournament_id),
        )

        stats["players"] = connection.execute(
            """
            SELECT COUNT(*)
            FROM tournament_entries
            WHERE tournament_id = ?
            """,
            (tournament_id,),
        ).fetchone()[0]

        connection.commit()

    return stats


def _set_results(
    connection: sqlite3.Connection,
    tournament_id: int,
    stage_counts: dict[str, int],
) -> None:
    """
    Fill in round_reached (the latest stage each Romanian player
    played in) and, when the final was played, the placements.
    """

    rows = connection.execute(
        """
        SELECT p.osu_id, p.side, m.stage, m.points_a, m.points_b
        FROM tournament_match_players p
        JOIN tournament_matches m ON m.id = p.match_id
        WHERE m.tournament_id = ?
          AND m.kind = 'match'
          AND p.country_code = ?
        """,
        (tournament_id, HOME_COUNTRY),
    ).fetchall()

    best: dict[int, tuple[int, str]] = {}
    placements: dict[int, int] = {}

    final_stage = (
        "Grand Finals" if "Grand Finals" in stage_counts else "Finals"
    )

    for row in rows:
        rank = stage_rank(row["stage"])

        if row["osu_id"] not in best or rank > best[row["osu_id"]][0]:
            best[row["osu_id"]] = (rank, row["stage"])

        if (
            row["stage"] == final_stage
            and row["side"]
            and row["points_a"] is not None
            and row["points_a"] != row["points_b"]
        ):
            mine = row["points_a"] if row["side"] == "a" else row["points_b"]
            theirs = row["points_b"] if row["side"] == "a" else row["points_a"]
            placements[row["osu_id"]] = 1 if mine > theirs else 2

    for osu_id, (rank, stage) in best.items():
        if rank == 0:
            # Not a recognised stage name (a tab name): not useful
            # as "round reached".
            continue

        connection.execute(
            """
            UPDATE tournament_entries
            SET round_reached = ?, placement = ?
            WHERE tournament_id = ? AND osu_id = ?
            """,
            (
                stage,
                placements.get(osu_id),
                tournament_id,
                osu_id,
            ),
        )


# ---- history -------------------------------------------------------

def find_player(text: str) -> sqlite3.Row | None:
    """Find a player by osu! username in stored tournament data."""

    with db.connect() as connection:
        return connection.execute(
            """
            SELECT osu_id, osu_username FROM (
                SELECT osu_id, osu_username
                FROM tournament_match_players
                UNION
                SELECT osu_id, osu_username
                FROM tournament_entries
            )
            WHERE LOWER(osu_username) = LOWER(?)
            LIMIT 1
            """,
            (text.strip(),),
        ).fetchone()


@dataclass(slots=True)
class HistoryItem:
    tournament_id: int
    name: str
    imported: bool
    first_played: str | None
    team: str | None
    matches: int = 0
    wins: int = 0
    losses: int = 0
    qualifier: bool = False
    round_reached: str | None = None
    placement: int | None = None
    teams: int | None = None


def player_history(osu_id: int) -> list[HistoryItem]:
    """
    Every tournament a player is known to have played in, newest
    first, with their match record.
    """

    items: dict[int, HistoryItem] = {}

    with db.connect() as connection:
        rows = connection.execute(
            """
            SELECT t.id, t.name, t.imported, t.teams,
                   m.kind, m.played_at, m.points_a, m.points_b,
                   m.team_a, m.team_b, p.side
            FROM tournament_match_players p
            JOIN tournament_matches m ON m.id = p.match_id
            JOIN tournaments t ON t.id = m.tournament_id
            WHERE p.osu_id = ?
            ORDER BY m.played_at
            """,
            (osu_id,),
        ).fetchall()

        entries = connection.execute(
            """
            SELECT t.id, t.name, t.imported, t.start_date, t.teams,
                   e.team_name, e.round_reached, e.placement
            FROM tournament_entries e
            JOIN tournaments t ON t.id = e.tournament_id
            WHERE e.osu_id = ?
              AND t.status != 'cancelled'
            """,
            (osu_id,),
        ).fetchall()

    for row in rows:
        item = items.setdefault(
            row["id"],
            HistoryItem(
                tournament_id=row["id"],
                name=row["name"],
                imported=bool(row["imported"]),
                first_played=row["played_at"],
                team=None,
                teams=row["teams"],
            ),
        )

        if row["kind"] == "qualifier":
            item.qualifier = True
            continue

        item.matches += 1

        side = row["side"]

        if side and row["points_a"] is not None:
            mine = row["points_a"] if side == "a" else row["points_b"]
            theirs = row["points_b"] if side == "a" else row["points_a"]

            if mine > theirs:
                item.wins += 1
            elif theirs > mine:
                item.losses += 1

            item.team = item.team or (
                row["team_a"] if side == "a" else row["team_b"]
            )

    for row in entries:
        item = items.setdefault(
            row["id"],
            HistoryItem(
                tournament_id=row["id"],
                name=row["name"],
                imported=bool(row["imported"]),
                first_played=row["start_date"],
                team=row["team_name"],
                teams=row["teams"],
            ),
        )
        item.team = item.team or row["team_name"]
        item.round_reached = row["round_reached"]
        item.placement = row["placement"]

    return sorted(
        items.values(),
        key=lambda item: item.first_played or "",
        reverse=True,
    )
