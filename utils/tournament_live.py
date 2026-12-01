"""
Live feed of a tournament, driven by its Google Sheet.

Every few minutes the bot re-reads the sheet of a running tournament:

* Romanian players found in the team list join the lineup (followers
  are told, the announcement posts are re-rendered).
* The Mappool tab is stored, so picks can be named (NM2, HD1...).
* The schedule tabs are read and one message in the live channel keeps
  the schedule up to date.
* Every finished lobby with Romanian players that the sheet links is
  stored and posted as a result card with the picked maps.

Parsing and storing live here without Discord objects so they can be
tested; `sync_tournament` is the part that talks to Discord.
"""

from __future__ import annotations

import asyncio
import calendar
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Iterable

import discord

from utils import pool_stats
from utils import tournament_import as importer
from utils import tournament_pool as pools
from utils import tournament_sheet as sheet
from utils import tournament_social as social
from utils import tournaments as db
from utils.osu_api import OsuAPI

SYNC_FEED_EVERY = 5      # background ticks (minutes) for the live feed
SYNC_LINEUP_EVERY = 30   # ... for lineup/pool only
MAX_NEW_MATCHES = 12     # lobbies fetched from osu! per pass
SCHEDULE_LINES = 12
HOME_FLAG = "🇷🇴"

# --------------------------------------------------
# DATES
# --------------------------------------------------

_MONTHS = {
    name.lower(): number
    for number, name in enumerate(calendar.month_abbr)
    if name
}
_ZONES = {
    "utc": 0, "gmt": 0, "z": 0, "wet": 0,
    "cet": 1, "bst": 1, "wat": 1,
    "cest": 2, "eet": 2, "cat": 2,
    "eest": 3, "msk": 3, "trt": 3,
    "est": -5, "edt": -4, "cst": -6, "cdt": -5,
    "mst": -7, "mdt": -6, "pst": -8, "pdt": -7,
}

_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_NUMERIC = re.compile(r"\b(\d{1,2})([./])(\d{1,2})(?:[./](\d{2,4}))?\b")
_MONTH_DAY = re.compile(
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*"
    r"(\d{1,2})(?:st|nd|rd|th)?\b",
    re.IGNORECASE,
)
_DAY_MONTH = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s*"
    r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b",
    re.IGNORECASE,
)
_TIME = re.compile(
    r"(?<![\d.])(\d{1,2}):(\d{2})(?::\d{2}(?:\.\d+)?)?\s*(am|pm)?",
    re.IGNORECASE,
)
_ZONE = re.compile(r"\b(" + "|".join(_ZONES) + r")\b", re.IGNORECASE)


@dataclass(slots=True)
class When:
    moment: datetime  # naive, UTC
    has_time: bool


def _date_part(text: str, today: datetime) -> tuple[int, int, int | None] | None:
    """(month, day, year or None) of a date written in `text`."""

    found = _ISO.search(text)

    if found:
        year, month, day = (int(group) for group in found.groups())
        return month, day, year

    found = _MONTH_DAY.search(text)

    if found:
        return _MONTHS[found.group(1).lower()[:3]], int(found.group(2)), None

    found = _DAY_MONTH.search(text)

    if found:
        return _MONTHS[found.group(2).lower()[:3]], int(found.group(1)), None

    found = _NUMERIC.search(text)

    if found:
        first, sep, second, year = found.groups()
        first, second = int(first), int(second)

        # 21.10 is day-first; with slashes sheets are usually month-first
        # unless the first number cannot be a month.
        if first > 12 or (sep == "." and second <= 12):
            day, month = first, second
        else:
            month, day = first, second

        if 1 <= month <= 12 and 1 <= day <= 31:
            if year is None:
                return month, day, None

            number = int(year)
            return month, day, number + 2000 if number < 100 else number

    return None


def parse_when(
    texts: Iterable[str | None],
    today: datetime | None = None,
) -> When | None:
    """
    Read a date (and time) out of the cells of a schedule row.

    The date and the time may sit in different cells ('2026-10-19' and
    '15:15 UTC') or in one ('Nov 28 (Sat) @20:15'). Without a time zone
    the time is taken as UTC. A date without a year takes the year that
    puts it closest to today.
    """

    today = today or datetime.utcnow()
    date = None
    date_text = None

    cells = [text for text in texts if text]

    for text in cells:
        date = _date_part(text, today)

        if date:
            date_text = text
            break

    if date is None:
        return None

    month, day, year = date

    if year is None:
        year = today.year
        guess = _safe_date(year, month, day)

        if guess is not None:
            if guess - today > timedelta(days=200):
                year -= 1
            elif today - guess > timedelta(days=165):
                year += 1

    base = _safe_date(year, month, day)

    if base is None:
        return None

    # A time in another cell wins over the 00:00:00 of a date cell.
    time_text = None
    others = [text for text in cells if text is not date_text]

    for text in others + [date_text]:
        if _TIME.search(text):
            time_text = text
            break

    if time_text is None:
        return When(base, False)

    found = _TIME.search(time_text)
    hour, minute = int(found.group(1)), int(found.group(2))
    meridiem = (found.group(3) or "").lower()

    if meridiem == "pm" and hour < 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0

    if hour > 23 or minute > 59:
        return When(base, False)

    zone = _ZONE.search(time_text)
    offset = _ZONES[zone.group(1).lower()] if zone else 0

    return When(base + timedelta(hours=hour - offset, minutes=minute), True)


