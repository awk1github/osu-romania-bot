"""
Tournament helpers: input parsing and database access.

This module deliberately does not import discord, so the parsing
rules can be tested on their own.
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from init_db import DATABASE_PATH, SCHEMA


LOCAL_TIMEZONE = ZoneInfo("Europe/Bucharest")

MAX_TEAM_SIZE = 8

DATE_FORMATS = (
    "%d.%m.%Y %H:%M",
    "%d/%m/%Y %H:%M",
    "%Y-%m-%d %H:%M",
)

DATE_HELP = "DD.MM.YYYY HH:MM (Romania time), e.g. 20.12.2026 20:00"


class TournamentInputError(ValueError):
    """Raised when a manager typed something we cannot use."""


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

    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    return closing(connection)


def ensure_tables() -> None:
    """Create the tournament tables if they do not exist yet."""

    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

    with connect() as connection:
        connection.executescript(SCHEMA)
        connection.commit()


def get_settings(guild_id: int) -> sqlite3.Row | None:
    with connect() as connection:
        return connection.execute(
            """
            SELECT guild_id, manager_role_id, announce_channel_id
            FROM tournament_settings
            WHERE guild_id = ?
            """,
            (guild_id,),
        ).fetchone()


def save_settings(
    guild_id: int,
    manager_role_id: int,
    announce_channel_id: int,
) -> None:
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO tournament_settings (
                guild_id,
                manager_role_id,
                announce_channel_id
            )
            VALUES (?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                manager_role_id = excluded.manager_role_id,
                announce_channel_id = excluded.announce_channel_id
            """,
            (guild_id, manager_role_id, announce_channel_id),
        )
        connection.commit()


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
                created_by
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            ),
        )
        connection.commit()

        return int(cursor.lastrowid)


def set_post_location(
    tournament_id: int,
    channel_id: int,
    message_id: int,
) -> None:
    with connect() as connection:
        connection.execute(
            """
            UPDATE tournaments
            SET channel_id = ?, message_id = ?
            WHERE id = ?
            """,
            (channel_id, message_id, tournament_id),
        )
        connection.commit()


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


def delete_tournament(tournament_id: int) -> None:
    """Remove a tournament and, through cascades, its data."""

    with connect() as connection:
        connection.execute(
            "DELETE FROM tournaments WHERE id = ?",
            (tournament_id,),
        )
        connection.commit()


def cancel_tournament(tournament_id: int) -> None:
    with connect() as connection:
        connection.execute(
            """
            UPDATE tournaments
            SET status = 'cancelled'
            WHERE id = ?
            """,
            (tournament_id,),
        )
        connection.commit()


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

    if not 1 <= team_size <= MAX_TEAM_SIZE:
        raise TournamentInputError(
            f"Team size must be between 1 and {MAX_TEAM_SIZE}."
        )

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
