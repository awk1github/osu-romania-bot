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
    ignored: int = 0  # stored scores that are not valid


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
            f" WHERE m.tournament_id IN ({ids})"
            f" AND {skill.valid_sql(conn)}",
            (guild_id,),
        ).fetchone()[0]

        top = conn.execute(
            f"SELECT s.beatmap_id AS b, COUNT(DISTINCT s.match_id || '-' ||"
            f" s.game_id) AS n FROM tournament_match_scores s"
            f" JOIN tournament_matches m ON m.id = s.match_id"
            f" WHERE m.tournament_id IN ({ids})"
            f" AND {skill.valid_sql(conn)}"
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

    data.ignored = skill.ignored_scores()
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

    note = "Based on the tournaments imported into the bot"

    if data.ignored:
        note += (
            f" · {data.ignored:,} scores ignored "
            "(not NoFail + ScoreV2)"
        )

    embed.set_footer(text=note)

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
              AND {skill.valid_sql(conn)}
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
    """Decided matches with at least one Romanian player in them."""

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
              AND EXISTS (
                  SELECT 1 FROM tournament_match_players p
                  WHERE p.match_id = m.id AND p.played = 1
                    AND p.country_code = 'RO'
              )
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

def hub_cards(
    guild_id: int,
    data: Overview,
) -> list[tuple[str, str, bool]]:
    """(title, text, inline) blocks for the hub's stats embed."""

    medals = ["🥇", "🥈", "🥉", "4.", "5."]
    blocks = []

    leaders = skill.leaderboard()[:5]

    if leaders:
        blocks.append(
            (
                "🏅 Top rated",
                "\n".join(
                    f"{medals[i]} **{name}**\n\u2003{skill.rating_text(r)} · {r.tier}"
                    for i, (_, name, r) in enumerate(leaders)
                ),
                True,
            )
        )

    recent = top(
        player_stats(guild_id, RECENT_DAYS),
        lambda s: s.matches_won,
        5,
    )

    if recent:
        blocks.append(
            (
                f"🔥 In form · {RECENT_DAYS} days",
                "\n".join(
                    f"{medals[i]} **{p.name}**\n\u2003"
                    f"{p.matches_won}-{p.matches_lost} in matches"
                    for i, p in enumerate(recent)
                ),
                True,
            )
        )

    if len(data.months) >= 2:
        (_, t_now, m_now), (_, t_prev, m_prev) = data.months[-1], data.months[-2]
        blocks.append(
            (
                "📈 Scene pulse",
                f"**This month:** {t_now} tournaments · {m_now} matches\n"
                f"**Last month:** {t_prev} tournaments · {m_prev} matches\n"
                f"**Overall:** {data.matches:,} matches · "
                f"{data.maps:,} maps · {data.players} players",
                False,
            )
        )

    return blocks


# --------------------------------------------------
# RANKINGS: MOVERS AND NEWCOMERS
# --------------------------------------------------

MOVER_DAYS = 30
NEWCOMER_DAYS = 90

_past: dict[tuple, skill.Ratings] = {}


def ratings_before(cutoff: str) -> skill.Ratings:
    """Ratings fitted on the scores played before `cutoff` (cached)."""

    with db.connect() as conn:
        key = (
            cutoff[:10],
            *conn.execute(
                "SELECT COUNT(*), COALESCE(MAX(id), 0) "
                "FROM tournament_match_scores"
            ).fetchone(),
        )

    if key not in _past:
        _past.clear()
        _past[key] = skill.fit(skill.load_rows(before=cutoff))

    return _past[key]


@dataclass(slots=True)
class Mover:
    name: str
    now: int
    delta: int
    provisional: bool


def movers(
    now: datetime | None = None,
    days: int = MOVER_DAYS,
) -> list[Mover]:
    """Rating change of established players over the last `days`."""

    from datetime import timedelta

    now = now or datetime.now(timezone.utc)
    then = ratings_before((now - timedelta(days=days)).isoformat())
    current = skill.ratings()
    result = []

    for osu_id, name in skill.romanian_names().items():
        a, b = then.get(osu_id), current.get(osu_id)

        if (
            a is None
            or b is None
            or a.scores < skill.LEADERBOARD_MIN_SCORES
            or b.scores <= a.scores
        ):
            continue

        result.append(Mover(name, b.rating, b.rating - a.rating, b.provisional))

    return result


def newcomers(
    now: datetime | None = None,
    days: int = NEWCOMER_DAYS,
) -> list[tuple[str, int, bool]]:
    """(name, rating, provisional) of players first seen recently."""

    from datetime import timedelta

    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=days)).isoformat()
    names = skill.romanian_names()
    everyone = skill.ratings()

    with db.connect() as conn:
        first = {
            row["osu_id"]: row["first"]
            for row in conn.execute(
                "SELECT s.osu_id, MIN(m.played_at) AS first "
                "FROM tournament_match_scores s "
                "JOIN tournament_matches m ON m.id = s.match_id "
                "GROUP BY s.osu_id"
            )
        }

    result = []

    for osu_id, name in names.items():
        rating = everyone.get(osu_id)
        seen = first.get(osu_id)

        if (
            rating
            and seen
            and seen >= since
            and rating.scores >= skill.LEADERBOARD_MIN_SCORES
        ):
            result.append((name, rating.rating, rating.provisional))

    result.sort(key=lambda item: -item[1])

    return result