def _safe_date(year: int, month: int, day: int) -> datetime | None:
    try:
        return datetime(year, month, day)
    except ValueError:
        return None


# --------------------------------------------------
# SCHEDULE TABS
# --------------------------------------------------

_ONE = {
    "team 1", "team a", "team1", "player 1", "player a", "team red",
    "red team", "red", "red player", "red side", "team 1 name",
}
_TWO = {
    "team 2", "team b", "team2", "player 2", "player b", "team blue",
    "blue team", "blue", "blue player", "blue side", "team 2 name",
}
_MATCH_ID = re.compile(r"^[a-z]{0,2}\d{1,4}[a-z]?$", re.IGNORECASE)
_SKIP_TAB = re.compile(r"qual|pool|team|player|regist|cover|main", re.I)


@dataclass(slots=True)
class ScheduleItem:
    key: str
    stage: str | None
    when: When | None
    team1: str
    team2: str
    played: bool
    # The lobby the sheet links for this match, if any.
    mp_id: int | None = None
    twitch: str | None = None


_TWITCH = re.compile(r"twitch\.tv/([A-Za-z0-9_]{3,25})", re.IGNORECASE)
_NOT_CHANNELS = {"videos", "directory", "downloads", "p", "settings"}


def twitch_links(cells: Iterable[sheet.Cell]) -> list[str]:
    """Twitch channel addresses in cells (visible text, formula or
    hyperlink), in order and without repeats."""

    found: dict[str, str] = {}

    for cell in cells:
        for part in cell:
            for match in _TWITCH.finditer(part or ""):
                name = match.group(1)

                if name.lower() not in _NOT_CHANNELS:
                    found.setdefault(
                        name.lower(), f"https://twitch.tv/{name}"
                    )

    return list(found.values())


def sheet_twitch(tabs: Iterable[tuple[str, list[sheet.Row]]]) -> str | None:
    """The tournament's stream, when the sheet names exactly one."""

    found: dict[str, str] = {}

    for _, rows in tabs:
        for row in rows:
            for link in twitch_links(row):
                found.setdefault(link.lower(), link)

    return next(iter(found.values())) if len(found) == 1 else None


def _text(cell: sheet.Cell) -> str:
    return (sheet._visible(cell) or "").strip()


def _team_at(row: sheet.Row, column: int) -> str | None:
    """A team name in the header's column or the two after it (merged
    cells push the text to the right)."""

    for cell in row[column : column + 3]:
        value = _text(cell)
        key = sheet._norm(value)

        if value and not sheet._is_number(value) and key not in _ONE | _TWO:
            return value

    return None


def scan_schedule(
    tabs: Iterable[tuple[str, list[sheet.Row]]],
    today: datetime | None = None,
) -> list[ScheduleItem]:
    """
    Matches listed in the schedule tabs: every row under a header with
    two team columns (team 1/team 2, team red/team blue, red/blue...).
    The date and time are read from anywhere in the row.
    """

    today = today or datetime.utcnow()
    items: list[ScheduleItem] = []
    seen: set[str] = set()

    for tab, rows in tabs:
        if _SKIP_TAB.search(tab) and not re.search(
            r"schedule|bracket", tab, re.I
        ):
            continue

        if re.search(r"qual", tab, re.I):
            continue

        header: tuple[int, int] | None = None
        stage: str | None = None

        for row in rows:
            one = two = None

            for c, cell in enumerate(row):
                key = sheet._norm(_text(cell))

                if key in _ONE and one is None:
                    one = c
                elif key in _TWO and two is None:
                    two = c

            if one is not None and two is not None:
                header = (one, two)
                continue

            filled = [_text(cell) for cell in row if _text(cell)]

            for text in filled[:3]:
                heading = importer.normalize_stage(text)

                if heading and len(filled) <= 3:
                    stage = heading[0]

            if header is None:
                continue

            team1 = _team_at(row, header[0])
            team2 = _team_at(row, header[1])

            if not team1 or not team2:
                continue

            # A team against itself is a placeholder formula.
            if sheet._norm(team1) == sheet._norm(team2):
                continue

            # Rows of column letters (A, B...) are not matches.
            if len(sheet._norm(team1)) < 2 or len(sheet._norm(team2)) < 2:
                continue

            outside = [
                _text(cell)
                for c, cell in enumerate(row)
                if c not in range(header[0], header[0] + 3)
                and c not in range(header[1], header[1] + 3)
            ]
            in_row = next(
                (
                    heading[0]
                    for text in outside
                    if text and (heading := importer.normalize_stage(text))
                ),
                None,
            )
            row_stage = in_row or stage

            if (
                sheet._norm(team1) in sheet.PLACEHOLDERS
                and sheet._norm(team2) in sheet.PLACEHOLDERS
            ):
                continue

            when = parse_when(
                [t for c, t in ((c, _text(x)) for c, x in enumerate(row))
                 if t and c not in range(header[0], header[0] + 3)
                 and c not in range(header[1], header[1] + 3)],
                today,
            )

            number = next(
                (
                    _text(cell)
                    for cell in row[: min(header) ]
                    if _MATCH_ID.match(_text(cell))
                ),
                None,
            )
            key = (
                f"{row_stage or tab}#{number}" if number
                else f"{row_stage or tab}:{sheet._norm(team1)}:"
                f"{sheet._norm(team2)}"
            )

            if key in seen:
                continue

            seen.add(key)
            lobbies = [
                match_id
                for cell in row
                for text in cell
                if text
                for match_id in importer.extract_match_ids(text)
            ]
            streams = twitch_links(row)
            items.append(
                ScheduleItem(
                    key, row_stage, when, team1, team2, bool(lobbies),
                    lobbies[0] if lobbies else None,
                    streams[0] if streams else None,
                )
            )

    return items


