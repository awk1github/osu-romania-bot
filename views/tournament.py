"""
Persistent buttons on tournament posts (Follow, Looking for team),
on LFT posts (Found a team) and in follower DMs (Unfollow).

Every button is a DynamicItem: the tournament id is part of its
custom_id, so the buttons keep working after a bot restart without
having to be registered one by one.
"""

from __future__ import annotations

import asyncio
import io
import re
import sqlite3
from datetime import datetime, timezone

import discord

from utils import pool_stats
from views.paging import line_pages, send_pages
from utils import scene_stats
from utils import tournaments as db
from utils.embeds import EmbedFactory
from utils.osu_api import OsuAPI
from utils.tournament_embed import build_tournament_embed, discord_timestamp
from utils.tournament_social import (
    build_lft_embed,
    follower_embed,
    send_dm,
    unfollow_view,
)


async def reply(
    interaction: discord.Interaction,
    embed: discord.Embed,
) -> None:
    """Answer an interaction privately, whatever its state."""

    if interaction.response.is_done():
        await interaction.followup.send(embed=embed, ephemeral=True)
    else:
        await interaction.response.send_message(
            embed=embed,
            ephemeral=True,
        )


def registration_open(row: sqlite3.Row) -> bool:
    if row["status"] != "registration":
        return False

    deadline = datetime.fromisoformat(row["registration_deadline"])

    return deadline > datetime.now(timezone.utc)


def build_post_view(
    row: sqlite3.Row,
    bracket: str,
) -> discord.ui.View | None:
    """
    The buttons a tournament post should carry, or None when it
    should have none (finished and cancelled tournaments).
    """

    view = discord.ui.View(timeout=None)

    if row["status"] in db.ACTIVE_STATUSES:
        view.add_item(FollowButton(row["id"]))

    if row["status"] == "registration" and row["team_size"] > 1:
        view.add_item(LFTButton(row["id"], bracket))

    # A lineup too long for the post gets a button with all of it.
    if row["status"] != "cancelled":
        _, _, hidden = db.lineup_display(
            db.get_entries(row["id"]),
            row["team_size"],
            db.get_teammates(row["id"]) if row["team_size"] != 1 else None,
        )

        if hidden:
            view.add_item(LineupButton(row["id"]))

    return view if view.children else None


# --------------------------------------------------
# FULL LINEUP
# --------------------------------------------------

class LineupButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"tournament:lineup:(?P<id>[0-9]+)",
):
    """Every team of a lineup that did not fit in the post."""

    def __init__(self, tournament_id: int):
        self.tournament_id = tournament_id

        super().__init__(
            discord.ui.Button(
                label="Full lineup",
                emoji="📋",
                style=discord.ButtonStyle.secondary,
                custom_id=f"tournament:lineup:{tournament_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return

        row = db.get_tournament(self.tournament_id, interaction.guild.id)

        if row is None:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Not Found", "This tournament no longer exists."
                ),
                ephemeral=True,
            )
            return

        entries = db.get_entries(row["id"])

        if row["team_size"] == 1:
            lines = [
                f"{db.ROMANIAN_FLAG} {e['osu_username']}" for e in entries
            ]
            noun = "players"
        else:
            lines = [
                f"**{team}** — {', '.join(names)}"
                for team, names in db.team_members(
                    entries, db.get_teammates(row["id"])
                )
            ]
            noun = "teams"

        def page_embed(text: str, page: int, pages: int) -> discord.Embed:
            embed = discord.Embed(
                title=f"📋 {row['name']} — lineup",
                description=text or "Nobody yet.",
                color=discord.Color.gold(),
            )
            embed.set_footer(text=f"{len(lines)} {noun}")

            return embed

        await send_pages(
            interaction,
            line_pages(lines, page_embed, per_page=15),
            ephemeral=True,
        )


# --------------------------------------------------
# FOLLOW
# --------------------------------------------------

class FollowButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"tournament:follow:(?P<id>[0-9]+)",
):
    def __init__(self, tournament_id: int):
        self.tournament_id = tournament_id

        super().__init__(
            discord.ui.Button(
                label="Follow",
                emoji="🔔",
                style=discord.ButtonStyle.secondary,
                custom_id=f"tournament:follow:{tournament_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)

        if interaction.guild is None:
            return

        row = db.get_tournament(self.tournament_id, interaction.guild.id)

        if row is None or row["status"] not in db.ACTIVE_STATUSES:
            await reply(
                interaction,
                EmbedFactory.error(
                    "Tournament Closed",
                    "This tournament is no longer active.",
                ),
            )
            return

        user = interaction.user

        if db.is_following(row["id"], user.id):
            db.unfollow(row["id"], user.id)

            await reply(
                interaction,
                EmbedFactory.success(
                    "Unfollowed",
                    f"You will no longer get DMs about "
                    f"**{row['name']}**.",
                ),
            )
            return

        entries = db.get_entries(row["id"])
        count, _, _ = db.lineup_display(entries, row["team_size"])
        noun = "players" if row["team_size"] == 1 else "teams"

        lines = [
            "You will get a DM here when:",
            "• a registration deadline is close",
            "• the lineup changes (players joining or leaving)",
            "• the tournament starts, finishes or is cancelled",
            "• staff share a stream, qualifier results, "
            "match results or news",
        ]

        embed = follower_embed(
            row,
            "🔔 You are now following this tournament",
            "\n".join(lines),
            color=discord.Color.green(),
        )

        if row["status"] == "registration":
            embed.add_field(
                name="Registration closes",
                value=discord_timestamp(
                    row["registration_deadline"],
                    "F",
                ),
                inline=False,
            )

        if count:
            embed.add_field(
                name="Lineup",
                value=f"{count} {noun} signed up so far",
                inline=False,
            )

        # Only save the follow if the DM actually arrives, so nobody
        # "follows" and silently gets nothing.
        if not await send_dm(user, embed, unfollow_view(row["id"])):
            await reply(
                interaction,
                EmbedFactory.error(
                    "I Cannot DM You",
                    "Enable **Direct Messages** from server members "
                    "(Server menu → Privacy Settings) and press "
                    "Follow again.",
                ),
            )
            return

        db.follow(row["id"], user.id)

        await reply(
            interaction,
            EmbedFactory.success(
                "Following",
                f"I sent you a DM. You will get updates about "
                f"**{row['name']}** there.",
            ),
        )


class UnfollowButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"tournament:unfollow:(?P<id>[0-9]+)",
):
    def __init__(self, tournament_id: int):
        self.tournament_id = tournament_id

        super().__init__(
            discord.ui.Button(
                label="Unfollow",
                emoji="🔕",
                style=discord.ButtonStyle.secondary,
                custom_id=f"tournament:unfollow:{tournament_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        db.unfollow(self.tournament_id, interaction.user.id)

        await interaction.response.send_message(
            "🔕 You will no longer get messages about this "
            "tournament.",
        )

        try:
            await interaction.message.edit(view=None)
        except discord.HTTPException:
            pass


# --------------------------------------------------
# LOOKING FOR TEAM
# --------------------------------------------------

class LFTModal(discord.ui.Modal, title="Looking for a team"):
    def __init__(self, tournament_id: int, bracket: str):
        super().__init__()

        self.tournament_id = tournament_id
        self.bracket = bracket

        self.availability = discord.ui.TextInput(
            label="Timezone / when can you play?",
            placeholder="e.g. UTC+2, evenings and weekends",
            max_length=100,
        )
        self.playstyle = discord.ui.TextInput(
            label="Your playstyle / strongest mods",
            placeholder="e.g. aim, jumps, DT / HR, comfortable with NM",
            max_length=150,
        )
        self.experience = discord.ui.TextInput(
            label="Tournament experience",
            placeholder="Optional",
            required=False,
            max_length=150,
        )
        self.looking_for = discord.ui.TextInput(
            label="Who are you looking for?",
            placeholder="Rank range, roles, anything else (optional)",
            required=False,
            style=discord.TextStyle.paragraph,
            max_length=400,
        )

        for item in (
            self.availability,
            self.playstyle,
            self.experience,
            self.looking_for,
        ):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)

        guild = interaction.guild

        if guild is None:
            return

        row = db.get_tournament(self.tournament_id, guild.id)
        problem = await lft_problem(interaction, row, self.bracket)

        if problem:
            await reply(
                interaction,
                EmbedFactory.error("Cannot Post", problem),
            )
            return

        account = db.get_linked_account(interaction.user.id)
        settings = db.get_brackets(guild.id)[self.bracket]
        channel = guild.get_channel(settings["lft_channel_id"])

        lft_id = db.create_lft(
            row["id"],
            self.bracket,
            interaction.user.id,
            account["osu_id"],
        )

        if lft_id is None:
            await reply(
                interaction,
                EmbedFactory.error(
                    "Already Posted",
                    "You already have an open post for this "
                    "tournament.",
                ),
            )
            return

        embed = build_lft_embed(
            row,
            interaction.user,
            account,
            {
                "Availability": self.availability.value.strip(),
                "Playstyle": self.playstyle.value.strip(),
                "Experience": (self.experience.value or "").strip(),
                "Looking for": (self.looking_for.value or "").strip(),
            },
        )

        view = discord.ui.View(timeout=None)
        view.add_item(LFTDoneButton(lft_id))

        try:
            message = await channel.send(
                embed=embed,
                view=view,
                allowed_mentions=discord.AllowedMentions.none(),
            )

        except (discord.Forbidden, discord.HTTPException):
            db.delete_lft(lft_id)

            await reply(
                interaction,
                EmbedFactory.error(
                    "Could Not Post",
                    "I cannot send messages in the LFT channel. "
                    "Please tell the staff.",
                ),
            )
            return

        db.set_lft_message(lft_id, message.channel.id, message.id)

        await reply(
            interaction,
            EmbedFactory.success(
                "Posted",
                f"Your post is up in {channel.mention}: "
                f"{message.jump_url}\n"
                "Press **Found a team** on it when you are done.",
            ),
        )

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
    ) -> None:
        print(
            "[TOURNAMENTS] LFT modal error: "
            f"{type(error).__name__}: {error}"
        )

        await reply(
            interaction,
            EmbedFactory.error(
                "Unexpected Error",
                "Something went wrong while posting.",
            ),
        )


async def lft_problem(
    interaction: discord.Interaction,
    row: sqlite3.Row | None,
    bracket: str,
) -> str | None:
    """Why this user cannot post an LFT message, or None."""

    if row is None or not registration_open(row):
        return "Registration for this tournament is closed."

    if row["team_size"] <= 1:
        return "This is a solo tournament, no team needed."

    account = db.get_linked_account(interaction.user.id)

    if account is None:
        return (
            "Link your osu! account first with `/link`, so "
            "others can see who you are."
        )

    rank = account["global_rank"]

    if rank:
        low, high = row["rank_min"], row["rank_max"]

        if (low and rank < low) or (high and rank > high):
            return (
                f"Your rank (#{rank:,}) is outside this "
                f"tournament's range "
                f"({db.format_rank_range(low, high)})."
            )

    entered = {
        entry["osu_id"] for entry in db.get_entries(row["id"])
    }

    if account["osu_id"] in entered:
        return "You are already in this tournament's lineup."

    if db.get_open_lft(row["id"], interaction.user.id):
        return (
            "You already have an open post for this tournament. "
            "Press **Found a team** on it first."
        )

    settings = db.get_brackets(interaction.guild.id).get(bracket)
    channel_id = settings["lft_channel_id"] if settings else None

    if not channel_id or interaction.guild.get_channel(channel_id) is None:
        return (
            "The staff have not set up an LFT channel for this "
            "category yet."
        )

    return None


class LFTButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"tournament:lft:(?P<id>[0-9]+):(?P<bracket>[a-z0-9]+)",
):
    def __init__(self, tournament_id: int, bracket: str):
        self.tournament_id = tournament_id
        self.bracket = bracket

        super().__init__(
            discord.ui.Button(
                label="Looking for team",
                emoji="🔎",
                style=discord.ButtonStyle.primary,
                custom_id=f"tournament:lft:{tournament_id}:{bracket}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ):
        return cls(int(match["id"]), match["bracket"])

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return

        row = db.get_tournament(self.tournament_id, interaction.guild.id)
        problem = await lft_problem(interaction, row, self.bracket)

        if problem:
            await reply(
                interaction,
                EmbedFactory.error("Looking For Team", problem),
            )
            return

        await interaction.response.send_modal(
            LFTModal(self.tournament_id, self.bracket)
        )


class LFTDoneButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"tournament:lftdone:(?P<id>[0-9]+)",
):
    def __init__(self, lft_id: int):
        self.lft_id = lft_id

        super().__init__(
            discord.ui.Button(
                label="Found a team",
                emoji="✅",
                style=discord.ButtonStyle.success,
                custom_id=f"tournament:lftdone:{lft_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        lft = db.get_lft(self.lft_id)
        member = interaction.user

        if lft is None or lft["status"] != "open":
            await reply(
                interaction,
                EmbedFactory.error(
                    "Already Closed",
                    "This post is no longer open.",
                ),
            )
            return

        allowed = member.id == lft["discord_id"]

        if not allowed and isinstance(member, discord.Member):
            allowed = db.can_manage(
                is_admin=member.guild_permissions.administrator,
                staff_of=db.staff_brackets(
                    member.guild.id,
                    [role.id for role in member.roles],
                ),
                needed=[lft["bracket"]],
            )

        if not allowed:
            await reply(
                interaction,
                EmbedFactory.error(
                    "Not Yours",
                    "Only the player who posted this, or staff, "
                    "can close it.",
                ),
            )
            return

        db.set_lft_status(self.lft_id, "found")

        embed = (
            interaction.message.embeds[0].copy()
            if interaction.message and interaction.message.embeds
            else discord.Embed(title="Looking for a team")
        )
        embed.color = discord.Color.green()
        embed.set_footer(text="✅ Found a team")

        await interaction.response.edit_message(embed=embed, view=None)


# --------------------------------------------------
# HUB MENU
# --------------------------------------------------

HUB_MENU_LIMIT = 25  # Discord allows 25 options in a select


class HubSelect(
    discord.ui.DynamicItem[discord.ui.Select],
    template=r"tournament:hub:(?P<bracket>[a-z0-9_]+)",
):
    """The menu under the hub board: pick a tournament for details."""

    def __init__(
        self,
        bracket: str,
        rows: list[sqlite3.Row] | None = None,
    ):
        self.bracket = bracket

        options = [
            discord.SelectOption(
                label=row["name"][:100],
                value=str(row["id"]),
                description=(
                    f"{row['format']} · "
                    f"{db.format_rank_range(row['rank_min'], row['rank_max'])}"
                )[:100],
                emoji="▶️" if row["status"] == "ongoing" else "🟢",
            )
            for row in (rows or [])[:HUB_MENU_LIMIT]
        ]

        # A select needs at least one option, even on an empty board.
        if not options:
            options = [
                discord.SelectOption(label="No active tournaments", value="0")
            ]

        super().__init__(
            discord.ui.Select(
                placeholder="Open a tournament for details…",
                options=options,
                custom_id=f"tournament:hub:{bracket}",
                disabled=not rows,
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Select,
        match: re.Match[str],
    ):
        return cls(match["bracket"])

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)

        if interaction.guild is None:
            return

        try:
            tournament_id = int(interaction.data["values"][0])
        except (KeyError, IndexError, ValueError):
            return

        row = db.get_tournament(tournament_id, interaction.guild.id)

        if row is None:
            await reply(
                interaction,
                EmbedFactory.error(
                    "Tournament Not Found",
                    "That tournament no longer exists.",
                ),
            )
            return

        entries = db.get_entries(row["id"])
        embeds = [build_tournament_embed(row, entries)]
        teams = await asyncio.to_thread(
            lambda: scene_stats.team_embed(
                row, *scene_stats.team_lines(row["id"])
            )
        )

        if teams is not None:
            embeds.append(teams)

        await interaction.followup.send(
            embeds=embeds,
            view=build_post_view(row, self.bracket),
            ephemeral=True,
        )


HUB_PAGES = {
    "overview": ("Scene overview", "📊"),
    "teams": ("Teams & standings", "👥"),
    "players": ("Players", "🔥"),
    "records": ("Records", "🏆"),
    "rankings": ("Rankings", "🏅"),
    "perf": ("Performances", "🎯"),
    "pools": ("Pools", "🎼"),
    "versus": ("Head to head", "⚔️"),
    "mine": ("My stats", "🙋"),
}

_map_titles: dict[int, str] = {}

# Beatmap titles looked up for one report; the rest show their ids.
MAX_TITLE_LOOKUPS = 40


async def map_titles(beatmap_ids: list[int]) -> dict[int, str]:
    """Titles of beatmaps, looked up once; failures fall back to ids."""

    def title_of(data: dict) -> str:
        mapset = data.get("beatmapset") or {}

        return (
            f"{mapset.get('artist', '?')} - {mapset.get('title', '?')} "
            f"[{data.get('version', '?')}]"
        )

    # Many ids: one request per 50 instead of one each.
    missing = [i for i in dict.fromkeys(beatmap_ids) if i not in _map_titles]

    if len(missing) > 1:
        try:
            for beatmap_id, data in (
                await OsuAPI.get_beatmaps(missing)
            ).items():
                _map_titles[beatmap_id] = title_of(data)
        except Exception:
            pass

    for beatmap_id in beatmap_ids:
        if beatmap_id in _map_titles:
            continue

        try:
            data = await OsuAPI.get_beatmap(beatmap_id)
        except Exception:
            data = None

        if data:
            _map_titles[beatmap_id] = title_of(data)

    return _map_titles


class VersusModal(discord.ui.Modal, title="Head to head"):
    first = discord.ui.TextInput(
        label="First player", max_length=40, required=True
    )
    second = discord.ui.TextInput(
        label="Second player", max_length=40, required=True
    )

    def __init__(self, own_name: str | None = None):
        super().__init__()
        self.first.default = own_name or ""
        self.second.default = ""

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)

        if interaction.guild is None:
            return

        picked = []

        for text in (str(self.first), str(self.second)):
            matches = scene_stats.find_player(text)

            if not matches:
                await reply(
                    interaction,
                    EmbedFactory.error(
                        "Player not found",
                        f"No Romanian player in the bot matches **{text}**.",
                    ),
                )
                return

            if len(matches) > 1:
                options = ", ".join(name for _, name in matches[:8])
                await reply(
                    interaction,
                    EmbedFactory.error(
                        "Which one?",
                        f"**{text}** matches several players: {options}. "
                        "Type the full name.",
                    ),
                )
                return

            picked.append(matches[0])

        if picked[0][0] == picked[1][0]:
            await reply(
                interaction,
                EmbedFactory.error(
                    "Same player", "Pick two different players."
                ),
            )
            return

        result = await asyncio.to_thread(
            scene_stats.head_to_head,
            interaction.guild.id,
            picked[0],
            picked[1],
        )
        titles = await map_titles(result.beatmap_ids[:MAX_TITLE_LOOKUPS])
        report = await asyncio.to_thread(
            scene_stats.versus_text, result, titles
        )
        name = f"{picked[0][1]}-vs-{picked[1][1]}".replace(" ", "_")
        await interaction.followup.send(
            embed=scene_stats.versus_embed(result),
            file=discord.File(
                io.BytesIO(report.encode("utf-8")), filename=f"{name}.txt"
            ),
            ephemeral=True,
        )


class HubPageButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"tournament:hubpage:(?P<page>[a-z]+):(?P<bracket>[a-z0-9_]+)",
):
    """A button of the hub that opens one stats page, privately."""

    def __init__(self, page: str, bracket: str):
        self.page = page
        self.bracket = bracket
        label, emoji = HUB_PAGES[page]

        super().__init__(
            discord.ui.Button(
                label=label,
                emoji=emoji,
                style=discord.ButtonStyle.primary,
                custom_id=f"tournament:hubpage:{page}:{bracket}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ):
        if match["page"] not in HUB_PAGES:
            raise ValueError("unknown hub page")

        return cls(match["page"], match["bracket"])

    async def callback(self, interaction: discord.Interaction) -> None:
        if self.page == "versus":
            account = scene_stats.linked_account(interaction.user.id)

            await interaction.response.send_modal(
                VersusModal(account["osu_username"] if account else None)
            )
            return

        await interaction.response.defer(ephemeral=True)

        if interaction.guild is None:
            return

        guild_id = interaction.guild.id
        scope = db.Scope(guild_id, self.bracket)

        if self.page == "overview":
            embeds = [
                await asyncio.to_thread(
                    lambda: scene_stats.overview_embed(
                        scene_stats.overview(scope),
                        None
                        if self.bracket == db.SCENE
                        else db.bracket_label(self.bracket),
                    )
                )
            ]
        elif self.page == "players":
            embeds = await asyncio.to_thread(
                lambda: scene_stats.players_embeds(
                    scene_stats.player_stats(scope),
                    scene_stats.player_stats(
                        scope, scene_stats.RECENT_DAYS
                    ),
                )
            )
        elif self.page == "rankings":
            embeds = await asyncio.to_thread(scene_stats.rankings_embeds)
        elif self.page == "perf":
            scores, perfs = await asyncio.to_thread(
                lambda: (
                    scene_stats.top_scores(scope, 5),
                    scene_stats.match_performances(scope),
                )
            )
            titles = await map_titles(
                scene_stats.performance_map_ids(scores)
            )
            embeds = [
                scene_stats.performances_embed(scores, perfs, titles)
            ]
        elif self.page == "pools":
            data = await asyncio.to_thread(pool_stats.global_pools, scope)
            titles = await map_titles(pool_stats.global_ids(data))
            embeds = [pool_stats.global_embed(data, titles)]
        elif self.page == "records":
            data = await asyncio.to_thread(scene_stats.records, scope)
            titles = await map_titles(scene_stats.record_map_ids(data))
            embeds = [scene_stats.records_embed(data, titles)]
        elif self.page == "mine":
            account = scene_stats.linked_account(interaction.user.id)

            if account is None:
                embeds = [
                    EmbedFactory.error(
                        "No osu! account linked",
                        "Link your osu! account with `/link` first, "
                        "then your stats will show up here.",
                    )
                ]
            else:
                mine = await asyncio.to_thread(
                    lambda: scene_stats.player_stats(scope).get(
                        account["osu_id"]
                    )
                )
                titles = (
                    await map_titles([mine.best_beatmap])
                    if mine and mine.best_beatmap
                    else {}
                )
                embeds = [
                    await asyncio.to_thread(
                        scene_stats.my_stats_embed,
                        account["osu_id"],
                        account["osu_username"],
                        scope,
                        titles,
                    )
                ]
        else:
            embeds = []

            for item in db.active_tournaments(guild_id, self.bracket):
                embed = await asyncio.to_thread(
                    lambda row=item.row: scene_stats.team_embed(
                        row, *scene_stats.team_lines(row["id"])
                    )
                )

                if embed is not None:
                    embeds.append(embed)

            embeds = embeds[:5]

            if not embeds:
                embeds = [
                    EmbedFactory.error(
                        "Nothing to show yet",
                        "No active tournament has teams or matches "
                        "imported yet.",
                    )
                ]

        await interaction.followup.send(embeds=embeds, ephemeral=True)


class PoolView(discord.ui.View):
    """Stage picker under a tournament's pool stats."""

    def __init__(self, name: str, pool: pool_stats.TournamentPool):
        super().__init__(timeout=900)
        self.name = name
        self.pool = pool
        self.stages = pool.stages

        options = [
            discord.SelectOption(
                label=(stage or "No stage")[:100], value=str(index)
            )
            for index, stage in enumerate(self.stages[:25])
        ]
        select = discord.ui.Select(
            placeholder="Pick a stage…", options=options
        )
        select.callback = self.pick
        self.add_item(select)

    async def pick(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()

        try:
            stage = self.stages[int(interaction.data["values"][0])]
        except (KeyError, IndexError, ValueError):
            return

        titles = await map_titles(pool_stats.listed_ids(self.pool, stage))
        await interaction.edit_original_response(
            embed=pool_stats.pool_embed(self.name, self.pool, stage, titles)
        )


def hub_view(bracket: str, rows: list[sqlite3.Row]) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(HubSelect(bracket, rows))

    for page in HUB_PAGES:
        view.add_item(HubPageButton(page, bracket))

    return view
