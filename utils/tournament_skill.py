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

# Tiers by rating: fixed steps of half a standard deviation from the
# average, so a tier means the same thing as more tournaments arrive
# (roughly: Bronze is the lower third, Gold the middle, Master the top
# 7% and Grandmaster the top 2%). Provisional ratings are Unranked.
TIERS = [
    (1400, "Grandmaster"),
    (1300, "Master"),
    (1200, "Diamond"),
    (1100, "Platinum"),
    (1000, "Gold"),
    (900, "Silver"),
]
LOWEST_TIER = "Bronze"
UNRANKED = "Unranked"


def tier_of(rating: int, provisional: bool = False) -> str:
    if provisional:
        return UNRANKED

    for floor, name in TIERS:
        if rating >= floor:
            return name

    return LOWEST_TIER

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

    return Ratings(by_player, sum(count.values()), len(maps))


# --------------------------------------------------
# DATABASE
# --------------------------------------------------

_cache: dict[str, object] = {"key": None, "ratings": None}


def load_rows() -> list[tuple[int, int, str, int]]:
    with db.connect() as conn:
        return [
            (r["osu_id"], r["beatmap_id"], r["mods"] or "", r["score"])
            for r in conn.execute(
                """
                SELECT osu_id, beatmap_id, mods, score
                FROM tournament_match_scores
                WHERE passed = 1 AND score > 0
                """
            )
        ]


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
        _cache["ratings"] = fit(load_rows())
        _cache["key"] = key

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