# --------------------------------------------------
# STORAGE
# --------------------------------------------------

ANNOUNCE_BEFORE = timedelta(minutes=20)   # post the match this early
ANNOUNCE_LATE = timedelta(minutes=45)     # ... or up to this late
DISCOVER_FROM = timedelta(minutes=10)     # start looking for the lobby
LOBBY_WINDOW = timedelta(hours=4)         # lobby must start near the slot
EXPIRE_AFTER = timedelta(hours=6)         # give up on a match
HUB_LINES = 8


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def get_feed_channel(guild_id: int) -> int | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT channel_id FROM guild_feed WHERE guild_id = ?",
            (guild_id,),
        ).fetchone()

    return row["channel_id"] if row else None


def set_feed_channel(guild_id: int, channel_id: int) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO guild_feed (guild_id, channel_id) VALUES (?, ?)"
            " ON CONFLICT(guild_id) DO UPDATE SET"
            " channel_id = excluded.channel_id",
            (guild_id, channel_id),
        )
        conn.commit()


def clear_feed_channel(guild_id: int) -> None:
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM guild_feed WHERE guild_id = ?", (guild_id,)
        )
        conn.commit()


def syncable() -> list:
    """Tournaments with a sheet that are open or running."""

    with db.connect() as conn:
        return conn.execute(
            """
            SELECT t.*
            FROM tournaments t
            WHERE t.imported = 0
              AND t.sheet_url IS NOT NULL AND t.sheet_url != ''
              AND t.status IN ('registration', 'ongoing')
            """
        ).fetchall()


