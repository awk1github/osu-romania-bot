"""
Tournament helpers: rank brackets, input parsing, lineups and
database access.

This module deliberately does not import discord, so the rules can
be tested on their own.
"""

from __future__ import annotations

import asyncio
import re
import sqlite3
from collections.abc import Awaitable, Callable, Iterable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

from init_db import DATABASE_PATH, SCHEMA


LOCAL_TIMEZONE = ZoneInfo("Europe/Bucharest")


# Extra players allowed per team on top of the team size (substitutes).
# National-team events carry bigger squads than the lobby size.
MAX_SUBSTITUTES = 6

STATUSES = ("registration", "ongoing", "finished", "cancelled")

# Statuses that count as "active" on the hub board.
ACTIVE_STATUSES = ("registration", "ongoing")

DATE_FORMATS = (
    "%d.%m.%Y %H:%M",
    "%d/%m/%Y %H:%M",
    "%Y-%m-%d %H:%M",
)

DATE_HELP = "DD.MM.YYYY HH:MM (Romania time), e.g. 20.12.2026 20:00"

# Discord limits a modal text box to 4000 characters.
LINEUP_EDITOR_LIMIT = 4000

# Room for the lineup inside one announcement embed. An embed field
# holds 1024 characters; the rest is left for the "...and N more"
# line that is added to the last block.
LINEUP_FIELD_LIMIT = 950
LINEUP_MAX_FIELDS = 4


class TournamentInputError(ValueError):
    """Raised when a manager typed something we cannot use."""


# --------------------------------------------------
# RANK BRACKETS
# --------------------------------------------------

SCENE = "scene"

# key: (label, lowest rank number, highest rank number or None)
DIGIT_BRACKETS: dict[str, tuple[str, int, int | None]] = {
    "4digit": ("4 Digit+", 1, 9_999),
    "5digit": ("5 Digit", 10_000, 99_999),
    "6digit": ("6 Digit", 100_000, None),
}

BRACKET_LABELS: dict[str, str] = {
    **{key: value[0] for key, value in DIGIT_BRACKETS.items()},
    SCENE: "Tournament Scene (open)",
}


def bracket_label(bracket: str) -> str:
    return BRACKET_LABELS.get(bracket, bracket)


def brackets_for_range(
    rank_min: int | None,
    rank_max: int | None,
) -> list[str]:
    """
    Return the brackets a tournament has to be announced in.

    A tournament with no rank limit is open and goes to the public
    Tournament Scene. Otherwise it goes to every digit bracket its
    range overlaps.
    """

    if rank_min is None and rank_max is None:
        return [SCENE]

    low = rank_min if rank_min is not None else 1
    high = rank_max

    result = []

    for key, (_, bracket_low, bracket_high) in DIGIT_BRACKETS.items():
        reaches_up = high is None or high >= bracket_low
        reaches_down = bracket_high is None or low <= bracket_high

        if reaches_up and reaches_down:
            result.append(key)

    return result


def can_manage(
    *,
    is_admin: bool,
    staff_of: set[str],
    needed: Iterable[str],
) -> bool:
    """
    Administrators can manage everything. Staff can manage a
    tournament only when they are staff of every bracket it covers.
    Open (Scene) tournaments are administrators only.
    """

    if is_admin:
        return True

    needed_set = set(needed)

    if not needed_set or SCENE in needed_set:
        return False

    return needed_set <= staff_of


# --------------------------------------------------
# DATABASE
# --------------------------------------------------

