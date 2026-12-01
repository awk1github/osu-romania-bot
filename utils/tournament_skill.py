"""
Skill rating from every stored tournament score.

A player's rating answers: "how high do you score on a map compared
to everyone else who played it, once you take into account how strong
those other players were?"

The model, on the logarithm of the score (so +0.10 means 10% more):

    ln(score) = map level + player skill + noise

where a "map" is one beatmap with one mod combination (NM, HD, HR,
DT, ...). The map level is what the typical player scores there, so
a long map or an easy one does not give anybody an advantage. The
levels and skills are fitted together, which means a map that only
strong players were given does not make its players look weak, and
beating a strong field is worth more than beating a weak one. This
is not "compared to your lobby": every score ever stored on the same
map counts.

Skills are shrunk towards the average: with few scores the rating
stays near 1000 and moves away only as the evidence grows. Scores
where the player failed the map are left out (a fail says little
about skill and a lot about a lobby's rules).

No discord import: everything here reads the database.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from utils import tournaments as db

# A map needs this many different players before it is used.
MIN_PLAYERS_PER_MAP = 6

# Shrinkage: a player's skill counts as if this many average scores
# were added to their own. Bigger = slower to trust few scores.
PRIOR_SCORES = 12.0
MOD_PRIOR_SCORES = 8.0

# Below this many scores a rating is shown as provisional.
PROVISIONAL_BELOW = 30

# Rating scale: 1000 is the average player, +200 per standard
# deviation of the (well measured) players.
CENTER = 1000
SPREAD = 200

ITERATIONS = 40

# Tiers by rating. Each tier holds four divisions of 25 points
# (1 is the lowest, 4 the highest); Grandmaster has no divisions.
# Silver starts at 900 and a full tier is 100 points from there, so
# a tier still means the same thing as more tournaments arrive
# (roughly: Bronze is the lower third, Gold the middle, Master the
# top 7% and Grandmaster the top 2%). Provisional ratings are
# Unranked.
DIVISION_POINTS = 25
DIVISIONS = 4
TIER_STARTS = [
    ("Silver", 900),
    ("Gold", 1000),
    ("Platinum", 1100),
    ("Diamond", 1200),
    ("Master", 1300),
]
GRANDMASTER = ("Grandmaster", 1400)
BRONZE_TOP = 900  # Bronze 4 ends here; Bronze 1 has no lower limit
UNRANKED = "Unranked"


def _build_floors() -> list[tuple[int, str]]:
    floors: list[tuple[int, str]] = [(-10**9, "Bronze 1")]

    for division in range(2, DIVISIONS + 1):
        floors.append(
            (
                BRONZE_TOP - (DIVISIONS - division + 1) * DIVISION_POINTS,
                f"Bronze {division}",
            )
        )

    for name, start in TIER_STARTS:
        for division in range(1, DIVISIONS + 1):
            floors.append(
                (start + (division - 1) * DIVISION_POINTS, f"{name} {division}")
            )

    floors.append((GRANDMASTER[1], GRANDMASTER[0]))

    return floors


# (lowest rating, name), lowest first.
TIER_FLOORS = _build_floors()


# Share of the established Romanian players in each tier, lowest
# first. Tiers follow the actual players of the scene instead of a
# fixed scale: 1000 is just the average of the scores the bot has,
# and a pool full of 4 digit players puts a decent player near it.
TIER_SHARES = [
    ("Bronze", 24),
    ("Silver", 21),
    ("Gold", 18),
    ("Platinum", 14),
    ("Diamond", 10),
    ("Master", 8),
]  # Grandmaster is whoever is left: the top 5%

# Below this many established players the fixed scale above is used.
MIN_PLAYERS_FOR_PERCENTILES = 20


def percentile_floors(values: list[int]) -> list[tuple[int, str]]:
    """
    Tier floors from the ratings of established players: every tier
    gets its share of them, split into four equal divisions.
    """

    ordered = sorted(values)
    count = len(ordered)
    floors: list[tuple[int, str]] = [(-10**9, "Bronze 1")]
    done = 0.0

    for name, share in TIER_SHARES:
        for division in range(1, DIVISIONS + 1):
            if name == "Bronze" and division == 1:
                done += share / DIVISIONS
                continue

            index = min(count - 1, int(count * done / 100))
            floor = ordered[index]

            if floors and floor < floors[-1][0]:
                floor = floors[-1][0]

            floors.append((floor, f"{name} {division}"))
            done += share / DIVISIONS

    floors.append(
        (max(ordered[min(count - 1, int(count * done / 100))], floors[-1][0]),
         GRANDMASTER[0])
    )

    return floors


def current_floors() -> list[tuple[int, str]]:
    """The tier floors in use (percentile based once there is data)."""

    return _cache.get("floors") or TIER_FLOORS  # type: ignore[return-value]


def tier_of(
    rating: int,
    provisional: bool = False,
    floors: list[tuple[int, str]] | None = None,
) -> str:
    if provisional:
        return UNRANKED

    floors = floors or current_floors()
    name = floors[0][1]

    for floor, label in floors:
        if rating >= floor:
            name = label

    return name


def next_tier_of(
    rating: int,
    floors: list[tuple[int, str]] | None = None,
) -> tuple[str, int] | None:
    """(name, points still needed) of the next division, if any."""

    for floor, label in floors or current_floors():
        if rating < floor:
            return label, floor - rating

    return None


def tier_starts(
    floors: list[tuple[int, str]] | None = None,
) -> list[tuple[str, int]]:
    """(tier name, rating where its first division starts)."""

    result = []

    for floor, label in floors or current_floors():
        name = label.split(" ")[0]

        if label.endswith((" 1", "Grandmaster")) and name != "Bronze":
            result.append((name, floor))

    return result


# --------------------------------------------------
# VALID SCORES
# --------------------------------------------------

# Tournament standard: NoFail and ScoreV2 on, only maps of the pool. ScoreV2 scores stay
# around one million; HDHRDT together reach about 1.26 million (a bit
# more with spin bonus), so anything above 1.3 million was set under
# another scoring and would wreck the ratings.
MAX_VALID_SCORE = 1_300_000


# A pool smaller than this is taken as a misread tab, not a real pool.
MIN_POOL_SIZE = 8


def valid_sql(conn, alias: str = "s") -> str:
    """
    An SQL condition keeping only valid scores of the given alias.

    Valid means NoFail on, a sane score, and, when the tournament has
    a stored mappool, a map of that pool in a match (not a warmup).
    V2 is only required once the stored data shows it at all (when no
    score carries the V2 mod, the API simply does not report it and
    requiring it would throw everything away).
    """

    parts = [
        f"{alias}.mods LIKE '%NF%'",
        f"{alias}.score <= {MAX_VALID_SCORE}",
    ]

    if conn.execute(
        "SELECT 1 FROM tournament_match_scores "
        "WHERE mods LIKE '%V2%' LIMIT 1"
    ).fetchone():
        parts.append(f"{alias}.mods LIKE '%V2%'")

    if conn.execute(
        "SELECT 1 FROM tournament_pool_maps LIMIT 1"
    ).fetchone():
        parts.append(
            f"""NOT EXISTS (
                SELECT 1 FROM tournament_matches mm
                WHERE mm.id = {alias}.match_id AND mm.kind = 'match'
                  AND (
                      SELECT COUNT(DISTINCT pp.beatmap_id)
                      FROM tournament_pool_maps pp
                      WHERE pp.tournament_id = mm.tournament_id
                  ) >= {MIN_POOL_SIZE}
                  AND NOT EXISTS (
                      SELECT 1 FROM tournament_pool_maps pp
                      WHERE pp.tournament_id = mm.tournament_id
                        AND pp.beatmap_id = {alias}.beatmap_id
                  )
            )"""
        )

    return "(" + " AND ".join(parts) + ")"


def ignored_scores() -> int:
    """How many stored scores are not valid and so are not counted."""

    with db.connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM tournament_match_scores s WHERE NOT "
            + valid_sql(conn)
        ).fetchone()[0]


# Mods that do not change what a score means.
_IGNORED_MODS = {"NF", "SD", "PF", "TD", "MR", "CL"}
_KNOWN = ["EZ", "HD", "HR", "DT", "HT", "FL", "SO"]


def mod_bucket(mods: str | None) -> str:
    """'NM', 'HD', 'HRDT', ... from stored mods text such as 'HDNFNC'."""

    text = (mods or "").upper().replace("NC", "DT")
    found = [m for m in _KNOWN if m in text]

    return "".join(found) or "NM"


@dataclass(slots=True)
class Rating:
    osu_id: int
    scores: int
    maps: int
    skill: float  # shrunk, ln-score units
    rating: int
    provisional: bool
    # mod bucket -> (scores, % above / below what the rating predicts)
    mods: dict[str, tuple[int, float]] = field(default_factory=dict)

    @property
    def tier(self) -> str:
        return tier_of(self.rating, self.provisional)


@dataclass(slots=True)
class Ratings:
    by_player: dict[int, Rating]
    scores_used: int
    maps_used: int
    # What the fit was made of, for explaining a rating.
    levels: dict[tuple[int, str], float] = field(default_factory=dict)
    maps: dict[tuple[int, str], dict[int, float]] = field(
        default_factory=dict
    )
    mean: float = 0.0
    spread: float = 1.0
    noise: float = 0.1

    def get(self, osu_id: int) -> Rating | None:
        return self.by_player.get(osu_id)


def fit(
    rows: list[tuple[int, int, str, int]],
) -> Ratings:
    """
    rows: (osu_id, beatmap_id, mods text, score) of passed scores.
    """

    # ---- keep only maps with enough different players ---------------

    grouped: dict[tuple[int, str], dict[int, float]] = {}

    for osu_id, beatmap_id, mods, score in rows:
        if score <= 0:
            continue

        key = (beatmap_id, mod_bucket(mods))
        value = math.log(score)
        best = grouped.setdefault(key, {})

        # Several scores by one player on one map: the best one.
        if osu_id not in best or value > best[osu_id]:
            best[osu_id] = value

    maps = [
        (key, players)
        for key, players in grouped.items()
        if len(players) >= MIN_PLAYERS_PER_MAP
    ]

    if not maps:
        return Ratings({}, 0, 0)

    skill: dict[int, float] = {}
    count: dict[int, int] = {}

    for _, players in maps:
        for osu_id in players:
            skill[osu_id] = 0.0
            count[osu_id] = count.get(osu_id, 0) + 1

    level = [0.0] * len(maps)

    # ---- alternate: map levels, then (shrunk) player skills ---------

    for _ in range(ITERATIONS):
        for index, (_, players) in enumerate(maps):
            level[index] = sum(
                value - skill[osu_id] for osu_id, value in players.items()
            ) / len(players)

        total: dict[int, float] = {osu_id: 0.0 for osu_id in skill}

        for index, (_, players) in enumerate(maps):
            for osu_id, value in players.items():
                total[osu_id] += value - level[index]

        for osu_id in skill:
            skill[osu_id] = total[osu_id] / (count[osu_id] + PRIOR_SCORES)

    # ---- scale to a rating ------------------------------------------

    solid = [skill[o] for o in skill if count[o] >= PROVISIONAL_BELOW]
    pool = solid if len(solid) >= 5 else list(skill.values())
    mean = sum(pool) / len(pool)
    spread = math.sqrt(sum((s - mean) ** 2 for s in pool) / len(pool))
    spread = spread or 1.0

    # ---- per-mod strengths: what is left over ------------------------

    residual: dict[int, dict[str, list[float]]] = {}

    for index, ((_, bucket), players) in enumerate(maps):
        for osu_id, value in players.items():
            residual.setdefault(osu_id, {}).setdefault(bucket, []).append(
                value - level[index] - skill[osu_id]
            )

    by_player = {}

    for osu_id, theta in skill.items():
        per_mod = {}
        buckets = residual.get(osu_id, {})
        everything = [v for values in buckets.values() for v in values]

        # Shrinking the skill leaves some of it in every residual:
        # measure each mod against the player's own average instead.
        own = sum(everything) / len(everything) if everything else 0.0

        for bucket, values in buckets.items():
            n = len(values)
            shrunk = sum(v - own for v in values) / (n + MOD_PRIOR_SCORES)
            per_mod[bucket] = (n, (math.exp(shrunk) - 1) * 100)

        by_player[osu_id] = Rating(
            osu_id=osu_id,
            scores=count[osu_id],
            maps=count[osu_id],
            skill=theta,
            rating=round(CENTER + SPREAD * (theta - mean) / spread),
            provisional=count[osu_id] < PROVISIONAL_BELOW,
            mods=per_mod,
        )

    squares = [
        (value - level[index] - skill[osu_id]) ** 2
        for index, (_, players) in enumerate(maps)
        for osu_id, value in players.items()
    ]

    return Ratings(
        by_player,
        sum(count.values()),
        len(maps),
        levels={key: level[i] for i, (key, _) in enumerate(maps)},
        maps={key: players for key, players in maps},
        mean=mean,
        spread=spread,
        noise=math.sqrt(sum(squares) / max(1, len(squares))),
    )


# --------------------------------------------------
# DATABASE
# --------------------------------------------------

_cache: dict[str, object] = {"key": None, "ratings": None}


def load_rows(
    before: str | None = None,
) -> list[tuple[int, int, str, int]]:
    """
    Passed scores for the fit. With `before` (an ISO timestamp) only
    those of matches played earlier, to see how ratings looked then.
    """

    with db.connect() as conn:
        query = (
            "SELECT s.osu_id, s.beatmap_id, s.mods, s.score "
            "FROM tournament_match_scores s "
        )
        args: tuple = ()
        valid = valid_sql(conn)

        if before:
            query += (
                "JOIN tournament_matches m ON m.id = s.match_id "
                f"WHERE s.passed = 1 AND s.score > 0 AND {valid} "
                "AND m.played_at < ?"
            )
            args = (before,)
        else:
            query += f"WHERE s.passed = 1 AND s.score > 0 AND {valid}"

        return [
            (r["osu_id"], r["beatmap_id"], r["mods"] or "", r["score"])
            for r in conn.execute(query, args)
        ]


def _floors_for(fitted: Ratings) -> list[tuple[int, str]]:
    """Percentile floors from established Romanian players, if enough."""

    names = romanian_names()
    established = [
        r.rating
        for osu_id, r in fitted.by_player.items()
        if osu_id in names
        and not r.provisional
        and r.scores >= LEADERBOARD_MIN_SCORES
    ]

    if len(established) < MIN_PLAYERS_FOR_PERCENTILES:
        return TIER_FLOORS

    return percentile_floors(established)


def ratings() -> Ratings:
    """All ratings; refitted only when the stored scores changed."""

    with db.connect() as conn:
        key = tuple(
            conn.execute(
                "SELECT COUNT(*), COALESCE(MAX(id), 0) "
                "FROM tournament_match_scores"
            ).fetchone()
        )

    if _cache["key"] != key:
        fitted = fit(load_rows())
        _cache["ratings"] = fitted
        _cache["key"] = key
        _cache["floors"] = _floors_for(fitted)

    return _cache["ratings"]  # type: ignore[return-value]


def player_rating(osu_id: int) -> Rating | None:
    return ratings().get(osu_id)


# --------------------------------------------------
# LEADERBOARD
# --------------------------------------------------

# Scores needed to appear on the leaderboard at all.
LEADERBOARD_MIN_SCORES = 5

HOME_COUNTRY = "RO"


def rating_text(rating: Rating) -> str:
    """'1034*' for a provisional rating (still subject to change)."""

    return f"{rating.rating}{'*' if rating.provisional else ''}"


def romanian_names() -> dict[int, str]:
    """osu id -> username of every Romanian player the bot knows."""

    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT osu_id, osu_username FROM tournament_match_players
            WHERE country_code = ?
            UNION
            SELECT osu_id, osu_username FROM osu_accounts
            UNION
            SELECT osu_id, osu_username FROM osu_counties
            """,
            (HOME_COUNTRY,),
        ).fetchall()

    names: dict[int, str] = {}

    for row in rows:
        names.setdefault(row["osu_id"], row["osu_username"])

    for osu_id in db.foreign_ids():
        names.pop(osu_id, None)

    return names