def save_schedule(
    tournament_id: int,
    items: list[ScheduleItem],
    romanian: Callable[[str], bool],
    default_twitch: str | None = None,
) -> None:
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM tournament_schedule WHERE tournament_id = ?",
            (tournament_id,),
        )

        for item in items:
            conn.execute(
                """
                INSERT INTO tournament_schedule (
                    tournament_id, match_key, stage, when_utc, has_time,
                    team1, team2, romanian, played, mp_id, twitch
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tournament_id,
                    item.key,
                    item.stage,
                    _iso(item.when.moment) if item.when else None,
                    int(item.when.has_time) if item.when else 0,
                    item.team1,
                    item.team2,
                    int(romanian(item.team1) or romanian(item.team2)),
                    int(item.played),
                    item.mp_id,
                    item.twitch or default_twitch,
                ),
            )

        conn.commit()


def schedule_row(tournament_id: int, key: str):
    with db.connect() as conn:
        return conn.execute(
            "SELECT * FROM tournament_schedule"
            " WHERE tournament_id = ? AND match_key = ?",
            (tournament_id, key),
        ).fetchone()


def schedule_by_mp(tournament_id: int, mp_id: int):
    with db.connect() as conn:
        return conn.execute(
            "SELECT * FROM tournament_schedule"
            " WHERE tournament_id = ? AND mp_id = ?",
            (tournament_id, mp_id),
        ).fetchone()


def is_baselined(tournament_id: int) -> bool:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT baselined FROM tournament_sync WHERE tournament_id = ?",
            (tournament_id,),
        ).fetchone()

    return bool(row and row["baselined"])


def set_baselined(tournament_id: int) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO tournament_sync (tournament_id, baselined)"
            " VALUES (?, 1) ON CONFLICT(tournament_id)"
            " DO UPDATE SET baselined = 1",
            (tournament_id,),
        )
        conn.commit()


def add_roster(
    tournament_id: int,
    roster: dict[int, tuple[str, str]],
) -> list[tuple[int, str]]:
    """Add players the lineup does not have yet; returns the new ones.
    Nobody is removed or moved: a lineup edited by staff stays."""

    added: list[tuple[int, str]] = []

    with db.connect() as conn:
        have = {
            row["osu_id"]
            for row in conn.execute(
                "SELECT osu_id FROM tournament_entries"
                " WHERE tournament_id = ?",
                (tournament_id,),
            )
        }

        foreign = db.foreign_ids(conn)

        for osu_id, (username, team) in roster.items():
            if osu_id in have or osu_id in foreign:
                continue

            conn.execute(
                """
                INSERT INTO tournament_entries (
                    tournament_id, osu_id, osu_username, team_name,
                    sort_order
                )
                VALUES (?, ?, ?, ?, 0)
                """,
                (tournament_id, osu_id, username, team),
            )
            added.append((osu_id, username))

        conn.commit()

    return added


def prune_foreign(tournament_id: int) -> list[str]:
    """Take linked members who are not Romanian out of a lineup (an
    earlier scan may have added them); returns their names."""

    with db.connect() as conn:
        foreign = db.foreign_ids(conn)

        if not foreign:
            return []

        rows = conn.execute(
            "SELECT osu_id, osu_username FROM tournament_entries"
            " WHERE tournament_id = ?",
            (tournament_id,),
        ).fetchall()
        gone = [r for r in rows if r["osu_id"] in foreign]

        for r in gone:
            conn.execute(
                "DELETE FROM tournament_entries"
                " WHERE tournament_id = ? AND osu_id = ?",
                (tournament_id, r["osu_id"]),
            )

        conn.commit()

    return [r["osu_username"] for r in gone]


def _posted(tournament_id: int) -> set[int]:
    with db.connect() as conn:
        return {
            row["mp_id"]
            for row in conn.execute(
                "SELECT mp_id FROM tournament_feed_posted"
                " WHERE tournament_id = ?",
                (tournament_id,),
            )
        }


def _mark_posted(tournament_id: int, mp_id: int) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO tournament_feed_posted"
            " (tournament_id, mp_id) VALUES (?, ?)",
            (tournament_id, mp_id),
        )
        conn.commit()


def store_live_match(
    tournament_id: int,
    summary: importer.MatchSummary,
) -> None:
    """Store one finished lobby without touching the tournament's
    bracket, dates or lineup (unlike a full import)."""

    with db.connect() as conn:
        conn.execute(
            "DELETE FROM tournament_matches"
            " WHERE tournament_id = ? AND mp_id = ?",
            (tournament_id, summary.mp_id),
        )
        match_id = conn.execute(
            """
            INSERT INTO tournament_matches (
                tournament_id, mp_id, stage, played_at, name,
                kind, team_a, team_b, points_a, points_b
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tournament_id, summary.mp_id, summary.stage,
                summary.played_at, summary.name, summary.kind,
                summary.team_a, summary.team_b,
                summary.points_a, summary.points_b,
            ),
        ).lastrowid

        for p in summary.players:
            conn.execute(
                """
                INSERT INTO tournament_match_players (
                    match_id, osu_id, osu_username, country_code,
                    side, played
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (match_id, p.osu_id, p.username, p.country, p.side,
                 int(p.played)),
            )

        for game in summary.games:
            conn.execute(
                """
                INSERT OR REPLACE INTO tournament_match_games (
                    match_id, game_id, beatmap_id, mods, winner, played_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (match_id, game.game_id, game.beatmap_id, game.mods,
                 game.winner, game.played_at),
            )

            for row in game.scores:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO tournament_match_scores (
                        match_id, game_id, beatmap_id, osu_id, score,
                        accuracy, mods, team, passed
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (match_id, game.game_id, game.beatmap_id, row.osu_id,
                     row.score, row.accuracy, row.mods, row.team,
                     int(row.passed)),
                )

        # Romanian players of the lobby join the lineup.
        for p in summary.players:
            if p.country != importer.HOME_COUNTRY:
                continue

            conn.execute(
                """
                INSERT INTO tournament_entries (
                    tournament_id, osu_id, osu_username, team_name,
                    sort_order
                )
                VALUES (?, ?, ?, ?, 0)
                ON CONFLICT(tournament_id, osu_id) DO UPDATE SET
                    team_name = COALESCE(
                        tournament_entries.team_name, excluded.team_name
                    )
                """,
                (tournament_id, p.osu_id, p.username, p.team),
            )

        conn.commit()


# ---- upcoming matches (hub) and the feed's own rows ----------------

def next_matches(
    guild_id: int,
    now: datetime | None = None,
    limit: int = 12,
    bracket: str | None = None,
) -> list:
    """Upcoming matches of the open and running tournaments, soonest
    first, each with its tournament's name. A digit `bracket` keeps the
    tournaments whose rank range reaches it (like the hub's list); the
    Scene hub, or no bracket, keeps all."""

    now = now or datetime.utcnow()

    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT s.*, t.name AS tournament,
                   t.rank_min AS rank_min, t.rank_max AS rank_max
            FROM tournament_schedule s
            JOIN tournaments t ON t.id = s.tournament_id
            WHERE t.guild_id = ?
              AND t.status IN ('registration', 'ongoing')
              AND s.when_utc IS NOT NULL
              AND s.played = 0
            ORDER BY s.when_utc, s.match_key
            """,
            (guild_id,),
        ).fetchall()

    upcoming = [
        row for row in rows
        if datetime.fromisoformat(row["when_utc"])
        + timedelta(hours=2 if row["has_time"] else 24) >= now
        and (
            bracket in (None, db.SCENE)
            or bracket in db.brackets_for_range(
                row["rank_min"], row["rank_max"]
            )
        )
    ]

    return upcoming[:limit]


def due_announcements(guild_id: int, now: datetime) -> list:
    """Romanian matches about to start that were not posted yet."""

    with db.connect() as conn:
        return conn.execute(
            """
            SELECT s.*, t.name AS tournament
            FROM tournament_schedule s
            JOIN tournaments t ON t.id = s.tournament_id
            LEFT JOIN feed_matches f
              ON f.tournament_id = s.tournament_id
             AND f.match_key = s.match_key
            WHERE t.guild_id = ?
              AND t.status = 'ongoing'
              AND s.romanian = 1
              AND s.played = 0
              AND s.has_time = 1
              AND s.when_utc BETWEEN ? AND ?
              AND f.match_key IS NULL
            ORDER BY s.when_utc
            """,
            (
                guild_id,
                _iso(now - ANNOUNCE_LATE),
                _iso(now + ANNOUNCE_BEFORE),
            ),
        ).fetchall()


def feed_row(tournament_id: int, key: str):
    with db.connect() as conn:
        return conn.execute(
            "SELECT * FROM feed_matches"
            " WHERE tournament_id = ? AND match_key = ?",
            (tournament_id, key),
        ).fetchone()


def save_feed(
    tournament_id: int,
    key: str,
    channel_id: int,
    message_id: int | None,
    mp_id: int | None = None,
    state: str = "announced",
) -> None:
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO feed_matches (
                tournament_id, match_key, channel_id, message_id,
                mp_id, state
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(tournament_id, match_key) DO UPDATE SET
                channel_id = excluded.channel_id,
                message_id = excluded.message_id,
                mp_id = COALESCE(excluded.mp_id, feed_matches.mp_id),
                state = excluded.state
            """,
            (tournament_id, key, channel_id, message_id, mp_id, state),
        )
        conn.commit()