def connect() -> closing:
    """
    Open a SQLite connection that is closed automatically.

    Usage:
        with connect() as connection:
            ...
    """

    # Wait for a lock for up to 30 seconds instead of failing after 5:
    # other parts of the bot write to the same file.
    connection = sqlite3.connect(DATABASE_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    try:
        connection.execute("PRAGMA journal_mode = WAL")
    except sqlite3.OperationalError:
        pass  # already set by init_db; switching needs an idle database

    return closing(connection)


def ensure_tables() -> None:
    """Create the tournament tables if they do not exist yet."""

    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

    with connect() as connection:
        connection.executescript(SCHEMA)

        # Databases created by an earlier version of the tournament
        # tables lack some columns, and CREATE TABLE IF NOT EXISTS
        # does not add them.
        _add_missing_columns(
            connection,
            "tournament_entries",
            {"sort_order": "INTEGER NOT NULL DEFAULT 0"},
        )
        _add_missing_columns(
            connection,
            "tournament_schedule",
            {"mp_id": "INTEGER", "twitch": "TEXT"},
        )
        _add_missing_columns(
            connection,
            "tournaments",
            {
                "imported": "INTEGER NOT NULL DEFAULT 0",
                "teams": "INTEGER",
                "bracket_type": "TEXT",
                "group_stage": "INTEGER NOT NULL DEFAULT 0",
                "swiss_stage": "INTEGER NOT NULL DEFAULT 0",
                "series": "TEXT",
                "division": "TEXT",
                "otr_id": "INTEGER",
            },
        )
        _add_missing_columns(
            connection,
            "tournament_matches",
            {
                "name": "TEXT",
                "kind": "TEXT NOT NULL DEFAULT 'match'",
                "team_a": "TEXT",
                "team_b": "TEXT",
                "points_a": "INTEGER",
                "points_b": "INTEGER",
            },
        )
        _add_missing_columns(
            connection,
            "tournament_match_players",
            {"played": "INTEGER NOT NULL DEFAULT 1"},
        )
        _add_missing_columns(
            connection,
            "tournaments",
            {"prize_pool": "TEXT", "discord_url": "TEXT"},
        )
        _add_missing_columns(
            connection,
            "tournament_submissions",
            {
                "prize_pool": "TEXT",
                "discord_url": "TEXT",
                "bracket_size": "TEXT",
                "team_size": "INTEGER",
            },
        )
        _add_missing_columns(
            connection,
            "tournament_brackets",
            {
                "hub_channel_id": "INTEGER",
                "hub_message_id": "INTEGER",
            },
        )

        connection.commit()


def _add_missing_columns(
    connection: sqlite3.Connection,
    table: str,
    columns: dict[str, str],
) -> None:
    existing = {
        row["name"]
        for row in connection.execute(f"PRAGMA table_info({table})")
    }

    for name, declaration in columns.items():
        if name not in existing:
            connection.execute(
                f"ALTER TABLE {table} ADD COLUMN {name} {declaration}"
            )


# ---- bracket configuration -------------------------------------------

def get_brackets(guild_id: int) -> dict[str, sqlite3.Row]:
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM tournament_brackets
            WHERE guild_id = ?
            """,
            (guild_id,),
        ).fetchall()

    return {row["bracket"]: row for row in rows}


def save_bracket(
    guild_id: int,
    bracket: str,
    *,
    staff_role_id: int | None = None,
    posts_channel_id: int | None = None,
    lft_channel_id: int | None = None,
    ping_role_id: int | None = None,
    hub_channel_id: int | None = None,
) -> None:
    """
    Create or update a bracket. Values left as None keep whatever
    was configured before. Moving the hub to another channel
    forgets the old hub message, so a new board gets posted.
    """

    if bracket not in BRACKET_LABELS:
        raise ValueError(f"Unknown bracket: {bracket}")

    with connect() as connection:
        connection.execute(
            """
            INSERT INTO tournament_brackets (
                guild_id,
                bracket,
                staff_role_id,
                posts_channel_id,
                lft_channel_id,
                ping_role_id,
                hub_channel_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, bracket) DO UPDATE SET
                staff_role_id = COALESCE(
                    excluded.staff_role_id, staff_role_id
                ),
                posts_channel_id = COALESCE(
                    excluded.posts_channel_id, posts_channel_id
                ),
                lft_channel_id = COALESCE(
                    excluded.lft_channel_id, lft_channel_id
                ),
                ping_role_id = COALESCE(
                    excluded.ping_role_id, ping_role_id
                ),
                hub_message_id = CASE
                    WHEN excluded.hub_channel_id IS NOT NULL
                     AND excluded.hub_channel_id IS NOT hub_channel_id
                    THEN NULL
                    ELSE hub_message_id
                END,
                hub_channel_id = COALESCE(
                    excluded.hub_channel_id, hub_channel_id
                )
            """,
            (
                guild_id,
                bracket,
                staff_role_id,
                posts_channel_id,
                lft_channel_id,
                ping_role_id,
                hub_channel_id,
            ),
        )
        connection.commit()


def set_hub_message(
    guild_id: int,
    bracket: str,
    message_id: int,
) -> None:
    with connect() as connection:
        connection.execute(
            """
            UPDATE tournament_brackets
            SET hub_message_id = ?
            WHERE guild_id = ? AND bracket = ?
            """,
            (message_id, guild_id, bracket),
        )
        connection.commit()


def staff_brackets(
    guild_id: int,
    role_ids: Iterable[int],
) -> set[str]:
    """Brackets for which one of the given roles is the staff role."""

    ids = list(role_ids)

    if not ids:
        return set()

    placeholders = ",".join("?" for _ in ids)

    with connect() as connection:
        rows = connection.execute(
            f"""
            SELECT bracket
            FROM tournament_brackets
            WHERE guild_id = ?
              AND staff_role_id IN ({placeholders})
            """,
            (guild_id, *ids),
        ).fetchall()

    return {row["bracket"] for row in rows}


# ---- tournaments ---------------------------------------------------------

@dataclass(slots=True)
class NewTournament:
    guild_id: int
    name: str
    format: str
    team_size: int
    rank_min: int | None
    rank_max: int | None
    beginner_friendly: bool
    registration_deadline: datetime
    start_date: datetime | None
    forum_url: str | None
    sheet_url: str | None
    signup_url: str | None
    created_by: int
    status: str = "registration"


def create_tournament(tournament: NewTournament) -> int:
    """Insert a tournament and return its new id."""

    with connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO tournaments (
                guild_id,
                name,
                format,
                team_size,
                rank_min,
                rank_max,
                beginner_friendly,
                registration_deadline,
                start_date,
                forum_url,
                sheet_url,
                signup_url,
                created_by,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tournament.guild_id,
                tournament.name,
                tournament.format,
                tournament.team_size,
                tournament.rank_min,
                tournament.rank_max,
                int(tournament.beginner_friendly),
                tournament.registration_deadline.isoformat(),
                (
                    tournament.start_date.isoformat()
                    if tournament.start_date
                    else None
                ),
                tournament.forum_url,
                tournament.sheet_url,
                tournament.signup_url,
                tournament.created_by,
                tournament.status,
            ),
        )
        connection.commit()

        return int(cursor.lastrowid)


def get_tournament(
    tournament_id: int,
    guild_id: int,
) -> sqlite3.Row | None:
    with connect() as connection:
        return connection.execute(
            """
            SELECT *
            FROM tournaments
            WHERE id = ? AND guild_id = ?
            """,
            (tournament_id, guild_id),
        ).fetchone()


def search_tournaments(
    guild_id: int,
    text: str = "",
    limit: int = 50,
) -> list[sqlite3.Row]:
    """
    Tournaments that can still be managed (not cancelled or
    finished), newest first.

    `text` matches the name or the id. Text starting with `#`
    (like `#12`) matches the id only.
    """

    cleaned = text.strip()
    id_only = cleaned.startswith("#")
    cleaned = cleaned.lstrip("#").strip()

    pattern = (
        "%"
        + cleaned.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
        + "%"
    )

    with connect() as connection:
        return connection.execute(
            """
            SELECT *
            FROM tournaments
            WHERE guild_id = ?
              AND status IN ('registration', 'ongoing')
              AND (
                  (? = 0 AND name LIKE ? ESCAPE '\\')
                  OR CAST(id AS TEXT) = ?
              )
            ORDER BY id DESC
            LIMIT ?
            """,
            (
                guild_id,
                int(id_only),
                pattern,
                cleaned,
                limit,
            ),
        ).fetchall()


def delete_tournament(tournament_id: int) -> None:
    """Remove a tournament and, through cascades, its data."""

    with connect() as connection:
        connection.execute(
            "DELETE FROM tournaments WHERE id = ?",
            (tournament_id,),
        )
        connection.commit()


def cancel_tournament(tournament_id: int) -> None:
    set_status(tournament_id, "cancelled")


def set_status(tournament_id: int, status: str) -> None:
    if status not in STATUSES:
        raise ValueError(f"Unknown status: {status}")

    with connect() as connection:
        connection.execute(
            """
            UPDATE tournaments
            SET status = ?
            WHERE id = ?
            """,
            (status, tournament_id),
        )
        connection.commit()


# ---- posts ---------------------------------------------------------------

def add_post(
    tournament_id: int,
    bracket: str,
    channel_id: int,
    message_id: int,
) -> None:
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO tournament_posts (
                tournament_id,
                bracket,
                channel_id,
                message_id
            )
            VALUES (?, ?, ?, ?)
            """,
            (tournament_id, bracket, channel_id, message_id),
        )
        connection.commit()


