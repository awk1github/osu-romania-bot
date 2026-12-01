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


def known_ranks() -> dict[int, int]:
    """osu id -> latest global rank the bot has stored for the player."""

    ranks: dict[int, int] = {}

    with db.connect() as conn:
        for table in ("osu_accounts", "osu_counties", "achievement_snapshots"):
            for row in conn.execute(
                f"SELECT osu_id, global_rank FROM {table}"
                " WHERE global_rank IS NOT NULL AND global_rank > 0"
            ):
                ranks.setdefault(row["osu_id"], row["global_rank"])

    return ranks


def scoped_names(scope: "db.Scope | int") -> dict[int, str]:
    """
    Romanian players a stats page may show. On a digit hub only the
    players whose current rank fits that bracket stay; players with
    no stored rank are kept, since there is nothing to judge them by.
    """

    names = skill.romanian_names()
    bracket = db.as_scope(scope).bracket
    digits = db.DIGIT_BRACKETS.get(bracket or "")

    if digits is None:
        return names

    _, low, high = digits
    ranks = known_ranks()

    return {
        osu_id: name
        for osu_id, name in names.items()
        if osu_id not in ranks
        or (ranks[osu_id] >= low and (high is None or ranks[osu_id] <= high))
    }


def overview(
    scope: "db.Scope | int", now: datetime | None = None
) -> Overview:
    scope = db.as_scope(scope)
    guild_id = scope.guild_id
    now = now or datetime.now(timezone.utc)
    data = Overview()
    wanted = recent_months(now)
    per_month = {m: [0, 0] for m in wanted}

    with db.connect() as conn:
        for row in conn.execute(
            "SELECT status, COALESCE(start_date, registration_deadline) AS d"
            " FROM tournaments WHERE guild_id = ? AND status != 'cancelled'"
            + db.scope_extra(scope),
            (guild_id,),
        ):
            data.tournaments += 1
            data.active += row["status"] in db.ACTIVE_STATUSES
            data.finished += row["status"] == "finished"
            month = (row["d"] or "")[:7]

            if month in per_month:
                per_month[month][0] += 1

        ids = "SELECT id FROM tournaments WHERE guild_id = ?" + db.scope_extra(scope)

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

    names = scoped_names(scope)

    with db.connect() as conn:
        in_scope = {
            row[0]
            for row in conn.execute(
                "SELECT DISTINCT osu_id FROM tournament_match_scores s"
                " WHERE s.match_id IN (SELECT m.id FROM tournament_matches m"
                f" WHERE m.tournament_id IN ({ids}))",
                (guild_id,),
            )
        } & set(names)
        data.players = len(in_scope)

    data.ignored = skill.ignored_scores()
    data.months = [(m, *per_month[m]) for m in wanted]
    board = skill.leaderboard()

    if scope.bracket and scope.bracket != db.SCENE:
        board = [entry for entry in board if entry[0] in in_scope]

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


