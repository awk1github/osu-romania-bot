"""Live streams: a hoisted "Live" role and stream announcements.

When a member goes live (Discord shows them as "Streaming", which happens
when they connect Twitch or YouTube to Discord and start a stream), the bot:

  • gives them the configured live role (hoisted, so they show at the top
    of the member list), and
  • posts their stream in the announcement channel.

When the stream ends the role is removed and the post is edited to show
that the stream is over. If the same person goes live again shortly after
(a crash or a quick restart), the old post is brought back to "live"
instead of posting again.

Needs the **Presence Intent** (Discord Developer Portal > Bot > Privileged
Gateway Intents) and `intents.presences = True` in main.py.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands, tasks
from dotenv import load_dotenv

from utils.embeds import EmbedFactory

load_dotenv()

GUILD_ID = int(os.getenv("GUILD_ID"))

DATABASE_PATH = (
    Path(__file__).resolve().parent.parent
    / "database"
    / "bot.db"
)

# A stream that restarts within this time re-uses the previous post.
REANNOUNCE_GRACE = timedelta(minutes=15)

LIVE_COLOR = discord.Color.from_rgb(145, 70, 255)
ENDED_COLOR = discord.Color.dark_grey()


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def _connect() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    return connection


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def get_stream(member: discord.Member | None) -> discord.Streaming | None:
    """The member's streaming activity, if they are live."""
    if member is None:
        return None
    for activity in member.activities:
        if isinstance(activity, discord.Streaming) and activity.url:
            return activity
    return None


def is_osu_stream(stream: discord.Streaming) -> bool:
    text = " ".join(
        str(part)
        for part in (stream.game, stream.name, stream.details)
        if part
    ).lower()
    return "osu" in text


def platform_name(stream: discord.Streaming) -> str:
    if stream.platform:
        return {
            "twitch": "Twitch",
            "youtube": "YouTube",
        }.get(stream.platform.lower(), stream.platform.title())
    url = (stream.url or "").lower()
    if "twitch.tv" in url:
        return "Twitch"
    if "youtube.com" in url or "youtu.be" in url:
        return "YouTube"
    return "stream"