def get_posts(tournament_id: int) -> list[sqlite3.Row]:
    with connect() as connection:
        return connection.execute(
            """
            SELECT *
            FROM tournament_posts
            WHERE tournament_id = ?
            ORDER BY id
            """,
            (tournament_id,),
        ).fetchall()


def get_post(tournament_id: int, bracket: str) -> sqlite3.Row | None:
    with connect() as connection:
        return connection.execute(
            """
            SELECT *
            FROM tournament_posts
            WHERE tournament_id = ? AND bracket = ?
            """,
            (tournament_id, bracket),
        ).fetchone()


# ---- follows -----------------------------------------------------------

def follow(tournament_id: int, discord_id: int) -> bool:
    """Start following. Returns False if already following."""

    with connect() as connection:
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO tournament_follows (
                tournament_id,
                discord_id
            )
            VALUES (?, ?)
            """,
            (tournament_id, discord_id),
        )
        connection.commit()
        return cursor.rowcount > 0


def unfollow(tournament_id: int, discord_id: int) -> bool:
    """Stop following. Returns False if they were not following."""

    with connect() as connection:
        cursor = connection.execute(
            """
            DELETE FROM tournament_follows
            WHERE tournament_id = ? AND discord_id = ?
            """,
            (tournament_id, discord_id),
        )
        connection.commit()
        return cursor.rowcount > 0


def is_following(tournament_id: int, discord_id: int) -> bool:
    with connect() as connection:
        return (
            connection.execute(
                """
                SELECT 1
                FROM tournament_follows
                WHERE tournament_id = ? AND discord_id = ?
                """,
                (tournament_id, discord_id),
            ).fetchone()
            is not None
        )


def get_followers(tournament_id: int) -> list[int]:
    with connect() as connection:
        return [
            row["discord_id"]
            for row in connection.execute(
                """
                SELECT discord_id
                FROM tournament_follows
                WHERE tournament_id = ?
                ORDER BY created_at, discord_id
                """,
                (tournament_id,),
            )
        ]


def followed_tournaments(
    guild_id: int,
    discord_id: int,
) -> list[sqlite3.Row]:
    """Active tournaments a user follows, soonest deadline first."""

    with connect() as connection:
        return connection.execute(
            """
            SELECT t.*
            FROM tournaments t
            JOIN tournament_follows f ON f.tournament_id = t.id
            WHERE f.discord_id = ?
              AND t.guild_id = ?
              AND t.status IN ('registration', 'ongoing')
            ORDER BY t.registration_deadline, t.id
            """,
            (discord_id, guild_id),
        ).fetchall()


# ---- looking for team --------------------------------------------------

def get_linked_account(discord_id: int) -> sqlite3.Row | None:
    """The osu! account a Discord user linked with /link."""

    with connect() as connection:
        return connection.execute(
            """
            SELECT *
            FROM osu_accounts
            WHERE discord_id = ?
            """,
            (discord_id,),
        ).fetchone()


def create_lft(
    tournament_id: int,
    bracket: str,
    discord_id: int,
    osu_id: int,
) -> int | None:
    """
    Reserve an open LFT slot. Returns the new id, or None if the
    user already has an open LFT post for this tournament.
    """

    with connect() as connection:
        try:
            cursor = connection.execute(
                """
                INSERT INTO tournament_lft (
                    tournament_id,
                    bracket,
                    discord_id,
                    osu_id
                )
                VALUES (?, ?, ?, ?)
                """,
                (tournament_id, bracket, discord_id, osu_id),
            )
        except sqlite3.IntegrityError:
            return None

        connection.commit()
        return int(cursor.lastrowid)


def get_lft(lft_id: int) -> sqlite3.Row | None:
    with connect() as connection:
        return connection.execute(
            "SELECT * FROM tournament_lft WHERE id = ?",
            (lft_id,),
        ).fetchone()


def get_open_lft(
    tournament_id: int,
    discord_id: int,
) -> sqlite3.Row | None:
    with connect() as connection:
        return connection.execute(
            """
            SELECT *
            FROM tournament_lft
            WHERE tournament_id = ?
              AND discord_id = ?
              AND status = 'open'
            """,
            (tournament_id, discord_id),
        ).fetchone()


def set_lft_message(
    lft_id: int,
    channel_id: int,
    message_id: int,
) -> None:
    with connect() as connection:
        connection.execute(
            """
            UPDATE tournament_lft
            SET channel_id = ?, message_id = ?
            WHERE id = ?
            """,
            (channel_id, message_id, lft_id),
        )
        connection.commit()


def set_lft_status(lft_id: int, status: str) -> None:
    if status not in ("open", "found", "expired"):
        raise ValueError(f"Unknown LFT status: {status}")

    with connect() as connection:
        connection.execute(
            "UPDATE tournament_lft SET status = ? WHERE id = ?",
            (status, lft_id),
        )
        connection.commit()


def delete_lft(lft_id: int) -> None:
    with connect() as connection:
        connection.execute(
            "DELETE FROM tournament_lft WHERE id = ?",
            (lft_id,),
        )
        connection.commit()


def lft_to_expire() -> list[sqlite3.Row]:
    """
    Open LFT posts whose tournament no longer accepts
    registrations (started, finished, cancelled or past deadline).
    """

    now = datetime.now(timezone.utc).isoformat()

    with connect() as connection:
        return connection.execute(
            """
            SELECT l.*
            FROM tournament_lft l
            JOIN tournaments t ON t.id = l.tournament_id
            WHERE l.status = 'open'
              AND (
                  t.status != 'registration'
                  OR t.registration_deadline < ?
              )
            """,
            (now,),
        ).fetchall()


def open_lft_for_tournament(tournament_id: int) -> list[sqlite3.Row]:
    with connect() as connection:
        return connection.execute(
            """
            SELECT *
            FROM tournament_lft
            WHERE tournament_id = ? AND status = 'open'
            """,
            (tournament_id,),
        ).fetchall()


# ---- reminders ---------------------------------------------------------

def _parse_utc(text: str | None) -> datetime | None:
    if not text:
        return None

    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        return None

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def reminder_kind(row: Any, now: datetime) -> str | None:
    """
    Which deadline reminder is due for a tournament: '24h', '1h' or
    None.

    Only tournaments in registration are reminded. The 1 hour reminder
    wins when both windows have been reached. A tournament that was
    created less than 24 hours before its deadline never gets the
    24 hour reminder (it would fire right after the announcement).
    """

    if row["status"] != "registration":
        return None

    deadline = _parse_utc(row["registration_deadline"])

    if deadline is None:
        return None

    remaining = (deadline - now).total_seconds()

    if remaining <= 0:
        return None

    if remaining <= 3600:
        return None if row["reminded_1h"] else "1h"

    if remaining <= 86400 and not row["reminded_24h"]:
        created = _parse_utc(row["created_at"])

        if created is not None and (
            (deadline - created).total_seconds() <= 86400
        ):
            return None

        return "24h"

    return None


def due_reminders(
    now: datetime | None = None,
) -> list[tuple[sqlite3.Row, str]]:
    now = now or datetime.now(timezone.utc)

    with connect() as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM tournaments
            WHERE status = 'registration'
            """
        ).fetchall()

    due = []

    for row in rows:
        kind = reminder_kind(row, now)

        if kind:
            due.append((row, kind))

    return due


