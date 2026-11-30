"""
Numbers for /tournament-profile, computed from the stored matches.

No discord import: everything here reads the database.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from utils import tournaments as db
from utils.tournament_import import (
    player_history,
    stage_rank,
)

# A map only counts for the performance index when at least this many
# players scored on it, otherwise "better than the lobby average" says
# very little.
MIN_LOBBY_SCORES = 4
BEST_MAPS = 3


@dataclass(slots=True)
class ModStats:
    maps: int = 0
    index_sum: float = 0.0
    index_count: int = 0

    @property
    def index(self) -> float | None:
        if not self.index_count:
            return None

        return self.index_sum / self.index_count


@dataclass(slots=True)
class BestMap:
    beatmap_id: int
    index: float
    score: int
    mods: str
    tournament: str


@dataclass(slots=True)
class Profile:
    osu_id: int
    username: str
    tournaments: int = 0
    titles: int = 0
    finals: int = 0
    matches: int = 0
    wins: int = 0
    losses: int = 0
    maps_played: int = 0
    maps_won: int = 0
    maps_decided: int = 0
    accuracy_sum: float = 0.0
    accuracy_count: int = 0
    index_sum: float = 0.0
    index_count: int = 0
    by_mods: dict[str, ModStats] = field(default_factory=dict)
    best_maps: list[BestMap] = field(default_factory=list)
    best_finish: str | None = None
    recent: list[str] = field(default_factory=list)

    @property
    def win_rate(self) -> float | None:
        played = self.wins + self.losses

        return self.wins / played if played else None

    @property
    def map_win_rate(self) -> float | None:
        return (
            self.maps_won / self.maps_decided
            if self.maps_decided
            else None
        )

    @property
    def accuracy(self) -> float | None:
        if not self.accuracy_count:
            return None

        return self.accuracy_sum / self.accuracy_count

    @property
    def index(self) -> float | None:
        if not self.index_count:
            return None

        return self.index_sum / self.index_count


def mod_category(mods: str | None) -> str:
    """
    'HDNF' -> 'HD', 'NF' or '' -> 'NM'. NoFail is ignored: nearly
    every tournament map is played with it.
    """

    text = (mods or "").upper()
    parts = [text[i : i + 2] for i in range(0, len(text), 2)]
    parts = [part for part in parts if part not in ("NF", "SD")]

    return "".join(sorted(parts)) or "NM"


def _finish_text(item) -> tuple[int, str]:
    """(sort key, text) of how far a player got in a tournament."""

    if item.placement == 1:
        return 1000, f"🥇 Winner of {item.name}"

    if item.placement == 2:
        return 900, f"🥈 Runner-up in {item.name}"

    if item.round_reached:
        rank = stage_rank(item.round_reached)
        size = f" (of {item.teams} teams)" if item.teams else ""

        return rank, f"Reached {item.round_reached}{size} in {item.name}"

    return 0, ""


def build_profile(osu_id: int, username: str) -> Profile | None:
    """The tournament profile of a player, or None without history."""

    history = player_history(osu_id)

    if not history:
        return None

    profile = Profile(osu_id=osu_id, username=username)
    profile.tournaments = len(history)

    best_key = 0

    for item in history:
        profile.matches += item.matches
        profile.wins += item.wins
        profile.losses += item.losses

        if item.placement == 1:
            profile.titles += 1

        if item.placement in (1, 2):
            profile.finals += 1

        key, text = _finish_text(item)

        if key > best_key:
            best_key, profile.best_finish = key, text

    profile.recent = [
        f"**{item.name}**"
        + (f" — {item.team}" if item.team else "")
        for item in history[:5]
    ]

    with db.connect() as connection:
        rows = connection.execute(
            """
            SELECT s.beatmap_id, s.score, s.accuracy, s.mods AS score_mods,
                   s.passed, g.mods AS game_mods, g.winner,
                   p.side, m.kind, t.name AS tournament,
                   (
                       SELECT AVG(x.score)
                       FROM tournament_match_scores x
                       WHERE x.match_id = s.match_id
                         AND x.game_id = s.game_id
                         AND x.passed = 1
                   ) AS lobby_average,
                   (
                       SELECT COUNT(*)
                       FROM tournament_match_scores x
                       WHERE x.match_id = s.match_id
                         AND x.game_id = s.game_id
                         AND x.passed = 1
                   ) AS lobby_scores
            FROM tournament_match_scores s
            JOIN tournament_match_games g
                ON g.match_id = s.match_id AND g.game_id = s.game_id
            JOIN tournament_matches m ON m.id = s.match_id
            JOIN tournaments t ON t.id = m.tournament_id
            JOIN tournament_match_players p
                ON p.match_id = s.match_id AND p.osu_id = s.osu_id
            WHERE s.osu_id = ?
            """,
            (osu_id,),
        ).fetchall()

    maps: list[BestMap] = []

    for row in rows:
        profile.maps_played += 1

        if row["accuracy"] is not None and row["passed"]:
            # The API gives accuracy as 0-1.
            profile.accuracy_sum += float(row["accuracy"]) * 100
            profile.accuracy_count += 1

        if row["kind"] == "match" and row["winner"] and row["side"]:
            profile.maps_decided += 1

            if row["winner"] == row["side"]:
                profile.maps_won += 1

        category = mod_category(row["score_mods"] or row["game_mods"])
        stats = profile.by_mods.setdefault(category, ModStats())
        stats.maps += 1

        average = row["lobby_average"]

        if (
            row["passed"]
            and average
            and row["lobby_scores"] >= MIN_LOBBY_SCORES
        ):
            index = row["score"] / average

            profile.index_sum += index
            profile.index_count += 1
            stats.index_sum += index
            stats.index_count += 1

            maps.append(
                BestMap(
                    beatmap_id=row["beatmap_id"],
                    index=index,
                    score=row["score"],
                    mods=category,
                    tournament=row["tournament"],
                )
            )

    maps.sort(key=lambda item: item.index, reverse=True)

    seen: set[int] = set()

    for item in maps:
        if item.beatmap_id in seen:
            continue

        seen.add(item.beatmap_id)
        profile.best_maps.append(item)

        if len(profile.best_maps) >= BEST_MAPS:
            break

    return profile
