"""
The data the website shows, as plain dictionaries ready for JSON.

Only public information goes in here: tournaments, matches, scores and
circuit points. Nothing links a Discord account to an osu! account.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from utils import circuit
from utils import tournament_skill as skill
from utils import tournament_wiki as wiki_data
from utils import tournaments as db
from utils.tournament_skill import match_url


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _row(place: int, row: circuit.Standing) -> dict[str, Any]:
    return {
        "place": place,
        "osu_id": row.osu_id,
        "name": row.name,
        "points": round(row.points, 2),
        "tournaments": row.tournaments,
        "by_rule": {k: round(v, 2) for k, v in row.by_rule.items()},
    }


def circuit_overview(data: circuit.Circuit) -> dict[str, Any]:
    rules = data.rules
    categories = []

    for item in rules["categories"]:
        table = data.category_table(item["key"])
        categories.append(
            {
                **item,
                "players": [_row(i, r) for i, r in enumerate(table, start=1)],
            }
        )

    loose = data.category_table(None)

    return {
        "season": rules["season"],
        "categories": categories,
        "uncategorised": [_row(i, r) for i, r in enumerate(loose, start=1)],
        "missing_info": len(data.missing),
        "labels": circuit.RULE_LABELS,
        "generated_at": _stamp(),
    }


def circuit_player(data: circuit.Circuit, osu_id: int) -> dict[str, Any] | None:
    standing = data.standings.get(osu_id)

    if standing is None:
        return None

    table = data.category_table(standing.category)
    place = next(
        (i for i, r in enumerate(table, start=1) if r.osu_id == osu_id), None
    )

    return {
        "osu_id": osu_id,
        "name": standing.name,
        "points": round(standing.points, 2),
        "tournaments": standing.tournaments,
        "category": standing.category,
        "category_label": circuit.category_label(standing.category, data.rules),
        "locked": standing.locked,
        "place": place,
        "of": len(table),
        "by_rule": {k: round(v, 2) for k, v in standing.by_rule.items()},
        "labels": circuit.RULE_LABELS,
        "season": data.rules["season"],
        "events": [
            {
                "rule": e.rule,
                "label": circuit.RULE_LABELS.get(e.rule, e.rule),
                "points": round(e.points, 3),
                "detail": e.detail,
                "tournament_id": e.tournament_id,
                "tournament": e.tournament,
                "match_url": match_url(e.mp_id),
                "when": e.when,
                "provisional": e.provisional,
            }
            for e in data.events_of(osu_id)
        ],
        "generated_at": _stamp(),
    }


def circuit_rules(rules: dict[str, Any]) -> dict[str, Any]:
    return {
        "season": rules["season"],
        "categories": rules["categories"],
        "points": rules["points"],
        "labels": circuit.RULE_LABELS,
        "text": circuit.rules_text(rules),
    }


def tournaments(guild_id: int, limit: int = 500) -> dict[str, Any]:
    items = []

    for row, winner in wiki_data.index(guild_id, limit):
        items.append(
            {
                "id": row["id"],
                "name": row["name"],
                "format": row["format"],
                "team_size": row["team_size"],
                "status": row["status"],
                "date": row["start_date"] or row["registration_deadline"],
                "teams": row["teams"],
                "winner": winner,
                "series": row["series"],
                "division": row["division"],
                "forum_url": row["forum_url"],
                "rank_min": row["rank_min"],
                "rank_max": row["rank_max"],
            }
        )

    return {"tournaments": items, "generated_at": _stamp()}


# ------------------------------------------------------------------ skill

def _tournament_counts() -> dict[int, int]:
    """osu id -> number of tournaments with a stored score."""

    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT s.osu_id, COUNT(DISTINCT m.tournament_id) AS n
            FROM tournament_match_scores s
            JOIN tournament_matches m ON m.id = s.match_id
            GROUP BY s.osu_id
            """
        ).fetchall()

    return {row["osu_id"]: int(row["n"]) for row in rows}