def mark_reminded(tournament_id: int, kind: str) -> None:
    """Record a reminder as sent (the 1h reminder also covers 24h)."""

    if kind not in ("24h", "1h"):
        raise ValueError(f"Unknown reminder: {kind}")

    column = "reminded_1h" if kind == "1h" else "reminded_24h"

    with connect() as connection:
        if kind == "1h":
            connection.execute(
                """
                UPDATE tournaments
                SET reminded_1h = 1, reminded_24h = 1
                WHERE id = ?
                """,
                (tournament_id,),
            )
        else:
            connection.execute(
                f"UPDATE tournaments SET {column} = 1 WHERE id = ?",
                (tournament_id,),
            )

        connection.commit()


def diff_lineups(
    before: Iterable[Any],
    after: Iterable[Any],
) -> dict[str, list[str]]:
    """
    Compare two lineups (anything with osu_id, osu_username and
    team_name). Returns usernames under 'added', 'removed' and
    'moved' (same player, different team).
    """

    old = {entry["osu_id"]: entry for entry in before}
    new = {entry["osu_id"]: entry for entry in after}

    added = [
        new[osu_id]["osu_username"]
        for osu_id in new
        if osu_id not in old
    ]
    removed = [
        old[osu_id]["osu_username"]
        for osu_id in old
        if osu_id not in new
    ]
    moved = [
        f"{new[osu_id]['osu_username']} → {new[osu_id]['team_name']}"
        for osu_id in new
        if osu_id in old
        and (old[osu_id]["team_name"] or "")
        != (new[osu_id]["team_name"] or "")
    ]

    return {"added": added, "removed": removed, "moved": moved}


# ---- hub board ---------------------------------------------------------

@dataclass(slots=True)
class HubItem:
    row: sqlite3.Row
    post_url: str | None
    lineup_count: int


