"""
Mini Cups run by the bot: registration, a random draw, a single-elimination
bracket of any size and the results.

A Mini Cup is a normal row of `tournaments` (series "Mini Cup"), so the
website, the calendar and the Circuit engine already know it. This module
adds what the bot needs to run one:

* the lineup is `tournament_entries`; a player's seed is `sort_order`;
* the bracket is `minicup_matches` (one row per match, round 1 = first);
* every result also fills `round_reached` and `placement` of the lineup,
  which is what the Circuit reads for the round points and the cup winner;
* the matches are mirrored into `tournament_schedule` for the calendar.

The bracket has as many rounds as the number of players needs. When the
number is not a power of two, the best seeds skip the first round (a bye).
"""

from __future__ import annotations

import math
import random
import sqlite3
from datetime import datetime, timezone
from typing import Any

from utils import tournaments as db

SERIES = "Mini Cup"


class MinicupError(Exception):
    """A problem the person running the cup can fix; the text is shown."""


# --------------------------------------------------
# PURE BRACKET MATHS
# --------------------------------------------------

def bracket_size(players: int) -> int:
    """The smallest power of two that holds `players` (at least 2)."""

    if players < 2:
        raise MinicupError("A Mini Cup needs at least 2 players.")

    return 1 << math.ceil(math.log2(players))


def round_count(players: int) -> int:
    return int(math.log2(bracket_size(players)))


def round_name(players_in_round: int) -> str:
    """The stage name of a round with that many players left in it."""

    return {
        2: "Finals",
        4: "Semifinals",
        8: "Quarterfinals",
    }.get(players_in_round, f"Round of {players_in_round}")


def seed_order(size: int) -> list[int]:
    """
    Seed numbers in bracket order for `size` places, so that the best
    seeds only meet in the last rounds: [1, 8, 4, 5, 2, 7, 3, 6] for 8.
    """

    order = [1]

    while len(order) < size:
        total = len(order) * 2 + 1
        order = [x for seed in order for x in (seed, total - seed)]

    return order


def first_round(players: list[int]) -> list[tuple[int | None, int | None]]:
    """
    Pairs of the first round for players listed best seed first. A
    missing opponent (None) is a bye for the player.
    """

    size = bracket_size(len(players))
    order = seed_order(size)
    pairs: list[tuple[int | None, int | None]] = []

    for index in range(0, size, 2):
        pair = []

        for seed in (order[index], order[index + 1]):
            pair.append(players[seed - 1] if seed <= len(players) else None)

        pairs.append((pair[0], pair[1]))

    return pairs


# --------------------------------------------------
# TOURNAMENT AND LINEUP
# --------------------------------------------------

def next_number(guild_id: int) -> int:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM tournaments"
            " WHERE guild_id = ? AND series = ?",
            (guild_id, SERIES),
        ).fetchone()

    return int(row["n"]) + 1


def create_cup(
    guild_id: int, name: str, start: datetime, created_by: int
) -> int:
    """A new Mini Cup with registration open until it starts."""

    tid = db.create_tournament(
        db.NewTournament(
            guild_id=guild_id,
            name=name,
            format="1v1",
            team_size=1,
            rank_min=None,
            rank_max=None,
            beginner_friendly=True,
            registration_deadline=start,
            start_date=start,
            forum_url=None,
            sheet_url=None,
            signup_url=None,
            created_by=created_by,
        )
    )

    with db.connect() as conn:
        conn.execute("UPDATE tournaments SET series = ? WHERE id = ?", (SERIES, tid))
        conn.commit()

    return tid


def get_cup(tid: int, guild_id: int) -> sqlite3.Row | None:
    with db.connect() as conn:
        return conn.execute(
            "SELECT * FROM tournaments WHERE id = ? AND guild_id = ? AND series = ?",
            (tid, guild_id, SERIES),
        ).fetchone()


def cups(guild_id: int, *, open_only: bool = False, limit: int = 25) -> list[sqlite3.Row]:
    """Mini Cups, newest first (only those not finished or cancelled if asked)."""

    query = "SELECT * FROM tournaments WHERE guild_id = ? AND series = ?"

    if open_only:
        query += " AND status IN ('registration', 'ongoing')"

    with db.connect() as conn:
        return conn.execute(
            query + " ORDER BY COALESCE(start_date, created_at) DESC LIMIT ?",
            (guild_id, SERIES, limit),
        ).fetchall()


