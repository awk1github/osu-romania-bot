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


# --------------------------------------------------
# PLAYERS
# --------------------------------------------------

MIN_MATCHES_FOR_RATE = 5
RECENT_DAYS = 90


@dataclass(slots=True)
class PlayerStat:
    osu_id: int
    name: str
    tournaments: set[int] = field(default_factory=set)
    matches_won: int = 0
    matches_lost: int = 0
    maps_played: int = 0
    maps_won: int = 0
    best_score: int = 0
    best_beatmap: int | None = None
    streak: int = 0  # longest run of won matches

    @property
    def matches(self) -> int:
        return self.matches_won + self.matches_lost

    @property
    def win_rate(self) -> float:
        return self.matches_won / self.matches if self.matches else 0.0


def cutoff_text(days: int | None, now: datetime | None = None) -> str | None:
    if days is None:
        return None

    from datetime import timedelta

    return ((now or datetime.now(timezone.utc)) - timedelta(days=days)).isoformat()


def player_stats(
    guild_id: int,
    days: int | None = None,
    now: datetime | None = None,
) -> dict[int, PlayerStat]:
    """Match and map numbers of every Romanian player, optionally recent."""

    names = skill.romanian_names()
    since = cutoff_text(days, now)
    stats: dict[int, PlayerStat] = {}
    results: dict[int, list[bool]] = {}

    def get(osu_id: int) -> PlayerStat | None:
        if osu_id not in names:
            return None

        return stats.setdefault(osu_id, PlayerStat(osu_id, names[osu_id]))

    where = (
        " AND m.played_at >= ?" if since else ""
    )
    extra = (since,) if since else ()
    guild = (
        "m.tournament_id IN (SELECT id FROM tournaments WHERE guild_id = ?)"
    )

    with db.connect() as conn:
        matches = conn.execute(
            f"""
            SELECT p.osu_id, m.tournament_id, p.side, m.points_a, m.points_b
            FROM tournament_match_players p
            JOIN tournament_matches m ON m.id = p.match_id
            WHERE {guild}{where} AND p.played = 1 AND m.kind = 'match'
            ORDER BY m.played_at, m.id
            """,
            (guild_id, *extra),
        ).fetchall()

        for row in matches:
            stat = get(row["osu_id"])

            if stat is None:
                continue

            stat.tournaments.add(row["tournament_id"])
            a, b = row["points_a"], row["points_b"]

            if row["side"] not in ("a", "b") or a is None or b is None or a == b:
                continue

            won = (a > b) == (row["side"] == "a")
            stat.matches_won += won
            stat.matches_lost += not won
            results.setdefault(row["osu_id"], []).append(won)

        maps = conn.execute(
            f"""
            SELECT s.osu_id, COUNT(*) AS played,
                   SUM(CASE WHEN g.winner = p.side THEN 1 ELSE 0 END) AS won
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            JOIN tournament_match_games g
                ON g.match_id = s.match_id AND g.game_id = s.game_id
            LEFT JOIN tournament_match_players p
                ON p.match_id = s.match_id AND p.osu_id = s.osu_id
            WHERE {guild}{where} AND m.kind = 'match'
            GROUP BY s.osu_id
            """,
            (guild_id, *extra),
        ).fetchall()

        for row in maps:
            stat = get(row["osu_id"])

            if stat:
                stat.maps_played = row["played"]
                stat.maps_won = row["won"] or 0

        best = conn.execute(
            f"""
            SELECT s.osu_id, s.score, s.beatmap_id
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            WHERE {guild}{where} AND s.passed = 1
            ORDER BY s.score DESC
            """,
            (guild_id, *extra),
        ).fetchall()

        for row in best:
            stat = get(row["osu_id"])

            if stat and row["score"] > stat.best_score:
                stat.best_score = row["score"]
                stat.best_beatmap = row["beatmap_id"]

    for osu_id, outcomes in results.items():
        run = longest = 0

        for won in outcomes:
            run = run + 1 if won else 0
            longest = max(longest, run)

        stats[osu_id].streak = longest

    return stats