def open_feed_rows(guild_id: int) -> list:
    """Posted matches that are not finished yet."""

    with db.connect() as conn:
        return conn.execute(
            """
            SELECT f.*, t.name AS tournament
            FROM feed_matches f
            JOIN tournaments t ON t.id = f.tournament_id
            WHERE t.guild_id = ? AND f.state IN ('announced', 'live')
            """,
            (guild_id,),
        ).fetchall()


# --------------------------------------------------
# EMBEDS
# --------------------------------------------------

def _stamp(row) -> str:
    moment = datetime.fromisoformat(row["when_utc"]).replace(
        tzinfo=timezone.utc
    )
    style = "f" if row["has_time"] else "D"

    return f"<t:{int(moment.timestamp())}:{style}>"


def _line(row, with_tournament: bool = True) -> str:
    flag = f"{HOME_FLAG} " if row["romanian"] else ""
    stage = f" · {row['stage']}" if row["stage"] else ""
    where = (
        f"\n　↳ *{row['tournament']}*{stage}"
        if with_tournament and "tournament" in row.keys()
        else stage
    )

    return (
        f"{flag}**{row['team1']}** vs **{row['team2']}**"
        f" — {_stamp(row)}{where}"
    )


def _fit(lines: list[str], limit: int = 1000) -> str:
    out: list[str] = []
    used = 0

    for line in lines:
        if used + len(line) + 1 > limit:
            out.append("…")
            break

        out.append(line)
        used += len(line) + 1

    return "\n".join(out)


