"""What the website shows about the Discord server and its staff."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

from utils import tournaments as db


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _public(channel, guild) -> bool:
    """Only channels everybody can see are named on the website."""

    try:
        return channel.permissions_for(guild.default_role).view_channel
    except Exception:
        return False


def server(guild) -> dict[str, Any]:
    """Counts about the server, the linked osu! accounts and the activity."""

    since = (datetime.now(timezone.utc) - timedelta(days=30)).date().isoformat()

    with db.connect() as conn:
        linked = conn.execute("SELECT COUNT(*) FROM osu_accounts").fetchone()[0]
        buckets = {"1 - 999": 0, "1,000 - 9,999": 0, "10,000 - 99,999": 0, "100,000+": 0}

        for row in conn.execute(
            "SELECT global_rank FROM osu_accounts WHERE global_rank IS NOT NULL AND global_rank > 0"
        ):
            rank = row[0]
            key = "1 - 999" if rank < 1000 else "1,000 - 9,999" if rank < 10000 else "10,000 - 99,999" if rank < 100000 else "100,000+"
            buckets[key] += 1

        counties = [
            {"name": r["county_name"], "players": r["n"]}
            for r in conn.execute(
                "SELECT county_name, COUNT(*) AS n FROM osu_counties GROUP BY county_name ORDER BY n DESC, county_name LIMIT 12"
            )
        ]
        days = [
            {"day": r["day"], "messages": r["n"]}
            for r in conn.execute(
                "SELECT day, SUM(messages) AS n FROM message_stats WHERE day >= ? GROUP BY day ORDER BY day",
                (since,),
            )
        ]
        per_channel = [
            (r["channel_id"], r["n"])
            for r in conn.execute(
                "SELECT channel_id, SUM(messages) AS n FROM message_stats WHERE day >= ? "
                "GROUP BY channel_id ORDER BY n DESC LIMIT 30",
                (since,),
            )
        ]
        tracking_since = conn.execute("SELECT MIN(day) FROM message_stats").fetchone()[0]

    channels = []

    if guild is not None:
        for channel_id, count in per_channel:
            channel = guild.get_channel(channel_id)

            if channel is not None and _public(channel, guild):
                channels.append({"name": channel.name, "messages": count})

            if len(channels) == 8:
                break

    payload: dict[str, Any] = {
        "linked_accounts": linked,
        "rank_buckets": [{"label": k, "players": v} for k, v in buckets.items()],
        "counties": counties,
        "messages_by_day": days,
        "messages_30d": sum(d["messages"] for d in days),
        "top_channels": channels,
        "tracking_since": tracking_since,
        "generated_at": _stamp(),
    }

    if guild is not None:
        humans = sum(1 for m in guild.members if not m.bot) if guild.chunked else guild.member_count
        payload.update(
            {
                "name": guild.name,
                "members": guild.member_count,
                "humans": humans,
                "text_channels": sum(1 for c in guild.text_channels if _public(c, guild)),
                "voice_channels": sum(1 for c in guild.voice_channels if _public(c, guild)),
                "roles": len(guild.roles) - 1,
                "boosts": guild.premium_subscription_count,
                "boost_level": guild.premium_tier,
                "created_at": guild.created_at.date().isoformat(),
                "icon": str(guild.icon.url) if guild.icon else None,
            }
        )

    return payload


def staff_role_ids(guild) -> list[int]:
    raw = os.getenv("WEB_STAFF_ROLE_IDS", "").replace(" ", "")
    ids = [int(x) for x in raw.split(",") if x.isdigit()]

    if ids:
        return ids

    with db.connect() as conn:
        return [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT staff_role_id FROM tournament_brackets WHERE guild_id = ? AND staff_role_id IS NOT NULL",
                (guild.id,),
            )
        ]


def staff(guild) -> dict[str, Any]:
    """Members of the staff roles, with their osu! profile when linked."""

    groups = []

    if guild is None:
        return {"groups": groups, "generated_at": _stamp()}

    with db.connect() as conn:
        accounts = {
            r["discord_id"]: (r["osu_id"], r["osu_username"])
            for r in conn.execute("SELECT discord_id, osu_id, osu_username FROM osu_accounts")
        }

    seen: set[int] = set()

    for role_id in staff_role_ids(guild):
        role = guild.get_role(role_id)

        if role is None:
            continue

        people = []

        for member in sorted(role.members, key=lambda m: m.display_name.lower()):
            if member.bot or member.id in seen:
                continue

            seen.add(member.id)
            osu = accounts.get(member.id)
            people.append(
                {
                    "name": member.display_name,
                    "avatar": str(member.display_avatar.replace(size=64).url),
                    "osu_id": osu[0] if osu else None,
                    "osu_name": osu[1] if osu else None,
                }
            )

        if people:
            groups.append({"role": role.name, "people": people})

    return {"groups": groups, "generated_at": _stamp()}