def top(
    stats: dict[int, PlayerStat],
    key,
    count: int = 5,
    keep=lambda s: True,
) -> list[PlayerStat]:
    chosen = [s for s in stats.values() if keep(s)]
    chosen.sort(key=lambda s: (-key(s), s.name.lower()))

    return [s for s in chosen if key(s) > 0][:count]


def board(
    title: str,
    players: list[PlayerStat],
    text,
) -> tuple[str, str]:
    medals = ["🥇", "🥈", "🥉"]

    if not players:
        return title, "*Not enough data yet.*"

    return title, "\n".join(
        f"{medals[i] if i < 3 else f'`{i + 1}.`'} **{p.name}** — {text(p)}"
        for i, p in enumerate(players)
    )


def players_embeds(
    everyone: dict[int, PlayerStat],
    recent: dict[int, PlayerStat],
) -> list[discord.Embed]:
    """Leaderboards of activity and wins, all time and recent."""

    embeds = []

    for label, stats, color in (
        ("all time", everyone, discord.Color.gold()),
        (f"last {RECENT_DAYS} days", recent, discord.Color.orange()),
    ):
        embed = discord.Embed(
            title=f"🔥 Players of the moment: {label}", color=color
        )
        sections = [
            board(
                "🎮 Most active",
                top(stats, lambda s: s.matches),
                lambda p: f"{p.matches} matches in {len(p.tournaments)} tournaments",
            ),
            board(
                f"📈 Best win rate (min {MIN_MATCHES_FOR_RATE} matches)",
                top(
                    stats,
                    lambda s: s.win_rate,
                    keep=lambda s: s.matches >= MIN_MATCHES_FOR_RATE,
                ),
                lambda p: (
                    f"{p.win_rate:.0%} ({p.matches_won}-{p.matches_lost})"
                ),
            ),
            board(
                "🗺️ Most maps won",
                top(stats, lambda s: s.maps_won),
                lambda p: f"{p.maps_won} of {p.maps_played} maps",
            ),
            board(
                "⚡ Longest win streak",
                top(stats, lambda s: s.streak),
                lambda p: f"{p.streak} matches in a row",
            ),
            board(
                "💥 Highest score",
                top(stats, lambda s: s.best_score),
                lambda p: (
                    f"{p.best_score:,} on "
                    f"[#{p.best_beatmap}](https://osu.ppy.sh/b/{p.best_beatmap})"
                ),
            ),
        ]

        for name, value in sections:
            embed.add_field(name=name, value=value[:1000] + "\n​", inline=False)

        embeds.append(embed)

    return embeds


# --------------------------------------------------
# RECORDS
# --------------------------------------------------

@dataclass(slots=True)
class MatchRecord:
    tournament: str
    stage: str | None
    team_a: str
    team_b: str
    points_a: int
    points_b: int
    gap: int = 0  # rating gap, for upsets


def match_text(record: MatchRecord) -> str:
    stage = f" · {record.stage}" if record.stage else ""

    return (
        f"**{record.team_a}** {record.points_a}-{record.points_b} "
        f"**{record.team_b}**\n*{record.tournament}{stage}*"
    )


