"""
Follower DMs, deadline reminders and "looking for team" posts.

Everything that talks to Discord for those features lives here so the
cog and the persistent buttons can share it.
"""

from __future__ import annotations

import asyncio
import sqlite3
from typing import Any, Coroutine

import discord
from discord.ext import commands

from utils import tournaments as db
from utils.tournament_embed import discord_timestamp

# Seconds between two DMs. Keeps a big follower list well under
# Discord's rate limits.
DM_SPACING = 0.4

NOTIFY_KINDS = {
    "stream": ("📺", "Stream", discord.Color.purple),
    "qualifier": ("📊", "Qualifier results", discord.Color.blue),
    "match": ("⚔️", "Match result", discord.Color.green),
    "news": ("📰", "News", discord.Color.gold),
}

# Background tasks need a strong reference or they can be
# garbage collected before they finish.
_background: set[asyncio.Task] = set()


def spawn(coro: Coroutine[Any, Any, Any]) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _background.add(task)
    task.add_done_callback(_background.discard)
    return task


# --------------------------------------------------
# FOLLOWER DMS
# --------------------------------------------------

def unfollow_view(tournament_id: int) -> discord.ui.View:
    # Imported here: the views module imports this one.
    from views.tournament import UnfollowButton

    view = discord.ui.View(timeout=None)
    view.add_item(UnfollowButton(tournament_id))

    return view


def follower_embed(
    row: sqlite3.Row | Any,
    title: str,
    description: str,
    *,
    color: discord.Color | None = None,
    link: str | None = None,
) -> discord.Embed:
    embed = discord.Embed(
        title=f"{title}",
        description=description[:4000],
        color=color or discord.Color.blurple(),
    )

    embed.set_author(name=row["name"])

    if link:
        embed.add_field(name="Link", value=link[:1000], inline=False)

    embed.set_footer(
        text=f"You follow tournament #{row['id']} • "
        "press Unfollow to stop these messages"
    )

    return embed


async def send_dm(
    user: discord.abc.User,
    embed: discord.Embed,
    view: discord.ui.View | None = None,
) -> bool:
    """Send a DM. Returns False if the user cannot receive it."""

    try:
        await user.send(embed=embed, view=view)
        return True

    except (discord.Forbidden, discord.HTTPException):
        return False


async def dm_followers(
    bot: commands.Bot,
    tournament_id: int,
    embed: discord.Embed,
) -> tuple[int, int]:
    """DM every follower. Returns (sent, failed)."""

    sent = 0
    failed = 0

    for discord_id in db.get_followers(tournament_id):
        try:
            user = bot.get_user(discord_id) or await bot.fetch_user(
                discord_id
            )
        except discord.HTTPException:
            failed += 1
            continue

        if await send_dm(user, embed, unfollow_view(tournament_id)):
            sent += 1
        else:
            failed += 1

        await asyncio.sleep(DM_SPACING)

    return sent, failed


def notify_followers(
    bot: commands.Bot,
    tournament_id: int,
    embed: discord.Embed,
) -> None:
    """Fire and forget: DMs are sent in the background."""

    if not db.get_followers(tournament_id):
        return

    spawn(_safe(dm_followers(bot, tournament_id, embed)))


async def _safe(coro: Coroutine[Any, Any, Any]) -> None:
    try:
        await coro
    except Exception as error:  # background task: never crash the bot
        print(
            "[TOURNAMENTS] Background task error: "
            f"{type(error).__name__}: {error}"
        )


def lineup_change_embed(
    row: sqlite3.Row | Any,
    diff: dict[str, list[str]],
    count: int,
    noun: str,
) -> discord.Embed | None:
    """Embed describing a lineup change, or None if nothing changed."""

    if not any(diff.values()):
        return None

    embed = follower_embed(
        row,
        "📋 Lineup updated",
        f"The lineup now has **{count}** {noun}.",
        color=discord.Color.blue(),
    )

    for key, label in (
        ("added", "➕ Joined"),
        ("removed", "➖ Left"),
        ("moved", "🔀 Moved"),
    ):
        if diff[key]:
            value = "\n".join(diff[key])

            if len(value) > 1000:
                value = value[:990].rsplit("\n", 1)[0] + "\n…"

            embed.add_field(name=label, value=value, inline=False)

    return embed


STATUS_MESSAGES = {
    "registration": (
        "🟢 Registration open",
        "Registration is open again.",
        discord.Color.green,
    ),
    "ongoing": (
        "▶️ Tournament started",
        "Registration is closed and the tournament is now ongoing.",
        discord.Color.gold,
    ),
    "finished": (
        "🏁 Tournament finished",
        "This tournament is over. Thanks for following!",
        discord.Color.dark_grey,
    ),
    "cancelled": (
        "❌ Tournament cancelled",
        "This tournament has been cancelled.",
        discord.Color.red,
    ),
}


def status_change_embed(
    row: sqlite3.Row | Any,
    status: str,
) -> discord.Embed:
    title, text, color = STATUS_MESSAGES[status]

    return follower_embed(row, title, text, color=color())


def staff_update_embed(
    row: sqlite3.Row | Any,
    kind: str,
    message: str,
    link: str | None,
) -> discord.Embed:
    emoji, label, color = NOTIFY_KINDS[kind]

    return follower_embed(
        row,
        f"{emoji} {label}",
        message,
        color=color(),
        link=link,
    )