def schedule_text(
    guild_id: int,
    now: datetime | None = None,
    bracket: str | None = None,
    limit: int = HUB_LINES,
) -> str | None:
    """The hub's permanent schedule block: the next matches with their
    tournaments, Romanian ones marked. None when nothing is scheduled."""

    rows = next_matches(guild_id, now, limit, bracket)

    if not rows:
        return None

    text = _fit([_line(row) for row in rows], 980)
    hidden = len(next_matches(guild_id, now, 500, bracket)) - len(rows)

    if hidden > 0 and not text.endswith("…"):
        text += f"\n*…and {hidden} more.*"

    return text + f"\n{HOME_FLAG} = Romanian player or team"


def announce_embed(row, twitch: str | None) -> discord.Embed:
    stage = f" · {row['stage']}" if row["stage"] else ""
    moment = datetime.fromisoformat(row["when_utc"]).replace(
        tzinfo=timezone.utc
    )
    stamp = int(moment.timestamp())
    embed = discord.Embed(
        title=f"⏰ {row['team1']} vs {row['team2']}"[:256],
        description=(
            f"**{row['tournament']}**{stage}\n"
            f"Starts <t:{stamp}:R> (<t:{stamp}:f>)"
        ),
        color=discord.Color.gold(),
    )

    if twitch:
        embed.add_field(name="📺 Watch", value=twitch, inline=False)

    embed.set_footer(text="This message updates as the match is played.")

    return embed


def importer_mp_url(mp_id: int) -> str:
    return f"https://osu.ppy.sh/community/matches/{mp_id}"


def result_embed(
    name: str,
    summary: importer.MatchSummary,
    slots: dict[int, str],
    titles: dict[int, str],
    live: bool = False,
    twitch: str | None = None,
) -> discord.Embed:
    """Match card: score, Romanian players and every picked map.
    While `live` it shows the maps played so far."""

    a = summary.team_a or "Team A"
    b = summary.team_b or "Team B"
    score = (
        f"{summary.points_a}–{summary.points_b}"
        if summary.points_a is not None else "vs"
    )
    embed = discord.Embed(
        title=f"{'🔴 LIVE' if live else '🏁'} {a} {score} {b}"[:256],
        description=(
            f"**{name}**"
            + (f" · {summary.stage}" if summary.stage else "")
            + f"\n[Match room]({importer_mp_url(summary.mp_id)})"
        ),
        color=discord.Color.red() if live else discord.Color.green(),
    )

    if live and twitch:
        embed.add_field(name="📺 Watch", value=twitch, inline=False)

    romanian = [
        p for p in summary.players
        if p.country == importer.HOME_COUNTRY and p.played
    ]

    if romanian:
        embed.add_field(
            name=f"{HOME_FLAG} Romanian players",
            value=", ".join(
                f"**{p.username}**"
                + (f" ({p.team})" if p.team else "")
                for p in romanian
            )[:1000],
            inline=False,
        )

    side_of = {p.osu_id: p.side for p in summary.players}
    lines = []

    for number, game in enumerate(summary.games, start=1):
        totals = {"a": 0, "b": 0}

        for row in game.scores:
            side = side_of.get(row.osu_id)

            if side in totals:
                totals[side] += row.score

        slot = slots.get(game.beatmap_id)
        tag = slot or game.mods or "?"
        title = titles.get(game.beatmap_id) or f"map {game.beatmap_id}"
        winner = {"a": a, "b": b}.get(game.winner or "", None)
        link = f"https://osu.ppy.sh/b/{game.beatmap_id}"
        end = (
            f" — **{winner}** {totals[game.winner]:,}"
            f" / {totals['b' if game.winner == 'a' else 'a']:,}"
            if winner and any(totals.values()) else ""
        )
        lines.append(f"`{number}.` `{tag}` [{title}]({link}){end}")

    if lines:
        embed.add_field(
            name="Picks" if not live else "Maps so far",
            value=_fit(lines, 1020),
            inline=False,
        )

    if live:
        embed.set_footer(text="Updates after every map.")

    return embed


# --------------------------------------------------
# DISCORD: FEED
# --------------------------------------------------