def leaderboard() -> list[tuple[int, str, Rating]]:
    """(place, username, rating) of Romanian players, best first."""

    everyone = ratings()
    rows = []

    for osu_id, username in romanian_names().items():
        rating = everyone.get(osu_id)

        if rating and rating.scores >= LEADERBOARD_MIN_SCORES:
            rows.append((username, rating))

    rows.sort(key=lambda item: (-item[1].rating, -item[1].scores))

    return [
        (place, username, rating)
        for place, (username, rating) in enumerate(rows, start=1)
    ]


# --------------------------------------------------
# EXPLAINING A RATING
# --------------------------------------------------

@dataclass(slots=True)
class BestScore:
    beatmap_id: int
    bucket: str
    score: int
    # % above what the player's rating predicts on this map
    above_expected: float
    # % above the typical score on this map
    above_typical: float
    place: int
    field: int


def best_scores(
    all_ratings: Ratings,
    osu_id: int,
    limit: int = 5,
) -> list[BestScore]:
    """The scores that beat the player's own rating by the most."""

    rating = all_ratings.get(osu_id)

    if rating is None:
        return []

    found = []

    for key, players in all_ratings.maps.items():
        if osu_id not in players:
            continue

        value = players[osu_id]
        level = all_ratings.levels[key]
        place = 1 + sum(1 for v in players.values() if v > value)

        found.append(
            BestScore(
                beatmap_id=key[0],
                bucket=key[1],
                score=round(math.exp(value)),
                above_expected=(math.exp(value - level - rating.skill) - 1)
                * 100,
                above_typical=(math.exp(value - level) - 1) * 100,
                place=place,
                field=len(players),
            )
        )

    found.sort(key=lambda item: -item.above_expected)

    return found[:limit]