def overview_embed(data: Overview, label: str | None = None) -> discord.Embed:
    embed = discord.Embed(
        title=f"📊 {label or 'Romanian scene'} overview",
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
            "(not NoFail + ScoreV2, or outside the mappool)"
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
    rated: int = 0  # members that have a rating
    members: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)  # teammates, no flag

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

    # Teammates the sheet lists next to the Romanian players: shown
    # after them, without a flag and without a rating.
    for name, others in db.get_teammates(tournament_id).items():
        if name in teams:
            shown = {db.normalize_name(m) for m in teams[name].members}
            teams[name].extra = [
                o for o in others if db.normalize_name(o) not in shown
            ]

    for name, values in ratings_of.items():
        teams[name].strength = round(sum(values) / len(values))
        teams[name].rated = len(values)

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
        shown = []
        used = 0

        for i, l in enumerate(rated[:12], start=1):
            line = f"`{i}.` **{l.name}** {l.strength}"

            if not solo:
                line += " · " + ", ".join(
                    [f"🇷🇴 {m}" for m in l.members] + l.extra
                )

                unrated = len(l.members) - l.rated

                if unrated:
                    line += f" *({l.rated}/{len(l.members)} rated)*"

            if used + len(line) + 1 > 1000:
                break

            shown.append(line)
            used += len(line) + 1

        embed.add_field(
            name="Strength preview (skill rating average)",
            value="\n".join(shown),
            inline=False,
        )

        if len(rated) > len(shown):
            embed.add_field(
                name="\u200b",
                value=f"*…and {len(rated) - len(shown)} more*",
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
    best_mods: str = ""
    best_mp: int | None = None
    best_tournament: str = ""
    best_stage: str | None = None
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
    guild_id: "db.Scope | int",
    days: int | None = None,
    now: datetime | None = None,
) -> dict[int, PlayerStat]:
    """Match and map numbers of every Romanian player, optionally recent."""

    scope = db.as_scope(guild_id)
    guild_id = scope.guild_id
    names = scoped_names(scope)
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
        "m.tournament_id IN (SELECT id FROM tournaments WHERE guild_id = ?"
        + db.scope_extra(scope)
        + ")"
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
            SELECT s.osu_id, s.score, s.beatmap_id, s.mods, m.mp_id,
                   m.stage, t.name AS tournament
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            JOIN tournaments t ON t.id = m.tournament_id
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
                stat.best_mods = row["mods"] or ""
                stat.best_mp = row["mp_id"]
                stat.best_tournament = row["tournament"]
                stat.best_stage = row["stage"]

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
                    f"\n\u2003*{where_text(p.best_tournament, p.best_stage, p.best_mp)}*"
                ),
            ),
        ]

        for name, value in sections:
            embed.add_field(name=name, value=value[:1000] + "\n​", inline=False)

        embeds.append(embed)

    return embeds


# --------------------------------------------------
# LINKS AND SPECIFIC LINES
# --------------------------------------------------

MP_URL = "https://osu.ppy.sh/mp/{}"


def map_link(beatmap_id: int | None, titles: dict[int, str] | None) -> str:
    if not beatmap_id:
        return "?"

    title = (titles or {}).get(beatmap_id) or f"Beatmap {beatmap_id}"

    return f"[{title[:70]}](https://osu.ppy.sh/b/{beatmap_id})"


def where_text(
    tournament: str | None,
    stage: str | None,
    mp_id: int | None,
) -> str:
    """'Tournament · Stage · [match](mp link)'."""

    parts = []

    if tournament:
        parts.append(tournament)

    if stage:
        parts.append(stage)

    text = " · ".join(parts)

    if mp_id:
        text += f"{' · ' if text else ''}[match]({MP_URL.format(mp_id)})"

    return text


@dataclass(slots=True)
class ScoreLine:
    osu_id: int
    name: str
    score: int
    beatmap_id: int
    mods: str
    tournament: str
    stage: str | None
    mp_id: int | None


def score_line_text(line: ScoreLine, titles: dict[int, str] | None) -> str:
    mods = skill.mod_bucket(line.mods)

    return (
        f"**{line.name}** · {line.score:,} on "
        f"{map_link(line.beatmap_id, titles)} `{mods}`\n"
        f"\u2003*{where_text(line.tournament, line.stage, line.mp_id)}*"
    )


