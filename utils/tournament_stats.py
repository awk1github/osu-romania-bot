"""
What /tournament-profile shows, computed from the stored history.

Only facts are shown here: results, finishes and the matches
themselves. Per-mod performance is left out on purpose until there is
a proper formula for it.

No discord import: everything here reads the database.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from utils import tournaments as db
from utils.tournament_import import (
    HistoryItem,
    MatchLine,
    match_lines,
    player_history,
    stage_rank,
)

MATCH_URL = "https://osu.ppy.sh/community/matches/{}"


@dataclass(slots=True)
class Profile:
    osu_id: int
    username: str
    history: list[HistoryItem] = field(default_factory=list)
    maps_won: int = 0
    maps_decided: int = 0
    best_finish: str | None = None

    @property
    def tournaments(self) -> int:
        return len(self.history)

    @property
    def titles(self) -> int:
        return sum(1 for item in self.history if item.placement == 1)

    @property
    def finals(self) -> int:
        return sum(
            1 for item in self.history if item.placement in (1, 2)
        )

    @property
    def matches(self) -> int:
        return sum(item.matches for item in self.history)

    @property
    def wins(self) -> int:
        return sum(item.wins for item in self.history)

    @property
    def losses(self) -> int:
        return sum(item.losses for item in self.history)

    @property
    def listed(self) -> int:
        return sum(item.listed for item in self.history)

    @property
    def win_rate(self) -> float | None:
        played = self.wins + self.losses

        return self.wins / played if played else None

    @property
    def map_win_rate(self) -> float | None:
        if not self.maps_decided:
            return None

        return self.maps_won / self.maps_decided


def finish_text(item: HistoryItem, with_name: bool = False) -> tuple[int, str]:
    """(sort key, text) describing how far a player got."""

    where = f" in {item.name}" if with_name else ""

    if item.placement == 1:
        return 1000, f"🥇 Winner{where}"

    if item.placement == 2:
        return 900, f"🥈 Runner-up{where}"

    if item.round_reached:
        size = f" (of {item.teams} teams)" if item.teams else ""

        return (
            stage_rank(item.round_reached),
            f"Reached {item.round_reached}{size}{where}",
        )

    return 0, ""


def build_profile(osu_id: int, username: str) -> Profile | None:
    """The tournament profile of a player, or None without history."""

    history = player_history(osu_id)

    if not history:
        return None

    profile = Profile(osu_id=osu_id, username=username, history=history)

    best_key = 0

    for item in history:
        key, text = finish_text(item, with_name=True)

        if key > best_key:
            best_key, profile.best_finish = key, text

    with db.connect() as connection:
        row = connection.execute(
            """
            SELECT
                SUM(CASE WHEN g.winner = p.side THEN 1 ELSE 0 END) AS won,
                COUNT(*) AS decided
            FROM tournament_match_scores s
            JOIN tournament_match_games g
                ON g.match_id = s.match_id AND g.game_id = s.game_id
            JOIN tournament_matches m ON m.id = s.match_id
            JOIN tournament_match_players p
                ON p.match_id = s.match_id AND p.osu_id = s.osu_id
            WHERE s.osu_id = ?
              AND m.kind = 'match'
              AND g.winner IS NOT NULL
              AND p.side IS NOT NULL
            """,
            (osu_id,),
        ).fetchone()

    profile.maps_won = row["won"] or 0
    profile.maps_decided = row["decided"] or 0

    return profile


# --------------------------------------------------
# MATCH LISTS
# --------------------------------------------------

def _month(played_at: str | None) -> str:
    if not played_at:
        return "??-????"

    try:
        moment = datetime.fromisoformat(played_at)
    except ValueError:
        return "??-????"

    return f"{moment.month:02d}-{moment.year}"


def match_list_text(lines: list[MatchLine]) -> str:
    """
    A plain text list of matches, one per line:

        11-2026 - RSC2: (awky) vs (Sincool) ----- https://osu.ppy.sh/...

    Matches the player was listed for but did not play say so.
    """

    out = []

    for line in lines:
        title = line.name or line.tournament

        text = (
            f"{_month(line.played_at)} - {title} ----- "
            f"{MATCH_URL.format(line.mp_id)}"
        )

        if not line.played:
            text += " (listed, did not play)"

        out.append(text)

    return "\n".join(out) + ("\n" if out else "")


def match_line_text(line: MatchLine) -> str:
    """One match as a line of an embed."""

    link = f"[mp]({MATCH_URL.format(line.mp_id)})"
    stage = line.stage or "Match"

    if line.kind == "qualifier":
        return f"`{stage}` lobby — {line.maps} map(s) · {link}"

    teams = (
        f"{line.team_a} vs {line.team_b}"
        if line.team_a and line.team_b
        else (line.name or "match")
    )

    if not line.played:
        return (
            f"`{stage}` {teams} — listed, did not play · {link}"
        )

    if line.points_a is None or line.points_b is None:
        return f"`{stage}` {teams} · {link}"

    symbol = {"W": "✅", "L": "❌"}.get(line.result or "", "➖")

    return (
        f"{symbol} `{stage}` {teams} — "
        f"**{line.points_a}-{line.points_b}** · {link}"
    )


def chunk_lines(lines: list[str], limit: int = 1000) -> list[str]:
    """Group lines into blocks that fit an embed field."""

    chunks: list[str] = []
    current: list[str] = []
    length = 0

    for line in lines:
        added = len(line) + (1 if current else 0)

        if current and length + added > limit:
            chunks.append("\n".join(current))
            current, length, added = [], 0, len(line)

        current.append(line)
        length += added

    if current:
        chunks.append("\n".join(current))

    return chunks
