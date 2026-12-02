"""
Changes made from the website by logged-in editors (see web_auth).

Every handler checks the editor again, validates every value and reuses the
same functions as the Discord commands, so both ways behave the same.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from aiohttp import web

from utils import tournament_wiki as wiki
from utils import tournaments as db
from utils import web_auth, web_cache

log = logging.getLogger(__name__)

STATUSES = ("registration", "ongoing", "finished", "cancelled")


def _json(payload: Any, status: int = 200) -> web.Response:
    return web.json_response(payload, status=status, headers={"Cache-Control": "no-store"})


async def _body(request: web.Request) -> dict[str, Any] | None:
    try:
        data = await request.json()
    except Exception:
        return None

    return data if isinstance(data, dict) else None


def _text(value: Any, limit: int = 2000) -> str | None:
    """None = field not sent. Other values become stripped text."""

    if value is None:
        return None

    return str(value)[:limit]


def _https(url: str) -> bool:
    return url.startswith("https://") and " " not in url and len(url) <= 300


# --------------------------------------------------------------- tournament

async def edit_tournament(request: web.Request) -> web.Response:
    user, denied = await web_auth.require_editor(request)

    if denied:
        return denied

    try:
        tid = int(request.match_info["tid"])
    except ValueError:
        return _json({"error": "bad id"}, 400)

    data = await _body(request)

    if data is None:
        return _json({"error": "bad request"}, 400)

    guild_id = web_auth.guild_id()
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM tournaments WHERE id = ? AND guild_id = ?", (tid, guild_id)
        ).fetchone()

    if row is None:
        return _json({"error": "unknown tournament"}, 404)

    texts = {
        "description": _text(data.get("description")),
        "host": _text(data.get("host")),
        "winner": _text(data.get("winner")),
        "runner_up": _text(data.get("runner_up")),
        "name": _text(data.get("name")),
    }
    teams = data.get("teams")

    if teams in ("", None):
        teams = None
    else:
        try:
            teams = int(teams)
        except (TypeError, ValueError):
            return _json({"error": "teams must be a number"}, 400)

    problem = wiki.check_edit(
        teams=teams,
        **{k: (v if v not in ("", "-") else None) for k, v in texts.items()},
    )

    if problem:
        return _json({"error": problem}, 400)

    add_link = None
    link = data.get("add_link")

    if isinstance(link, dict) and link.get("label") and link.get("url"):
        label, url = str(link["label"]).strip(), str(link["url"]).strip()

        if not _https(url):
            return _json({"error": "links must start with https://"}, 400)

        problem = wiki.check_edit(link_label=label)

        if problem:
            return _json({"error": problem}, 400)

        add_link = (label, url)

    status = data.get("status")

    if status is not None and status not in STATUSES:
        return _json({"error": "bad status"}, 400)

    forum = _text(data.get("forum_url"), 300)

    if forum and not _https(forum.strip()):
        return _json({"error": "the forum link must start with https://"}, 400)

    def apply() -> list[str]:
        changes = wiki.edit(
            tid, user["uid"],
            description=texts["description"], host=texts["host"], winner=texts["winner"],
            runner_up=texts["runner_up"], add_link=add_link,
            remove_link=_text(data.get("remove_link"), 100),
        )
        changes += wiki.edit_facts(tid, name=texts["name"] if texts["name"] not in ("", "-") else None, teams=teams)

        with db.connect() as conn:
            if status is not None and status != row["status"]:
                conn.execute("UPDATE tournaments SET status = ? WHERE id = ?", (status, tid))
                changes.append(f"status set to {status}")

            if forum is not None:
                conn.execute(
                    "UPDATE tournaments SET forum_url = ? WHERE id = ?",
                    (forum.strip() or None, tid),
                )
                changes.append("forum link updated")

            circuit = data.get("circuit")

            if isinstance(circuit, dict):
                conn.execute(
                    "INSERT OR IGNORE INTO circuit_tournaments (tournament_id) VALUES (?)", (tid,)
                )

                if "counts" in circuit:
                    conn.execute(
                        "UPDATE circuit_tournaments SET counts = ? WHERE tournament_id = ?",
                        (1 if circuit["counts"] else 0, tid),
                    )
                    changes.append("circuit: counts " + ("yes" if circuit["counts"] else "no"))

                if circuit.get("multiplier") not in (None, ""):
                    multiplier = float(circuit["multiplier"])

                    if not 0 <= multiplier <= 5:
                        raise ValueError("multiplier must be between 0 and 5")

                    conn.execute(
                        "UPDATE circuit_tournaments SET multiplier = ? WHERE tournament_id = ?",
                        (multiplier, tid),
                    )
                    changes.append(f"circuit: multiplier {multiplier:g}")

                for key in ("bracket_slots", "qualifier_players"):
                    if key in circuit:
                        value = circuit[key]
                        value = None if value in (None, "") else int(value)

                        if value is not None and not 1 <= value <= 4096:
                            raise ValueError(f"{key} must be between 1 and 4096")

                        conn.execute(
                            f"UPDATE circuit_tournaments SET {key} = ? WHERE tournament_id = ?",
                            (value, tid),
                        )
                        changes.append(f"circuit: {key.replace('_', ' ')} updated")

            conn.commit()

        return changes

    import asyncio

    try:
        changes = await asyncio.to_thread(apply)
    except ValueError as error:
        return _json({"error": str(error)}, 400)

    web_cache.invalidate()
    log.info("site edit: tournament %s by %s (%s): %s", tid, user["name"], user["uid"], changes)

    return _json({"ok": True, "changes": changes})


# --------------------------------------------------------------------- news

def _news_fields(data: dict[str, Any]) -> tuple[str, str, int] | str:
    title = str(data.get("title") or "").strip()
    body = str(data.get("body") or "").strip()

    if not 3 <= len(title) <= 120:
        return "The title must be 3–120 characters."

    if not 1 <= len(body) <= 4000:
        return "The text must be 1–4000 characters."

    return title, body, 1 if data.get("pinned") else 0


async def create_news(request: web.Request) -> web.Response:
    user, denied = await web_auth.require_editor(request)

    if denied:
        return denied

    data = await _body(request)

    if data is None:
        return _json({"error": "bad request"}, 400)

    fields = _news_fields(data)

    if isinstance(fields, str):
        return _json({"error": fields}, 400)

    title, body, pinned = fields

    with db.connect() as conn:
        cursor = conn.execute(
            "INSERT INTO site_news (title, body, pinned, author_id, author_name) VALUES (?, ?, ?, ?, ?)",
            (title, body, pinned, user["uid"], user["name"] or "staff"),
        )
        conn.commit()

    web_cache.invalidate()
    log.info("site news %s posted by %s", cursor.lastrowid, user["uid"])

    return _json({"ok": True, "id": cursor.lastrowid})


async def update_news(request: web.Request) -> web.Response:
    user, denied = await web_auth.require_editor(request)

    if denied:
        return denied

    try:
        nid = int(request.match_info["nid"])
    except ValueError:
        return _json({"error": "bad id"}, 400)

    data = await _body(request)
    fields = _news_fields(data or {})

    if isinstance(fields, str):
        return _json({"error": fields}, 400)

    title, body, pinned = fields

    with db.connect() as conn:
        cursor = conn.execute(
            "UPDATE site_news SET title = ?, body = ?, pinned = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (title, body, pinned, nid),
        )
        conn.commit()

    if not cursor.rowcount:
        return _json({"error": "unknown post"}, 404)

    web_cache.invalidate()
    log.info("site news %s edited by %s", nid, user["uid"])

    return _json({"ok": True})


async def delete_news(request: web.Request) -> web.Response:
    user, denied = await web_auth.require_editor(request)

    if denied:
        return denied

    try:
        nid = int(request.match_info["nid"])
    except ValueError:
        return _json({"error": "bad id"}, 400)

    with db.connect() as conn:
        cursor = conn.execute("DELETE FROM site_news WHERE id = ?", (nid,))
        conn.commit()

    if not cursor.rowcount:
        return _json({"error": "unknown post"}, 404)

    web_cache.invalidate()
    log.info("site news %s deleted by %s", nid, user["uid"])

    return _json({"ok": True})


TEXT_PATH = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z0-9_]+){0,5}$")


async def edit_site_text(request: web.Request) -> web.Response:
    """Change (or, with an empty value, reset) one text of the site. Owner only."""

    user, denied = await web_auth.require_owner(request)

    if denied:
        return denied

    data = await _body(request)

    if data is None:
        return _json({"error": "bad request"}, 400)

    lang, path, value = data.get("lang"), data.get("path"), data.get("value", "")

    if lang not in ("en", "ro") or not isinstance(path, str) or not TEXT_PATH.match(path) or len(path) > 120:
        return _json({"error": "unknown text"}, 400)

    if not isinstance(value, str) or len(value) > 3000:
        return _json({"error": "text is too long (3000 characters at most)"}, 400)

    value = value.strip()

    with db.connect() as conn:
        if value:
            conn.execute(
                """
                INSERT INTO site_text (lang, path, value, updated_by) VALUES (?, ?, ?, ?)
                ON CONFLICT(lang, path) DO UPDATE SET value = excluded.value,
                    updated_by = excluded.updated_by, updated_at = datetime('now')
                """,
                (lang, path, value, user["uid"]),
            )
        else:
            conn.execute("DELETE FROM site_text WHERE lang = ? AND path = ?", (lang, path))

        conn.commit()

    web_cache.invalidate()
    log.info("site text %s/%s %s by %s", lang, path, "changed" if value else "reset", user["uid"])

    return _json({"ok": True})


def register(app: web.Application) -> None:
    app.router.add_post("/api/v1/admin/site-text", edit_site_text)
    app.router.add_post("/api/v1/admin/tournaments/{tid}", edit_tournament)
    app.router.add_post("/api/v1/admin/news", create_news)
    app.router.add_put("/api/v1/admin/news/{nid}", update_news)
    app.router.add_delete("/api/v1/admin/news/{nid}", delete_news)
