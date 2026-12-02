"""
Discord login for the website.

Visitors log in with Discord (identify scope only). The site then asks the
bot's own view of the server what that member may do, every time:

* editors: administrators, plus members of the roles in WEB_EDITOR_ROLE_IDS
  (comma separated role ids). They can edit tournaments and post news.

The login is kept in a signed cookie (nothing is stored in the database).
It is off until DISCORD_CLIENT_ID, DISCORD_CLIENT_SECRET, WEB_SESSION_SECRET
and WEB_PUBLIC_URL are set.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import aiohttp
from aiohttp import web
from dotenv import load_dotenv

load_dotenv()  # the settings below are read when this file is imported

log = logging.getLogger(__name__)

CLIENT_ID = os.getenv("DISCORD_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "")
SECRET = os.getenv("WEB_SESSION_SECRET", "")
PUBLIC_URL = os.getenv("WEB_PUBLIC_URL", "").rstrip("/")
EDITOR_ROLES = {
    int(x) for x in os.getenv("WEB_EDITOR_ROLE_IDS", "").replace(" ", "").split(",") if x.isdigit()
}

COOKIE = "osuro_session"
STATE_COOKIE = "osuro_state"
SESSION_SECONDS = 7 * 86400

DISCORD = "https://discord.com/api/v10"

bot: Any = None


def enabled() -> bool:
    return bool(CLIENT_ID and CLIENT_SECRET and SECRET and PUBLIC_URL)


def guild_id() -> int:
    return int(os.getenv("GUILD_ID", "0") or 0)


# -------------------------------------------------------------- cookies

def _sign(payload: str) -> str:
    return hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()


def pack(data: dict[str, Any]) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).decode()

    return f"{raw}.{_sign(raw)}"


def unpack(value: str | None) -> dict[str, Any] | None:
    if not value or "." not in value or not SECRET:
        return None

    raw, signature = value.rsplit(".", 1)

    if not hmac.compare_digest(signature, _sign(raw)):
        return None

    try:
        data = json.loads(base64.urlsafe_b64decode(raw.encode()))
    except Exception:
        return None

    if not isinstance(data, dict) or data.get("exp", 0) < time.time():
        return None

    return data


def session(request: web.Request) -> dict[str, Any] | None:
    return unpack(request.cookies.get(COOKIE))


def _secure() -> bool:
    return PUBLIC_URL.startswith("https://")


def _safe_next(value: str | None) -> str:
    """Only paths of this site: never another address."""

    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value

    return "/"


# ------------------------------------------------------------ permissions

async def member_of(uid: int):
    """The server member with this id, or None."""

    guild = bot.get_guild(guild_id()) if bot else None

    if guild is None:
        return None

    member = guild.get_member(uid)

    if member is None:
        try:
            member = await guild.fetch_member(uid)
        except Exception:
            member = None

    return member


OWNER_IDS = {
    int(x) for x in os.getenv("WEB_OWNER_IDS", "").replace(" ", "").split(",") if x.isdigit()
}


def is_owner(member) -> bool:
    """The server owner (or an id listed in WEB_OWNER_IDS): may edit the site's texts."""

    if member is None:
        return False

    return member.id in OWNER_IDS or member.id == getattr(member.guild, "owner_id", 0)


def can_edit(member) -> bool:
    if member is None:
        return False

    if member.guild_permissions.administrator:
        return True

    return any(role.id in EDITOR_ROLES for role in member.roles)


async def current(request: web.Request) -> dict[str, Any] | None:
    """{uid, name, avatar, can_edit} of the logged-in visitor, if any."""

    data = session(request)

    if not data:
        return None

    member = await member_of(int(data["uid"]))

    return {
        "uid": int(data["uid"]),
        "name": data.get("name") or "",
        "avatar": data.get("avatar"),
        "member": member is not None,
        "can_edit": can_edit(member),
        "owner": is_owner(member),
    }


def same_origin(request: web.Request) -> bool:
    """Requests that change data must come from the site itself."""

    origin = request.headers.get("Origin")

    if origin is None:
        return True  # not a browser cross-site request

    return bool(PUBLIC_URL) and origin.rstrip("/") == PUBLIC_URL