def rankings_embeds(
    now: datetime | None = None,
    top_count: int = 10,
) -> list[discord.Embed]:
    medals = ["🥇", "🥈", "🥉"]
    board = skill.leaderboard()[:top_count]
    embeds = []

    top_embed = discord.Embed(
        title="🏅 Romanian skill ranking", color=discord.Color.gold()
    )
    top_embed.description = "\n".join(
        f"{medals[i] if i < 3 else f'`{i + 1}.`'} **{name}** · "
        f"{skill.rating_text(r)} · {r.tier}"
        for i, (_, name, r) in enumerate(board)
    ) or "*Nobody has enough scores yet.*"
    top_embed.set_footer(text="* = estimate, still subject to change")
    embeds.append(top_embed)

    moves = movers(now)
    up = sorted((m for m in moves if m.delta > 0), key=lambda m: -m.delta)[:5]
    down = sorted((m for m in moves if m.delta < 0), key=lambda m: m.delta)[:5]

    form = discord.Embed(
        title=f"📊 Movers · last {MOVER_DAYS} days",
        color=discord.Color.green(),
    )
    form.add_field(
        name="📈 Rising",
        value="\n".join(
            f"**{m.name}** {m.delta:+d} → {m.now}{'*' if m.provisional else ''}"
            for m in up
        ) or "*No changes yet.*",
        inline=False,
    )
    form.add_field(
        name="📉 Falling",
        value="\n".join(
            f"**{m.name}** {m.delta:+d} → {m.now}{'*' if m.provisional else ''}"
            for m in down
        ) or "*No changes yet.*",
        inline=False,
    )
    form.set_footer(
        text="Ratings are relative to the whole pool, so everyone shifts "
        "a little when new scores arrive."
    )
    embeds.append(form)

    fresh = newcomers(now)[:5]
    new = discord.Embed(
        title=f"🌱 Newcomers · first seen in the last {NEWCOMER_DAYS} days",
        description="\n".join(
            f"**{name}** · {rating}{'*' if prov else ''}"
            for name, rating, prov in fresh
        ) or "*No new rated players yet.*",
        color=discord.Color.teal() if hasattr(discord.Color, "teal") else None,
    )
    embeds.append(new)

    return embeds


# --------------------------------------------------
# MAP POOL
# --------------------------------------------------

MIN_PLAYS_FOR_DIFFICULTY = 8


@dataclass(slots=True)
class MapStat:
    beatmap_id: int
    bucket: str
    plays: int = 0
    passed: int = 0
    total_score: int = 0
    players: set[int] = field(default_factory=set)
    tournaments: set[int] = field(default_factory=set)

    @property
    def pass_rate(self) -> float:
        return self.passed / self.plays if self.plays else 0.0

    @property
    def average(self) -> int:
        return round(self.total_score / self.passed) if self.passed else 0