def foreign_ids(connection: sqlite3.Connection | None = None) -> set[int]:
    """
    osu! ids of linked server members who are not from Romania. Being
    in the server does not make someone Romanian, so they are never
    looked for in sheets, ratings or lineups.
    """

    sql = (
        "SELECT osu_id FROM osu_accounts"
        " WHERE country_code IS NOT NULL AND trim(country_code) != ''"
        " AND upper(country_code) != 'RO'"
        " AND osu_id NOT IN (SELECT osu_id FROM osu_counties)"
    )

    if connection is not None:
        return {row[0] for row in connection.execute(sql)}

    with connect() as conn:
        return {row[0] for row in conn.execute(sql)}


class Scope(NamedTuple):
    """Which tournaments a stats page covers: the guild, or one bracket."""

    guild_id: int
    bracket: str | None = None


def as_scope(value: "Scope | int") -> Scope:
    return value if isinstance(value, Scope) else Scope(value)


def scope_extra(value: "Scope | int", column: str = "id") -> str:
    """
    SQL to append after a `guild_id = ?` test so it only keeps the
    tournaments of the scope's bracket. Empty for the whole guild and
    for the Scene (which spans everything). The ids come from our own
    table, so they are written into the text.
    """

    scope = as_scope(value)

    if not scope.bracket or scope.bracket == SCENE:
        return ""

    with connect() as connection:
        rows = connection.execute(
            "SELECT id, rank_min, rank_max FROM tournaments"
            " WHERE guild_id = ? AND status != 'cancelled'",
            (scope.guild_id,),
        ).fetchall()

    ids = [
        int(row["id"])
        for row in rows
        if scope.bracket
        in brackets_for_range(row["rank_min"], row["rank_max"])
    ]

    if not ids:
        return " AND 0"

    return f" AND {column} IN ({', '.join(map(str, ids))})"