def top_scores(guild_id: "db.Scope | int", limit: int = 5) -> list[ScoreLine]:
    """The best valid score of each Romanian player, highest first."""

    scope = db.as_scope(guild_id)
    guild_id = scope.guild_id
    extra = db.scope_extra(scope, "t.id")
    names = scoped_names(scope)

    with db.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT s.osu_id, s.score, s.beatmap_id, s.mods, m.mp_id,
                   m.stage, t.name AS tournament
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            JOIN tournaments t ON t.id = m.tournament_id
            WHERE t.guild_id = ?{extra} AND s.passed = 1
              AND {skill.valid_sql(conn)}
            ORDER BY s.score DESC
            """,
            (guild_id,),
        ).fetchall()

    lines: list[ScoreLine] = []
    seen: set[int] = set()

    for row in rows:
        if row["osu_id"] not in names or row["osu_id"] in seen:
            continue

        seen.add(row["osu_id"])
        lines.append(
            ScoreLine(
                row["osu_id"],
                names[row["osu_id"]],
                row["score"],
                row["beatmap_id"],
                row["mods"] or "",
                row["tournament"],
                row["stage"],
                row["mp_id"],
            )
        )

        if len(lines) >= limit:
            break

    return lines


# --------------------------------------------------
# MATCH COST
# --------------------------------------------------

MIN_MAPS_FOR_COST = 3


@dataclass(slots=True)
class MatchPerf:
    osu_id: int
    name: str
    cost: float
    played: int
    total: int
    tournament: str
    stage: str | None
    mp_id: int | None
    title: str | None
    points: str | None


def match_performances(
    guild_id: "db.Scope | int",
    min_maps: int = MIN_MAPS_FOR_COST,
) -> list[MatchPerf]:
    """
    Match cost of every Romanian player in every match, best first.

    The osu!plus / match history formula: 2 / (n + 2) * sum(s_i / m_i)
    where n is the number of maps in the match, s_i the player's score
    on map i (0 when they did not play it) and m_i the average score
    of everyone who played map i. Only valid scores are used, and a
    player needs at least `min_maps` maps to be listed.
    """

    scope = db.as_scope(guild_id)
    guild_id = scope.guild_id
    extra = db.scope_extra(scope, "t.id")
    names = scoped_names(scope)

    with db.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT s.match_id, s.game_id, s.osu_id, s.score,
                   m.mp_id, m.stage, m.name AS title,
                   m.points_a, m.points_b, t.name AS tournament
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            JOIN tournaments t ON t.id = m.tournament_id
            WHERE t.guild_id = ?{extra} AND m.kind = 'match'
              AND {skill.valid_sql(conn)}
            """,
            (guild_id,),
        ).fetchall()

    matches: dict[int, dict] = {}

    for row in rows:
        match = matches.setdefault(
            row["match_id"], {"info": row, "games": {}}
        )
        match["games"].setdefault(row["game_id"], []).append(
            (row["osu_id"], row["score"])
        )

    result: list[MatchPerf] = []

    for match in matches.values():
        info = match["info"]
        games = match["games"]
        total = len(games)
        ratios: dict[int, list[float]] = {}

        for scores in games.values():
            average = sum(score for _, score in scores) / len(scores)

            if average <= 0:
                continue

            for osu_id, score in scores:
                ratios.setdefault(osu_id, []).append(score / average)

        for osu_id, values in ratios.items():
            if osu_id not in names or len(values) < min_maps:
                continue

            cost = 2 / (total + 2) * sum(values)
            points = (
                f"{info['points_a']}-{info['points_b']}"
                if info["points_a"] is not None
                and info["points_b"] is not None
                else None
            )
            result.append(
                MatchPerf(
                    osu_id,
                    names[osu_id],
                    cost,
                    len(values),
                    total,
                    info["tournament"],
                    info["stage"],
                    info["mp_id"],
                    info["title"],
                    points,
                )
            )

    result.sort(key=lambda p: (-p.cost, p.name.lower()))

    return result


def perf_text(perf: MatchPerf) -> str:
    title = f" · {perf.title}" if perf.title else ""
    points = f" ({perf.points})" if perf.points else ""

    return (
        f"**{perf.name}** · cost **{perf.cost:.2f}** over "
        f"{perf.played}/{perf.total} maps\n"
        f"\u2003*{where_text(perf.tournament, perf.stage, perf.mp_id)}"
        f"{title}{points}*"
    )


def performance_map_ids(scores: list[ScoreLine]) -> list[int]:
    return [line.beatmap_id for line in scores]


