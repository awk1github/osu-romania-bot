"""
The data behind /tournament-wiki: one page per tournament with its
details, winners, stages and the Romanian players.

Winner and runner-up are worked out from the final match (every match
is stored, not only Romanian ones) unless an administrator has filled
them in by hand. Nothing here imports discord.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone

from utils import tournaments as db
from utils.tournament_import import stage_rank

MAX_DESCRIPTION = 1500
MAX_LINKS = 8


@dataclass(slots=True)
class Participant:
    osu_id: int
    username: str
    team: str | None
    round_reached: str | None
    placement: int | None


@dataclass(slots=True)
class Wiki:
    tournament: sqlite3.Row
    description: str | None = None
    host: str | None = None
    links: list[tuple[str, str]] = field(default_factory=list)
    winner: str | None = None
    runner_up: str | None = None
    # True when winner/runner-up were typed in by an administrator.
    winner_manual: bool = False
    # Romanian players of the winning / runner-up team.
    winner_players: list[str] = field(default_factory=list)
    runner_up_players: list[str] = field(default_factory=list)
    stages: list[tuple[str, int]] = field(default_factory=list)
    participants: list[Participant] = field(default_factory=list)
    matches: int = 0
    maps: int = 0
    updated_by: int | None = None
    # The other divisions of the same event: (name, division, winner).
    siblings: list[tuple[str, str | None, str | None]] = field(
        default_factory=list
    )


# --------------------------------------------------
# FINDING
# --------------------------------------------------

def search(guild_id: int, text: str = "", limit: int = 25) -> list[sqlite3.Row]:
    """Tournaments (not cancelled) whose name or #id matches, newest first."""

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

    with db.connect() as connection:
        return connection.execute(
            """
            SELECT *
            FROM tournaments
            WHERE guild_id = ?
              AND status != 'cancelled'
              AND (
                    (? = 0 AND name LIKE ? ESCAPE '\\')
                 OR CAST(id AS TEXT) = ?
              )
            ORDER BY COALESCE(start_date, registration_deadline) DESC, id DESC
            LIMIT ?
            """,
            (guild_id, int(id_only), pattern, cleaned, limit),
        ).fetchall()


def get(guild_id: int, tournament_id: int) -> sqlite3.Row | None:
    with db.connect() as connection:
        return connection.execute(
            """
            SELECT * FROM tournaments
            WHERE id = ? AND guild_id = ? AND status != 'cancelled'
            """,
            (tournament_id, guild_id),
        ).fetchone()


# --------------------------------------------------
# READING
# --------------------------------------------------

def parse_links(raw: str | None) -> list[tuple[str, str]]:
    if not raw:
        return []

    try:
        data = json.loads(raw)
    except ValueError:
        return []

    links = []

    for item in data if isinstance(data, list) else []:
        if (
            isinstance(item, (list, tuple))
            and len(item) == 2
            and all(isinstance(part, str) for part in item)
        ):
            links.append((item[0], item[1]))

    return links


def _same(a: str | None, b: str | None) -> bool:
    return bool(a and b) and db.normalize_name(a) == db.normalize_name(b)


def final_result(
    connection: sqlite3.Connection,
    tournament_id: int,
) -> tuple[str | None, str | None]:
    """(winner, runner-up) names from the final match, if it was decided."""

    rows = connection.execute(
        """
        SELECT stage, team_a, team_b, points_a, points_b
        FROM tournament_matches
        WHERE tournament_id = ?
          AND kind = 'match'
          AND stage IN ('Grand Finals', 'Finals')
          AND points_a IS NOT NULL
          AND points_b IS NOT NULL
          AND points_a != points_b
        ORDER BY (stage = 'Grand Finals') DESC, played_at DESC
        """,
        (tournament_id,),
    ).fetchall()

    if not rows:
        return None, None

    row = rows[0]

    if row["points_a"] > row["points_b"]:
        return row["team_a"], row["team_b"]

    return row["team_b"], row["team_a"]