def _plain(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


async def recent_lobbies() -> list[dict]:
    data = await OsuAPI.api_get(
        "matches", params={"limit": 50, "sort": "id_desc"}
    )

    return list((data or {}).get("matches") or [])


def find_lobby(
    lobbies: list[dict],
    team1: str,
    team2: str,
    when: datetime,
) -> int | None:
    """The newest lobby whose name has both teams and that started
    around the scheduled time."""

    one, two = _plain(team1), _plain(team2)

    if len(one) < 2 or len(two) < 2:
        return None

    best = None

    for lobby in lobbies:
        name = _plain(lobby.get("name"))

        if one not in name or two not in name:
            continue

        try:
            start = datetime.fromisoformat(
                str(lobby.get("start_time")).replace("Z", "+00:00")
            ).replace(tzinfo=None)
        except ValueError:
            start = None

        if start is not None and abs(start - when) > LOBBY_WINDOW:
            continue

        if best is None or lobby["id"] > best:
            best = lobby["id"]

    return best


async def _post(
    channel: Any,
    **kwargs: Any,
) -> discord.Message | None:
    try:
        return await channel.send(**kwargs)
    except discord.HTTPException:
        return None


async def _show(
    channel: Any,
    message_id: int | None,
    embed: discord.Embed,
) -> int | None:
    """Edit the match's message, or post a new one when it is gone.
    Returns the message id."""

    if message_id:
        try:
            message = await channel.fetch_message(message_id)
            await message.edit(embed=embed)
            return message_id
        except discord.HTTPException:
            pass

    message = await _post(channel, embed=embed)

    return message.id if message else None


async def feed_tick(
    bot: Any,
    guild: discord.Guild,
    titles: Callable[[list[int]], Awaitable[dict[int, str]]],
    now: datetime | None = None,
) -> None:
    """Every minute: announce matches about to start, find their lobby,
    and update the message after every map. Never raises."""

    channel_id = get_feed_channel(guild.id)
    channel = guild.get_channel(channel_id) if channel_id else None

    if channel is None:
        return

    now = now or datetime.utcnow()

    try:
        for row in due_announcements(guild.id, now):
            message = await _post(
                channel, embed=announce_embed(row, row["twitch"])
            )

            if message is not None:
                save_feed(
                    row["tournament_id"], row["match_key"],
                    channel.id, message.id,
                )

        lobbies: list[dict] | None = None
        known = importer.known_player_ids()

        for feed in open_feed_rows(guild.id):
            sched = schedule_row(feed["tournament_id"], feed["match_key"])

            if sched is None or not sched["when_utc"]:
                continue

            when = datetime.fromisoformat(sched["when_utc"])
            mp_id = feed["mp_id"]

            if mp_id is None:
                if now < when - DISCOVER_FROM:
                    continue

                if now > when + EXPIRE_AFTER:
                    save_feed(
                        feed["tournament_id"], feed["match_key"],
                        feed["channel_id"], feed["message_id"],
                        None, "expired",
                    )
                    continue

                if lobbies is None:
                    lobbies = await recent_lobbies()

                mp_id = sched["mp_id"] or find_lobby(
                    lobbies, sched["team1"], sched["team2"], when
                )

                if mp_id is None:
                    continue

            await _track(
                channel, feed, sched, mp_id, known, titles
            )

    except Exception as error:
        print(f"[FEED] tick failed: {type(error).__name__}: {error}")


def name_sides(summary: importer.MatchSummary, sched: Any) -> None:
    """Use the schedule's team names when the lobby title has none."""

    if not (summary.team_a and summary.team_b):
        summary.team_a = summary.team_a or sched["team1"]
        summary.team_b = summary.team_b or sched["team2"]


async def _track(
    channel: Any,
    feed: Any,
    sched: Any,
    mp_id: int,
    known: Any,
    titles: Callable[[list[int]], Awaitable[dict[int, str]]],
) -> None:
    tid, key = feed["tournament_id"], feed["match_key"]
    data = await importer.fetch_match(mp_id, OsuAPI.api_get)

    if data is None:
        return

    ended = bool((data.get("match") or {}).get("end_time"))
    summary = importer.summarize_match(
        data,
        stage=sched["stage"] or "",
        qualifier=False,
        known_ids=known,
        listed={},
        keep_all=True,
    )

    if summary is None:
        # Nothing played yet; remember the lobby for the next minute.
        save_feed(
            tid, key, feed["channel_id"], feed["message_id"], mp_id,
            "expired" if ended else "announced",
        )
        return

    summary.mp_id = mp_id
    name_sides(summary, sched)
    slots = {
        beatmap: slot
        for _, slot, beatmap in pools.pool_of(tid) if slot
    }
    names = await titles([game.beatmap_id for game in summary.games])
    embed = result_embed(
        feed["tournament"], summary, slots, names,
        live=not ended, twitch=sched["twitch"],
    )
    message_id = await _show(channel, feed["message_id"], embed)

    if ended:
        store_live_match(tid, summary)

    save_feed(
        tid, key, feed["channel_id"], message_id, mp_id,
        "done" if ended else "live",
    )


# --------------------------------------------------
# DISCORD: SHEET SYNC
# --------------------------------------------------

async def sync_tournament(
    bot: Any,
    row: Any,
    resolve: Callable[..., Awaitable[Any]],
    refresh_posts: Callable[..., Awaitable[Any]],
    titles: Callable[[list[int]], Awaitable[dict[int, str]]],
) -> None:
    """One pass over a tournament's sheet: lineup, pool, schedule and
    finished lobbies. Never raises."""

    api_key = os.getenv("GOOGLE_API_KEY")
    tid = row["id"]
    guild = bot.get_guild(row["guild_id"])

    if not api_key or guild is None:
        return

    try:
        known_names, id_names = importer.known_player_names()
        _, scan = await sheet.read_sheet(
            importer.parse_sheet_id(row["sheet_url"]),
            api_key,
            known_names,
            id_names,
            resolve,
            sheet.resolve_beatmapsets,
        )

        # ---- lineup ----
        before = db.get_entries(tid)
        pruned = prune_foreign(tid)
        added = add_roster(tid, scan.roster)

        # Teammates of the Romanian players, so lineups show full teams.
        teammates_changed = False
        if row["team_size"] != 1 and scan.teammates:
            known = {
                e["team_name"]
                for e in db.get_entries(tid)
                if e["team_name"]
            }
            wanted = {
                team: scan.teammates[sheet._norm(team)]
                for team in known
                if sheet._norm(team) in scan.teammates
            }

            if wanted != db.get_teammates(tid):
                db.save_teammates(tid, wanted)
                teammates_changed = True

        if added or pruned or teammates_changed:
            fresh = db.get_tournament(tid, row["guild_id"]) or row
            await refresh_posts(guild, fresh)

        if added or pruned:
            saved = db.get_entries(tid)
            count, _, _ = db.lineup_display(saved, fresh["team_size"])
            change = social.lineup_change_embed(
                fresh,
                db.diff_lineups(before, saved),
                count,
                "players" if fresh["team_size"] == 1 else "teams",
            )

            if change is not None:
                social.notify_followers(bot, tid, change)

        # ---- pool ----
        if scan.pools:
            pools.store_pool(tid, pools.pool_for_division(scan.pools, None))

        # ---- schedule (the hub and the feed read it) ----
        teams = {sheet._norm(team) for _, team in scan.roster.values()}

        def romanian(text: str) -> bool:
            key = sheet._norm(text)
            return key in teams or key in known_names

        save_schedule(
            tid,
            scan_schedule(scan.tabs),
            romanian,
            sheet_twitch(scan.tabs),
        )

        # ---- finished lobbies ----
        await _sync_results(
            guild, row, scan, known_names, id_names, titles
        )

    except Exception as error:  # one bad tournament must not stop the rest
        print(
            f"[LIVE] sync of tournament {tid} failed: "
            f"{type(error).__name__}: {error}"
        )


async def _sync_results(
    guild: discord.Guild,
    row: Any,
    scan: sheet.SheetScan,
    known_names: dict[str, int],
    id_names: dict[int, str],
    titles: Callable[[list[int]], Awaitable[dict[int, str]]],
) -> None:
    """Store every finished lobby the sheet links. Lobbies with
    Romanian players are posted in the feed channel (final card), by
    editing the match's message when the feed followed it live."""

    tid = row["id"]
    done = _posted(tid)
    first_pass = not is_baselined(tid)
    channel_id = get_feed_channel(guild.id)
    channel = guild.get_channel(channel_id) if channel_id else None
    known = importer.known_player_ids()
    slots = {beatmap: slot for _, slot, beatmap in pools.pool_of(tid) if slot}
    fetched = 0

    for link in scan.links:
        if link.match_id in done:
            continue

        if fetched >= MAX_NEW_MATCHES:
            break

        fetched += 1
        data = await importer.fetch_match(link.match_id, OsuAPI.api_get)
        await asyncio.sleep(0.4)

        if data is None:
            continue

        # A lobby still being played is picked up when it closes.
        if not (data.get("match") or {}).get("end_time"):
            continue

        qualifier = (
            importer.is_qualifier_tab(link.tab)
            or link.stage == importer.QUALIFIERS
        )
        summary = importer.summarize_match(
            data,
            stage=link.stage,
            qualifier=qualifier,
            known_ids=known,
            listed=scan.listed_for(link, known_names, id_names),
            keep_all=True,
        )

        _mark_posted(tid, link.match_id)

        if summary is None:
            continue

        sheet.apply_sheet_result(summary, link)
        summary.mp_id = link.match_id
        store_live_match(tid, summary)

        has_romanian = any(
            p.country == importer.HOME_COUNTRY and p.played
            for p in summary.players
        )

        if (
            first_pass
            or qualifier
            or summary.kind != "match"
            or not has_romanian
            or channel is None
        ):
            continue

        sched = schedule_by_mp(tid, link.match_id)
        feed = feed_row(tid, sched["match_key"]) if sched else None

        if feed is not None and feed["state"] == "done":
            continue  # the feed already showed the final result

        names = await titles([game.beatmap_id for game in summary.games])
        embed = result_embed(row["name"], summary, slots, names)
        message_id = await _show(
            channel, feed["message_id"] if feed else None, embed
        )

        if sched is not None:
            save_feed(
                tid, sched["match_key"], channel.id, message_id,
                link.match_id, "done",
            )

    # The first pass only records what already exists, once every
    # link has been handled.
    if first_pass and fetched < MAX_NEW_MATCHES:
        set_baselined(tid)
