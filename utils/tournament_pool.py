"""
Mappools of tournaments, read from the Mappool tab of a sheet.

A match can hold maps that are not part of the pool: warmups. Once a
tournament's pool is stored, scores on other maps of its matches are
not counted in ratings, match costs or records (see
`tournament_skill.valid_sql`).
"""

from __future__ import annotations

from utils import tournaments as db
from utils.tournament_sheet import PoolMap


def store_pool(tournament_id: int, pools: list[PoolMap]) -> int:
    """Replace the stored pool of a tournament; returns its size."""

    with db.connect() as conn:
        conn.execute(
            "DELETE FROM tournament_pool_maps WHERE tournament_id = ?",
            (tournament_id,),
        )

        for item in pools:
            conn.execute(
                "INSERT OR IGNORE INTO tournament_pool_maps"
                " (tournament_id, stage, beatmap_id, slot)"
                " VALUES (?, ?, ?, ?)",
                (tournament_id, item.stage, item.beatmap_id, item.slot),
            )

        conn.commit()

        return conn.execute(
            "SELECT COUNT(DISTINCT beatmap_id) FROM tournament_pool_maps"
            " WHERE tournament_id = ?",
            (tournament_id,),
        ).fetchone()[0]


def pool_for_division(
    pools: list[PoolMap],
    division: str | None,
) -> list[PoolMap]:
    """The pool of one division; tabs without a division count for all."""

    return [
        item
        for item in pools
        if item.division is None or item.division == division
    ]


def pool_of(tournament_id: int) -> list[tuple[str, str | None, int]]:
    """(stage, slot, beatmap id) of a tournament's pool."""

    with db.connect() as conn:
        return [
            (row["stage"], row["slot"], row["beatmap_id"])
            for row in conn.execute(
                "SELECT stage, slot, beatmap_id FROM tournament_pool_maps"
                " WHERE tournament_id = ? ORDER BY stage, slot, beatmap_id",
                (tournament_id,),
            )
        ]