def active_tournaments(
    guild_id: int,
    bracket: str,
) -> list[HubItem]:
    """
    Tournaments to list on a bracket's hub board.

    A digit bracket lists the active tournaments whose rank range
    reaches it. The public Scene hub lists only the open-rank ones
    (no rank limit); restricted tournaments belong to their digit
    hubs. The schedule block is separate and covers every tournament.

    Ongoing tournaments come first, then the ones still taking
    registrations, soonest deadline first. Each item links to the
    announcement post in that same bracket when there is one (a
    post in a private bracket is no use to the Scene audience).
    """

    with connect() as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM tournaments
            WHERE guild_id = ?
              AND status IN ('registration', 'ongoing')
            ORDER BY
                CASE status WHEN 'ongoing' THEN 0 ELSE 1 END,
                registration_deadline,
                id
            """,
            (guild_id,),
        ).fetchall()

        items: list[HubItem] = []

        for row in rows:
            if bracket not in brackets_for_range(
                row["rank_min"],
                row["rank_max"],
            ):
                continue

            post = connection.execute(
                """
                SELECT channel_id, message_id
                FROM tournament_posts
                WHERE tournament_id = ? AND bracket = ?
                """,
                (row["id"], bracket),
            ).fetchone()

            if row["team_size"] == 1:
                count = connection.execute(
                    """
                    SELECT COUNT(*)
                    FROM tournament_entries
                    WHERE tournament_id = ?
                    """,
                    (row["id"],),
                ).fetchone()[0]
            else:
                count = connection.execute(
                    """
                    SELECT COUNT(DISTINCT COALESCE(team_name, ''))
                    FROM tournament_entries
                    WHERE tournament_id = ?
                    """,
                    (row["id"],),
                ).fetchone()[0]

            items.append(
                HubItem(
                    row=row,
                    post_url=(
                        "https://discord.com/channels/"
                        f"{guild_id}/{post['channel_id']}/"
                        f"{post['message_id']}"
                        if post
                        else None
                    ),
                    lineup_count=int(count),
                )
            )

    return items


# --------------------------------------------------
# LINEUPS
# --------------------------------------------------

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_\-\[\] ]{1,15}$")


@dataclass(slots=True)
class ParsedLine:
    team_name: str | None
    names: list[str]


@dataclass(slots=True)
class LineupEntry:
    osu_id: int
    osu_username: str
    team_name: str | None


def normalize_name(name: str) -> str:
    """osu! treats underscores and spaces in usernames the same."""

    return " ".join(name.replace("_", " ").lower().split())


def parse_lineup_text(
    text: str,
    team_size: int,
) -> list[ParsedLine]:
    """
    Parse the text a manager typed into the lineup editor.

    1v1:   one username per line (commas also work).
    Teams: `Team name: player1, player2`, one team per line.
    """

    lines: list[ParsedLine] = []
    team_names_seen: set[str] = set()

    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()

        if not line:
            continue

        if team_size == 1:
            names = [part.strip() for part in line.split(",")]
            team_name = None

            for name in names:
                _check_username(name, number)
                lines.append(ParsedLine(None, [name]))

            continue

        if ":" not in line:
            raise TournamentInputError(
                f"Line {number} needs a team name, like "
                "`Team name: player1, player2`."
            )

        team_name, _, players = line.partition(":")
        team_name = " ".join(team_name.split())

        if not 1 <= len(team_name) <= 40:
            raise TournamentInputError(
                f"Line {number}: team names must be 1-40 characters."
            )

        if team_name.lower() in team_names_seen:
            raise TournamentInputError(
                f"Line {number}: the team **{team_name}** is "
                "listed twice. Put all its players on one line."
            )

        team_names_seen.add(team_name.lower())

        names = [
            part.strip() for part in players.split(",") if part.strip()
        ]

        maximum = team_size + MAX_SUBSTITUTES

        if not 1 <= len(names) <= maximum:
            raise TournamentInputError(
                f"Line {number}: team **{team_name}** needs between "
                f"1 and {maximum} players "
                f"({team_size} plus up to {MAX_SUBSTITUTES} "
                "substitutes)."
            )

        for name in names:
            _check_username(name, number)

        lines.append(ParsedLine(team_name, names))

    return lines


def _check_username(name: str, line_number: int) -> None:
    if not USERNAME_PATTERN.match(name):
        raise TournamentInputError(
            f"Line {line_number}: `{name or ' '}` is not a valid "
            "osu! username."
        )


def lineup_to_text(
    entries: Iterable[sqlite3.Row | LineupEntry],
    team_size: int,
) -> str:
    """Turn a stored lineup back into editor text."""

    entries = list(entries)

    if team_size == 1:
        return "\n".join(entry["osu_username"] for entry in entries)

    return "\n".join(
        f"{team}: {', '.join(names)}"
        for team, names in _group_teams(entries)
    )


ROMANIAN_FLAG = "🇷🇴"


def get_teammates(tournament_id: int) -> dict[str, list[str]]:
    """Team name -> the other players the sheet lists in that team."""

    with connect() as connection:
        rows = connection.execute(
            "SELECT team_name, name FROM tournament_teammates"
            " WHERE tournament_id = ? ORDER BY id",
            (tournament_id,),
        ).fetchall()

    teammates: dict[str, list[str]] = {}

    for row in rows:
        teammates.setdefault(row["team_name"], []).append(row["name"])

    return teammates


def save_teammates(
    tournament_id: int,
    teammates: dict[str, list[str]],
) -> None:
    """Replace the stored teammates (team name -> names)."""

    with connect() as connection:
        connection.execute(
            "DELETE FROM tournament_teammates WHERE tournament_id = ?",
            (tournament_id,),
        )
        connection.executemany(
            "INSERT OR IGNORE INTO tournament_teammates"
            " (tournament_id, team_name, name) VALUES (?, ?, ?)",
            [
                (tournament_id, team, name)
                for team, names in teammates.items()
                for name in names
            ],
        )
        connection.commit()


def team_members(
    entries: list[Any],
    teammates: dict[str, list[str]] | None = None,
) -> list[tuple[str, list[str]]]:
    """
    Teams with every member: the Romanian players of the lineup first,
    each marked with a flag, then the rest of the team as the sheet
    lists them. Keeps the order teams first appear.
    """

    teammates = teammates or {}
    teams: dict[str, list[str]] = {}
    seen: dict[str, set[str]] = {}

    for entry in entries:
        team = entry["team_name"] or "No team"
        teams.setdefault(team, []).append(
            f"{ROMANIAN_FLAG} {entry['osu_username']}"
        )
        seen.setdefault(team, set()).add(
            normalize_name(entry["osu_username"])
        )

    for team, members in teams.items():
        for name in teammates.get(team, []):
            if normalize_name(name) not in seen[team]:
                members.append(name)
                seen[team].add(normalize_name(name))

    return list(teams.items())


def _group_teams(
    entries: list[Any],
) -> list[tuple[str, list[str]]]:
    """Group entries by team, keeping the order they first appear."""

    teams: dict[str, list[str]] = {}

    for entry in entries:
        team = entry["team_name"] or "No team"
        teams.setdefault(team, []).append(entry["osu_username"])

    return list(teams.items())


async def resolve_players(
    names: Iterable[str],
    api_lookup: Callable[[str], Awaitable[dict[str, Any] | None]],
    *,
    concurrency: int = 4,
) -> tuple[dict[str, tuple[int, str]], list[str]]:
    """
    Turn usernames into (osu_id, canonical username).

    Linked accounts and the county database are checked first, so
    only unknown players cost an osu! API request.

    Returns (resolved, unresolved) where `resolved` is keyed by the
    normalized name.
    """

    wanted: dict[str, str] = {}

    for name in names:
        wanted.setdefault(normalize_name(name), name.strip())

    resolved: dict[str, tuple[int, str]] = {}

    if wanted:
        keys = list(wanted)
        placeholders = ",".join("?" for _ in keys)

        with connect() as connection:
            for table in ("osu_accounts", "osu_counties"):
                try:
                    rows = connection.execute(
                        f"""
                        SELECT osu_id, osu_username
                        FROM {table}
                        WHERE lower(replace(osu_username, '_', ' '))
                              IN ({placeholders})
                        """,
                        keys,
                    ).fetchall()
                except sqlite3.OperationalError:
                    # The table does not exist on a fresh database.
                    continue

                for row in rows:
                    key = normalize_name(row["osu_username"])
                    resolved.setdefault(
                        key,
                        (int(row["osu_id"]), row["osu_username"]),
                    )

    missing = [key for key in wanted if key not in resolved]
    semaphore = asyncio.Semaphore(concurrency)

    async def lookup(key: str) -> None:
        async with semaphore:
            user = await api_lookup(wanted[key])

        if user and user.get("id") and user.get("username"):
            resolved[key] = (int(user["id"]), str(user["username"]))

    await asyncio.gather(*(lookup(key) for key in missing))

    unresolved = [
        wanted[key] for key in wanted if key not in resolved
    ]

    return resolved, unresolved


def build_entries(
    parsed: list[ParsedLine],
    resolved: dict[str, tuple[int, str]],
) -> list[LineupEntry]:
    """Combine parsed lines and resolved players into entries."""

    entries: list[LineupEntry] = []
    seen: dict[int, str] = {}

    for line in parsed:
        for name in line.names:
            osu_id, username = resolved[normalize_name(name)]

            if osu_id in seen:
                raise TournamentInputError(
                    f"**{username}** appears more than once "
                    "in the lineup."
                )

            seen[osu_id] = username
            entries.append(LineupEntry(osu_id, username, line.team_name))

    return entries


def get_entries(tournament_id: int) -> list[sqlite3.Row]:
    with connect() as connection:
        return connection.execute(
            """
            SELECT *
            FROM tournament_entries
            WHERE tournament_id = ?
            ORDER BY sort_order, id
            """,
            (tournament_id,),
        ).fetchall()


def replace_lineup(
    tournament_id: int,
    entries: list[LineupEntry],
) -> None:
    """
    Make the stored lineup match `entries`.

    Players who stay keep their row, so results saved later
    (round reached, placement) are not lost when a lineup is edited.
    """

    with connect() as connection:
        existing = {
            row["osu_id"]
            for row in connection.execute(
                """
                SELECT osu_id
                FROM tournament_entries
                WHERE tournament_id = ?
                """,
                (tournament_id,),
            )
        }

        keep = {entry.osu_id for entry in entries}

        for osu_id in existing - keep:
            connection.execute(
                """
                DELETE FROM tournament_entries
                WHERE tournament_id = ? AND osu_id = ?
                """,
                (tournament_id, osu_id),
            )

        for order, entry in enumerate(entries):
            connection.execute(
                """
                INSERT INTO tournament_entries (
                    tournament_id,
                    osu_id,
                    osu_username,
                    team_name,
                    sort_order
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(tournament_id, osu_id) DO UPDATE SET
                    osu_username = excluded.osu_username,
                    team_name = excluded.team_name,
                    sort_order = excluded.sort_order
                """,
                (
                    tournament_id,
                    entry.osu_id,
                    entry.osu_username,
                    entry.team_name,
                    order,
                ),
            )

        connection.commit()


def lineup_display(
    entries: Iterable[Any],
    team_size: int,
    teammates: dict[str, list[str]] | None = None,
) -> tuple[int, list[str], int]:
    """
    Prepare a lineup for an embed.

    Returns (count, chunks, hidden): `count` is the number of
    players (1v1) or teams, `chunks` are blocks of text that each
    fit in one embed field, and `hidden` is how many lines did not
    fit.
    """

    entries = list(entries)

    if team_size == 1:
        lines = [
            f"{ROMANIAN_FLAG} {entry['osu_username']}" for entry in entries
        ]
    else:
        lines = [
            f"**{team}** — {', '.join(names)}"
            for team, names in team_members(entries, teammates)
        ]

    chunks: list[str] = []
    current: list[str] = []
    length = 0
    shown = 0

    for line in lines:
        added = len(line) + (1 if current else 0)

        if length + added > LINEUP_FIELD_LIMIT:
            chunks.append("\n".join(current))
            current, length = [], 0
            added = len(line)

            if len(chunks) >= LINEUP_MAX_FIELDS:
                break

        current.append(line)
        length += added
        shown += 1

    if current and len(chunks) < LINEUP_MAX_FIELDS:
        chunks.append("\n".join(current))

    return len(lines), chunks, len(lines) - shown


# --------------------------------------------------
# PARSING
# --------------------------------------------------

def _parse_rank_number(text: str) -> int:
    """Turn '10k', '10,000', '10 000' or '10.000' into 10000."""

    cleaned = text.strip().lower().replace(" ", "")

    multiplier = 1

    if cleaned.endswith("k"):
        multiplier = 1000
        cleaned = cleaned[:-1]

    # Treat dots and commas as thousands separators.
    cleaned = cleaned.replace(",", "").replace(".", "")

    if not cleaned.isdigit():
        raise TournamentInputError(
            f"`{text.strip()}` is not a valid rank number."
        )

    value = int(cleaned) * multiplier

    if value < 1:
        raise TournamentInputError("Ranks must be 1 or higher.")

    return value


def check_team_size(size: int) -> int:
    """A roster size (players in a team): any number from 1 up."""

    if size < 1:
        raise TournamentInputError("Team size must be at least 1.")

    return size


def parse_rank_range(text: str) -> tuple[int | None, int | None]:
    """
    Parse a global-rank range.

    Accepted: 'any', '1000-50000', '10k-50k', '10000+', '-5000'.
    Returns (rank_min, rank_max); None means no limit on that side.
    """

    cleaned = text.strip().lower()

    if cleaned in {"", "any", "open", "all", "none"}:
        return None, None

    if cleaned.endswith("+"):
        return _parse_rank_number(cleaned[:-1]), None

    if cleaned.startswith("-"):
        return None, _parse_rank_number(cleaned[1:])

    # Accept ASCII hyphen, en dash and em dash as the separator.
    parts = re.split(r"\s*[-–—]\s*", cleaned)

    if len(parts) != 2:
        raise TournamentInputError(
            "Rank range must look like `10000-50000`, `10000+` "
            "or `any`."
        )

    rank_min = _parse_rank_number(parts[0])
    rank_max = _parse_rank_number(parts[1])

    if rank_min > rank_max:
        raise TournamentInputError(
            "The first rank must be lower than the second one "
            "(rank 1 is the best, so `1000-50000` is correct)."
        )

    return rank_min, rank_max


def parse_format(text: str) -> tuple[str, int]:
    """
    Parse a tournament format such as '2v2' or '1v1 double elim'.

    Returns (format_text, team_size).
    """

    cleaned = " ".join(text.split())

    match = re.search(r"(\d+)\s*v\s*(\d+)", cleaned, re.IGNORECASE)

    if match is None:
        raise TournamentInputError(
            "Format must include the team size as `NvN`, "
            "for example `1v1` or `2v2 double elimination`."
        )

    team_size = int(match.group(1))

    if team_size < 1:
        raise TournamentInputError("Team size must be at least 1.")

    return cleaned, team_size


def parse_local_datetime(text: str) -> datetime:
    """
    Parse a date typed in Romania time and return it in UTC.
    """

    cleaned = " ".join(text.split())

    for date_format in DATE_FORMATS:
        try:
            naive = datetime.strptime(cleaned, date_format)
        except ValueError:
            continue

        local = naive.replace(tzinfo=LOCAL_TIMEZONE)

        return local.astimezone(timezone.utc)

    raise TournamentInputError(
        f"`{cleaned}` is not a valid date. Use {DATE_HELP}."
    )


def classify_links(
    text: str,
) -> tuple[str | None, str | None, str | None]:
    """
    Sort pasted links into (forum, sheet, signup).

    - osu! forum topics become the forum link
    - Google Sheets become the schedule sheet
    - anything else becomes the signup link
    """

    forum_url = None
    sheet_url = None
    signup_url = None

    for raw in text.split():
        url = raw.strip().strip("<>")

        if not url:
            continue

        if not re.match(r"^https?://\S+$", url, re.IGNORECASE):
            raise TournamentInputError(
                f"`{url}` is not a valid link. "
                "Links must start with http:// or https://."
            )

        lowered = url.lower()

        if "docs.google.com/spreadsheets" in lowered:
            slot = "sheet"
        elif "osu.ppy.sh/community/forums" in lowered:
            slot = "forum"
        else:
            slot = "signup"

        if slot == "sheet":
            if sheet_url is not None:
                raise TournamentInputError(
                    "I found two Google Sheets links. "
                    "Please paste only one."
                )
            sheet_url = url

        elif slot == "forum":
            if forum_url is not None:
                raise TournamentInputError(
                    "I found two osu! forum links. "
                    "Please paste only one."
                )
            forum_url = url

        else:
            if signup_url is not None:
                raise TournamentInputError(
                    "I found two links that are neither a forum "
                    "post nor a Google Sheet. Please paste only "
                    "one signup link."
                )
            signup_url = url

    return forum_url, sheet_url, signup_url


def format_rank_range(
    rank_min: int | None,
    rank_max: int | None,
) -> str:
    if rank_min is None and rank_max is None:
        return "Open rank"

    if rank_max is None:
        return f"#{rank_min:,}+"

    if rank_min is None:
        return f"Top {rank_max:,}"

    return f"#{rank_min:,} – #{rank_max:,}"


# --------------------------------------------------
# DISCORD LINK, PRIZE POOL
# --------------------------------------------------

_DISCORD_LINK = re.compile(
    r"https?://(?:www\.)?(?:discord\.gg|discord(?:app)?\.com/invite)/\S+",
    re.IGNORECASE,
)


def split_discord(text: str) -> tuple[str | None, str]:
    """(first Discord invite in `text`, the text without Discord invites)."""

    found = _DISCORD_LINK.search(text or "")

    if not found:
        return None, text or ""

    return (
        found.group(0).strip("<>"),
        _DISCORD_LINK.sub(" ", text),
    )


def set_details(
    tournament_id: int,
    *,
    prize_pool: str | None = None,
    discord_url: str | None = None,
    clear_prize: bool = False,
    clear_discord: bool = False,
) -> list[str]:
    """Set the prize pool / Discord link. Returns what changed."""

    sets, params, changes = [], [], []

    if prize_pool is not None or clear_prize:
        sets.append("prize_pool = ?")
        params.append(None if clear_prize else prize_pool.strip()[:300])
        changes.append("prize pool " + ("cleared" if clear_prize else "updated"))

    if discord_url is not None or clear_discord:
        sets.append("discord_url = ?")
        params.append(None if clear_discord else discord_url.strip())
        changes.append("Discord link " + ("cleared" if clear_discord else "updated"))

    if sets:
        with connect() as connection:
            connection.execute(
                f"UPDATE tournaments SET {', '.join(sets)} WHERE id = ?",
                (*params, tournament_id),
            )
            connection.commit()

    return changes


# --------------------------------------------------
# EDITING
# --------------------------------------------------

EDITABLE = {
    "name",
    "format",
    "team_size",
    "rank_min",
    "rank_max",
    "registration_deadline",
    "forum_url",
    "sheet_url",
    "signup_url",
    "discord_url",
}


def local_text(iso: str) -> str:
    """A stored UTC time as `DD.MM.YYYY HH:MM` Romania time."""

    return (
        datetime.fromisoformat(iso)
        .astimezone(LOCAL_TIMEZONE)
        .strftime(DATE_FORMATS[0])
    )


def update_tournament(tournament_id: int, fields: dict) -> None:
    """Change the given columns (only the editable ones)."""

    unknown = set(fields) - EDITABLE

    if unknown:
        raise ValueError(f"Not editable: {', '.join(sorted(unknown))}")

    if not fields:
        return

    with connect() as connection:
        connection.execute(
            "UPDATE tournaments SET "
            + ", ".join(f"{column} = ?" for column in fields)
            + " WHERE id = ?",
            (*fields.values(), tournament_id),
        )
        connection.commit()


def reset_reminders(tournament_id: int) -> None:
    """After a later deadline the 24h / 1h reminders are due again."""

    with connect() as connection:
        connection.execute(
            "UPDATE tournaments SET reminded_24h = 0, reminded_1h = 0 "
            "WHERE id = ?",
            (tournament_id,),
        )
        connection.commit()
