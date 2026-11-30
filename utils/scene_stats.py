"""
Numbers and pages for the hub's stats center.

`overview` and `team_page` read the tournament database; the embed
builders only format. Everything here is guild-scoped where the data
is, and says how much it is based on, because older tournaments may
have no match data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

import discord

from utils import tournament_skill as skill
from utils import tournaments as db

MONTHS_SHOWN = 6


# --------------------------------------------------
# OVERVIEW
# --------------------------------------------------

@dataclass(slots=True)
class Overview:
    tournaments: int = 0
    active: int = 0
    finished: int = 0
    matches: int = 0
    maps: int = 0
    scores: int = 0
    players: int = 0
    # (YYYY-MM, tournaments, matches), oldest first, last N months.
    months: list[tuple[str, int, int]] = field(default_factory=list)
    top_map: tuple[int, int] | None = None  # beatmap id, times played
    top_player: tuple[str, int] | None = None  # name, rating
    rated: int = 0


def recent_months(now: datetime, count: int = MONTHS_SHOWN) -> list[str]:
    year, month = now.year, now.month
    months = []

    for _ in range(count):
        months.append(f"{year:04d}-{month:02d}")
        month -= 1

        if month == 0:
            month, year = 12, year - 1

    return months[::-1]


def overview(guild_id: int, now: datetime | None = None) -> Overview:
    now = now or datetime.now(timezone.utc)
    data = Overview()
    wanted = recent_months(now)
    per_month = {m: [0, 0] for m in wanted}

    with db.connect() as conn:
        for row in conn.execute(
            "SELECT status, COALESCE(start_date, registration_deadline) AS d"
            " FROM tournaments WHERE guild_id = ? AND status != 'cancelled'",
            (guild_id,),
        ):
            data.tournaments += 1
            data.active += row["status"] in db.ACTIVE_STATUSES
            data.finished += row["status"] == "finished"
            month = (row["d"] or "")[:7]

            if month in per_month:
                per_month[month][0] += 1

        ids = "SELECT id FROM tournaments WHERE guild_id = ?"

        data.matches = conn.execute(
            f"SELECT COUNT(*) FROM tournament_matches WHERE kind = 'match'"
            f" AND tournament_id IN ({ids})",
            (guild_id,),
        ).fetchone()[0]

        for row in conn.execute(
            f"SELECT substr(played_at, 1, 7) AS m, COUNT(*) AS n"
            f" FROM tournament_matches WHERE kind = 'match'"
            f" AND tournament_id IN ({ids}) GROUP BY m",
            (guild_id,),
        ):
            if row["m"] in per_month:
                per_month[row["m"]][1] = row["n"]

        data.maps = conn.execute(
            f"SELECT COUNT(*) FROM tournament_match_games g"
            f" JOIN tournament_matches m ON m.id = g.match_id"
            f" WHERE m.tournament_id IN ({ids})",
            (guild_id,),
        ).fetchone()[0]

        data.scores = conn.execute(
            f"SELECT COUNT(*) FROM tournament_match_scores s"
            f" JOIN tournament_matches m ON m.id = s.match_id"
            f" WHERE m.tournament_id IN ({ids})",
            (guild_id,),
        ).fetchone()[0]

        top = conn.execute(
            f"SELECT s.beatmap_id AS b, COUNT(DISTINCT s.match_id || '-' ||"
            f" s.game_id) AS n FROM tournament_match_scores s"
            f" JOIN tournament_matches m ON m.id = s.match_id"
            f" WHERE m.tournament_id IN ({ids})"
            f" GROUP BY s.beatmap_id ORDER BY n DESC, b LIMIT 1",
            (guild_id,),
        ).fetchone()

        if top and top["n"] > 1:
            data.top_map = (top["b"], top["n"])

    names = skill.romanian_names()

    with db.connect() as conn:
        data.players = len(
            {
                row[0]
                for row in conn.execute(
                    "SELECT DISTINCT osu_id FROM tournament_match_scores"
                )
            }
            & set(names)
        )

    data.months = [(m, *per_month[m]) for m in wanted]
    board = skill.leaderboard()
    data.rated = len(board)

    if board:
        data.top_player = (board[0][1], board[0][2].rating)

    return data


FACTS = (
    lambda o: f"The bot has tracked **{o.maps:,}** maps in tournament matches."
    if o.maps
    else None,
    lambda o: (
        f"**{o.scores:,}** individual scores feed the skill ratings."
        if o.scores
        else None
    ),
    lambda o: (
        f"The most played map is [#{o.top_map[0]}]"
        f"(https://osu.ppy.sh/b/{o.top_map[0]}), played {o.top_map[1]} times."
        if o.top_map
        else None
    ),
    lambda o: (
        f"**{o.players}** Romanian players have played in tracked matches."
        if o.players
        else None
    ),
    lambda o: (
        f"**{o.top_player[0]}** leads the skill leaderboard "
        f"with {o.top_player[1]}."
        if o.top_player
        else None
    ),
)


def fun_fact(data: Overview, today: datetime | None = None) -> str | None:
    """One fact, changing daily, from those the data supports."""

    today = today or datetime.now(timezone.utc)
    facts = [f for f in (make(data) for make in FACTS) if f]

    if not facts:
        return None

    return facts[today.toordinal() % len(facts)]


def bar(value: int, top: int, width: int = 10) -> str:
    if top <= 0:
        return ""

    filled = round(width * value / top)

    return "█" * filled + "░" * (width - filled)


def overview_embed(data: Overview) -> discord.Embed:
    embed = discord.Embed(
        title="📊 Romanian scene overview",
        description=(
            f"**{data.tournaments}** tournaments tracked "
            f"({data.active} active, {data.finished} finished)"
        ),
        color=discord.Color.gold(),
    )
    embed.add_field(name="Matches", value=f"{data.matches:,}", inline=True)
    embed.add_field(name="Maps played", value=f"{data.maps:,}", inline=True)
    embed.add_field(name="Scores", value=f"{data.scores:,}", inline=True)
    embed.add_field(name="Players", value=str(data.players), inline=True)
    embed.add_field(
        name="Rated players", value=str(data.rated), inline=True
    )

    if data.top_map:
        embed.add_field(
            name="Most played map",
            value=(
                f"[#{data.top_map[0]}]"
                f"(https://osu.ppy.sh/b/{data.top_map[0]}) · "
                f"{data.top_map[1]}×"
            ),
            inline=True,
        )

    top = max([m[1] + m[2] for m in data.months] + [0])

    if top:
        lines = [
            f"`{month}` {bar(t + m, top)} {t} tournaments · {m} matches"
            for month, t, m in data.months
        ]
        embed.add_field(
            name=f"Last {len(data.months)} months",
            value="\n".join(lines),
            inline=False,
        )

    embed.set_footer(
        text="Based on the tournaments imported into the bot"
    )

    return embed


# --------------------------------------------------
# TEAMS OF ONE TOURNAMENT
# --------------------------------------------------

@dataclass(slots=True)
class TeamLine:
    name: str
    wins: int = 0
    losses: int = 0
    maps_won: int = 0
    maps_lost: int = 0
    # Mean skill rating of the members that have one.
    strength: int | None = None
    members: list[str] = field(default_factory=list)

    @property
    def played(self) -> int:
        return self.wins + self.losses


def team_lines(tournament_id: int) -> tuple[list[TeamLine], int]:
    """Teams of a tournament and the number of matches they come from."""

    everyone = skill.ratings()
    teams: dict[str, TeamLine] = {}

    with db.connect() as conn:
        entries = conn.execute(
            "SELECT osu_id, osu_username, team_name FROM tournament_entries"
            " WHERE tournament_id = ? ORDER BY sort_order, id",
            (tournament_id,),
        ).fetchall()

        matches = conn.execute(
            "SELECT team_a, team_b, points_a, points_b FROM tournament_matches"
            " WHERE tournament_id = ? AND kind = 'match'"
            " AND points_a IS NOT NULL AND points_b IS NOT NULL",
            (tournament_id,),
        ).fetchall()

    ratings_of: dict[str, list[int]] = {}

    for entry in entries:
        name = entry["team_name"] or entry["osu_username"]
        line = teams.setdefault(name, TeamLine(name))
        line.members.append(entry["osu_username"])
        rating = everyone.get(entry["osu_id"])

        if rating:
            ratings_of.setdefault(name, []).append(rating.rating)

    for name, values in ratings_of.items():
        teams[name].strength = round(sum(values) / len(values))

    counted = 0

    for match in matches:
        a, b = match["team_a"], match["team_b"]

        if not a or not b or match["points_a"] == match["points_b"]:
            continue

        counted += 1

        for name, mine, theirs in (
            (a, match["points_a"], match["points_b"]),
            (b, match["points_b"], match["points_a"]),
        ):
            line = teams.setdefault(name, TeamLine(name))
            line.maps_won += mine
            line.maps_lost += theirs

            if mine > theirs:
                line.wins += 1
            else:
                line.losses += 1

    return list(teams.values()), counted


def team_embed(row, lines: list[TeamLine], counted: int) -> discord.Embed | None:
    """Standings for a running tournament, strength for an upcoming one."""

    if not lines:
        return None

    solo = row["team_size"] == 1
    noun = "Players" if solo else "Teams"
    embed = discord.Embed(
        title=f"👥 {noun}: {row['name']}"[:256],
        color=discord.Color.blurple(),
    )

    if counted:
        ranked = sorted(
            (l for l in lines if l.played),
            key=lambda l: (
                -l.wins,
                -(l.maps_won - l.maps_lost),
                l.name.lower(),
            ),
        )[:15]
        embed.add_field(
            name="Standings so far",
            value="\n".join(
                f"`{i}.` **{l.name}** {l.wins}-{l.losses} "
                f"(maps {l.maps_won}-{l.maps_lost})"
                for i, l in enumerate(ranked, start=1)
            )[:1000],
            inline=False,
        )
        embed.set_footer(text=f"From {counted} imported matches")

    rated = sorted(
        (l for l in lines if l.strength is not None),
        key=lambda l: -l.strength,
    )

    if rated:
        top = rated[:10]
        embed.add_field(
            name=f"Strength preview (skill rating average)",
            value="\n".join(
                f"`{i}.` **{l.name}** {l.strength}"
                + (
                    f" · {', '.join(l.members[:4])}"
                    if not solo
                    else ""
                )
                for i, l in enumerate(top, start=1)
            )[:1000],
            inline=False,
        )

        if not counted:
            embed.set_footer(
                text="Estimate from players with rated scores; "
                "not a prediction."
            )

    if not embed.fields:
        return None

    return embed