@dataclass(slots=True)
class Details:
    rating: Rating
    maps: int
    tournaments: int
    # +/- on the rating: about two out of three times the true value
    # is within this.
    margin: int
    # Average rating of the others on the maps this player played.
    field_rating: int
    # Share of the rated players (30+ scores) this player is above.
    percentile: float | None
    next_tier: str | None
    points_to_next: int | None


def details(all_ratings: Ratings, osu_id: int) -> Details | None:
    rating = all_ratings.get(osu_id)

    if rating is None:
        return None

    mine = [
        (key, players)
        for key, players in all_ratings.maps.items()
        if osu_id in players
    ]

    others = [
        all_ratings.by_player[o].skill
        for _, players in mine
        for o in players
        if o != osu_id and o in all_ratings.by_player
    ]
    field = (
        sum(others) / len(others) if others else all_ratings.mean
    )
    field_rating = round(
        CENTER + SPREAD * (field - all_ratings.mean) / all_ratings.spread
    )

    # One score tells about noise (sd) log units; skill is a shrunk mean.
    n = rating.scores
    sd = all_ratings.noise * math.sqrt(n) / (n + PRIOR_SCORES)
    margin = round(SPREAD * sd / all_ratings.spread)

    established = sorted(
        r.rating
        for r in all_ratings.by_player.values()
        if not r.provisional
    )
    percentile = None

    if len(established) >= 5 and not rating.provisional:
        below = sum(1 for value in established if value < rating.rating)
        percentile = 100 * below / len(established)

    following = next_tier_of(rating.rating)
    next_tier, points = following if following else (None, None)

    return Details(
        rating=rating,
        maps=len(mine),
        tournaments=tournaments_played(osu_id),
        margin=margin,
        field_rating=field_rating,
        percentile=percentile,
        next_tier=next_tier,
        points_to_next=points,
    )


def tournaments_played(osu_id: int) -> int:
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT COUNT(DISTINCT m.tournament_id) AS n
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            WHERE s.osu_id = ?
            """,
            (osu_id,),
        ).fetchone()

    return int(row["n"] or 0)


def score_context(osu_id: int, beatmap_id: int, score: int) -> str | None:
    """Name of the tournament a score was set in."""

    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT t.name, m.stage
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            JOIN tournaments t ON t.id = m.tournament_id
            WHERE s.osu_id = ? AND s.beatmap_id = ? AND s.score >= ?
            ORDER BY s.score
            LIMIT 1
            """,
            (osu_id, beatmap_id, score - 1),
        ).fetchone()

    return row["name"] if row else None