def leaderboard() -> dict[str, Any]:
    everyone = skill.ratings()
    counts = _tournament_counts()
    players = []

    for place, name, rating in skill.leaderboard():
        players.append(
            {
                "place": place,
                "osu_id": rating.osu_id,
                "name": name,
                "rating": rating.rating,
                "tier": rating.tier,
                "provisional": rating.provisional,
                "scores": rating.scores,
                "maps": rating.maps,
                "tournaments": counts.get(rating.osu_id, 0),
            }
        )

    return {
        "players": players,
        "tiers": [{"name": n, "from": v} for n, v in skill.tier_starts()],
        "scores_used": everyone.scores_used,
        "maps_used": everyone.maps_used,
        "min_scores": skill.LEADERBOARD_MIN_SCORES,
        "generated_at": _stamp(),
    }


def player(guild_id: int, osu_id: int) -> dict[str, Any] | None:
    everyone = skill.ratings()
    rating = everyone.get(osu_id)
    names = skill.romanian_names()

    with db.connect() as conn:
        entries = conn.execute(
            """
            SELECT t.id, t.name, t.format, t.status,
                   COALESCE(t.start_date, t.registration_deadline) AS date,
                   e.osu_username, e.team_name, e.round_reached, e.placement
            FROM tournament_entries e
            JOIN tournaments t ON t.id = e.tournament_id
            WHERE e.osu_id = ? AND t.guild_id = ? AND t.status != 'cancelled'
            ORDER BY date DESC, t.id DESC
            """,
            (osu_id, guild_id),
        ).fetchall()
        scored = {
            row["tournament_id"]
            for row in conn.execute(
                """
                SELECT DISTINCT m.tournament_id
                FROM tournament_match_scores s
                JOIN tournament_matches m ON m.id = s.match_id
                WHERE s.osu_id = ?
                """,
                (osu_id,),
            )
        }

    if rating is None and not entries and osu_id not in names:
        return None

    name = names.get(osu_id) or (entries[0]["osu_username"] if entries else str(osu_id))
    place = next(
        (p for p, _, r in skill.leaderboard() if r.osu_id == osu_id), None
    )
    info = skill.details(everyone, osu_id) if rating else None

    return {
        "osu_id": osu_id,
        "name": name,
        "rating": (
            {
                "value": rating.rating,
                "tier": rating.tier,
                "provisional": rating.provisional,
                "scores": rating.scores,
                "maps": info.maps if info else rating.maps,
                "margin": info.margin if info else None,
                "percentile": round(info.percentile, 1) if info and info.percentile is not None else None,
                "next_tier": info.next_tier if info else None,
                "points_to_next": info.points_to_next if info else None,
                "place": place,
                "mods": {k: {"scores": v[0], "vs_expected": round(v[1], 1)} for k, v in rating.mods.items()},
            }
            if rating
            else None
        ),
        "best_scores": [
            {
                "beatmap_id": b.beatmap_id,
                "beatmap_url": f"https://osu.ppy.sh/beatmaps/{b.beatmap_id}",
                "mods": b.bucket,
                "score": b.score,
                "above_expected": round(b.above_expected, 1),
                "place": b.place,
                "field": b.field,
            }
            for b in skill.best_scores(everyone, osu_id, 5)
        ],
        "tournaments": [
            {
                "id": row["id"],
                "name": row["name"],
                "format": row["format"],
                "status": row["status"],
                "date": row["date"],
                "team": row["team_name"],
                "round": row["round_reached"],
                "placement": row["placement"],
                "played": row["id"] in scored,
            }
            for row in entries
        ],
        "generated_at": _stamp(),
    }


# -------------------------------------------------------------- tournament