def build(row: sqlite3.Row) -> Wiki:
    """The wiki page of a tournament row."""

    tournament_id = row["id"]
    wiki = Wiki(tournament=row)

    with db.connect() as connection:
        info = connection.execute(
            "SELECT * FROM tournament_wiki WHERE tournament_id = ?",
            (tournament_id,),
        ).fetchone()

        auto_winner, auto_runner_up = final_result(
            connection,
            tournament_id,
        )

        entries = connection.execute(
            """
            SELECT osu_id, osu_username, team_name,
                   round_reached, placement
            FROM tournament_entries
            WHERE tournament_id = ?
            """,
            (tournament_id,),
        ).fetchall()

        wiki.stages = [
            (stage["stage"], stage["matches"])
            for stage in connection.execute(
                """
                SELECT stage, matches FROM tournament_stages
                WHERE tournament_id = ?
                """,
                (tournament_id,),
            ).fetchall()
        ]

        if row["series"]:
            for other in connection.execute(
                """
                SELECT id, name, division FROM tournaments
                WHERE guild_id = ? AND series = ? AND id != ?
                  AND status != 'cancelled'
                ORDER BY division, id
                """,
                (row["guild_id"], row["series"], tournament_id),
            ).fetchall():
                other_info = connection.execute(
                    "SELECT winner FROM tournament_wiki "
                    "WHERE tournament_id = ?",
                    (other["id"],),
                ).fetchone()

                wiki.siblings.append(
                    (
                        other["name"],
                        other["division"],
                        (other_info["winner"] if other_info else None)
                        or final_result(connection, other["id"])[0],
                    )
                )

        counts = connection.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM tournament_matches
                 WHERE tournament_id = ?) AS matches,
                (SELECT COUNT(*) FROM tournament_match_games g
                 JOIN tournament_matches m ON m.id = g.match_id
                 WHERE m.tournament_id = ?) AS maps
            """,
            (tournament_id, tournament_id),
        ).fetchone()

    wiki.matches, wiki.maps = counts["matches"], counts["maps"]
    wiki.stages.sort(key=lambda item: (stage_rank(item[0]), item[0]))

    if info:
        wiki.description = info["description"]
        wiki.host = info["host"]
        wiki.links = parse_links(info["links"])
        wiki.updated_by = info["updated_by"]

    manual_winner = info["winner"] if info else None
    manual_runner_up = info["runner_up"] if info else None

    wiki.winner = manual_winner or auto_winner
    wiki.runner_up = manual_runner_up or auto_runner_up
    wiki.winner_manual = bool(manual_winner or manual_runner_up)

    wiki.participants = sorted(
        (
            Participant(
                osu_id=entry["osu_id"],
                username=entry["osu_username"],
                team=entry["team_name"],
                round_reached=entry["round_reached"],
                placement=entry["placement"],
            )
            for entry in entries
        ),
        key=lambda p: (
            -(1000 if p.placement == 1 else 900 if p.placement == 2 else 0)
            - stage_rank(p.round_reached or ""),
            (p.team or "").lower(),
            p.username.lower(),
        ),
    )

    def roster(team: str | None, placement: int) -> list[str]:
        return [
            p.username
            for p in wiki.participants
            if (team and _same(p.team, team))
            or (not team and p.placement == placement)
        ]

    # A 1v1 winner is named by username: no separate player list.
    wiki.winner_players = [
        name for name in roster(wiki.winner, 1)
        if not _same(name, wiki.winner)
    ]
    wiki.runner_up_players = [
        name for name in roster(wiki.runner_up, 2)
        if not _same(name, wiki.runner_up)
    ]

    return wiki


def index(guild_id: int, limit: int = 25) -> list[tuple[sqlite3.Row, str | None]]:
    """Newest tournaments with their winner, for the wiki's front page."""

    rows = search(guild_id, "", limit)
    result = []

    with db.connect() as connection:
        for row in rows:
            info = connection.execute(
                "SELECT winner FROM tournament_wiki WHERE tournament_id = ?",
                (row["id"],),
            ).fetchone()

            winner = (info["winner"] if info else None) or final_result(
                connection,
                row["id"],
            )[0]
            result.append((row, winner))

    return result


# --------------------------------------------------
# EDITING
# --------------------------------------------------

CLEAR = "-"

LIMITS = {
    "name": (3, 100),
    "description": (1, MAX_DESCRIPTION),
    "host": (1, 100),
    "winner": (1, 100),
    "runner_up": (1, 100),
    "link_label": (1, 50),
    "remove_link": (1, 50),
}