# --------------------------------------------------
# DEADLINE REMINDERS
# --------------------------------------------------

def reminder_embed(
    row: sqlite3.Row | Any,
    kind: str,
    entry_count: int,
) -> discord.Embed:
    deadline = row["registration_deadline"]

    when = "in **1 hour**" if kind == "1h" else "in **less than 24 hours**"

    embed = discord.Embed(
        title=f"⏰ {row['name']}",
        description=(
            f"Registration closes {when}: "
            f"{discord_timestamp(deadline, 'F')} "
            f"({discord_timestamp(deadline, 'R')})."
        ),
        color=(
            discord.Color.red() if kind == "1h" else discord.Color.orange()
        ),
    )

    if entry_count:
        embed.add_field(
            name="Signed up so far",
            value=str(entry_count),
            inline=True,
        )

    links = []

    if row["signup_url"]:
        links.append(f"[Sign up]({row['signup_url']})")

    if row["forum_url"]:
        links.append(f"[Forum post]({row['forum_url']})")

    if links:
        embed.add_field(name="Links", value=" • ".join(links))

    return embed


async def send_reminder(
    bot: commands.Bot,
    row: sqlite3.Row,
    kind: str,
) -> None:
    guild = bot.get_guild(row["guild_id"])

    if guild is None:
        return

    config = db.get_brackets(guild.id)
    entries = db.get_entries(row["id"])
    embed = reminder_embed(row, kind, len(entries))

    for post in db.get_posts(row["id"]):
        channel = guild.get_channel(post["channel_id"])

        if not isinstance(channel, discord.TextChannel):
            continue

        settings = config.get(post["bracket"])
        role_id = settings["ping_role_id"] if settings else None
        role = guild.get_role(role_id) if role_id else None

        try:
            await channel.send(
                content=role.mention if role else None,
                embed=embed,
                reference=discord.MessageReference(
                    message_id=post["message_id"],
                    channel_id=post["channel_id"],
                    guild_id=guild.id,
                    fail_if_not_exists=False,
                ),
                allowed_mentions=(
                    discord.AllowedMentions(roles=[role])
                    if role
                    else discord.AllowedMentions.none()
                ),
            )
        except (discord.Forbidden, discord.HTTPException):
            continue

    followers = discord.Embed(
        title=embed.title,
        description=embed.description,
        color=embed.color,
    )
    followers.set_author(name=row["name"])

    for field in embed.fields:
        followers.add_field(
            name=field.name,
            value=field.value,
            inline=field.inline,
        )

    followers.set_footer(
        text=f"You follow tournament #{row['id']} • "
        "press Unfollow to stop these messages"
    )

    notify_followers(bot, row["id"], followers)


async def run_reminders(bot: commands.Bot) -> int:
    """Send every deadline reminder that is due. Returns the count."""

    count = 0

    for row, kind in db.due_reminders():
        # Mark first: if sending fails halfway, a reminder is lost
        # rather than repeated every minute.
        db.mark_reminded(row["id"], kind)

        await send_reminder(bot, row, kind)
        count += 1

    return count


# --------------------------------------------------
# LOOKING FOR TEAM
# --------------------------------------------------

def build_lft_embed(
    tournament: sqlite3.Row | Any,
    member: discord.abc.User,
    account: sqlite3.Row | Any,
    answers: dict[str, str],
    *,
    state: str = "open",
) -> discord.Embed:
    colors = {
        "open": discord.Color.orange(),
        "found": discord.Color.green(),
        "expired": discord.Color.dark_grey(),
    }

    embed = discord.Embed(
        title=f"🔎 Looking for a team — {tournament['name']}",
        description=(
            f"{member.mention} • "
            f"[{account['osu_username']}]"
            f"(https://osu.ppy.sh/users/{account['osu_id']})"
        ),
        color=colors[state],
    )

    rank = account["global_rank"]

    if rank:
        embed.add_field(name="Rank", value=f"#{rank:,}", inline=True)

    embed.add_field(
        name="Format",
        value=f"{tournament['format']}",
        inline=True,
    )

    for label, text in answers.items():
        if text:
            embed.add_field(
                name=label,
                value=text[:1000],
                inline=False,
            )

    footer = {
        "open": "Send them a message if you want to team up!",
        "found": "✅ Found a team",
        "expired": "⌛ Expired — registration is closed",
    }[state]

    embed.set_footer(text=footer)

    return embed


async def expire_lft(bot: commands.Bot) -> int:
    """Close LFT posts of tournaments that stopped taking players."""

    count = 0

    for lft in db.lft_to_expire():
        db.set_lft_status(lft["id"], "expired")
        count += 1

        if not lft["channel_id"] or not lft["message_id"]:
            continue

        channel = bot.get_channel(lft["channel_id"])

        if channel is None:
            continue

        try:
            message = await channel.fetch_message(lft["message_id"])

            if message.embeds:
                embed = message.embeds[0].copy()
                embed.color = discord.Color.dark_grey()
                embed.set_footer(
                    text="⌛ Expired — registration is closed"
                )
                await message.edit(embed=embed, view=None)
            else:
                await message.edit(view=None)

        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            continue

    return count