def tournament(guild_id: int, tournament_id: int) -> dict[str, Any] | None:
    row = wiki_data.get(guild_id, tournament_id)

    if row is None:
        return None

    wiki = wiki_data.build(row)

    with db.connect() as conn:
        matches = conn.execute(
            """
            SELECT mp_id, stage, played_at, name, kind,
                   team_a, team_b, points_a, points_b
            FROM tournament_matches
            WHERE tournament_id = ?
            ORDER BY COALESCE(played_at, ''), mp_id
            """,
            (tournament_id,),
        ).fetchall()
        flag = conn.execute(
            "SELECT counts, multiplier, bracket_slots, qualifier_players FROM circuit_tournaments "
            "WHERE tournament_id = ?",
            (tournament_id,),
        ).fetchone()

    return {
        "id": row["id"],
        "name": row["name"],
        "format": row["format"],
        "team_size": row["team_size"],
        "status": row["status"],
        "date": row["start_date"] or row["registration_deadline"],
        "teams": row["teams"],
        "series": row["series"],
        "division": row["division"],
        "rank_min": row["rank_min"],
        "rank_max": row["rank_max"],
        "forum_url": row["forum_url"],
        "description": wiki.description,
        "host": wiki.host,
        "links": [{"label": a, "url": b} for a, b in wiki.links],
        "winner": wiki.winner,
        "runner_up": wiki.runner_up,
        "winner_players": wiki.winner_players,
        "runner_up_players": wiki.runner_up_players,
        "counts_for_circuit": bool(flag["counts"]) if flag else True,
        "circuit": {
            "counts": bool(flag["counts"]) if flag else True,
            "multiplier": flag["multiplier"] if flag else 1,
            "bracket_slots": flag["bracket_slots"] if flag else None,
            "qualifier_players": flag["qualifier_players"] if flag else None,
        },
        "matches_total": wiki.matches,
        "maps_total": wiki.maps,
        "stages": [{"stage": a, "matches": b} for a, b in wiki.stages],
        "siblings": [
            {"name": a, "division": b, "winner": c} for a, b, c in wiki.siblings
        ],
        "participants": [
            {
                "osu_id": p.osu_id,
                "name": p.username,
                "team": p.team,
                "round": p.round_reached,
                "placement": p.placement,
            }
            for p in wiki.participants
        ],
        "matches": [
            {
                "mp_id": m["mp_id"],
                "url": match_url(m["mp_id"]),
                "stage": m["stage"],
                "played_at": m["played_at"],
                "name": m["name"],
                "kind": m["kind"],
                "team_a": m["team_a"],
                "team_b": m["team_b"],
                "points_a": m["points_a"],
                "points_b": m["points_b"],
            }
            for m in matches
        ],
        "generated_at": _stamp(),
    }


# ------------------------------------------------------------------- stats

