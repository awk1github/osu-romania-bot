"""
The data the website shows, as plain dictionaries ready for JSON.

Only public information goes in here: tournaments, matches, scores and
circuit points. Nothing links a Discord account to an osu! account.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from utils import circuit
from utils import tournament_wiki as wiki_data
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