def check_edit(
    *,
    teams: int | None = None,
    **texts: str | None,
) -> str | None:
    """A message describing the first invalid value, or None."""

    for field_name, value in texts.items():
        if value is None:
            continue

        low, high = LIMITS[field_name]
        length = len(value.strip())

        if not low <= length <= high:
            return (
                f"`{field_name}` must be {low}–{high} characters "
                f"(it has {length})."
            )

    if teams is not None and not 2 <= teams <= 1024:
        return "`teams` must be between 2 and 1024."

    return None


def _clean(value: str | None) -> str | None:
    """None = leave alone, '' = clear, otherwise the stripped text."""

    if value is None:
        return None

    value = value.strip()

    return "" if value in ("", CLEAR) else value


def edit(
    tournament_id: int,
    updated_by: int,
    *,
    description: str | None = None,
    host: str | None = None,
    winner: str | None = None,
    runner_up: str | None = None,
    add_link: tuple[str, str] | None = None,
    remove_link: str | None = None,
) -> list[str]:
    """
    Change a wiki page. Text fields: None leaves the value alone and
    '-' clears it. Returns what changed, for the confirmation message.
    """

    changes: list[str] = []
    values = {
        "description": _clean(description),
        "host": _clean(host),
        "winner": _clean(winner),
        "runner_up": _clean(runner_up),
    }

    with db.connect() as connection:
        connection.execute(
            "INSERT OR IGNORE INTO tournament_wiki (tournament_id) VALUES (?)",
            (tournament_id,),
        )

        row = connection.execute(
            "SELECT links FROM tournament_wiki WHERE tournament_id = ?",
            (tournament_id,),
        ).fetchone()

        for column, value in values.items():
            if value is None:
                continue

            connection.execute(
                f"UPDATE tournament_wiki SET {column} = ? "
                "WHERE tournament_id = ?",
                (value or None, tournament_id),
            )
            changes.append(
                f"{column.replace('_', ' ')} "
                + ("cleared" if not value else "updated")
            )

        links = parse_links(row["links"])
        changed_links = False

        if remove_link:
            kept = [
                (label, url)
                for label, url in links
                if not _same(label, remove_link)
            ]

            if len(kept) != len(links):
                links, changed_links = kept, True
                changes.append(f"link “{remove_link.strip()}” removed")

        if add_link:
            label, url = add_link[0].strip(), add_link[1].strip()
            links = [
                (old, target)
                for old, target in links
                if not _same(old, label)
            ]
            links.append((label, url))
            links = links[-MAX_LINKS:]
            changed_links = True
            changes.append(f"link “{label}” set")

        if changed_links:
            connection.execute(
                "UPDATE tournament_wiki SET links = ? WHERE tournament_id = ?",
                (json.dumps(links) if links else None, tournament_id),
            )

        connection.execute(
            """
            UPDATE tournament_wiki
            SET updated_by = ?, updated_at = ?
            WHERE tournament_id = ?
            """,
            (
                updated_by,
                datetime.now(timezone.utc).isoformat(),
                tournament_id,
            ),
        )
        connection.commit()

    return changes


def edit_facts(
    tournament_id: int,
    *,
    name: str | None = None,
    teams: int | None = None,
    bracket_type: str | None = None,
    group_stage: bool | None = None,
    swiss_stage: bool | None = None,
) -> list[str]:
    """Change the tournament's own details. Returns what changed."""

    changes: list[str] = []
    sets: list[str] = []
    params: list[object] = []

    if name is not None and name.strip():
        sets.append("name = ?")
        params.append(name.strip())
        changes.append("name updated")

    if teams is not None:
        sets.append("teams = ?")
        params.append(teams)
        changes.append(f"field size set to {teams}")

    if bracket_type is not None:
        sets.append("bracket_type = ?")
        params.append(bracket_type)
        changes.append("bracket type updated")

    if group_stage is not None:
        sets.append("group_stage = ?")
        params.append(int(group_stage))
        changes.append(
            "group stage " + ("on" if group_stage else "off")
        )

    if swiss_stage is not None:
        sets.append("swiss_stage = ?")
        params.append(int(swiss_stage))
        changes.append(
            "Swiss stage " + ("on" if swiss_stage else "off")
        )

    if sets:
        with db.connect() as connection:
            connection.execute(
                f"UPDATE tournaments SET {', '.join(sets)} WHERE id = ?",
                (*params, tournament_id),
            )
            connection.commit()

    return changes