def decided_matches(guild_id: int) -> list[tuple[int, MatchRecord]]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT m.id, m.stage, m.team_a, m.team_b, m.points_a, m.points_b,
                   t.name AS tournament
            FROM tournament_matches m
            JOIN tournaments t ON t.id = m.tournament_id
            WHERE t.guild_id = ? AND m.kind = 'match'
              AND m.points_a IS NOT NULL AND m.points_b IS NOT NULL
              AND m.points_a != m.points_b
              AND m.team_a IS NOT NULL AND m.team_b IS NOT NULL
            """,
            (guild_id,),
        ).fetchall()

    return [
        (
            row["id"],
            MatchRecord(
                row["tournament"],
                row["stage"],
                row["team_a"],
                row["team_b"],
                row["points_a"],
                row["points_b"],
            ),
        )
        for row in rows
    ]


def biggest_upset(guild_id: int) -> MatchRecord | None:
    """The win with the largest rating gap in favour of the loser."""

    matches = decided_matches(guild_id)

    if not matches:
        return None

    everyone = skill.ratings()
    ids = {match_id for match_id, _ in matches}
    sides: dict[int, dict[str, list[int]]] = {}

    with db.connect() as conn:
        for row in conn.execute(
            "SELECT match_id, osu_id, side FROM tournament_match_players"
            " WHERE played = 1 AND side IN ('a', 'b')"
        ):
            if row["match_id"] not in ids:
                continue

            rating = everyone.get(row["osu_id"])

            if rating:
                sides.setdefault(row["match_id"], {"a": [], "b": []})[
                    row["side"]
                ].append(rating.rating)

    best: MatchRecord | None = None

    for match_id, record in matches:
        pair = sides.get(match_id)

        if not pair or not pair["a"] or not pair["b"]:
            continue

        strength_a = sum(pair["a"]) / len(pair["a"])
        strength_b = sum(pair["b"]) / len(pair["b"])
        a_won = record.points_a > record.points_b
        gap = round((strength_b - strength_a) if a_won else (strength_a - strength_b))

        if gap > 0 and (best is None or gap > best.gap):
            record.gap = gap
            best = record

    return best


def records(guild_id: int) -> dict[str, object]:
    matches = [record for _, record in decided_matches(guild_id)]
    stats = player_stats(guild_id)

    close = [r for r in matches if abs(r.points_a - r.points_b) == 1]

    return {
        "score": top(stats, lambda s: s.best_score, 1),
        "closest": max(
            close, key=lambda r: r.points_a + r.points_b, default=None
        ),
        "longest": max(
            matches, key=lambda r: r.points_a + r.points_b, default=None
        ),
        "upset": biggest_upset(guild_id),
        "streak": top(stats, lambda s: s.streak, 1),
    }


def records_embed(data: dict[str, object]) -> discord.Embed:
    embed = discord.Embed(
        title="🏆 Scene records", color=discord.Color.gold()
    )
    score = data["score"]
    streak = data["streak"]
    fields = []

    if score:
        p = score[0]
        fields.append(
            (
                "💥 Highest score",
                f"**{p.name}** — {p.best_score:,} on "
                f"[#{p.best_beatmap}](https://osu.ppy.sh/b/{p.best_beatmap})",
            )
        )

    if data["closest"]:
        fields.append(
            (
                "😰 Closest long match",
                match_text(data["closest"]),  # type: ignore[arg-type]
            )
        )

    if data["longest"]:
        r = data["longest"]
        fields.append(
            (
                "⏱️ Longest match",
                f"{match_text(r)}\n{r.points_a + r.points_b} maps",  # type: ignore[union-attr]
            )
        )

    if data["upset"]:
        r = data["upset"]
        winner = r.team_a if r.points_a > r.points_b else r.team_b  # type: ignore[union-attr]
        fields.append(
            (
                "🤯 Biggest upset",
                f"{match_text(r)}\n**{winner}** won despite a "  # type: ignore[arg-type]
                f"{r.gap} rating deficit",  # type: ignore[union-attr]
            )
        )

    if streak:
        p = streak[0]
        fields.append(
            (
                "⚡ Longest win streak",
                f"**{p.name}** — {p.streak} matches in a row",
            )
        )

    if not fields:
        embed.description = "*No records yet. Import some matches first.*"

    for name, value in fields:
        embed.add_field(name=name, value=value + "\n​", inline=False)

    embed.set_footer(text="Based on the tournaments imported into the bot")

    return embed


# --------------------------------------------------
# MY STATS
# --------------------------------------------------

def linked_account(discord_id: int):
    with db.connect() as conn:
        return conn.execute(
            "SELECT osu_id, osu_username FROM osu_accounts"
            " WHERE discord_id = ?",
            (discord_id,),
        ).fetchone()


def my_stats_embed(osu_id: int, username: str, guild_id: int) -> discord.Embed:
    from utils import tournament_stats as tstats

    embed = discord.Embed(
        title=f"🙋 {username}: your scene stats",
        color=discord.Color.blurple(),
    )
    stat = player_stats(guild_id).get(osu_id)
    rating = skill.player_rating(osu_id)
    place = next(
        (p for p, _, r in skill.leaderboard() if r is rating), None
    ) if rating else None

    if rating:
        text = f"**{skill.rating_text(rating)}** · {rating.tier}"
        embed.add_field(
            name="Skill rating",
            value=text + (f"\nRank **#{place}** among Romanians" if place else ""),
            inline=False,
        )

    if stat is None or not (stat.matches or stat.maps_played):
        if not rating:
            embed.description = (
                "*No tournament matches found for you yet.*"
            )

        return embed

    embed.add_field(
        name="Matches",
        value=f"{stat.matches_won}-{stat.matches_lost}"
        + (f" ({stat.win_rate:.0%})" if stat.matches else ""),
        inline=True,
    )
    embed.add_field(
        name="Maps won",
        value=f"{stat.maps_won} / {stat.maps_played}",
        inline=True,
    )
    embed.add_field(
        name="Tournaments", value=str(len(stat.tournaments)), inline=True
    )
    embed.add_field(
        name="Longest streak", value=f"{stat.streak} matches", inline=True
    )

    if stat.best_beatmap:
        embed.add_field(
            name="Best score",
            value=(
                f"{stat.best_score:,} on "
                f"[#{stat.best_beatmap}](https://osu.ppy.sh/b/{stat.best_beatmap})"
            ),
            inline=True,
        )

    profile = tstats.build_profile(osu_id, username)

    if profile and profile.best_finish:
        embed.add_field(
            name="Best finish", value=profile.best_finish, inline=False
        )

    return embed


# --------------------------------------------------
# SMALL CARDS FOR THE HUB MESSAGE
# --------------------------------------------------

def hub_cards(guild_id: int, data: Overview) -> list[discord.Embed]:
    """Compact stat cards shown on the hub board itself."""

    medals = ["🥇", "🥈", "🥉", "4.", "5."]
    cards = []

    leaders = skill.leaderboard()[:5]

    if leaders:
        card = discord.Embed(
            title="🏅 Top rated",
            description="\n".join(
                f"{medals[i]} **{name}** · {skill.rating_text(r)} {r.tier}"
                for i, (_, name, r) in enumerate(leaders)
            ),
            color=discord.Color.gold(),
        )
        cards.append(card)

    recent = top(
        player_stats(guild_id, RECENT_DAYS),
        lambda s: s.matches_won,
        5,
    )

    if recent:
        cards.append(
            discord.Embed(
                title=f"🔥 In form · last {RECENT_DAYS} days",
                description="\n".join(
                    f"{medals[i]} **{p.name}** · "
                    f"{p.matches_won}-{p.matches_lost} in matches"
                    for i, p in enumerate(recent)
                ),
                color=discord.Color.orange(),
            )
        )

    if data.months and len(data.months) >= 2:
        (_, t_now, m_now), (_, t_prev, m_prev) = data.months[-1], data.months[-2]
        cards.append(
            discord.Embed(
                title="📈 Scene pulse",
                description=(
                    f"**This month:** {t_now} tournaments · {m_now} matches\n"
                    f"**Last month:** {t_prev} tournaments · {m_prev} matches\n"
                    f"**Overall:** {data.matches:,} matches · "
                    f"{data.maps:,} maps · {data.players} players"
                ),
                color=discord.Color.green(),
            )
        )

    return cards