def stats(guild_id: int) -> dict[str, Any]:
    with db.connect() as conn:
        one = lambda sql, *a: conn.execute(sql, a).fetchone()[0]  # noqa: E731
        totals = {
            "tournaments": one(
                "SELECT COUNT(*) FROM tournaments WHERE guild_id = ? AND status != 'cancelled'",
                guild_id,
            ),
            "finished": one(
                "SELECT COUNT(*) FROM tournaments WHERE guild_id = ? AND status = 'finished'",
                guild_id,
            ),
            "matches": one(
                "SELECT COUNT(*) FROM tournament_matches m JOIN tournaments t ON t.id = m.tournament_id "
                "WHERE t.guild_id = ? AND t.status != 'cancelled'",
                guild_id,
            ),
            "maps": one(
                "SELECT COUNT(*) FROM tournament_match_games g JOIN tournament_matches m ON m.id = g.match_id "
                "JOIN tournaments t ON t.id = m.tournament_id WHERE t.guild_id = ? AND t.status != 'cancelled'",
                guild_id,
            ),
            "players": one(
                "SELECT COUNT(DISTINCT e.osu_id) FROM tournament_entries e JOIN tournaments t "
                "ON t.id = e.tournament_id WHERE t.guild_id = ? AND t.status != 'cancelled'",
                guild_id,
            ),
        }
        by_year = [
            {"year": r["y"], "tournaments": r["n"]}
            for r in conn.execute(
                """
                SELECT substr(COALESCE(start_date, registration_deadline), 1, 4) AS y, COUNT(*) AS n
                FROM tournaments WHERE guild_id = ? AND status != 'cancelled'
                GROUP BY y HAVING y GLOB '[0-9][0-9][0-9][0-9]' ORDER BY y
                """,
                (guild_id,),
            )
        ]
        by_format = [
            {"team_size": r["team_size"], "tournaments": r["n"]}
            for r in conn.execute(
                """
                SELECT team_size, COUNT(*) AS n FROM tournaments
                WHERE guild_id = ? AND status != 'cancelled'
                GROUP BY team_size ORDER BY team_size
                """,
                (guild_id,),
            )
        ]
        active = [
            {"osu_id": r["osu_id"], "name": r["name"], "tournaments": r["n"]}
            for r in conn.execute(
                """
                SELECT e.osu_id, MAX(e.osu_username) AS name, COUNT(DISTINCT e.tournament_id) AS n
                FROM tournament_entries e JOIN tournaments t ON t.id = e.tournament_id
                WHERE t.guild_id = ? AND t.status != 'cancelled'
                GROUP BY e.osu_id ORDER BY n DESC, name LIMIT 10
                """,
                (guild_id,),
            )
        ]
        podiums = [
            {"osu_id": r["osu_id"], "name": r["name"], "titles": r["n"]}
            for r in conn.execute(
                """
                SELECT e.osu_id, MAX(e.osu_username) AS name, COUNT(*) AS n
                FROM tournament_entries e JOIN tournaments t ON t.id = e.tournament_id
                WHERE t.guild_id = ? AND t.status != 'cancelled' AND e.placement = 1
                GROUP BY e.osu_id ORDER BY n DESC, name LIMIT 10
                """,
                (guild_id,),
            )
        ]

    with db.connect() as conn:
        recent = [
            {
                "tournament_id": r["tid"], "tournament": r["tname"], "stage": r["stage"],
                "team_a": r["team_a"], "team_b": r["team_b"], "points_a": r["points_a"],
                "points_b": r["points_b"], "played_at": r["played_at"], "url": match_url(r["mp_id"]),
            }
            for r in conn.execute(
                """
                SELECT m.mp_id, m.stage, m.team_a, m.team_b, m.points_a, m.points_b, m.played_at,
                       t.id AS tid, t.name AS tname
                FROM tournament_matches m JOIN tournaments t ON t.id = m.tournament_id
                WHERE t.guild_id = ? AND t.status != 'cancelled' AND m.kind = 'match'
                  AND m.team_a IS NOT NULL AND m.team_b IS NOT NULL AND m.played_at IS NOT NULL
                ORDER BY m.played_at DESC LIMIT 8
                """,
                (guild_id,),
            )
        ]

    return {
        "totals": totals,
        "recent_matches": recent,
        "by_year": by_year,
        "by_format": by_format,
        "most_active": active,
        "most_titles": podiums,
        "generated_at": _stamp(),
    }


# -------------------------------------------------------------------- news

def news(limit: int = 20) -> dict[str, Any]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT id, title, body, pinned, author_name, created_at, updated_at
            FROM site_news ORDER BY pinned DESC, created_at DESC, id DESC LIMIT ?
            """,
            (max(1, min(limit, 100)),),
        ).fetchall()

    return {
        "news": [
            {
                "id": r["id"], "title": r["title"], "body": r["body"], "pinned": bool(r["pinned"]),
                "author": r["author_name"], "created_at": r["created_at"], "updated_at": r["updated_at"],
            }
            for r in rows
        ],
        "generated_at": _stamp(),
    }


# ---------------------------------------------------------------- mappools

def mappool_index(guild_id: int) -> dict[str, Any]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT t.id, t.name, t.format, COALESCE(t.start_date, t.registration_deadline) AS date,
                   COUNT(p.beatmap_id) AS maps, COUNT(DISTINCT p.stage) AS stages, i.label
            FROM tournament_pool_maps p
            JOIN tournaments t ON t.id = p.tournament_id
            LEFT JOIN tournament_pool_info i ON i.tournament_id = t.id
            WHERE t.guild_id = ? AND t.status != 'cancelled'
            GROUP BY t.id ORDER BY date DESC, t.id DESC
            """,
            (guild_id,),
        ).fetchall()

    return {
        "pools": [
            {"id": r["id"], "name": r["name"], "format": r["format"], "date": r["date"],
             "maps": r["maps"], "stages": r["stages"], "label": r["label"]}
            for r in rows
        ],
        "generated_at": _stamp(),
    }


