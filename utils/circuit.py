"""
The Romanian tournament circuit: players earn points for taking part in
and doing well in tournaments during a season, and the best of every
rank category meet in a final.

Everything here is calculated from the stored tournaments. The rules and
the point values live in `DEFAULT_RULES`; a `circuit_rules.json` file in
the bot's folder can override any of them without touching the code.
Staff can add what the bot cannot know (staff roles, hosts, manual
adjustments, the size of a qualifier) with the /circuit commands.
"""

from __future__ import annotations

import json
import math
import sqlite3
import statistics
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from utils import tournaments as db
from utils import tournament_skill as skill
from utils.tournament_import import normalize_stage

RULES_FILE = Path(__file__).resolve().parent.parent / "circuit_rules.json"

QUALIFIERS = "Qualifiers"
MANUAL_RULES = {"staff", "host", "mapper", "adjustment"}
STAFF_ROLES = ["referee", "mappooler", "caster", "streamer", "playtester"]

DEFAULT_RULES: dict[str, Any] = {
    "season": {
        "id": "S1",
        "name": "Season 1",
        "start": "2027-01-01",
        "end": "2027-06-30",
    },
    # Rank categories: key, label, lowest and highest global rank.
    "categories": [
        {"key": "elite", "label": "1 - 999", "min": 1, "max": 999},
        {"key": "4d", "label": "1,000 - 9,999", "min": 1000, "max": 9999},
        {"key": "5d", "label": "10,000 - 99,999", "min": 10000, "max": 99999},
        {"key": "6d", "label": "100,000+", "min": 100000, "max": None},
    ],
    "points": {
        "played": 1,
        # Acceptance rate = bracket slots / players who played the
        # qualifiers. Everyone advancing (no cut) gives nothing.
        "qualified": {"over_half": 1, "quarter_to_half": 2, "under_quarter": 3},
        "qualified_unknown": 1,
        "first_tournament": 2,
        "new_format": 1,
        "activity_month": 2,
        "round": {"winner": 8, "final": 5, "semifinal": 3, "quarterfinal": 2},
        "mvp_match": 1,
        "mvp_stage": 3,
        "mvp_tournament": 5,
        "mvp_match_min_maps": 3,
        "mvp_stage_min_maps": 3,
        "mvp_tournament_min_maps": 6,
        "clean_sweep": 1,
        "clean_sweep_min_maps": 2,
        # Qualifier seed bonus: [highest seed, points], best first. Only
        # when the qualifiers had at least `seed_min_players` players.
        "seed": [[4, 2], [8, 1]],
        "seed_min_players": 16,
        "top_score": 1,
        "milestones": {"5": 1, "10": 2, "20": 3},
        # Staff: the first role of a tournament is worth `role`, every
        # further role of the same person in it is multiplied once more
        # by `role_decay` (0.25, 0.125, 0.0625...).
        "role": 0.25,
        "role_decay": 0.5,
        "host": 5,
        "mapper": 3,
        # Mini Cups (1v1, one day): extra points on top of everything else,
        # for every match won and for winning the cup. A tournament is a
        # Mini Cup when its name or series contains one of `names`.
        "minicup": {
            "match_win": 2,
            "winner": 5,
            "names": ["mini cup", "minicup"],
        },
    },
}