def players(tid: int) -> list[sqlite3.Row]:
    """The lineup: by seed once drawn, otherwise by sign-up time."""

    with db.connect() as conn:
        return conn.execute(
            "SELECT * FROM tournament_entries WHERE tournament_id = ?"
            " ORDER BY CASE WHEN sort_order > 0 THEN 0 ELSE 1 END, sort_order, id",
            (tid,),
        ).fetchall()


def has_bracket(tid: int) -> bool:
    with db.connect() as conn:
        return (
            conn.execute(
                "SELECT 1 FROM minicup_matches WHERE tournament_id = ? LIMIT 1",
                (tid,),
            ).fetchone()
            is not None
        )


def register(tid: int, osu_id: int, username: str) -> bool:
    """Sign a player up. False when they already were."""

    with db.connect() as conn:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO tournament_entries"
            " (tournament_id, osu_id, osu_username) VALUES (?, ?, ?)",
            (tid, osu_id, username),
        )
        conn.commit()

        return cursor.rowcount > 0


def unregister(tid: int, osu_id: int) -> bool:
    with db.connect() as conn:
        cursor = conn.execute(
            "DELETE FROM tournament_entries WHERE tournament_id = ? AND osu_id = ?",
            (tid, osu_id),
        )
        conn.commit()

        return cursor.rowcount > 0


# --------------------------------------------------
# DISCORD MESSAGES
# --------------------------------------------------

def set_post(tid: int, kind: str, channel_id: int, message_id: int) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO minicup_posts (tournament_id, kind, channel_id, message_id)"
            " VALUES (?, ?, ?, ?) ON CONFLICT (tournament_id, kind)"
            " DO UPDATE SET channel_id = excluded.channel_id, message_id = excluded.message_id",
            (tid, kind, channel_id, message_id),
        )
        conn.commit()


def get_post(tid: int, kind: str) -> sqlite3.Row | None:
    with db.connect() as conn:
        return conn.execute(
            "SELECT * FROM minicup_posts WHERE tournament_id = ? AND kind = ?",
            (tid, kind),
        ).fetchone()


def delete_post(tid: int, kind: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM minicup_posts WHERE tournament_id = ? AND kind = ?", (tid, kind)
        )
        conn.commit()


# --------------------------------------------------
# DRAW
# --------------------------------------------------

def draw(tid: int, rng: random.Random | None = None) -> int:
    """
    Random seeds for everyone signed up, then the whole bracket. Byes
    move on at once. Returns the number of players.
    """

    rng = rng or random.SystemRandom()
    lineup = players(tid)

    if len(lineup) < 2:
        raise MinicupError("At least 2 players have to sign up before the draw.")

    if has_bracket(tid):
        raise MinicupError(
            "The bracket is already drawn. Use `redo` to draw again "
            "(only possible while no result is entered)."
        )

    return _draw(tid, lineup, rng)


def redraw(tid: int, rng: random.Random | None = None) -> int:
    """Draw again. Only while no match has been decided."""

    rng = rng or random.SystemRandom()

    with db.connect() as conn:
        decided = conn.execute(
            "SELECT 1 FROM minicup_matches WHERE tournament_id = ?"
            " AND winner IS NOT NULL AND (player_a IS NULL OR player_b IS NULL) = 0 LIMIT 1",
            (tid,),
        ).fetchone()

        if decided:
            raise MinicupError("A result is already entered, so the cup cannot be drawn again.")

        conn.execute("DELETE FROM minicup_matches WHERE tournament_id = ?", (tid,))
        conn.commit()

    lineup = players(tid)

    if len(lineup) < 2:
        raise MinicupError("At least 2 players have to sign up before the draw.")

    return _draw(tid, lineup, rng)


