"""
Importing tournaments that were not hosted through the bot.

A tournament's public Google Sheet lists its mp links. The links are
read from the sheet, every match is fetched from the osu! API, and the
matches with Romanian players are stored as tournament history.

Nothing in this module imports discord.
"""

from __future__ import annotations

import math
import re
import sqlite3
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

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
# Players looked up by name per import (sheets of national teams).
MAX_NAME_LOOKUPS = 60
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


# ---- stages ----------------------------------------------------------

QUALIFIERS = "Qualifiers"

_STAGE_FIXED = [
    (re.compile(r"grand\s*-?\s*finals?|gf"), "Grand Finals", 90),
    (re.compile(r"finals?"), "Finals", 80),
    (re.compile(r"semi\s*-?\s*finals?|sf"), "Semifinals", 70),
    # (people misspell it as 'quaterfinals')
    (re.compile(r"quar?ter\s*-?\s*finals?|qf"), "Quarterfinals", 60),
    (re.compile(r"qualifiers?|quals?"), QUALIFIERS, 10),
    # Swiss rounds come after the qualifiers and before any playoffs;
    # 'Swiss', 'Swiss Stage', 'Swiss Round 3', 'Swiss R3'...
    (
        re.compile(r"swiss(?:\s*-?\s*(?:stage|rounds?|r))?(?:\s*\d{1,2})?"),
        "Swiss Stage",
        25,
    ),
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
_STAGE_FILLER = re.compile(
    r"\b(?:stage|bracket|round|matches|menu|mappool|pool|maps)\b"
)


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
    # False for a player the sheet lists for the match (their team
    # played it) who never scored in the lobby.
    played: bool = True
    team: str | None = None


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
    # Division of the sheet tab the match came from, if it has any.
    division: str | None = None


def _same(left: str, right: str) -> bool:
    return db.normalize_name(left) == db.normalize_name(right)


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


# The API names the score differently depending on its version:
# newer versions drop `score` and use lazer-style fields. The classic
# (stable / ScoreV2) number is what tournaments use.
SCORE_KEYS = (
    "legacy_total_score",
    "classic_total_score",
    "score",
    "total_score",
)


def _score_value(raw: dict[str, Any]) -> int:
    fallback = 0

    for key in SCORE_KEYS:
        value = raw.get(key)

        if value is None:
            continue

        try:
            number = int(value)
        except (TypeError, ValueError):
            continue

        if number > 0:
            return number

        fallback = number

    return fallback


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
    listed: dict[int, tuple[str, str | None]] | None = None,
    keep_all: bool = False,
) -> MatchSummary | None:
    """
    Turn raw API data into a MatchSummary, or None when the match is
    not worth keeping (no maps played, not osu!standard, or no
    Romanian player took part).

    With `keep_all` matches without Romanian players are kept too:
    every score is data for the skill rating and the tournament wiki
    (who won), and Romanian players are still told apart by country.

    `listed` maps osu id -> (username, team) for players the sheet
    lists for this match. Those who did not score are kept as players
    with played=False, and a match is kept for them even if no
    Romanian scored.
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
                    score=_score_value(raw),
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

    listed = listed or {}

    if not keep_all and not any(
        player.country == HOME_COUNTRY or player.osu_id in known_ids
        for player in players
    ) and not (listed and not is_qualifier):
        return None

    # ---- names ----------------------------------------------------

    name = str(info.get("name") or "")
    team_a = team_b = None

    if not is_qualifier:
        titled = TITLE_TEAMS.search(name)

        if titled:
            team_a = titled.group(1).strip()
            team_b = titled.group(2).strip()

            # A solo tournament played as 1v1 team lobbies: the title
            # names the two players, but not necessarily red first.
            # The sides the scores say are the truth.
            by_side = {p.side: p.username for p in players if p.side}

            if (
                len(players) == 2
                and set(by_side) == {"a", "b"}
                and {db.normalize_name(team_a), db.normalize_name(team_b)}
                == {db.normalize_name(n) for n in by_side.values()}
            ):
                team_a, team_b = by_side["a"], by_side["b"]
        elif not team_mode:
            by_side = {p.side: p.username for p in players}
            team_a, team_b = by_side.get("a"), by_side.get("b")

    # Listed players who did not play: side comes from the team name
    # in the lobby title.
    if not is_qualifier:
        scored = {player.osu_id for player in players}

        for osu_id, (username, team) in listed.items():
            if osu_id in scored:
                continue

            side = None

            if team and team_a and _same(team, team_a):
                side = "a"
            elif team and team_b and _same(team, team_b):
                side = "b"

            players.append(
                PlayerRow(
                    osu_id=osu_id,
                    username=username,
                    country=HOME_COUNTRY,
                    side=side,
                    played=False,
                    team=team,
                )
            )

        for player in players:
            if player.team is None:
                player.team = (
                    team_a
                    if player.side == "a"
                    else team_b if player.side == "b" else None
                )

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
        foreign = db.foreign_ids(connection)

    return {row["osu_id"] for row in rows} - foreign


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
                f" [{country}] {team} {_score_value(raw):,}{failed}"
            )

        lines.append(
            f"• `{game.get('team_type')}` "
            f"mode `{game.get('mode_int', game.get('mode'))}` "
            f"map {game.get('beatmap_id')}: " + "; ".join(parts)
        )

    if len(finished) > 12:
        lines.append(f"… and {len(finished) - 12} more games")

    for game in finished:
        scores = game.get("scores") or []

        if scores and not _score_value(scores[0]):
            lines.append(
                "⚠️ Scores read as 0. Fields in the first score: "
                + ", ".join(sorted(scores[0]))
            )
            break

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


def known_player_names() -> tuple[dict[str, int], dict[int, str]]:
    """
    Players to look for in a sheet: (normalised username -> osu id,
    osu id -> username), from linked members, the Romanian players
    list and earlier tournament lineups.
    """

    with db.connect() as connection:
        rows = connection.execute(
            """
            SELECT osu_id, osu_username FROM osu_accounts
            UNION
            SELECT osu_id, osu_username FROM osu_counties
            UNION
            SELECT osu_id, osu_username FROM tournament_entries
            """
        ).fetchall()

    by_name: dict[str, int] = {}
    by_id: dict[int, str] = {}
    foreign = db.foreign_ids()

    for row in rows:
        if row["osu_id"] in foreign:
            continue

        by_name[db.normalize_name(row["osu_username"])] = row["osu_id"]
        by_id.setdefault(row["osu_id"], row["osu_username"])

    return by_name, by_id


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
    series: str | None = None,
    division: str | None = None,
    forum_url: str | None = None,
    rank_min: int | None = None,
    team_size: int = 1,
) -> int:
    now = datetime.now(timezone.utc)

    tournament_id = db.create_tournament(
        db.NewTournament(
            guild_id=guild_id,
            name=name.strip(),
            format="Imported",
            team_size=max(1, team_size),
            rank_min=rank_min,
            rank_max=None,
            beginner_friendly=False,
            registration_deadline=now,
            start_date=None,
            forum_url=forum_url,
            sheet_url=sheet_url or None,
            signup_url=None,
            created_by=created_by,
            status="finished",
        )
    )

    with db.connect() as connection:
        connection.execute(
            """
            UPDATE tournaments
            SET imported = 1, series = ?, division = ?
            WHERE id = ?
            """,
            (series, division, tournament_id),
        )
        connection.commit()

    return tournament_id


def adopt_tournament(
    tournament_id: int,
    name: str,
    sheet_url: str,
    series: str | None = None,
    division: str | None = None,
) -> None:
    """
    Make an existing imported tournament (e.g. one created from o!TR)
    the one a sheet import fills in: it gets the sheet's name.
    """

    with db.connect() as connection:
        connection.execute(
            """
            UPDATE tournaments
            SET name = ?, sheet_url = ?, series = ?, division = ?,
                imported = 1
            WHERE id = ?
            """,
            (name, sheet_url, series, division, tournament_id),
        )
        connection.commit()


# Bracket types the import can be told about: key -> (label, teams).
# "(64 teams)" brackets start with 32 teams in a losers bracket that
# fight their way up until they meet the upper bracket's teams that
# dropped down; the same shape exists for 16 and 32.
BRACKET_TYPES: dict[str, tuple[str, int]] = {
    "ro128": ("RO128", 128),
    "ro64": ("RO64", 64),
    "ro32": ("RO32", 32),
    "ro32_64": ("RO32 (64 teams, 32 start in losers)", 64),
    "ro16": ("RO16", 16),
    "ro16_32": ("RO16 (32 teams, 16 start in losers)", 32),
}


def bracket_label(
    key: str | None,
    group_stage: bool = False,
    swiss_stage: bool = False,
) -> str | None:
    if key not in BRACKET_TYPES:
        return "Swiss stage" if swiss_stage else None

    label = BRACKET_TYPES[key][0]

    if swiss_stage:
        label = f"Swiss stage + {label}"

    return f"{label} + group stage" if group_stage else label


def set_bracket(tournament_id: int, size: int) -> None:
    """Set the bracket from its size: RO16/32/64/128 and the field size."""

    key = f"ro{size}" if f"ro{size}" in BRACKET_TYPES else None

    with db.connect() as connection:
        connection.execute(
            "UPDATE tournaments SET bracket_type = ?, teams = ? WHERE id = ?",
            (key, size, tournament_id),
        )
        connection.commit()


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
    roster: dict[int, tuple[str, str]] | None = None,
    bracket_type: str | None = None,
    group_stage: bool = False,
    swiss_stage: bool = False,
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
        "romanian_matches": 0,
    }

    with db.connect() as connection:
        # An imported tournament's lineup comes only from its sheet and
        # matches, so a re-import starts it afresh (this removes players
        # an earlier, less accurate import added by mistake).
        connection.execute(
            """
            DELETE FROM tournament_entries
            WHERE tournament_id = ?
              AND tournament_id IN (
                  SELECT id FROM tournaments WHERE imported = 1
              )
            """,
            (tournament_id,),
        )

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

            if any(p.country == HOME_COUNTRY for p in match.players):
                stats["romanian_matches"] += 1

            for player in match.players:
                connection.execute(
                    """
                    INSERT INTO tournament_match_players (
                        match_id, osu_id, osu_username,
                        country_code, side, played
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        match_id,
                        player.osu_id,
                        player.username,
                        player.country,
                        player.side,
                        int(player.played),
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

                team = player.team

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

        # Players found in the sheet's team list took part in the
        # tournament even if they never played a lobby.
        for osu_id, (username, team) in (roster or {}).items():
            connection.execute(
                """
                INSERT INTO tournament_entries (
                    tournament_id, osu_id, osu_username,
                    team_name, sort_order
                )
                VALUES (?, ?, ?, ?, 0)
                ON CONFLICT(tournament_id, osu_id) DO UPDATE SET
                    osu_username = excluded.osu_username,
                    team_name = COALESCE(
                        excluded.team_name,
                        tournament_entries.team_name
                    )
                """,
                (tournament_id, osu_id, username, team),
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

        if bracket_type in BRACKET_TYPES and teams is None:
            teams = BRACKET_TYPES[bracket_type][1]

        connection.execute(
            """
            UPDATE tournaments
            SET bracket_type = ?, group_stage = ?, swiss_stage = ?
            WHERE id = ?
            """,
            (
                bracket_type,
                int(group_stage),
                # Also on when the sheet itself has a Swiss stage.
                int(swiss_stage or "Swiss Stage" in (stage_counts or {})),
                tournament_id,
            ),
        )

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
    """
    Find a Romanian player by osu! username in stored tournament data
    (matches of other countries are stored too, but only Romanian
    players have a history here).
    """

    with db.connect() as connection:
        return connection.execute(
            """
            SELECT osu_id, osu_username FROM (
                SELECT osu_id, osu_username
                FROM tournament_match_players
                WHERE country_code = 'RO'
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
    # Matches the sheet lists for the player's team that they did
    # not play themselves.
    listed: int = 0
    qualifier: bool = False
    round_reached: str | None = None
    placement: int | None = None
    teams: int | None = None
    bracket_type: str | None = None
    group_stage: bool = False
    swiss_stage: bool = False


@dataclass(slots=True)
class MatchLine:
    """One match in a player's history."""

    tournament_id: int
    tournament: str
    stage: str | None
    kind: str
    name: str
    team_a: str | None
    team_b: str | None
    points_a: int | None
    points_b: int | None
    side: str | None
    played: bool
    mp_id: int
    played_at: str | None
    maps: int

    @property
    def result(self) -> str | None:
        """'W', 'L' or None (unknown, a tie, or not a played match)."""

        if (
            self.kind != "match"
            or not self.played
            or not self.side
            or self.points_a is None
            or self.points_b is None
        ):
            return None

        mine = self.points_a if self.side == "a" else self.points_b
        theirs = self.points_b if self.side == "a" else self.points_a

        if mine > theirs:
            return "W"

        if theirs > mine:
            return "L"

        return None


def match_lines(
    osu_id: int,
    tournament_id: int | None = None,
) -> list[MatchLine]:
    """
    Every match a player is attached to (played, or listed for their
    team), newest first. Optionally only one tournament's.
    """

    query = """
        SELECT t.id AS tournament_id, t.name AS tournament,
               m.stage, m.kind, m.name, m.team_a, m.team_b,
               m.points_a, m.points_b, m.mp_id, m.played_at,
               p.side, p.played,
               (
                   SELECT COUNT(*)
                   FROM tournament_match_scores s
                   WHERE s.match_id = m.id AND s.osu_id = p.osu_id
               ) AS maps
        FROM tournament_match_players p
        JOIN tournament_matches m ON m.id = p.match_id
        JOIN tournaments t ON t.id = m.tournament_id
        WHERE p.osu_id = ?
    """
    params: list[Any] = [osu_id]

    if tournament_id is not None:
        query += " AND t.id = ?"
        params.append(tournament_id)

    query += " ORDER BY m.played_at DESC, m.mp_id DESC"

    with db.connect() as connection:
        rows = connection.execute(query, params).fetchall()

    return [
        MatchLine(
            tournament_id=row["tournament_id"],
            tournament=row["tournament"],
            stage=row["stage"],
            kind=row["kind"],
            name=row["name"] or "",
            team_a=row["team_a"],
            team_b=row["team_b"],
            points_a=row["points_a"],
            points_b=row["points_b"],
            side=row["side"],
            played=bool(row["played"]),
            mp_id=row["mp_id"],
            played_at=row["played_at"],
            maps=row["maps"],
        )
        for row in rows
    ]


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
                   t.bracket_type, t.group_stage, t.swiss_stage,
                   m.kind, m.played_at, m.points_a, m.points_b,
                   m.team_a, m.team_b, p.side, p.played, p.osu_username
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
                   t.bracket_type, t.group_stage, t.swiss_stage,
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
                bracket_type=row["bracket_type"],
                group_stage=bool(row["group_stage"]),
                swiss_stage=bool(row["swiss_stage"]),
            ),
        )

        if row["kind"] == "qualifier":
            item.qualifier = True
            continue

        if not row["played"]:
            item.listed += 1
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
                bracket_type=row["bracket_type"],
                group_stage=bool(row["group_stage"]),
                swiss_stage=bool(row["swiss_stage"]),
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