async def require_editor(request: web.Request) -> tuple[dict[str, Any] | None, web.Response | None]:
    if not same_origin(request):
        return None, web.json_response({"error": "bad origin"}, status=403)

    user = await current(request)

    if user is None:
        return None, web.json_response({"error": "log in first"}, status=401)

    if not user["can_edit"]:
        return None, web.json_response({"error": "not allowed"}, status=403)

    return user, None


async def require_owner(request: web.Request) -> tuple[dict[str, Any] | None, web.Response | None]:
    user, denied = await require_editor(request)

    if denied:
        return None, denied

    if not user["owner"]:
        return None, web.json_response({"error": "only the server owner can edit texts"}, status=403)

    return user, None


# ----------------------------------------------------------------- routes

async def login(request: web.Request) -> web.Response:
    if not enabled():
        return web.json_response({"error": "login is not set up"}, status=503)

    state = secrets.token_urlsafe(24)
    nxt = _safe_next(request.query.get("next"))
    url = "https://discord.com/oauth2/authorize?" + urlencode(
        {
            "client_id": CLIENT_ID,
            "redirect_uri": f"{PUBLIC_URL}/api/v1/auth/callback",
            "response_type": "code",
            "scope": "identify",
            "state": state,
            "prompt": "none",
        }
    )
    response = web.HTTPFound(url)
    response.set_cookie(
        STATE_COOKIE, pack({"state": state, "next": nxt, "exp": time.time() + 600}),
        max_age=600, httponly=True, secure=_secure(), samesite="Lax", path="/api/v1/auth",
    )

    return response


async def callback(request: web.Request) -> web.Response:
    if not enabled():
        return web.json_response({"error": "login is not set up"}, status=503)

    saved = unpack(request.cookies.get(STATE_COOKIE))
    code = request.query.get("code")

    if not saved or not code or not hmac.compare_digest(str(saved.get("state")), request.query.get("state", "")):
        return web.json_response({"error": "login expired, try again"}, status=400)

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as http:
            async with http.post(
                f"{DISCORD}/oauth2/token",
                data={
                    "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "grant_type": "authorization_code",
                    "code": code, "redirect_uri": f"{PUBLIC_URL}/api/v1/auth/callback",
                },
            ) as reply:
                token = await reply.json()

            async with http.get(
                f"{DISCORD}/users/@me", headers={"Authorization": f"Bearer {token.get('access_token', '')}"}
            ) as reply:
                me = await reply.json()
    except Exception:
        log.exception("discord login failed")

        return web.json_response({"error": "could not reach Discord"}, status=502)

    if "id" not in me:
        return web.json_response({"error": "Discord refused the login"}, status=400)

    response = web.HTTPFound(_safe_next(saved.get("next")))
    response.set_cookie(
        COOKIE,
        pack({
            "uid": int(me["id"]), "name": me.get("global_name") or me.get("username") or "",
            "avatar": f"https://cdn.discordapp.com/avatars/{me['id']}/{me['avatar']}.png?size=64" if me.get("avatar") else None,
            "exp": time.time() + SESSION_SECONDS,
        }),
        max_age=SESSION_SECONDS, httponly=True, secure=_secure(), samesite="Lax", path="/",
    )
    response.del_cookie(STATE_COOKIE, path="/api/v1/auth")

    return response


async def me(request: web.Request) -> web.Response:
    user = await current(request) if enabled() else None
    payload = {"enabled": enabled(), "logged_in": user is not None}

    if user:
        payload.update(name=user["name"], avatar=user["avatar"], can_edit=user["can_edit"], owner=user["owner"])

    return web.json_response(payload, headers={"Cache-Control": "no-store"})


async def logout(request: web.Request) -> web.Response:
    if not same_origin(request):
        return web.json_response({"error": "bad origin"}, status=403)

    response = web.json_response({"ok": True})
    response.del_cookie(COOKIE, path="/")

    return response


def register(app: web.Application, discord_bot: Any) -> None:
    global bot
    bot = discord_bot
    app.router.add_get("/api/v1/auth/login", login)
    app.router.add_get("/api/v1/auth/callback", callback)
    app.router.add_get("/api/v1/auth/me", me)
    app.router.add_post("/api/v1/auth/logout", logout)