def _draw(tid: int, lineup: list[sqlite3.Row], rng: random.Random) -> int:
    order = list(lineup)
    rng.shuffle(order)
    ids = [row["osu_id"] for row in order]
    pairs = first_round(ids)
    rounds = round_count(len(ids))

    with db.connect() as conn:
        for seed, row in enumerate(order, start=1):
            conn.execute(
                "UPDATE tournament_entries SET sort_order = ?, round_reached = NULL,"
                " placement = NULL WHERE tournament_id = ? AND osu_id = ?",
                (seed, tid, row["osu_id"]),
            )

        for index, (a, b) in enumerate(pairs, start=1):
            conn.execute(
                "INSERT INTO minicup_matches (tournament_id, round, slot, player_a, player_b)"
                " VALUES (?, 1, ?, ?, ?)",
                (tid, index, a, b),
            )

        for r in range(2, rounds + 1):
            for slot in range(1, len(pairs) // 2 ** (r - 1) + 1):
                conn.execute(
                    "INSERT INTO minicup_matches (tournament_id, round, slot) VALUES (?, ?, ?)",
                    (tid, r, slot),
                )

        # Byes move on without a match.
        for index, (a, b) in enumerate(pairs, start=1):
            if (a is None) != (b is None):
                _decide(conn, tid, 1, index, a if a is not None else b, None, None, None)

        conn.execute(
            "UPDATE tournaments SET teams = ?, status = 'ongoing' WHERE id = ?",
            (len(ids), tid),
        )
        conn.commit()

    sync_results(tid)
    publish_schedule(tid)

    return len(ids)


# --------------------------------------------------
# MATCHES AND RESULTS
# --------------------------------------------------

def matches(tid: int) -> list[sqlite3.Row]:
    with db.connect() as conn:
        return conn.execute(
            "SELECT * FROM minicup_matches WHERE tournament_id = ? ORDER BY round, slot",
            (tid,),
        ).fetchall()


def total_rounds(tid: int) -> int:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT MAX(round) AS r FROM minicup_matches WHERE tournament_id = ?", (tid,)
        ).fetchone()

    return int(row["r"] or 0)


def stage_of(tid: int, round_number: int) -> str:
    """Stage name of a round: 'Finals', 'Semifinals', 'Round of 16'..."""

    return round_name(2 ** (total_rounds(tid) - round_number + 1))


def names(tid: int) -> dict[int, str]:
    return {row["osu_id"]: row["osu_username"] for row in players(tid)}


def open_matches(tid: int) -> list[sqlite3.Row]:
    """Matches with both players known and no result yet."""

    return [
        m for m in matches(tid)
        if m["player_a"] is not None and m["player_b"] is not None and m["winner"] is None
    ]