def mappool(guild_id: int, tournament_id: int) -> dict[str, Any] | None:
    with db.connect() as conn:
        t = conn.execute(
            "SELECT id, name, format, COALESCE(start_date, registration_deadline) AS date, forum_url "
            "FROM tournaments WHERE id = ? AND guild_id = ? AND status != 'cancelled'",
            (tournament_id, guild_id),
        ).fetchone()

        if t is None:
            return None

        label = conn.execute(
            "SELECT label FROM tournament_pool_info WHERE tournament_id = ?", (tournament_id,)
        ).fetchone()
        maps = conn.execute(
            "SELECT stage, beatmap_id, slot FROM tournament_pool_maps WHERE tournament_id = ? ORDER BY rowid",
            (tournament_id,),
        ).fetchall()

    if not maps:
        return None

    return {
        "id": t["id"], "name": t["name"], "format": t["format"], "date": t["date"],
        "forum_url": t["forum_url"], "label": label["label"] if label else None,
        "maps": [
            {"stage": m["stage"], "beatmap_id": m["beatmap_id"], "slot": m["slot"],
             "url": f"https://osu.ppy.sh/beatmaps/{m['beatmap_id']}"}
            for m in maps
        ],
        "generated_at": _stamp(),
    }


def site_text() -> dict[str, Any]:
    """Texts the owner changed on the site: {"en": {path: text}, "ro": {...}}."""

    out: dict[str, dict[str, str]] = {"en": {}, "ro": {}}

    with db.connect() as conn:
        for row in conn.execute("SELECT lang, path, value FROM site_text"):
            out.setdefault(row["lang"], {})[row["path"]] = row["value"]

    return {"overrides": out}

def schedule(guild_id: int) -> dict[str, Any]:
    """Matches for the calendar: the sheets' schedules and recent results."""
    with db.connect() as conn:
        upcoming = [
            {
                "tournament_id": r["tid"], "tournament": r["tname"], "series": r["series"],
                "stage": r["stage"], "when": r["when_utc"], "has_time": bool(r["has_time"]),
                "team1": r["team1"], "team2": r["team2"], "romanian": bool(r["romanian"]),
                "played": bool(r["played"]), "stream": r["twitch"],
                "url": match_url(r["mp_id"]) if r["mp_id"] else None,
            }
            for r in conn.execute(
                """
                SELECT s.stage, s.when_utc, s.has_time, s.team1, s.team2, s.romanian,
                       s.played, s.twitch, s.mp_id, t.id AS tid, t.name AS tname, t.series
                FROM tournament_schedule s JOIN tournaments t ON t.id = s.tournament_id
                WHERE t.guild_id = ? AND t.status != 'cancelled' AND s.when_utc IS NOT NULL
                  AND s.when_utc >= date('now', '-45 day') AND s.when_utc <= date('now', '+270 day')
                ORDER BY s.when_utc LIMIT 1500
                """,
                (guild_id,),
            )
        ]
        results = [
            {
                "tournament_id": r["tid"], "tournament": r["tname"], "series": r["series"],
                "stage": r["stage"], "when": r["played_at"], "team1": r["team_a"], "team2": r["team_b"],
                "points1": r["points_a"], "points2": r["points_b"], "url": match_url(r["mp_id"]),
            }
            for r in conn.execute(
                """
                SELECT m.mp_id, m.stage, m.team_a, m.team_b, m.points_a, m.points_b, m.played_at,
                       t.id AS tid, t.name AS tname, t.series
                FROM tournament_matches m JOIN tournaments t ON t.id = m.tournament_id
                WHERE t.guild_id = ? AND t.status != 'cancelled' AND m.kind = 'match'
                  AND m.team_a IS NOT NULL AND m.team_b IS NOT NULL AND m.played_at IS NOT NULL
                  AND m.played_at >= date('now', '-45 day')
                ORDER BY m.played_at DESC LIMIT 1500
                """,
                (guild_id,),
            )
        ]
    return {"upcoming": upcoming, "results": results, "generated_at": _stamp()}
