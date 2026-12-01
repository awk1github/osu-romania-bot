"""
Statistics of mappools: per tournament and over all stored data.

Scores are the valid ones (NoFail, ScoreV2, inside the pool of a
match); every player who played the map counts, Romanian or not.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import discord

from utils import tournament_skill as skill
from utils import tournaments as db

MP_URL = "https://osu.ppy.sh/mp/{}"
MIN_PLAYS_FOR_AVERAGE = 8
SLOT_ORDER = ["NM", "EZ", "HD", "HR", "DT", "HT", "FL", "FM", "CM", "TB"]


def slot_tag(slot: str | None) -> str:
    """'NM' for 'NM3'; '?' when the sheet gave no slot."""

    match = re.match(r"[A-Z]+", (slot or "").upper())

    return match.group(0) if match else "?"


def slot_key(slot: str | None) -> tuple[int, int]:
    tag = slot_tag(slot)
    number = re.search(r"\d+", slot or "")

    return (
        SLOT_ORDER.index(tag) if tag in SLOT_ORDER else len(SLOT_ORDER),
        int(number.group(0)) if number else 0,
    )


def short_score(value: float) -> str:
    return f"{value / 1000:,.0f}k" if value >= 10_000 else f"{value:,.0f}"


# --------------------------------------------------
# LABELS
# --------------------------------------------------

def set_label(tournament_id: int, label: str | None) -> None:
    with db.connect() as conn:
        if label:
            conn.execute(
                "INSERT INTO tournament_pool_info (tournament_id, label)"
                " VALUES (?, ?) ON CONFLICT (tournament_id)"
                " DO UPDATE SET label = excluded.label",
                (tournament_id, label.strip()[:60]),
            )
        else:
            conn.execute(
                "DELETE FROM tournament_pool_info WHERE tournament_id = ?",
                (tournament_id,),
            )

        conn.commit()


def get_label(tournament_id: int) -> str | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT label FROM tournament_pool_info WHERE tournament_id = ?",
            (tournament_id,),
        ).fetchone()

    return row["label"] if row else None


# --------------------------------------------------
# ONE TOURNAMENT
# --------------------------------------------------

@dataclass(slots=True)
class MapStat:
    beatmap_id: int
    stage: str
    slot: str | None
    plays: int = 0
    players: int = 0
    average: float = 0.0
    best: int = 0
    best_player: str = ""
    best_mp: int | None = None
    best_stage: str | None = None


@dataclass(slots=True)
class TournamentPool:
    maps: list[MapStat] = field(default_factory=list)
    label: str | None = None
    scores: int = 0
    # slot tag -> (maps, plays, average score)
    slots: dict[str, tuple[int, int, float]] = field(default_factory=dict)

    @property
    def stages(self) -> list[str]:
        seen: list[str] = []

        for item in self.maps:
            if item.stage not in seen:
                seen.append(item.stage)

        return seen


def tournament_pool(tournament_id: int) -> TournamentPool:
    result = TournamentPool(label=get_label(tournament_id))

    with db.connect() as conn:
        pool = conn.execute(
            "SELECT stage, slot, beatmap_id FROM tournament_pool_maps"
            " WHERE tournament_id = ?",
            (tournament_id,),
        ).fetchall()

        if not pool:
            return result

        rows = conn.execute(
            f"""
            SELECT s.beatmap_id, s.score, s.osu_id, m.mp_id, m.stage,
                   COALESCE(p.osu_username, CAST(s.osu_id AS TEXT)) AS name
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            LEFT JOIN tournament_match_players p
                ON p.match_id = s.match_id AND p.osu_id = s.osu_id
            WHERE m.tournament_id = ? AND s.passed = 1
              AND {skill.valid_sql(conn)}
            """,
            (tournament_id,),
        ).fetchall()

    by_map: dict[int, list] = {}

    for row in rows:
        by_map.setdefault(row["beatmap_id"], []).append(row)

    for item in pool:
        scores = by_map.get(item["beatmap_id"], [])
        stat = MapStat(item["beatmap_id"], item["stage"], item["slot"])

        if scores:
            top = max(scores, key=lambda r: r["score"])
            stat.plays = len(scores)
            stat.players = len({r["osu_id"] for r in scores})
            stat.average = sum(r["score"] for r in scores) / len(scores)
            stat.best = top["score"]
            stat.best_player = top["name"]
            stat.best_mp = top["mp_id"]
            stat.best_stage = top["stage"]

        result.maps.append(stat)

    result.maps.sort(
        key=lambda m: (m.stage == "", m.stage, *slot_key(m.slot), m.beatmap_id)
    )
    result.scores = sum(m.plays for m in result.maps)

    totals: dict[str, list[float]] = {}

    for stat in result.maps:
        entry = totals.setdefault(slot_tag(stat.slot), [0, 0, 0.0])
        entry[0] += 1
        entry[1] += stat.plays
        entry[2] += stat.average * stat.plays

    result.slots = {
        tag: (int(maps), int(plays), total / plays if plays else 0.0)
        for tag, (maps, plays, total) in totals.items()
    }

    return result


def map_line(stat: MapStat, titles: dict[int, str] | None) -> str:
    title = (titles or {}).get(stat.beatmap_id) or f"Beatmap {stat.beatmap_id}"
    slot = f"`{stat.slot}` " if stat.slot else ""
    text = f"{slot}[{title[:60]}](https://osu.ppy.sh/b/{stat.beatmap_id})"

    if not stat.plays:
        return text + " — *no scores yet*"

    best = f"**{stat.best:,}** ({stat.best_player}"

    if stat.best_mp:
        best += f" · [match]({MP_URL.format(stat.best_mp)})"

    best += ")"

    return (
        f"{text}\n {stat.plays} plays by {stat.players} players · "
        f"avg {stat.average:,.0f} · best {best}"
    )


def slots_text(slots: dict[str, tuple[int, int, float]]) -> str:
    ordered = sorted(slots.items(), key=lambda item: slot_key(item[0]))

    return "  ".join(
        f"`{tag}` {short_score(avg)}" for tag, (_, plays, avg) in ordered if plays
    )


def pool_embed(
    name: str,
    pool: TournamentPool,
    stage: str | None,
    titles: dict[int, str] | None = None,
) -> discord.Embed:
    shown = [m for m in pool.maps if stage is None or m.stage == stage]
    heading = f"🎼 Pool: {name}" + (f" · {stage}" if stage else "")
    embed = discord.Embed(title=heading[:256], color=discord.Color.purple()
                          if hasattr(discord.Color, "purple") else None)
    lines = [map_line(m, titles) for m in shown]
    text = ""
    used = 0

    for line in lines:
        if len(text) + len(line) + 2 > 3400:
            break

        text += line + "\n\n"
        used += 1

    if used < len(lines):
        text += f"*…and {len(lines) - used} more*"

    embed.description = text.strip() or "*No maps stored.*"
    info = [f"{len(pool.maps)} maps", f"{pool.scores:,} valid scores"]

    if pool.label:
        info.insert(0, f"📅 {pool.label}")

    embed.add_field(name="Pool", value=" · ".join(info), inline=False)

    if pool.slots and slots_text(pool.slots):
        embed.add_field(
            name="Average score by slot",
            value=slots_text(pool.slots),
            inline=False,
        )

    embed.set_footer(text="Valid scores of every player in the tournament")

    return embed


def listed_ids(pool: TournamentPool, stage: str | None, limit: int = 15) -> list[int]:
    return [
        m.beatmap_id
        for m in pool.maps
        if stage is None or m.stage == stage
    ][:limit]


# --------------------------------------------------
# ALL DATA
# --------------------------------------------------

@dataclass(slots=True)
class GlobalMap:
    beatmap_id: int
    pools: int  # tournaments whose pool holds the map
    plays: int = 0
    players: int = 0
    average: float = 0.0
    best: int = 0
    best_player: str = ""
    best_mp: int | None = None
    best_tournament: str = ""


@dataclass(slots=True)
class GlobalPools:
    tournaments: int = 0
    maps: list[GlobalMap] = field(default_factory=list)
    scores: int = 0
    slots: dict[str, tuple[int, int, float]] = field(default_factory=dict)
    labeled: list[tuple[int, str, str]] = field(default_factory=list)


def global_pools(guild_id: "db.Scope | int") -> GlobalPools:
    scope = db.as_scope(guild_id)
    guild_id = scope.guild_id
    extra = db.scope_extra(scope, "t.id")
    result = GlobalPools()

    with db.connect() as conn:
        pool = conn.execute(
            f"""
            SELECT pm.tournament_id, pm.beatmap_id, pm.slot
            FROM tournament_pool_maps pm
            JOIN tournaments t ON t.id = pm.tournament_id
            WHERE t.guild_id = ?{extra}
            """,
            (guild_id,),
        ).fetchall()

        if not pool:
            return result

        result.tournaments = len({r["tournament_id"] for r in pool})

        result.labeled = [
            (r["id"], r["name"], r["label"])
            for r in conn.execute(
                "SELECT t.id, t.name, i.label FROM tournament_pool_info i"
                " JOIN tournaments t ON t.id = i.tournament_id"
                " WHERE t.guild_id = ?" + extra + " ORDER BY t.id DESC",
                (guild_id,),
            )
        ]

        rows = conn.execute(
            f"""
            SELECT s.beatmap_id, s.score, s.osu_id, m.tournament_id,
                   m.mp_id, t.name AS tournament,
                   COALESCE(p.osu_username, CAST(s.osu_id AS TEXT)) AS name
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            JOIN tournaments t ON t.id = m.tournament_id
            LEFT JOIN tournament_match_players p
                ON p.match_id = s.match_id AND p.osu_id = s.osu_id
            WHERE t.guild_id = ?{extra} AND s.passed = 1
              AND {skill.valid_sql(conn)}
              AND s.beatmap_id IN (
                  SELECT beatmap_id FROM tournament_pool_maps
              )
            """,
            (guild_id,),
        ).fetchall()

    pools_of: dict[int, set[int]] = {}

    for row in pool:
        pools_of.setdefault(row["beatmap_id"], set()).add(
            row["tournament_id"]
        )

    by_map: dict[int, list] = {}

    for row in rows:
        by_map.setdefault(row["beatmap_id"], []).append(row)

    for beatmap_id, tournaments in pools_of.items():
        item = GlobalMap(beatmap_id, len(tournaments))
        scores = by_map.get(beatmap_id, [])

        if scores:
            top = max(scores, key=lambda r: r["score"])
            item.plays = len(scores)
            item.players = len({r["osu_id"] for r in scores})
            item.average = sum(r["score"] for r in scores) / len(scores)
            item.best = top["score"]
            item.best_player = top["name"]
            item.best_mp = top["mp_id"]
            item.best_tournament = top["tournament"]

        result.maps.append(item)

    result.scores = sum(m.plays for m in result.maps)

    # Average score per slot type, from each tournament's own slots.
    totals: dict[str, list[float]] = {}
    by_tournament_map: dict[tuple[int, int], list[int]] = {}

    for row in rows:
        by_tournament_map.setdefault(
            (row["tournament_id"], row["beatmap_id"]), []
        ).append(row["score"])

    for row in pool:
        scores = by_tournament_map.get(
            (row["tournament_id"], row["beatmap_id"]), []
        )
        entry = totals.setdefault(slot_tag(row["slot"]), [0, 0, 0.0])
        entry[0] += 1
        entry[1] += len(scores)
        entry[2] += sum(scores)

    result.slots = {
        tag: (int(maps), int(plays), total / plays if plays else 0.0)
        for tag, (maps, plays, total) in totals.items()
    }

    return result


def global_line(item: GlobalMap, titles: dict[int, str] | None) -> str:
    title = (titles or {}).get(item.beatmap_id) or f"Beatmap {item.beatmap_id}"
    text = f"[{title[:60]}](https://osu.ppy.sh/b/{item.beatmap_id})"

    if not item.plays:
        return text + " — *no scores yet*"

    best = f"**{item.best:,}** ({item.best_player}"

    if item.best_mp:
        best += f" · [match]({MP_URL.format(item.best_mp)})"

    best += ")"

    return (
        f"{text}\n {item.plays} plays · avg {item.average:,.0f} · "
        f"best {best}"
        + (f" · in {item.pools} pools" if item.pools > 1 else "")
    )


def global_lists(data: GlobalPools) -> dict[str, list[GlobalMap]]:
    return {
        "reused": sorted(
            (m for m in data.maps if m.pools > 1),
            key=lambda m: (-m.pools, -m.plays, m.beatmap_id),
        )[:5],
        "played": sorted(
            data.maps, key=lambda m: (-m.plays, m.beatmap_id)
        )[:5],
        "average": sorted(
            (m for m in data.maps if m.plays >= MIN_PLAYS_FOR_AVERAGE),
            key=lambda m: (-m.average, m.beatmap_id),
        )[:5],
    }


def global_ids(data: GlobalPools) -> list[int]:
    seen: list[int] = []

    for items in global_lists(data).values():
        for item in items:
            if item.beatmap_id not in seen:
                seen.append(item.beatmap_id)

    return seen


def global_embed(
    data: GlobalPools,
    titles: dict[int, str] | None = None,
) -> discord.Embed:
    embed = discord.Embed(
        title="🎼 Mappool stats: all tournaments",
        color=discord.Color.purple()
        if hasattr(discord.Color, "purple") else None,
    )

    if not data.maps:
        embed.description = (
            "*No mappools stored yet. `/tournament import` reads the "
            "Mappool tab of a tournament's sheet.*"
        )
        return embed

    embed.description = (
        f"**{data.tournaments}** tournaments with a stored pool · "
        f"**{len(data.maps)}** different maps · "
        f"**{data.scores:,}** valid scores on them"
    )
    lists = global_lists(data)

    for key, name in (
        ("reused", "♻️ Most reused maps"),
        ("played", "🔁 Most played"),
        ("average", f"💯 Highest average (min {MIN_PLAYS_FOR_AVERAGE} plays)"),
    ):
        if lists[key]:
            embed.add_field(
                name=name,
                value="\n".join(
                    global_line(item, titles) for item in lists[key]
                )[:1000],
                inline=False,
            )

    if data.slots and slots_text(data.slots):
        embed.add_field(
            name="Average score by slot",
            value=slots_text(data.slots),
            inline=False,
        )

    if data.labeled:
        embed.add_field(
            name="📅 Labeled pools",
            value="\n".join(
                f"#{tid} {name} — {label}"
                for tid, name, label in data.labeled[:10]
            )[:1000],
            inline=False,
        )

    embed.set_footer(
        text="Valid scores of every player · /tournament-pool for one tournament"
    )

    return embed