def performances_embed(
    scores: list[ScoreLine],
    perfs: list[MatchPerf],
    titles: dict[int, str] | None = None,
) -> discord.Embed:
    embed = discord.Embed(
        title="🎯 Top performances", color=discord.Color.purple()
        if hasattr(discord.Color, "purple") else None
    )

    if not scores and not perfs:
        embed.description = "*No valid scores or matches yet.*"
        return embed

    if scores:
        embed.add_field(
            name="💥 Highest scores",
            value="\n".join(
                f"{i}. {score_line_text(line, titles)}"
                for i, line in enumerate(scores, start=1)
            )[:1000],
            inline=False,
        )

    if perfs:
        best, seen = [], set()

        for perf in perfs:
            if perf.osu_id in seen:
                continue

            seen.add(perf.osu_id)
            best.append(perf)

            if len(best) >= 5:
                break

        embed.add_field(
            name="🏅 Best match performances (match cost)",
            value="\n".join(
                f"{i}. {perf_text(perf)}"
                for i, perf in enumerate(best, start=1)
            )[:1000],
            inline=False,
        )

    embed.set_footer(
        text="Valid scores only (NoFail + ScoreV2). Match cost = "
        "2/(n+2) · Σ score ÷ map average, n = maps in the match; at least "
        f"{MIN_MAPS_FOR_COST} maps played."
    )

    return embed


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
    mp_id: int | None = None


def match_text(record: MatchRecord) -> str:
    return (
        f"**{record.team_a}** {record.points_a}-{record.points_b} "
        f"**{record.team_b}**\n"
        f"\u2003*{where_text(record.tournament, record.stage, record.mp_id)}*"
    )


def decided_matches(guild_id: "db.Scope | int") -> list[tuple[int, MatchRecord]]:
    """Decided matches with at least one Romanian player in them."""

    scope = db.as_scope(guild_id)
    guild_id = scope.guild_id
    extra = db.scope_extra(scope, "t.id")

    with db.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT m.id, m.stage, m.team_a, m.team_b, m.points_a, m.points_b,
                   m.mp_id, t.name AS tournament
            FROM tournament_matches m
            JOIN tournaments t ON t.id = m.tournament_id
            WHERE t.guild_id = ?{extra} AND m.kind = 'match'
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
                mp_id=row["mp_id"],
            ),
        )
        for row in rows
    ]


def biggest_upset(guild_id: "db.Scope | int") -> MatchRecord | None:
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


def records(guild_id: "db.Scope | int") -> dict[str, object]:
    matches = [record for _, record in decided_matches(guild_id)]
    stats = player_stats(guild_id)
    perfs = match_performances(guild_id)

    close = [r for r in matches if abs(r.points_a - r.points_b) == 1]

    return {
        "score": top_scores(guild_id, 1),
        "perf": perfs[:1],
        "closest": max(
            close, key=lambda r: r.points_a + r.points_b, default=None
        ),
        "longest": max(
            matches, key=lambda r: r.points_a + r.points_b, default=None
        ),
        "upset": biggest_upset(guild_id),
        "streak": top(stats, lambda s: s.streak, 1),
    }


def record_map_ids(data: dict[str, object]) -> list[int]:
    return [line.beatmap_id for line in data.get("score") or []]  # type: ignore[union-attr]


def records_embed(
    data: dict[str, object],
    titles: dict[int, str] | None = None,
) -> discord.Embed:
    embed = discord.Embed(
        title="🏆 Scene records", color=discord.Color.gold()
    )
    fields = []

    if data["score"]:
        fields.append(
            (
                "💥 Highest score",
                score_line_text(data["score"][0], titles),  # type: ignore[index]
            )
        )

    if data.get("perf"):
        fields.append(
            (
                "🏅 Best match performance",
                perf_text(data["perf"][0]),  # type: ignore[index]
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
                f"{match_text(r)}\n\u2003{r.points_a + r.points_b} maps",  # type: ignore[arg-type,union-attr]
            )
        )

    if data["upset"]:
        r = data["upset"]
        winner = r.team_a if r.points_a > r.points_b else r.team_b  # type: ignore[union-attr]
        fields.append(
            (
                "🤯 Biggest upset",
                f"{match_text(r)}\n\u2003**{winner}** won despite a "  # type: ignore[arg-type]
                f"{r.gap} rating deficit",  # type: ignore[union-attr]
            )
        )

    if data["streak"]:
        p = data["streak"][0]  # type: ignore[index]
        fields.append(
            (
                "⚡ Longest win streak",
                f"**{p.name}** — {p.streak} matches in a row",
            )
        )

    if not fields:
        embed.description = "*No records yet. Import some matches first.*"

    for name, value in fields:
        embed.add_field(name=name, value=value + "\n\u200b", inline=False)

    embed.set_footer(
        text="Romanian players only · valid scores (NoFail + ScoreV2)"
    )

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