def map_stats(guild_id: int) -> tuple[list[MapStat], dict[str, int]]:
    """Per map and mod bucket, plus how often each mod bucket is played."""

    maps: dict[tuple[int, str], MapStat] = {}
    mods: dict[str, int] = {}

    with db.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT s.beatmap_id, s.mods, s.score, s.passed, s.osu_id,
                   m.tournament_id
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            WHERE m.tournament_id IN
                (SELECT id FROM tournaments WHERE guild_id = ?)
              AND m.kind = 'match'
              AND {skill.valid_sql(conn)}
            """,
            (guild_id,),
        ).fetchall()

    for row in rows:
        bucket = skill.mod_bucket(row["mods"])
        stat = maps.setdefault(
            (row["beatmap_id"], bucket),
            MapStat(row["beatmap_id"], bucket),
        )
        stat.plays += 1
        stat.players.add(row["osu_id"])
        stat.tournaments.add(row["tournament_id"])
        mods[bucket] = mods.get(bucket, 0) + 1

        if row["passed"]:
            stat.passed += 1
            stat.total_score += row["score"]

    return list(maps.values()), mods


def listed_maps(stats: list[MapStat]) -> list[int]:
    """Beatmap ids the map pool page will show, for title lookups."""

    seen: list[int] = []
    pools = (
        sorted(stats, key=lambda s: (-s.plays, s.beatmap_id))[:5],
        sorted(
            (s for s in stats if s.plays >= MIN_PLAYS_FOR_DIFFICULTY),
            key=lambda s: (s.pass_rate, s.beatmap_id),
        )[:5],
        sorted(
            (
                s
                for s in stats
                if s.plays >= MIN_PLAYS_FOR_DIFFICULTY and s.passed
            ),
            key=lambda s: (-s.average, s.beatmap_id),
        )[:5],
    )

    for pool in pools:
        for stat in pool:
            if stat.beatmap_id not in seen:
                seen.append(stat.beatmap_id)

    return seen


def map_pool_embed(
    stats: list[MapStat],
    mods: dict[str, int],
    titles: dict[int, str] | None = None,
) -> discord.Embed:
    titles = titles or {}

    def line(stat: MapStat, detail: str) -> str:
        title = titles.get(stat.beatmap_id, f"Beatmap {stat.beatmap_id}")

        return (
            f"[{title[:60]}](https://osu.ppy.sh/b/{stat.beatmap_id}) "
            f"`{stat.bucket}` · {detail}"
        )

    embed = discord.Embed(
        title="🗺️ Map pool stats", color=discord.Color.purple()
        if hasattr(discord.Color, "purple") else None
    )

    if not stats:
        embed.description = "*No map data yet.*"
        return embed

    popular = sorted(stats, key=lambda s: (-s.plays, s.beatmap_id))[:5]
    embed.add_field(
        name="🔁 Most played",
        value="\n".join(
            line(s, f"{s.plays} plays in {len(s.tournaments)} tournaments")
            for s in popular
        ),
        inline=False,
    )

    hard = sorted(
        (s for s in stats if s.plays >= MIN_PLAYS_FOR_DIFFICULTY),
        key=lambda s: (s.pass_rate, s.beatmap_id),
    )[:5]
    embed.add_field(
        name=f"💀 Hardest (lowest pass rate, min {MIN_PLAYS_FOR_DIFFICULTY} plays)",
        value="\n".join(
            line(s, f"{s.pass_rate:.0%} passed of {s.plays}") for s in hard
        ) or "*Not enough plays yet.*",
        inline=False,
    )

    easy = sorted(
        (s for s in stats if s.plays >= MIN_PLAYS_FOR_DIFFICULTY and s.passed),
        key=lambda s: (-s.average, s.beatmap_id),
    )[:5]
    embed.add_field(
        name="💯 Highest average score",
        value="\n".join(
            line(s, f"avg {s.average:,} ({s.passed} passes)") for s in easy
        ) or "*Not enough plays yet.*",
        inline=False,
    )

    total = sum(mods.values())
    order = sorted(mods.items(), key=lambda item: -item[1])[:6]
    embed.add_field(
        name="🎛️ Mods played",
        value="  ".join(f"`{m}` {n / total:.0%}" for m, n in order) or "-",
        inline=False,
    )
    embed.set_footer(text="Based on matches imported into the bot")

    return embed


# --------------------------------------------------
# HEAD TO HEAD
# --------------------------------------------------

def find_player(text: str) -> list[tuple[int, str]]:
    """Romanian players matching a name: exact first, then contains."""

    wanted = text.strip().lower().lstrip("@")

    if not wanted:
        return []

    names = skill.romanian_names()
    exact = [(i, n) for i, n in names.items() if n.lower() == wanted]

    if exact:
        return exact

    return sorted(
        ((i, n) for i, n in names.items() if wanted in n.lower()),
        key=lambda item: item[1].lower(),
    )


@dataclass(slots=True)
class Versus:
    a: tuple[int, str]
    b: tuple[int, str]
    matches_a: int = 0
    matches_b: int = 0
    maps_a: int = 0
    maps_b: int = 0
    common_a: int = 0  # shared maps where A scored higher
    common_b: int = 0
    last: list[str] = field(default_factory=list)


def head_to_head(
    guild_id: int,
    a: tuple[int, str],
    b: tuple[int, str],
) -> Versus:
    result = Versus(a, b)

    with db.connect() as conn:
        for row in conn.execute(
            """
            SELECT m.id, m.stage, m.points_a, m.points_b, m.played_at,
                   m.name, pa.side AS side_a
            FROM tournament_match_players pa
            JOIN tournament_match_players pb
                ON pb.match_id = pa.match_id
            JOIN tournament_matches m ON m.id = pa.match_id
            WHERE pa.osu_id = ? AND pb.osu_id = ?
              AND pa.side IN ('a', 'b') AND pb.side IN ('a', 'b')
              AND pa.side != pb.side AND pa.played = 1 AND pb.played = 1
              AND m.kind = 'match'
              AND m.tournament_id IN
                  (SELECT id FROM tournaments WHERE guild_id = ?)
            ORDER BY m.played_at DESC
            """,
            (a[0], b[0], guild_id),
        ).fetchall():
            pa, pb = row["points_a"], row["points_b"]

            if pa is None or pb is None or pa == pb:
                continue

            a_won = (pa > pb) == (row["side_a"] == "a")
            result.matches_a += a_won
            result.matches_b += not a_won

            if len(result.last) < 3:
                result.last.append(
                    f"{'**' + a[1] + '**' if a_won else '**' + b[1] + '**'}"
                    f" won {max(pa, pb)}-{min(pa, pb)}"
                    f" · {row['name'] or row['stage'] or 'match'}"
                )

            for game in conn.execute(
                """
                SELECT g.winner FROM tournament_match_games g
                WHERE g.match_id = ? AND g.winner IN ('a', 'b')
                """,
                (row["id"],),
            ):
                if game["winner"] == row["side_a"]:
                    result.maps_a += 1
                else:
                    result.maps_b += 1

        best: dict[int, dict[tuple[int, str], int]] = {a[0]: {}, b[0]: {}}

        for row in conn.execute(
            f"""
            SELECT s.osu_id, s.beatmap_id, s.mods, s.score
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            WHERE s.osu_id IN (?, ?) AND s.passed = 1
              AND {skill.valid_sql(conn)}
              AND m.tournament_id IN
                  (SELECT id FROM tournaments WHERE guild_id = ?)
            """,
            (a[0], b[0], guild_id),
        ):
            key = (row["beatmap_id"], skill.mod_bucket(row["mods"]))
            mine = best[row["osu_id"]]
            mine[key] = max(mine.get(key, 0), row["score"])

    for key in best[a[0]].keys() & best[b[0]].keys():
        if best[a[0]][key] > best[b[0]][key]:
            result.common_a += 1
        elif best[a[0]][key] < best[b[0]][key]:
            result.common_b += 1

    return result


def versus_embed(result: Versus) -> discord.Embed:
    a, b = result.a[1], result.b[1]
    everyone = skill.ratings()
    ra, rb = everyone.get(result.a[0]), everyone.get(result.b[0])
    embed = discord.Embed(
        title=f"⚔️ {a} vs {b}", color=discord.Color.red()
    )

    if ra and rb:
        embed.add_field(
            name="Skill rating",
            value=(
                f"**{a}** {skill.rating_text(ra)} · {ra.tier}\n"
                f"**{b}** {skill.rating_text(rb)} · {rb.tier}"
            ),
            inline=False,
        )

    played = result.matches_a + result.matches_b

    if played:
        embed.add_field(
            name="Direct matches",
            value=(
                f"**{a}** {result.matches_a} - {result.matches_b} **{b}**"
                f"\nMaps: {result.maps_a} - {result.maps_b}"
            ),
            inline=False,
        )
        embed.add_field(
            name="Latest",
            value="\n".join(result.last),
            inline=False,
        )
    else:
        embed.add_field(
            name="Direct matches",
            value="*They have not faced each other in tracked matches.*",
            inline=False,
        )

    common = result.common_a + result.common_b

    if common:
        embed.add_field(
            name="On the same maps (same mods)",
            value=(
                f"**{a}** scored higher on {result.common_a}, "
                f"**{b}** on {result.common_b} "
                f"of {common + 0} shared maps (ties excluded)"
            ),
            inline=False,
        )

    return embed