def format_duration(delta: timedelta) -> str:
    minutes = max(int(delta.total_seconds() // 60), 0)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


class WatchView(discord.ui.View):
    """A single link button. Link buttons need no persistent handler."""

    def __init__(self, url: str) -> None:
        super().__init__(timeout=None)
        self.add_item(
            discord.ui.Button(
                label="Watch stream",
                emoji="📺",
                style=discord.ButtonStyle.link,
                url=url,
            )
        )


# --------------------------------------------------
# COG
# --------------------------------------------------

class Streams(commands.Cog):
    streams = app_commands.Group(
        name="streams",
        description="Live role and stream announcements.",
        guild_ids=[GUILD_ID],
        default_permissions=discord.Permissions(administrator=True),
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._locks: dict[int, asyncio.Lock] = {}
        self.ensure_tables()
        self.sweep.start()

    def cog_unload(self) -> None:
        self.sweep.cancel()

    # ---------------- database ----------------

    def ensure_tables(self) -> None:
        DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with _connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS stream_settings (
                    guild_id INTEGER PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 0,
                    role_id INTEGER,
                    channel_id INTEGER,
                    ping_role_id INTEGER,
                    osu_only INTEGER NOT NULL DEFAULT 0,
                    linked_only INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS stream_announcements (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    url TEXT,
                    title TEXT,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    PRIMARY KEY (guild_id, user_id)
                );
                """
            )

    def get_settings(self, guild_id: int) -> sqlite3.Row | None:
        with _connect() as connection:
            return connection.execute(
                "SELECT * FROM stream_settings WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()

    def get_announcement(
        self, guild_id: int, user_id: int
    ) -> sqlite3.Row | None:
        with _connect() as connection:
            return connection.execute(
                """
                SELECT * FROM stream_announcements
                WHERE guild_id = ? AND user_id = ?
                """,
                (guild_id, user_id),
            ).fetchone()

    def get_osu_account(self, discord_id: int) -> sqlite3.Row | None:
        try:
            with _connect() as connection:
                return connection.execute(
                    """
                    SELECT osu_id, osu_username, global_rank,
                           country_rank, avatar_url
                    FROM osu_accounts
                    WHERE discord_id = ?
                    """,
                    (discord_id,),
                ).fetchone()
        except sqlite3.Error:
            return None

    # ---------------- core logic ----------------

    def _lock(self, user_id: int) -> asyncio.Lock:
        lock = self._locks.get(user_id)
        if lock is None:
            lock = self._locks[user_id] = asyncio.Lock()
        return lock

    def is_eligible(
        self,
        member: discord.Member,
        stream: discord.Streaming | None,
        settings: sqlite3.Row,
    ) -> bool:
        if stream is None or member.bot:
            return False
        if settings["osu_only"] and not is_osu_stream(stream):
            return False
        if (
            settings["linked_only"]
            and self.get_osu_account(member.id) is None
        ):
            return False
        return True

    async def update_member(
        self,
        member: discord.Member,
        settings: sqlite3.Row | None = None,
    ) -> None:
        """Bring the member's role and announcement in line with
        whether they are live right now."""
        if settings is None:
            settings = self.get_settings(member.guild.id)
        if settings is None or not settings["enabled"]:
            return

        async with self._lock(member.id):
            stream = get_stream(member)
            live = self.is_eligible(member, stream, settings)

            role = (
                member.guild.get_role(settings["role_id"])
                if settings["role_id"]
                else None
            )
            if role is not None:
                try:
                    if live and role not in member.roles:
                        await member.add_roles(role, reason="Went live")
                    elif not live and role in member.roles:
                        await member.remove_roles(
                            role, reason="Stream ended"
                        )
                except (discord.Forbidden, discord.HTTPException):
                    pass

            if live:
                await self.announce_start(member, stream, settings)
            else:
                await self.announce_end(member.guild, member.id, member)

    # ---------------- announcements ----------------

    def build_live_embed(
        self,
        member: discord.Member,
        stream: discord.Streaming,
        started_at: datetime,
    ) -> discord.Embed:
        platform = platform_name(stream)
        title = (stream.name or f"{member.display_name} is live!")[:256]

        embed = discord.Embed(
            title=title,
            url=stream.url,
            description=(
                f"🔴 {member.mention} is **live on {platform}**!"
            ),
            color=LIVE_COLOR,
            timestamp=started_at,
        )
        embed.set_author(
            name=f"{member.display_name} is live",
            icon_url=member.display_avatar.url,
            url=stream.url,
        )

        if stream.game:
            embed.add_field(name="Playing", value=str(stream.game)[:1024])

        account = self.get_osu_account(member.id)
        if account is not None:
            rank_parts = []
            if account["global_rank"]:
                rank_parts.append(f"#{account['global_rank']:,}")
            if account["country_rank"]:
                rank_parts.append(f"🇷🇴 #{account['country_rank']:,}")
            value = (
                f"[{account['osu_username']}]"
                f"(https://osu.ppy.sh/users/{account['osu_id']})"
            )
            if rank_parts:
                value += " • " + " • ".join(rank_parts)
            embed.add_field(name="osu!", value=value)

        twitch_name = getattr(stream, "twitch_name", None)
        if twitch_name:
            # Twitch's live preview; the timestamp stops Discord from
            # showing an old cached frame.
            embed.set_image(
                url=(
                    "https://static-cdn.jtvnw.net/previews-ttv/"
                    f"live_user_{twitch_name.lower()}-1280x720.jpg"
                    f"?t={int(time.time())}"
                )
            )
        else:
            embed.set_thumbnail(url=member.display_avatar.url)

        embed.set_footer(text="osu!Romania • Live since")
        return embed

    def build_ended_embed(
        self,
        member: discord.abc.User | None,
        row: sqlite3.Row,
        ended_at: datetime,
    ) -> discord.Embed:
        started = _parse(row["started_at"]) or ended_at
        name = member.display_name if member else "This member"
        title = (row["title"] or f"{name}'s stream")[:256]

        embed = discord.Embed(
            title=title,
            url=row["url"] or None,
            description=(
                f"⚫ {name}'s stream has ended "
                f"(live for {format_duration(ended_at - started)})."
            ),
            color=ENDED_COLOR,
            timestamp=ended_at,
        )
        if member is not None:
            embed.set_author(
                name=member.display_name,
                icon_url=member.display_avatar.url,
            )
        embed.set_footer(text="osu!Romania • Ended")
        return embed

    async def _fetch_message(
        self, guild: discord.Guild, row: sqlite3.Row
    ) -> discord.Message | None:
        channel = guild.get_channel(row["channel_id"])
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            return None
        try:
            return await channel.fetch_message(row["message_id"])
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return None

    async def announce_start(
        self,
        member: discord.Member,
        stream: discord.Streaming,
        settings: sqlite3.Row,
    ) -> None:
        guild = member.guild
        row = self.get_announcement(guild.id, member.id)
        now = _now()

        # Already announced and still live: keep the post up to date
        # (title or link changes).
        if row is not None and row["ended_at"] is None:
            if row["title"] != stream.name or row["url"] != stream.url:
                message = await self._fetch_message(guild, row)
                if message is not None:
                    started = _parse(row["started_at"]) or now
                    try:
                        await message.edit(
                            embed=self.build_live_embed(
                                member, stream, started
                            ),
                            view=WatchView(stream.url),
                        )
                    except (discord.Forbidden, discord.HTTPException):
                        pass
                with _connect() as connection:
                    connection.execute(
                        """
                        UPDATE stream_announcements
                        SET title = ?, url = ?
                        WHERE guild_id = ? AND user_id = ?
                        """,
                        (stream.name, stream.url, guild.id, member.id),
                    )
            return

        # Went live again shortly after ending: revive the old post.
        if row is not None:
            ended = _parse(row["ended_at"])
            if ended is not None and now - ended < REANNOUNCE_GRACE:
                message = await self._fetch_message(guild, row)
                if message is not None:
                    started = _parse(row["started_at"]) or now
                    try:
                        await message.edit(
                            embed=self.build_live_embed(
                                member, stream, started
                            ),
                            view=WatchView(stream.url),
                        )
                    except (discord.Forbidden, discord.HTTPException):
                        message = None
                if message is not None:
                    with _connect() as connection:
                        connection.execute(
                            """
                            UPDATE stream_announcements
                            SET ended_at = NULL, title = ?, url = ?
                            WHERE guild_id = ? AND user_id = ?
                            """,
                            (stream.name, stream.url, guild.id, member.id),
                        )
                    return

        channel = (
            guild.get_channel(settings["channel_id"])
            if settings["channel_id"]
            else None
        )
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            return

        ping_role = (
            guild.get_role(settings["ping_role_id"])
            if settings["ping_role_id"]
            else None
        )

        try:
            message = await channel.send(
                content=ping_role.mention if ping_role else None,
                embed=self.build_live_embed(member, stream, now),
                view=WatchView(stream.url),
                allowed_mentions=discord.AllowedMentions(
                    everyone=False,
                    users=False,
                    roles=[ping_role] if ping_role else False,
                ),
            )
        except (discord.Forbidden, discord.HTTPException):
            return

        with _connect() as connection:
            connection.execute(
                """
                INSERT INTO stream_announcements (
                    guild_id, user_id, channel_id, message_id,
                    url, title, started_at, ended_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
                ON CONFLICT(guild_id, user_id) DO UPDATE SET
                    channel_id = excluded.channel_id,
                    message_id = excluded.message_id,
                    url = excluded.url,
                    title = excluded.title,
                    started_at = excluded.started_at,
                    ended_at = NULL
                """,
                (
                    guild.id,
                    member.id,
                    message.channel.id,
                    message.id,
                    stream.url,
                    stream.name,
                    now.isoformat(),
                ),
            )

    async def announce_end(
        self,
        guild: discord.Guild,
        user_id: int,
        member: discord.Member | None,
    ) -> None:
        row = self.get_announcement(guild.id, user_id)
        if row is None or row["ended_at"] is not None:
            return

        now = _now()
        with _connect() as connection:
            connection.execute(
                """
                UPDATE stream_announcements SET ended_at = ?
                WHERE guild_id = ? AND user_id = ?
                """,
                (now.isoformat(), guild.id, user_id),
            )

        message = await self._fetch_message(guild, row)
        if message is None:
            return
        user = member or self.bot.get_user(user_id)
        try:
            await message.edit(
                content=None,
                embed=self.build_ended_embed(user, row, now),
                view=None,
            )
        except (discord.Forbidden, discord.HTTPException):
            pass

    # ---------------- events ----------------

    @commands.Cog.listener()
    async def on_presence_update(
        self,
        before: discord.Member,
        after: discord.Member,
    ) -> None:
        before_stream = get_stream(before)
        after_stream = get_stream(after)

        # Presence updates fire constantly (games, Spotify, status);
        # only react when something about the stream changed.
        def key(stream: discord.Streaming | None):
            if stream is None:
                return None
            return (stream.url, stream.name, str(stream.game or ""))

        if key(before_stream) == key(after_stream):
            return

        await self.update_member(after)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        settings = self.get_settings(member.guild.id)
        if settings is None or not settings["enabled"]:
            return
        await self.announce_end(member.guild, member.id, member)

    # ---------------- periodic check ----------------

    async def sync_guild(self, guild: discord.Guild) -> tuple[int, int]:
        """Fix anything missed (bot restarts, dropped events).
        Returns (live members, posts closed)."""
        settings = self.get_settings(guild.id)
        if settings is None or not settings["enabled"]:
            return 0, 0

        role = (
            guild.get_role(settings["role_id"])
            if settings["role_id"]
            else None
        )

        to_check: dict[int, discord.Member] = {}
        for member in guild.members:
            if get_stream(member) is not None:
                to_check[member.id] = member
        if role is not None:
            for member in role.members:
                to_check[member.id] = member

        for member in to_check.values():
            await self.update_member(member, settings)

        # Posts still marked live for people who are no longer here.
        closed = 0
        with _connect() as connection:
            open_rows = connection.execute(
                """
                SELECT user_id FROM stream_announcements
                WHERE guild_id = ? AND ended_at IS NULL
                """,
                (guild.id,),
            ).fetchall()
        for row in open_rows:
            member = guild.get_member(row["user_id"])
            if member is None or not self.is_eligible(
                member, get_stream(member), settings
            ):
                await self.announce_end(guild, row["user_id"], member)
                closed += 1

        live = 0
        if role is not None:
            live = len(role.members)
        return live, closed

    @tasks.loop(minutes=5)
    async def sweep(self) -> None:
        for guild in self.bot.guilds:
            try:
                await self.sync_guild(guild)
            except Exception as error:  # never let the loop die
                print(f"[streams] sync failed for {guild.id}: {error!r}")

    @sweep.before_loop
    async def before_sweep(self) -> None:
        await self.bot.wait_until_ready()

    # ---------------- commands ----------------

    @streams.command(
        name="setup",
        description="Set the live role and the stream announcement channel.",
    )
    @app_commands.describe(
        role="Role given while a member is streaming (shown separately).",
        channel="Channel where streams are posted.",
        ping_role="Optional role pinged when someone goes live.",
        osu_only="Only count streams of osu! (default: any stream).",
        linked_only="Only members with a linked osu! account (default: no).",
        move_to_top=(
            "Move the role right under the bot's role so live members "
            "show first (default: yes)."
        ),
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_cmd(
        self,
        interaction: discord.Interaction,
        role: discord.Role,
        channel: discord.TextChannel,
        ping_role: discord.Role | None = None,
        osu_only: bool = False,
        linked_only: bool = False,
        move_to_top: bool = True,
    ) -> None:
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Server Only",
                    "This command can only be used inside a server.",
                ),
                ephemeral=True,
            )
            return

        me = guild.me
        problem = None
        if role.is_default() or role.managed:
            problem = "Pick a normal role (not @everyone or a bot role)."
        elif not me.guild_permissions.manage_roles:
            problem = "I need the **Manage Roles** permission."
        elif role >= me.top_role:
            problem = (
                f"{role.mention} is above or equal to my highest role. "
                "Move my bot role above it first."
            )
        else:
            perms = channel.permissions_for(me)
            if not (perms.send_messages and perms.embed_links):
                problem = (
                    f"I need **Send Messages** and **Embed Links** in "
                    f"{channel.mention}."
                )
        if problem:
            await interaction.response.send_message(
                embed=EmbedFactory.error("Can't Set Up Streams", problem),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)

        notes: list[str] = []

        # Hoist the role so live members get their own section.
        try:
            if not role.hoist:
                await role.edit(
                    hoist=True,
                    reason="Live role: show members separately",
                )
                notes.append(
                    "Turned on *Display role members separately* for the "
                    "role."
                )
        except (discord.Forbidden, discord.HTTPException):
            notes.append(
                "⚠️ Couldn't turn on *Display role members separately* — "
                "do it in the role settings."
            )

        if move_to_top:
            target = me.top_role.position - 1
            if target > 0 and role.position != target:
                try:
                    await role.edit(
                        position=target,
                        reason="Live role: show live members first",
                    )
                    notes.append(
                        "Moved the role right under my own role."
                    )
                except (discord.Forbidden, discord.HTTPException):
                    notes.append(
                        "⚠️ Couldn't move the role — drag it above your "
                        "other separately-shown roles yourself."
                    )

        if not self.bot.intents.presences:
            notes.append(
                "⚠️ The **Presence Intent** is off, so I can't see who is "
                "streaming. Turn it on in main.py and in the Developer "
                "Portal."
            )

        with _connect() as connection:
            connection.execute(
                """
                INSERT INTO stream_settings (
                    guild_id, enabled, role_id, channel_id,
                    ping_role_id, osu_only, linked_only
                )
                VALUES (?, 1, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET
                    enabled = 1,
                    role_id = excluded.role_id,
                    channel_id = excluded.channel_id,
                    ping_role_id = excluded.ping_role_id,
                    osu_only = excluded.osu_only,
                    linked_only = excluded.linked_only
                """,
                (
                    guild.id,
                    role.id,
                    channel.id,
                    ping_role.id if ping_role else None,
                    int(osu_only),
                    int(linked_only),
                ),
            )

        live, _closed = await self.sync_guild(guild)

        description = (
            f"**Live role:** {role.mention}\n"
            f"**Announcements:** {channel.mention}\n"
            f"**Ping:** {ping_role.mention if ping_role else 'none'}\n"
            f"**Streams counted:** "
            f"{'osu! only' if osu_only else 'any'}"
            f"{', linked members only' if linked_only else ''}\n"
            f"**Live right now:** {live}"
        )
        if notes:
            description += "\n\n" + "\n".join(f"• {n}" for n in notes)

        await interaction.followup.send(
            embed=EmbedFactory.success("Streams Set Up", description),
            ephemeral=True,
        )

    @streams.command(
        name="disable",
        description="Stop giving the live role and posting streams.",
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def disable_cmd(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None:
            return
        await interaction.response.defer(ephemeral=True)

        settings = self.get_settings(guild.id)
        with _connect() as connection:
            connection.execute(
                """
                INSERT INTO stream_settings (guild_id, enabled)
                VALUES (?, 0)
                ON CONFLICT(guild_id) DO UPDATE SET enabled = 0
                """,
                (guild.id,),
            )

        removed = 0
        if settings is not None and settings["role_id"]:
            role = guild.get_role(settings["role_id"])
            if role is not None:
                for member in list(role.members):
                    try:
                        await member.remove_roles(
                            role, reason="Stream role disabled"
                        )
                        removed += 1
                    except (discord.Forbidden, discord.HTTPException):
                        pass

        with _connect() as connection:
            open_rows = connection.execute(
                """
                SELECT user_id FROM stream_announcements
                WHERE guild_id = ? AND ended_at IS NULL
                """,
                (guild.id,),
            ).fetchall()
        for row in open_rows:
            await self.announce_end(
                guild, row["user_id"], guild.get_member(row["user_id"])
            )

        await interaction.followup.send(
            embed=EmbedFactory.success(
                "Streams Disabled",
                f"Live role removed from **{removed}** member(s).",
            ),
            ephemeral=True,
        )

    @streams.command(
        name="status",
        description="Show the stream settings and who is live now.",
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def status_cmd(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None:
            return
        settings = self.get_settings(guild.id)
        if settings is None or not settings["enabled"]:
            await interaction.response.send_message(
                embed=EmbedFactory.info(
                    "Streams Off",
                    "Use `/streams setup` to turn it on.",
                ),
                ephemeral=True,
            )
            return

        role = guild.get_role(settings["role_id"] or 0)
        channel = guild.get_channel(settings["channel_id"] or 0)
        ping = guild.get_role(settings["ping_role_id"] or 0)

        live_lines = []
        if role is not None:
            for member in role.members[:20]:
                stream = get_stream(member)
                if stream is not None:
                    live_lines.append(
                        f"🔴 {member.mention} — [{platform_name(stream)}]"
                        f"({stream.url})"
                    )
                else:
                    live_lines.append(f"🔴 {member.mention}")

        description = (
            f"**Live role:** {role.mention if role else '*missing*'}\n"
            f"**Announcements:** "
            f"{channel.mention if channel else '*missing*'}\n"
            f"**Ping:** {ping.mention if ping else 'none'}\n"
            f"**Streams counted:** "
            f"{'osu! only' if settings['osu_only'] else 'any'}"
            f"{', linked members only' if settings['linked_only'] else ''}\n"
            f"**Presence intent:** "
            f"{'on' if self.bot.intents.presences else '⚠️ off'}\n\n"
            + ("\n".join(live_lines) if live_lines else "Nobody is live.")
        )
        await interaction.response.send_message(
            embed=EmbedFactory.info("Streams", description),
            ephemeral=True,
        )

    @streams.command(
        name="refresh",
        description="Re-check everyone's stream status now.",
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def refresh_cmd(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None:
            return
        await interaction.response.defer(ephemeral=True)
        live, closed = await self.sync_guild(guild)
        await interaction.followup.send(
            embed=EmbedFactory.success(
                "Streams Refreshed",
                f"Live now: **{live}**\nPosts closed: **{closed}**",
            ),
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Streams(bot))