def my_stats_embed(
    osu_id: int,
    username: str,
    guild_id: "db.Scope | int",
    titles: dict[int, str] | None = None,
) -> discord.Embed:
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
            name="💥 Best score",
            value=(
                f"{stat.best_score:,} on "
                f"{map_link(stat.best_beatmap, titles)} "
                f"`{skill.mod_bucket(stat.best_mods)}`\n"
                f"*{where_text(stat.best_tournament, stat.best_stage, stat.best_mp)}*"
            ),
            inline=False,
        )

    mine = [p for p in match_performances(guild_id) if p.osu_id == osu_id]

    if mine:
        embed.add_field(
            name="🏅 Best match performance",
            value=perf_text(mine[0]),
            inline=False,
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
    guild_id: "db.Scope | int",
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
class GameDetail:
    beatmap_id: int
    mods: str
    score_a: int | None
    score_b: int | None
    valid_a: bool
    valid_b: bool
    # 'a' / 'b' for the player whose team won the map, None if unknown.
    winner: str | None


@dataclass(slots=True)
class MatchDetail:
    mp_id: int | None
    tournament: str
    stage: str | None
    title: str | None
    played_at: str | None
    points_a: int  # maps won by A's team
    points_b: int
    games: list[GameDetail] = field(default_factory=list)

    @property
    def a_won(self) -> bool:
        return self.points_a > self.points_b


@dataclass(slots=True)
class SharedMap:
    beatmap_id: int
    bucket: str
    score_a: int
    score_b: int
    where_a: str
    where_b: str


@dataclass(slots=True)
class Versus:
    a: tuple[int, str]
    b: tuple[int, str]
    matches: list[MatchDetail] = field(default_factory=list)
    shared: list[SharedMap] = field(default_factory=list)

    @property
    def matches_a(self) -> int:
        return sum(m.a_won for m in self.matches)

    @property
    def matches_b(self) -> int:
        return len(self.matches) - self.matches_a

    @property
    def maps_a(self) -> int:
        return sum(
            sum(g.winner == "a" for g in m.games) for m in self.matches
        )

    @property
    def maps_b(self) -> int:
        return sum(
            sum(g.winner == "b" for g in m.games) for m in self.matches
        )

    @property
    def common_a(self) -> int:
        return sum(1 for m in self.shared if m.score_a > m.score_b)

    @property
    def common_b(self) -> int:
        return sum(1 for m in self.shared if m.score_a < m.score_b)

    @property
    def beatmap_ids(self) -> list[int]:
        seen: list[int] = []

        for match in self.matches:
            for game in match.games:
                if game.beatmap_id not in seen:
                    seen.append(game.beatmap_id)

        for item in self.shared:
            if item.beatmap_id not in seen:
                seen.append(item.beatmap_id)

        return seen


def head_to_head(
    guild_id: int,
    a: tuple[int, str],
    b: tuple[int, str],
) -> Versus:
    result = Versus(a, b)

    with db.connect() as conn:
        valid = skill.valid_sql(conn)

        for row in conn.execute(
            """
            SELECT m.id, m.mp_id, m.stage, m.points_a, m.points_b,
                   m.played_at, m.name, pa.side AS side_a,
                   t.name AS tournament
            FROM tournament_match_players pa
            JOIN tournament_match_players pb
                ON pb.match_id = pa.match_id
            JOIN tournament_matches m ON m.id = pa.match_id
            JOIN tournaments t ON t.id = m.tournament_id
            WHERE pa.osu_id = ? AND pb.osu_id = ?
              AND pa.side IN ('a', 'b') AND pb.side IN ('a', 'b')
              AND pa.side != pb.side AND pa.played = 1 AND pb.played = 1
              AND m.kind = 'match' AND t.guild_id = ?
            ORDER BY m.played_at DESC, m.id DESC
            """,
            (a[0], b[0], guild_id),
        ).fetchall():
            pa, pb = row["points_a"], row["points_b"]

            if pa is None or pb is None or pa == pb:
                continue

            mine = pa if row["side_a"] == "a" else pb
            theirs = pb if row["side_a"] == "a" else pa
            detail = MatchDetail(
                row["mp_id"],
                row["tournament"],
                row["stage"],
                row["name"],
                row["played_at"],
                mine,
                theirs,
            )
            scores = {
                (r["game_id"], r["osu_id"]): (
                    r["score"],
                    bool(r["ok"]),
                )
                for r in conn.execute(
                    f"""
                    SELECT s.game_id, s.osu_id, s.score,
                           {valid} AS ok
                    FROM tournament_match_scores s
                    WHERE s.match_id = ? AND s.osu_id IN (?, ?)
                    """,
                    (row["id"], a[0], b[0]),
                )
            }

            for game in conn.execute(
                "SELECT game_id, beatmap_id, mods, winner"
                " FROM tournament_match_games WHERE match_id = ?"
                " ORDER BY played_at, game_id",
                (row["id"],),
            ):
                sa = scores.get((game["game_id"], a[0]))
                sb = scores.get((game["game_id"], b[0]))
                winner = None

                if game["winner"] in ("a", "b"):
                    winner = (
                        "a" if game["winner"] == row["side_a"] else "b"
                    )

                detail.games.append(
                    GameDetail(
                        game["beatmap_id"],
                        game["mods"] or "",
                        sa[0] if sa else None,
                        sb[0] if sb else None,
                        bool(sa and sa[1]),
                        bool(sb and sb[1]),
                        winner,
                    )
                )

            result.matches.append(detail)

        best: dict[int, dict[tuple[int, str], tuple[int, str]]] = {
            a[0]: {},
            b[0]: {},
        }

        for row in conn.execute(
            f"""
            SELECT s.osu_id, s.beatmap_id, s.mods, s.score, m.mp_id,
                   m.stage, t.name AS tournament
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            JOIN tournaments t ON t.id = m.tournament_id
            WHERE s.osu_id IN (?, ?) AND s.passed = 1
              AND {valid} AND t.guild_id = ?
            """,
            (a[0], b[0], guild_id),
        ):
            key = (row["beatmap_id"], skill.mod_bucket(row["mods"]))
            mine = best[row["osu_id"]]

            if key not in mine or row["score"] > mine[key][0]:
                mine[key] = (
                    row["score"],
                    where_text(row["tournament"], row["stage"], row["mp_id"]),
                )

    for key in sorted(best[a[0]].keys() & best[b[0]].keys()):
        score_a, where_a = best[a[0]][key]
        score_b, where_b = best[b[0]][key]
        result.shared.append(
            SharedMap(key[0], key[1], score_a, score_b, where_a, where_b)
        )

    return result


def match_label(match: MatchDetail) -> str:
    parts = [match.tournament]

    if match.stage:
        parts.append(match.stage)

    label = " · ".join(parts)

    if match.mp_id:
        return f"[{label}]({MP_URL.format(match.mp_id)})"

    return label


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

    if result.matches:
        embed.add_field(
            name="Direct matches",
            value=(
                f"**{a}** {result.matches_a} - {result.matches_b} **{b}**"
                f"\nMaps won by their teams: {result.maps_a} - "
                f"{result.maps_b}"
            ),
            inline=False,
        )
        lines = []

        for match in result.matches[:5]:
            winner = a if match.a_won else b
            lines.append(
                f"{match_label(match)}\n\u2003**{winner}**'s team won "
                f"{max(match.points_a, match.points_b)}-"
                f"{min(match.points_a, match.points_b)}"
            )

        if len(result.matches) > 5:
            lines.append(f"*…and {len(result.matches) - 5} more in the file*")

        embed.add_field(
            name="Matches", value="\n".join(lines)[:1000], inline=False
        )
    else:
        embed.add_field(
            name="Direct matches",
            value="*They have not faced each other in tracked matches.*",
            inline=False,
        )

    if result.shared:
        embed.add_field(
            name="Same map, same mods (any match)",
            value=(
                f"**{a}** scored higher on {result.common_a}, "
                f"**{b}** on {result.common_b} of {len(result.shared)} "
                "shared maps (ties excluded)"
            ),
            inline=False,
        )

    if result.matches or result.shared:
        embed.set_footer(
            text="Every score and who won what is in the attached file"
        )

    return embed


def _score_text(score: int | None, valid: bool) -> str:
    if score is None:
        return "did not play"

    return f"{score:,}" + ("" if valid else " (not valid)")


def versus_text(result: Versus, titles: dict[int, str] | None = None) -> str:
    """A plain text report: every score and who won what."""

    titles = titles or {}
    a, b = result.a[1], result.b[1]

    def name_of(beatmap_id: int) -> str:
        return titles.get(beatmap_id) or f"Beatmap {beatmap_id}"

    everyone = skill.ratings()
    out = [f"HEAD TO HEAD: {a} vs {b}", "=" * 60, ""]

    for player in (result.a, result.b):
        rating = everyone.get(player[0])

        if rating:
            out.append(
                f"{player[1]}: rating {skill.rating_text(rating)}"
                f" ({rating.tier}), {rating.scores} scores"
            )

    out += [
        "",
        f"Direct matches: {a} {result.matches_a} - {result.matches_b} {b}"
        f"  (maps won by their teams {result.maps_a} - {result.maps_b})",
        "Only valid scores (NoFail + ScoreV2) count towards ratings; "
        "others are marked.",
        "",
        "DIRECT MATCHES",
        "-" * 60,
    ]

    if not result.matches:
        out.append("They have not faced each other in tracked matches.")

    for match in result.matches:
        stage = f" - {match.stage}" if match.stage else ""
        when = f"[{match.played_at[:10]}] " if match.played_at else ""
        winner = a if match.a_won else b
        out.append(f"{when}{match.tournament}{stage}")

        if match.title:
            out.append(f"  {match.title}")

        if match.mp_id:
            out.append(f"  {MP_URL.format(match.mp_id)}")

        out.append(
            f"  Result: {winner}'s team won "
            f"{max(match.points_a, match.points_b)}-"
            f"{min(match.points_a, match.points_b)}"
        )

        for number, game in enumerate(match.games, start=1):
            mods = skill.mod_bucket(game.mods)
            out.append(f"  {number}. {name_of(game.beatmap_id)} [{mods}]")
            out.append(
                f"     {a}: {_score_text(game.score_a, game.valid_a)}"
                f" | {b}: {_score_text(game.score_b, game.valid_b)}"
            )

            notes = []

            if game.winner:
                notes.append(
                    f"{a if game.winner == 'a' else b}'s team won the map"
                )

            if (
                game.score_a is not None
                and game.score_b is not None
                and game.score_a != game.score_b
            ):
                higher = a if game.score_a > game.score_b else b
                notes.append(
                    f"{higher} scored higher by "
                    f"{abs(game.score_a - game.score_b):,}"
                )

            if notes:
                out.append("     -> " + "; ".join(notes))

        out.append("")

    out += [
        "SAME MAP, SAME MODS (best valid score of each, any match)",
        "-" * 60,
    ]

    if not result.shared:
        out.append("No shared maps.")

    for item in result.shared:
        if item.score_a > item.score_b:
            verdict = f"{a} higher by {item.score_a - item.score_b:,}"
        elif item.score_a < item.score_b:
            verdict = f"{b} higher by {item.score_b - item.score_a:,}"
        else:
            verdict = "tie"

        out.append(f"{name_of(item.beatmap_id)} [{item.bucket}]")
        out.append(f"  {a}: {item.score_a:,}  ({item.where_a})")
        out.append(f"  {b}: {item.score_b:,}  ({item.where_b})")
        out.append(f"  -> {verdict}")

    out += [
        "",
        f"Shared maps: {a} higher on {result.common_a}, "
        f"{b} higher on {result.common_b} of {len(result.shared)}.",
    ]

    # Markdown links from the "where" text are noise in a text file.
    import re

    return re.sub(r"\[([^\]]*)\]\((https?://[^)]*)\)", r"\1 \2", "\n".join(out)) + "\n"