def load_rules() -> dict[str, Any]:
    """The default rules with `circuit_rules.json` laid over them."""

    rules = deepcopy(DEFAULT_RULES)

    try:
        override = json.loads(RULES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return rules

    def merge(base: dict, extra: dict) -> None:
        for key, value in extra.items():
            if isinstance(value, dict) and isinstance(base.get(key), dict):
                merge(base[key], value)
            else:
                base[key] = value

    if isinstance(override, dict):
        merge(rules, override)

    return rules


# --------------------------------------------------
# DATA CLASSES
# --------------------------------------------------

RULE_LABELS = {
    "played": "Played",
    "qualified": "Qualified",
    "seed": "Qualifier seed",
    "first_tournament": "First tournament",
    "new_format": "New format",
    "activity_month": "Active month",
    "round": "Round reached",
    "mvp_match": "Match MVP",
    "mvp_stage": "Stage MVP",
    "mvp_tournament": "Tournament MVP",
    "clean_sweep": "Clean sweep",
    "minicup_match": "Mini Cup match win",
    "minicup_winner": "Mini Cup winner",
    "top_score": "Top score of a stage",
    "milestone": "Milestone",
    "staff": "Staff",
    "host": "Host",
    "mapper": "Mapper",
    "adjustment": "Adjustment",
}


@dataclass(slots=True)
class Event:
    osu_id: int
    rule: str
    points: float
    detail: str = ""
    tournament_id: int | None = None
    tournament: str = ""
    mp_id: int | None = None
    when: str | None = None
    provisional: bool = False


@dataclass(slots=True)
class Standing:
    osu_id: int
    name: str
    points: float = 0.0
    tournaments: int = 0
    category: str | None = None
    locked: bool = False
    by_rule: dict[str, float] = field(default_factory=dict)


@dataclass(slots=True)
class Circuit:
    rules: dict[str, Any]
    events: list[Event]
    standings: dict[int, Standing]
    # Tournaments of the season that still lack information.
    missing: list[tuple[int, str, str]]

    def events_of(self, osu_id: int) -> list[Event]:
        return sorted(
            (e for e in self.events if e.osu_id == osu_id),
            key=lambda e: (e.when or "", e.rule),
        )

    def category_table(self, key: str | None) -> list[Standing]:
        rows = [s for s in self.standings.values() if s.category == key]
        rows.sort(key=lambda s: (-s.points, -s.tournaments, s.name.lower()))

        return rows


# --------------------------------------------------
# CATEGORIES
# --------------------------------------------------

def category_for(rank: int | None, rules: dict[str, Any]) -> str | None:
    if not rank or rank <= 0:
        return None

    for item in rules["categories"]:
        top = item["max"]

        if rank >= item["min"] and (top is None or rank <= top):
            return item["key"]

    return None


def category_label(key: str | None, rules: dict[str, Any]) -> str:
    for item in rules["categories"]:
        if item["key"] == key:
            return item["label"]

    return "No rank known"


def lock_categories(
    rules: dict[str, Any], ranks: dict[int, int], osu_ids: list[int]
) -> int:
    """Remember each player's category for the season (first time only)."""

    season = rules["season"]["id"]
    added = 0

    with db.connect() as conn:
        for osu_id in osu_ids:
            rank = ranks.get(osu_id)
            key = category_for(rank, rules)

            if key is None:
                continue

            cursor = conn.execute(
                "INSERT OR IGNORE INTO circuit_players "
                "(season, osu_id, rank_at_lock, category) VALUES (?, ?, ?, ?)",
                (season, osu_id, rank, key),
            )
            added += cursor.rowcount

        conn.commit()

    return added


def season_has_locks(rules: dict[str, Any]) -> bool:
    """True once any category of this season was locked."""

    with db.connect() as conn:
        return (
            conn.execute(
                "SELECT 1 FROM circuit_players WHERE season = ? LIMIT 1",
                (rules["season"]["id"],),
            ).fetchone()
            is not None
        )


def season_is_running(rules: dict[str, Any], today: str) -> bool:
    """`today` is an ISO date (YYYY-MM-DD)."""

    return rules["season"]["start"] <= today <= rules["season"]["end"]


def set_category(rules: dict[str, Any], osu_id: int, key: str, rank=None) -> None:
    season = rules["season"]["id"]

    with db.connect() as conn:
        conn.execute(
            "INSERT INTO circuit_players (season, osu_id, rank_at_lock, category)"
            " VALUES (?, ?, ?, ?) ON CONFLICT(season, osu_id) DO UPDATE SET "
            "category = excluded.category",
            (season, osu_id, rank, key),
        )
        conn.commit()


# --------------------------------------------------
# THE CALCULATION
# --------------------------------------------------

def _in_season(date: str | None, rules: dict[str, Any]) -> bool:
    if not date:
        return False

    season = rules["season"]

    return season["start"] <= date[:10] <= season["end"]


def _bucket(mods: str | None) -> str:
    return skill.mod_bucket(mods)


def is_minicup(row, points: dict[str, Any]) -> bool:
    """True when the tournament's name or series marks it as a Mini Cup."""

    text = f"{row['series'] or ''} {row['name'] or ''}".lower()

    return any(token in text for token in points["minicup"]["names"])


def _round_key(entry_placement, round_reached) -> str | None:
    if entry_placement == 1:
        return "winner"

    if entry_placement == 2:
        return "final"

    found = normalize_stage(round_reached)

    if not found:
        return None

    return {
        "Grand Finals": "final",
        "Finals": "final",
        "Semifinals": "semifinal",
        "Quarterfinals": "quarterfinal",
    }.get(found[0])


def qualified_points(
    entrants: int | None, slots: int | None, points: dict[str, Any]
) -> tuple[float, str, bool]:
    """(points, explanation, provisional) for making the bracket."""

    if not entrants or not slots:
        return (
            float(points["qualified_unknown"]),
            "qualifier size not entered yet",
            True,
        )

    if slots >= entrants:
        return 0.0, f"everyone advanced ({slots} of {entrants})", False

    rate = slots / entrants
    text = f"{slots} slots for {entrants} players ({rate:.0%})"
    table = points["qualified"]

    if rate > 0.5:
        return float(table["over_half"]), text, False

    if rate >= 0.25:
        return float(table["quarter_to_half"]), text, False

    return float(table["under_quarter"]), text, False


def staff_points(count: int, points: dict[str, Any]) -> float:
    """Points of the n-th (1-based) staff role of one person in one
    tournament: the first is full, every further one is reduced."""

    return float(points["role"]) * float(points["role_decay"]) ** (count - 1)


def compute(
    guild_id: int,
    rules: dict[str, Any] | None = None,
    names: dict[int, str] | None = None,
    ranks: dict[int, int] | None = None,
) -> Circuit:
    rules = rules or load_rules()
    pts = rules["points"]
    season = rules["season"]["id"]
    names = dict(names if names is not None else skill.romanian_names())
    romanian = set(names)
    ranks = ranks or {}
    events: list[Event] = []
    missing: list[tuple[int, str, str]] = []

    with db.connect() as conn:
        conn.row_factory = sqlite3.Row
        valid = skill.valid_sql(conn)

        # ---- tournaments of the season that count ----
        tournaments: dict[int, sqlite3.Row] = {}
        flags: dict[int, sqlite3.Row] = {}

        for row in conn.execute(
            """
            SELECT t.*, (
                SELECT MIN(m.played_at) FROM tournament_matches m
                WHERE m.tournament_id = t.id
            ) AS first_played
            FROM tournaments t
            WHERE t.guild_id = ? AND t.status != 'cancelled'
            """,
            (guild_id,),
        ):
            tournaments[row["id"]] = row

        for row in conn.execute("SELECT * FROM circuit_tournaments"):
            flags[row["tournament_id"]] = row

        def date_of(tid: int) -> str | None:
            row = tournaments[tid]

            return row["first_played"] or row["start_date"]

        def multiplier(tid: int) -> float:
            flag = flags.get(tid)

            return float(flag["multiplier"]) if flag and flag["multiplier"] else 1.0

        def counts(tid: int) -> bool:
            flag = flags.get(tid)

            return bool(flag["counts"]) if flag else True

        active = {
            tid
            for tid in tournaments
            if counts(tid) and _in_season(date_of(tid), rules)
        }

        def add(osu_id: int, rule: str, points: float, tid: int | None, **kw) -> None:
            # Only Romanian players earn points from tournaments; staff
            # roles, hosting and adjustments are entered by name.
            if points == 0 or (
                rule not in MANUAL_RULES and osu_id not in romanian
            ):
                return

            if tid is not None:
                points *= multiplier(tid)

            events.append(
                Event(
                    osu_id=osu_id,
                    rule=rule,
                    points=points,
                    tournament_id=tid,
                    tournament=tournaments[tid]["name"] if tid else "",
                    **kw,
                )
            )

        if not active:
            events_manual(conn, season, names, events)
            return _finish(conn, rules, events, names, ranks, missing, set())

        marks = ",".join("?" for _ in active)
        ids = sorted(active)

        # ---- every score of those tournaments ----
        score_rows = conn.execute(
            f"""
            SELECT s.match_id, s.game_id, s.beatmap_id, s.osu_id, s.score,
                   s.mods, s.passed, m.tournament_id, m.mp_id, m.stage,
                   m.kind, m.played_at, ({valid}) AS is_valid
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            WHERE m.tournament_id IN ({marks})
            """,
            ids,
        ).fetchall()

        played: dict[tuple[int, int], dict] = {}

        for row in score_rows:
            # Playing a qualifier lobby is not playing a match: only
            # matches of the main stages count.
            if row["kind"] != "match" or row["stage"] == QUALIFIERS:
                continue

            info = played.setdefault(
                (row["tournament_id"], row["osu_id"]),
                {"first": row["played_at"], "mp": row["mp_id"], "months": set()},
            )

            if row["played_at"]:
                info["months"].add(row["played_at"][:7])

                if not info["first"] or row["played_at"] < info["first"]:
                    info["first"] = row["played_at"]
                    info["mp"] = row["mp_id"]

        players = {osu_id for _, osu_id in played}

        # ---- played ----
        for (tid, osu_id), info in played.items():
            add(
                osu_id,
                "played",
                pts["played"],
                tid,
                detail="Played",
                mp_id=info["mp"],
                when=info["first"],
            )

        # ---- qualified ----
        for tid in active:
            row = tournaments[tid]
            flag = flags.get(tid)
            has_quals = (
                bool(flag["has_qualifiers"])
                if flag and flag["has_qualifiers"] is not None
                else None
            )

            qual_players = {
                r["osu_id"]
                for r in score_rows
                if r["tournament_id"] == tid
                and (r["kind"] == "qualifier" or r["stage"] == QUALIFIERS)
            }

            if has_quals is None:
                has_quals = bool(qual_players)

            if not has_quals:
                continue

            entrants = flag["qualifier_players"] if flag else None
            slots = (flag["bracket_slots"] if flag else None) or row["teams"]

            if not entrants and row["team_size"] == 1 and qual_players:
                entrants = len(qual_players)

            reached = {
                r["osu_id"]: r
                for r in score_rows
                if r["tournament_id"] == tid
                and r["kind"] == "match"
                and r["stage"] != QUALIFIERS
            }
            value, text, provisional = qualified_points(entrants, slots, pts)

            if provisional:
                missing.append((tid, row["name"], "qualifier size"))

            seeds = {
                r["osu_id"]: r["seed"]
                for r in conn.execute(
                    "SELECT osu_id, seed FROM circuit_seeds WHERE tournament_id = ?",
                    (tid,),
                )
            }

            if not entrants or entrants >= pts["seed_min_players"]:
                for osu_id, seed in seeds.items():
                    for highest, bonus in pts["seed"]:
                        if seed <= highest:
                            add(
                                osu_id,
                                "seed",
                                bonus,
                                tid,
                                detail=f"Qualifier seed #{seed}",
                                when=date_of(tid),
                            )
                            break

            for osu_id, source in reached.items():
                add(
                    osu_id,
                    "qualified",
                    value,
                    tid,
                    detail=f"Qualified: {text}",
                    mp_id=source["mp_id"],
                    when=source["played_at"],
                    provisional=provisional,
                )

        # ---- first tournament ever, new format, active months, milestones ----
        first_ever: dict[int, tuple[str, int]] = {}

        for row in conn.execute(
            """
            SELECT s.osu_id, m.tournament_id, MIN(m.played_at) AS first
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            WHERE m.played_at IS NOT NULL AND m.kind = 'match'
              AND COALESCE(m.stage, '') != 'Qualifiers'
            GROUP BY s.osu_id, m.tournament_id
            """
        ):
            current = first_ever.get(row["osu_id"])

            if current is None or row["first"] < current[0]:
                first_ever[row["osu_id"]] = (row["first"], row["tournament_id"])

        per_player: dict[int, list[int]] = defaultdict(list)

        for tid, osu_id in played:
            per_player[osu_id].append(tid)

        for osu_id, tids in per_player.items():
            tids.sort(key=lambda t: (played[(t, osu_id)]["first"] or "", t))

            if osu_id in first_ever and first_ever[osu_id][1] in active:
                tid = first_ever[osu_id][1]
                add(
                    osu_id,
                    "first_tournament",
                    pts["first_tournament"],
                    tid,
                    detail="First tournament in the stored history",
                    mp_id=played[(tid, osu_id)]["mp"],
                    when=played[(tid, osu_id)]["first"],
                )

            seen_formats: set[int] = set()
            seen_months: set[str] = set()

            for number, tid in enumerate(tids, start=1):
                info = played[(tid, osu_id)]
                size = min(int(tournaments[tid]["team_size"] or 1), 4)

                if size not in seen_formats:
                    seen_formats.add(size)
                    label = "1v1" if size == 1 else f"{size}v{size}" if size < 4 else "4v4+"
                    add(
                        osu_id,
                        "new_format",
                        pts["new_format"],
                        tid,
                        detail=f"First {label} tournament of the season",
                        mp_id=info["mp"],
                        when=info["first"],
                    )

                for month in sorted(info["months"]):
                    if month not in seen_months and _in_season(month + "-01", rules):
                        seen_months.add(month)
                        add(
                            osu_id,
                            "activity_month",
                            pts["activity_month"],
                            tid,
                            detail=f"Played in {month}",
                            mp_id=info["mp"],
                            when=info["first"],
                        )

                reward = pts["milestones"].get(str(number))

                if reward:
                    add(
                        osu_id,
                        "milestone",
                        reward,
                        tid,
                        detail=f"{number} tournaments this season",
                        mp_id=info["mp"],
                        when=info["first"],
                    )

        # ---- round reached ----
        overrides = {
            (r["tournament_id"], r["osu_id"]): r["round"]
            for r in conn.execute("SELECT * FROM circuit_rounds")
        }
        entries = conn.execute(
            f"""
            SELECT tournament_id, osu_id, osu_username, round_reached, placement
            FROM tournament_entries WHERE tournament_id IN ({marks})
            """,
            ids,
        ).fetchall()
        rounded: set[tuple[int, int]] = set()

        for entry in entries:
            key = (entry["tournament_id"], entry["osu_id"])
            level = overrides.get(key) or _round_key(
                entry["placement"], entry["round_reached"]
            )

            if level not in pts["round"]:
                continue

            rounded.add(key)
            add(
                entry["osu_id"],
                "round",
                pts["round"][level],
                entry["tournament_id"],
                detail=f"Reached: {level}",
                when=date_of(entry["tournament_id"]),
            )

            if level == "winner" and is_minicup(
                tournaments[entry["tournament_id"]], pts
            ):
                add(
                    entry["osu_id"],
                    "minicup_winner",
                    pts["minicup"]["winner"],
                    entry["tournament_id"],
                    detail="Won the Mini Cup",
                    when=date_of(entry["tournament_id"]),
                )

        for key, level in overrides.items():
            if key not in rounded and key[0] in active and level in pts["round"]:
                add(
                    key[1],
                    "round",
                    pts["round"][level],
                    key[0],
                    detail=f"Reached: {level} (entered by staff)",
                    when=date_of(key[0]),
                )

                if level == "winner" and is_minicup(tournaments[key[0]], pts):
                    add(
                        key[1],
                        "minicup_winner",
                        pts["minicup"]["winner"],
                        key[0],
                        detail="Won the Mini Cup (entered by staff)",
                        when=date_of(key[0]),
                    )

        # ---- performance: MVPs, clean sweeps, top scores ----
        match_info: dict[int, sqlite3.Row] = {}
        games: dict[int, dict[int, list[sqlite3.Row]]] = defaultdict(
            lambda: defaultdict(list)
        )

        for row in score_rows:
            if row["is_valid"] and row["passed"] and row["score"] > 0:
                match_info[row["match_id"]] = row
                games[row["match_id"]][row["game_id"]].append(row)

        for match_id, game_map in games.items():
            info = match_info[match_id]

            if info["kind"] != "match":
                continue

            total = len(game_map)
            ratios: dict[int, list[float]] = defaultdict(list)

            for rows in game_map.values():
                average = sum(r["score"] for r in rows) / len(rows)

                if average <= 0:
                    continue

                for r in rows:
                    ratios[r["osu_id"]].append(r["score"] / average)

            costs = {
                osu_id: 2 / (total + 2) * sum(values)
                for osu_id, values in ratios.items()
                if len(values) >= pts["mvp_match_min_maps"]
            }

            if not costs:
                continue

            best = max(costs.values())

            for osu_id, cost in costs.items():
                if cost == best:
                    add(
                        osu_id,
                        "mvp_match",
                        pts["mvp_match"],
                        info["tournament_id"],
                        detail=f"Match cost {cost:.2f} ({info['stage'] or 'match'})",
                        mp_id=info["mp_id"],
                        when=info["played_at"],
                    )

        # zsum: per map, z of every player's best score; summed per stage
        # and per tournament.
        by_stage: dict[tuple[int, str], dict] = defaultdict(
            lambda: defaultdict(dict)
        )
        by_tournament: dict[int, dict] = defaultdict(lambda: defaultdict(dict))

        for row in score_rows:
            if not (row["is_valid"] and row["passed"] and row["score"] > 0):
                continue

            key = (row["beatmap_id"], _bucket(row["mods"]))
            stage = row["stage"] or ""

            for table in (
                by_stage[(row["tournament_id"], stage)] if stage else None,
                by_tournament[row["tournament_id"]],
            ):
                if table is None:
                    continue

                best_for_map = table[key]
                old = best_for_map.get(row["osu_id"])

                if old is None or row["score"] > old[0]:
                    best_for_map[row["osu_id"]] = (row["score"], row["mp_id"])

        def zsums(table: dict) -> dict[int, tuple[float, int, int | None]]:
            totals: dict[int, list] = {}

            for key, scores in table.items():
                if len(scores) < 3:
                    continue

                values = [s for s, _ in scores.values()]
                spread = statistics.pstdev(values)

                if spread <= 0:
                    continue

                mean = statistics.fmean(values)

                for osu_id, (score, mp_id) in scores.items():
                    z = (score - mean) / spread
                    item = totals.setdefault(osu_id, [0.0, 0, mp_id])
                    item[0] += z
                    item[1] += 1

            return {k: (v[0], v[1], v[2]) for k, v in totals.items()}

        for (tid, stage), table in by_stage.items():
            sums = {
                o: v
                for o, v in zsums(table).items()
                if v[1] >= pts["mvp_stage_min_maps"]
            }

            if sums:
                best = max(v[0] for v in sums.values())

                for osu_id, (total, count, mp_id) in sums.items():
                    if total == best:
                        add(
                            osu_id,
                            "mvp_stage",
                            pts["mvp_stage"],
                            tid,
                            detail=f"{stage} MVP: zsum {total:.2f} over {count} maps",
                            mp_id=mp_id,
                            when=date_of(tid),
                        )

        for tid, table in by_tournament.items():
            sums = {
                o: v
                for o, v in zsums(table).items()
                if v[1] >= pts["mvp_tournament_min_maps"]
            }

            if sums:
                best = max(v[0] for v in sums.values())

                for osu_id, (total, count, mp_id) in sums.items():
                    if total == best:
                        add(
                            osu_id,
                            "mvp_tournament",
                            pts["mvp_tournament"],
                            tid,
                            detail=f"Tournament MVP: zsum {total:.2f} over {count} maps",
                            mp_id=mp_id,
                            when=date_of(tid),
                        )

        # top score of each stage
        top: dict[tuple[int, str], list[sqlite3.Row]] = {}

        for row in score_rows:
            if not (row["is_valid"] and row["passed"] and row["score"] > 0):
                continue

            if not row["stage"]:
                continue

            key = (row["tournament_id"], row["stage"])
            current = top.get(key)

            if current is None or row["score"] > current[0]["score"]:
                top[key] = [row]
            elif row["score"] == current[0]["score"]:
                current.append(row)

        for (tid, stage), rows in top.items():
            for row in rows:
                add(
                    row["osu_id"],
                    "top_score",
                    pts["top_score"],
                    tid,
                    detail=f"{row['score']:,} was the best score of {stage}",
                    mp_id=row["mp_id"],
                    when=row["played_at"],
                )

        # clean sweeps: a match won without losing a single map
        sides: dict[int, dict[int, str]] = defaultdict(dict)

        for row in conn.execute(
            f"""
            SELECT p.match_id, p.osu_id, p.side
            FROM tournament_match_players p
            JOIN tournament_matches m ON m.id = p.match_id
            WHERE m.tournament_id IN ({marks}) AND p.played = 1
              AND p.side IN ('a', 'b')
            """,
            ids,
        ):
            sides[row["match_id"]][row["osu_id"]] = row["side"]

        for match in conn.execute(
            f"""
            SELECT m.id, m.tournament_id, m.mp_id, m.stage, m.played_at,
                   m.points_a, m.points_b,
                   SUM(g.winner = 'a') AS wins_a,
                   SUM(g.winner = 'b') AS wins_b
            FROM tournament_matches m
            LEFT JOIN tournament_match_games g ON g.match_id = m.id
            WHERE m.tournament_id IN ({marks}) AND m.kind = 'match'
            GROUP BY m.id
            """,
            ids,
        ):
            wins_a, wins_b = match["wins_a"], match["wins_b"]

            if wins_a is None and wins_b is None:
                wins_a, wins_b = match["points_a"], match["points_b"]

            wins_a, wins_b = wins_a or 0, wins_b or 0

            # Mini Cup: every match won is worth extra points.
            if is_minicup(tournaments[match["tournament_id"]], pts) and wins_a != wins_b:
                cup_winner = "a" if wins_a > wins_b else "b"

                for osu_id, side in sides.get(match["id"], {}).items():
                    if side == cup_winner:
                        add(
                            osu_id,
                            "minicup_match",
                            pts["minicup"]["match_win"],
                            match["tournament_id"],
                            detail=(
                                f"Won {max(wins_a, wins_b)}-{min(wins_a, wins_b)} "
                                f"({match['stage'] or 'match'})"
                            ),
                            mp_id=match["mp_id"],
                            when=match["played_at"],
                        )

            need = pts["clean_sweep_min_maps"]
            winner = (
                "a" if wins_a >= need and wins_b == 0
                else "b" if wins_b >= need and wins_a == 0
                else None
            )

            if winner is None:
                continue

            for osu_id, side in sides.get(match["id"], {}).items():
                if side == winner:
                    add(
                        osu_id,
                        "clean_sweep",
                        pts["clean_sweep"],
                        match["tournament_id"],
                        detail=f"Won {max(wins_a, wins_b)}-0 ({match['stage'] or 'match'})",
                        mp_id=match["mp_id"],
                        when=match["played_at"],
                    )

        # ---- staff, hosts, mappers (entered by staff or read from the pool) ----
        order = {role: i for i, role in enumerate(STAFF_ROLES)}
        roles: dict[tuple[int, int], list[str]] = defaultdict(list)

        for row in conn.execute(
            f"SELECT * FROM circuit_staff WHERE tournament_id IN ({marks})", ids
        ):
            names.setdefault(row["osu_id"], row["osu_username"])

            if row["role"] == "host":
                add(
                    row["osu_id"],
                    "host",
                    pts["host"],
                    row["tournament_id"],
                    detail="Hosted the tournament",
                    when=date_of(row["tournament_id"]),
                )
            else:
                roles[(row["tournament_id"], row["osu_id"])].append(row["role"])

        for (tid, osu_id), given in roles.items():
            given.sort(key=lambda r: order.get(r, 99))

            for number, role in enumerate(given, start=1):
                add(
                    osu_id,
                    "staff",
                    staff_points(number, pts),
                    tid,
                    detail=f"{role.title()}"
                    + (f" (role {number} of {len(given)}, reduced)" if number > 1 else ""),
                    when=date_of(tid),
                )

        creators = {
            r["beatmap_id"]: [int(x) for x in r["creator_ids"].split(",") if x]
            for r in conn.execute("SELECT beatmap_id, creator_ids FROM circuit_creators")
        }

        for tid in active:
            mappers: dict[int, int] = {}

            for row in conn.execute(
                "SELECT DISTINCT beatmap_id FROM tournament_pool_maps "
                "WHERE tournament_id = ?",
                (tid,),
            ):
                for creator in creators.get(row["beatmap_id"], []):
                    mappers.setdefault(creator, row["beatmap_id"])

            for creator, beatmap_id in mappers.items():
                if creator in romanian:
                    add(
                        creator,
                        "mapper",
                        pts["mapper"],
                        tid,
                        detail=f"Mapped a pool map (beatmap {beatmap_id})",
                        when=date_of(tid),
                    )

        events_manual(conn, season, names, events)

        return _finish(conn, rules, events, names, ranks, missing, active)


def events_manual(conn, season: str, names: dict[int, str], events: list[Event]) -> None:
    for row in conn.execute(
        "SELECT * FROM circuit_adjustments WHERE season = ?", (season,)
    ):
        names.setdefault(row["osu_id"], row["osu_username"])
        events.append(
            Event(
                osu_id=row["osu_id"],
                rule="adjustment",
                points=float(row["points"]),
                detail=row["reason"] or "Adjustment",
                when=row["created_at"],
            )
        )


def _finish(conn, rules, events, names, ranks, missing, active) -> Circuit:
    season = rules["season"]["id"]
    locked = {
        row["osu_id"]: row["category"]
        for row in conn.execute(
            "SELECT osu_id, category FROM circuit_players WHERE season = ?",
            (season,),
        )
    }
    standings: dict[int, Standing] = {}
    tournaments_played: dict[int, set[int]] = defaultdict(set)

    for event in events:
        if event.rule == "played" and event.tournament_id:
            tournaments_played[event.osu_id].add(event.tournament_id)

    for event in events:
        row = standings.get(event.osu_id)

        if row is None:
            row = standings[event.osu_id] = Standing(
                osu_id=event.osu_id,
                name=names.get(event.osu_id, str(event.osu_id)),
            )

        row.points += event.points
        row.by_rule[event.rule] = row.by_rule.get(event.rule, 0.0) + event.points

    for osu_id, row in standings.items():
        row.tournaments = len(tournaments_played.get(osu_id, ()))

        if osu_id in locked:
            row.category, row.locked = locked[osu_id], True
        else:
            row.category = category_for(ranks.get(osu_id), rules)

    return Circuit(rules, events, standings, sorted(set(missing)))


# --------------------------------------------------
# NAMES, TEXT
# --------------------------------------------------

def points_text(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")

    return text or "0"


def ledger_text(circuit: Circuit, osu_id: int) -> str:
    from utils.tournament_skill import match_url

    standing = circuit.standings.get(osu_id)
    name = standing.name if standing else str(osu_id)
    season = circuit.rules["season"]
    out = [
        f"Circuit points ledger: {name} (osu! id {osu_id})",
        f"{season['name']} ({season['start']} to {season['end']})",
        "",
    ]

    if standing:
        out.append(
            f"Total: {points_text(standing.points)} points, "
            f"{standing.tournaments} tournament(s) played, category "
            f"{category_label(standing.category, circuit.rules)}"
            + ("" if standing.locked else " (not locked yet)")
        )
        out.append("")
        out.append("By rule:")

        for rule, value in sorted(standing.by_rule.items(), key=lambda kv: -kv[1]):
            out.append(f"  {RULE_LABELS.get(rule, rule):<24}{points_text(value):>8}")

    out += ["", "=" * 72]
    last = None

    for event in circuit.events_of(osu_id):
        if event.tournament != last:
            out += ["", event.tournament or "Manual"]
            last = event.tournament

        link = f"  {match_url(event.mp_id)}" if event.mp_id else ""
        flag = "  (provisional)" if event.provisional else ""
        out.append(
            f"  {points_text(event.points):>6}  "
            f"{RULE_LABELS.get(event.rule, event.rule)}: {event.detail}{flag}"
        )

        if link:
            out.append(f"        {link.strip()}")

    return "\n".join(out) + "\n"


def standings_csv(circuit: Circuit) -> str:
    rules = circuit.rules
    lines = ["category,place,osu_id,player,points,tournaments"]

    for key in [c["key"] for c in rules["categories"]] + [None]:
        for place, row in enumerate(circuit.category_table(key), start=1):
            lines.append(
                f"{category_label(key, rules)},{place},{row.osu_id},"
                f"\"{row.name}\",{points_text(row.points)},{row.tournaments}"
            )

    return "\n".join(lines) + "\n"


def events_csv(circuit: Circuit) -> str:
    from utils.tournament_skill import match_url

    lines = ["player,osu_id,tournament,rule,points,detail,match"]

    for event in sorted(circuit.events, key=lambda e: (e.osu_id, e.when or "")):
        name = circuit.standings[event.osu_id].name
        detail = event.detail.replace('"', "'")
        lines.append(
            f"\"{name}\",{event.osu_id},\"{event.tournament}\",{event.rule},"
            f"{points_text(event.points)},\"{detail}\","
            f"{match_url(event.mp_id) or ''}"
        )

    return "\n".join(lines) + "\n"


def rules_text(rules: dict[str, Any]) -> str:
    p = rules["points"]
    season = rules["season"]
    q = p["qualified"]

    return "\n".join(
        [
            f"**{season['name']}** · {season['start']} to {season['end']}",
            "",
            f"**Played** +{points_text(p['played'])} (a match of the main "
            "stages; qualifier lobbies alone do not count)",
            f"**Qualified** +{q['over_half']} (over 50% advance), "
            f"+{q['quarter_to_half']} (25-50%), +{q['under_quarter']} "
            "(under 25%); nothing when everyone advances",
            "**Qualifier seed** "
            + ", ".join(f"top {h} +{b}" for h, b in p["seed"])
            + f" (seed = place by zsum in the qualifiers; qualifiers of at least {p['seed_min_players']} players)",
            f"**First tournament ever** +{p['first_tournament']}",
            f"**New format** +{p['new_format']} (each of 1v1, 2v2, 3v3, 4v4+, once)",
            f"**Active month** +{p['activity_month']} per month",
            "**Round reached** (furthest only): winner "
            f"+{p['round']['winner']}, final +{p['round']['final']}, "
            f"semifinal +{p['round']['semifinal']}, quarterfinal "
            f"+{p['round']['quarterfinal']}",
            f"**MVP** match +{p['mvp_match']} (match cost), stage "
            f"+{p['mvp_stage']} and tournament +{p['mvp_tournament']} (zsum)",
            f"**Clean sweep** +{p['clean_sweep']} (a match won without losing a map)",
            f"**Mini Cups** (extra, on top of the rest) +{p['minicup']['match_win']} for "
            f"every match won and +{p['minicup']['winner']} for winning the cup",
            f"**Top score of a stage** +{p['top_score']}",
            "**Milestones** "
            + ", ".join(f"{k} tournaments +{v}" for k, v in p["milestones"].items()),
            "",
            f"**Staff** (referee, mappooler, caster, streamer, playtester) "
            f"+{points_text(p['role'])} for the first role in a tournament, "
            f"each further role of the same person is worth "
            f"{p['role_decay']:.0%} of the one before",
            f"**Mapper** +{p['mapper']} (a map in the pool) · "
            f"**Host** +{p['host']}",
        ]
    )


# --------------------------------------------------
# MAPPERS OF POOL MAPS
# --------------------------------------------------

def pool_beatmaps_missing(guild_id: int, rules: dict[str, Any] | None = None) -> list[int]:
    """Pool maps of this season's tournaments whose mappers are unknown."""

    rules = rules or load_rules()

    with db.connect() as conn:
        found = []

        for row in conn.execute(
            """
            SELECT t.id, (
                SELECT MIN(m.played_at) FROM tournament_matches m
                WHERE m.tournament_id = t.id
            ) AS first_played, t.start_date
            FROM tournaments t
            WHERE t.guild_id = ? AND t.status != 'cancelled'
            """,
            (guild_id,),
        ):
            if _in_season(row["first_played"] or row["start_date"], rules):
                found.append(row["id"])

        if not found:
            return []

        marks = ",".join("?" for _ in found)

        return [
            r["beatmap_id"]
            for r in conn.execute(
                f"""
                SELECT DISTINCT p.beatmap_id FROM tournament_pool_maps p
                WHERE p.tournament_id IN ({marks})
                  AND p.beatmap_id NOT IN (SELECT beatmap_id FROM circuit_creators)
                """,
                found,
            )
        ]


def save_creators(beatmaps: dict[int, dict[str, Any]], wanted: list[int]) -> int:
    """Store the mapper (and the set's creator) of every beatmap fetched.
    A beatmap the API did not return is stored with no mapper, so it is
    not asked for again and again."""

    with db.connect() as conn:
        for beatmap_id in wanted:
            data = beatmaps.get(beatmap_id) or {}
            owners = {data.get("user_id")}
            owners.add((data.get("beatmapset") or {}).get("user_id"))
            owners.discard(None)
            conn.execute(
                "INSERT OR REPLACE INTO circuit_creators (beatmap_id, creator_ids)"
                " VALUES (?, ?)",
                (beatmap_id, ",".join(str(o) for o in sorted(owners))),
            )

        conn.commit()

    return len(wanted)