def _decide(
    conn: sqlite3.Connection,
    tid: int,
    round_number: int,
    slot: int,
    winner: int,
    score_a: int | None,
    score_b: int | None,
    mp_id: int | None,
) -> None:
    conn.execute(
        "UPDATE minicup_matches SET winner = ?, score_a = ?, score_b = ?,"
        " mp_id = COALESCE(?, mp_id) WHERE tournament_id = ? AND round = ? AND slot = ?",
        (winner, score_a, score_b, mp_id, tid, round_number, slot),
    )
    column = "player_a" if slot % 2 else "player_b"
    conn.execute(
        f"UPDATE minicup_matches SET {column} = ? WHERE tournament_id = ?"
        " AND round = ? AND slot = ?",
        (winner, tid, round_number + 1, (slot + 1) // 2),
    )


def record_result(
    tid: int,
    round_number: int,
    slot: int,
    winner: int,
    score_a: int | None = None,
    score_b: int | None = None,
    mp_id: int | None = None,
) -> sqlite3.Row:
    """
    Enter or correct the result of a match and move the winner on.
    A correction that changes the winner is refused once the next
    match of that bracket line has been decided.
    """

    with db.connect() as conn:
        match = conn.execute(
            "SELECT * FROM minicup_matches WHERE tournament_id = ? AND round = ? AND slot = ?",
            (tid, round_number, slot),
        ).fetchone()

        if match is None:
            raise MinicupError("That match does not exist.")

        if match["player_a"] is None or match["player_b"] is None:
            raise MinicupError("This match does not have both players yet.")

        if winner not in (match["player_a"], match["player_b"]):
            raise MinicupError("The winner has to be one of the two players of the match.")

        old = match["winner"]

        if old is not None and old != winner:
            later = conn.execute(
                "SELECT winner FROM minicup_matches WHERE tournament_id = ? AND round = ? AND slot = ?",
                (tid, round_number + 1, (slot + 1) // 2),
            ).fetchone()

            if later is not None and later["winner"] is not None:
                raise MinicupError(
                    "The next match of this line already has a result, "
                    "so the winner of this one cannot be changed."
                )

        _decide(conn, tid, round_number, slot, winner, score_a, score_b, mp_id)
        conn.commit()

    sync_results(tid)
    publish_schedule(tid)

    with db.connect() as conn:
        return conn.execute(
            "SELECT * FROM minicup_matches WHERE tournament_id = ? AND round = ? AND slot = ?",
            (tid, round_number, slot),
        ).fetchone()


def champion(tid: int) -> int | None:
    rounds = total_rounds(tid)

    if not rounds:
        return None

    with db.connect() as conn:
        row = conn.execute(
            "SELECT winner FROM minicup_matches WHERE tournament_id = ? AND round = ? AND slot = 1",
            (tid, rounds),
        ).fetchone()

    return row["winner"] if row else None


def sync_results(tid: int) -> None:
    """
    Write what the Circuit reads: the furthest round of every player
    and, once the final is decided, the first two places and the end of
    the tournament.
    """

    rounds = total_rounds(tid)

    if not rounds:
        return

    reached: dict[int, int] = {}

    for m in matches(tid):
        for osu_id in (m["player_a"], m["player_b"]):
            if osu_id is not None:
                reached[osu_id] = max(reached.get(osu_id, 0), m["round"])

    final = next((m for m in matches(tid) if m["round"] == rounds), None)
    placement: dict[int, int] = {}

    if final is not None and final["winner"] is not None:
        placement[final["winner"]] = 1
        loser = final["player_b"] if final["winner"] == final["player_a"] else final["player_a"]
        placement[loser] = 2

    with db.connect() as conn:
        for osu_id, r in reached.items():
            conn.execute(
                "UPDATE tournament_entries SET round_reached = ?, placement = ?"
                " WHERE tournament_id = ? AND osu_id = ?",
                (round_name(2 ** (rounds - r + 1)), placement.get(osu_id), tid, osu_id),
            )

        if placement:
            conn.execute(
                "UPDATE tournaments SET status = 'finished' WHERE id = ? AND status = 'ongoing'",
                (tid,),
            )

        conn.commit()


# --------------------------------------------------
# SCHEDULE (the website's calendar)
# --------------------------------------------------

def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def set_round_time(tid: int, round_number: int, when: datetime) -> int:
    """Set the start time of every match of a round. Returns how many."""

    with db.connect() as conn:
        cursor = conn.execute(
            "UPDATE minicup_matches SET when_utc = ? WHERE tournament_id = ? AND round = ?",
            (_iso(when), tid, round_number),
        )
        conn.commit()
        changed = cursor.rowcount

    publish_schedule(tid)

    return changed


def publish_schedule(tid: int) -> None:
    """Mirror the bracket into `tournament_schedule` (matches with a bye are left out)."""

    with db.connect() as conn:
        cup = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tid,)).fetchone()

    if cup is None:
        return

    who = names(tid)
    rounds = total_rounds(tid)

    with db.connect() as conn:
        conn.execute("DELETE FROM tournament_schedule WHERE tournament_id = ?", (tid,))

        for m in matches(tid):
            if m["round"] == 1 and (m["player_a"] is None or m["player_b"] is None):
                continue

            when = m["when_utc"] or cup["start_date"]

            conn.execute(
                """
                INSERT INTO tournament_schedule (
                    tournament_id, match_key, stage, when_utc, has_time,
                    team1, team2, romanian, played, mp_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    tid,
                    f"R{m['round']}-{m['slot']}",
                    round_name(2 ** (rounds - m["round"] + 1)),
                    when,
                    int(m["when_utc"] is not None),
                    who.get(m["player_a"], "TBD"),
                    who.get(m["player_b"], "TBD"),
                    int(m["winner"] is not None),
                    m["mp_id"],
                ),
            )

        conn.commit()


# --------------------------------------------------
# PICTURES
# --------------------------------------------------

def _when_text(value: str | None) -> str:
    """'10 Jan 2030 · 18:00' in Romania time."""

    if not value:
        return "Date to be announced"

    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return "Date to be announced"

    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)

    return moment.astimezone(db.LOCAL_TIMEZONE).strftime("%d %b %Y  ·  %H:%M")


def picture_data(tid: int):
    """What the pictures need: (CupData, matches, names, seeds)."""

    from utils import minicup_image as image

    with db.connect() as conn:
        cup = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tid,)).fetchone()

    lineup = players(tid)
    rounds = total_rounds(tid)
    data = image.CupData(
        name=cup["name"],
        when_text=_when_text(cup["start_date"]),
        status=cup["status"],
        players=len(lineup),
        rounds=rounds,
        champion=champion(tid),
    )
    rows = [
        image.MatchData(
            round=m["round"], slot=m["slot"], a=m["player_a"], b=m["player_b"],
            winner=m["winner"], score_a=m["score_a"], score_b=m["score_b"],
        )
        for m in matches(tid)
    ]
    seeds = {r["osu_id"]: r["sort_order"] for r in lineup if r["sort_order"]}

    return data, rows, {r["osu_id"]: r["osu_username"] for r in lineup}, seeds


def podium(tid: int) -> tuple[int | None, int | None, list[int]]:
    """(winner, runner-up, semifinal losers) once the final is decided."""

    rounds = total_rounds(tid)
    ms = matches(tid)
    final = next((m for m in ms if m["round"] == rounds), None)

    if final is None or final["winner"] is None:
        return None, None, []

    second = final["player_b"] if final["winner"] == final["player_a"] else final["player_a"]
    thirds: list[int] = []

    if rounds >= 2:
        for m in ms:
            if m["round"] == rounds - 1 and m["winner"] is not None:
                loser = m["player_b"] if m["winner"] == m["player_a"] else m["player_a"]

                if loser is not None:
                    thirds.append(loser)

    return final["winner"], second, thirds


def banner_png(tid: int) -> bytes:
    from utils import minicup_image as image

    data, _, _, _ = picture_data(tid)

    return image.render_banner(data)


def bracket_png(tid: int) -> bytes:
    from utils import minicup_image as image

    data, rows, who, seeds = picture_data(tid)

    return image.render_bracket(data, rows, who, seeds)


# --------------------------------------------------
# TEXT
# --------------------------------------------------

def match_label(m: sqlite3.Row, who: dict[int, str], rounds: int) -> str:
    """One line for a match, e.g. 'Quarterfinals #2: awk vs peppy'."""

    stage = round_name(2 ** (rounds - m["round"] + 1))
    a = who.get(m["player_a"], "TBD")
    b = who.get(m["player_b"], "TBD")

    return f"{stage} #{m['slot']}: {a} vs {b}"


def bracket_lines(tid: int) -> list[str]:
    """The bracket as text lines, round by round (byes shown once)."""

    who = names(tid)
    rounds = total_rounds(tid)
    lines: list[str] = []
    current = 0

    for m in matches(tid):
        if m["round"] != current:
            current = m["round"]
            lines.append(f"**{round_name(2 ** (rounds - current + 1))}**")

        a = who.get(m["player_a"], "TBD")
        b = who.get(m["player_b"], "TBD")

        if m["round"] == 1 and (m["player_a"] is None or m["player_b"] is None):
            lines.append(f"`#{m['slot']}` {a if m['player_a'] is not None else b} (bye)")
            continue

        if m["winner"] is not None:
            score = (
                f" {m['score_a']}-{m['score_b']}"
                if m["score_a"] is not None and m["score_b"] is not None
                else ""
            )
            won_a = m["winner"] == m["player_a"]
            lines.append(
                f"`#{m['slot']}` {'**' + a + '**' if won_a else a} vs "
                f"{'**' + b + '**' if not won_a else b}{score}"
            )
        else:
            lines.append(f"`#{m['slot']}` {a} vs {b}")

    return lines
