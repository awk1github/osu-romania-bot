import asyncio
import io
import os
import re
import sqlite3
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks
from dotenv import load_dotenv

from utils import tournaments as db
from utils.embeds import EmbedFactory
from utils.osu_api import OsuAPI
from utils.tournament_embed import (
    bracket_size_text,
    build_tournament_embed,
    discord_timestamp,
)
from utils import otr
from utils import tournament_import as importer
from utils import tournament_sheet as sheet
from utils import tournament_stats as stats
from utils import tournament_wiki as wiki_data
from utils import scene_stats
from utils import pool_stats
from utils import tournament_hub as hub
from utils import tournament_pool as pools
from utils import tournament_skill as skill
from utils import tournament_submit as submit
from utils import tournament_social as social
from utils import tournament_live as tlive
from views.paging import Pager, line_pages, send_pages
from views.tournament import (
    FollowButton,
    LineupButton,
    HubPageButton,
    HubSelect,
    LFTButton,
    PoolView,
    map_titles,
    LFTDoneButton,
    UnfollowButton,
    build_post_view,
    hub_view,
)

load_dotenv()

GUILD_ID = int(os.getenv("GUILD_ID"))

HUB_REFRESH_EVERY = 10  # background passes (one per minute)

BRACKET_CHOICES = [
    app_commands.Choice(name=label, value=key)
    for key, label in db.BRACKET_LABELS.items()
]


# --------------------------------------------------
# PERMISSION HELPERS
# --------------------------------------------------

def member_staff_brackets(member: discord.Member) -> set[str]:
    """Brackets for which the member holds the staff role."""

    return db.staff_brackets(
        member.guild.id,
        [role.id for role in member.roles],
    )


def member_can_manage(
    member: discord.Member,
    needed_brackets: list[str],
) -> bool:
    return db.can_manage(
        is_admin=member.guild_permissions.administrator,
        staff_of=member_staff_brackets(member),
        needed=needed_brackets,
    )


def tournament_brackets(row: sqlite3.Row) -> list[str]:
    return db.brackets_for_range(row["rank_min"], row["rank_max"])


def missing_post_permissions(
    channel: discord.TextChannel,
    guild: discord.Guild,
) -> str | None:
    """Describe the permissions the bot lacks in a channel."""

    permissions = channel.permissions_for(guild.me)

    required = {
        "view_channel": "View Channel",
        "send_messages": "Send Messages",
        "embed_links": "Embed Links",
    }

    missing = [
        label
        for attribute, label in required.items()
        if not getattr(permissions, attribute)
    ]

    return ", ".join(missing) if missing else None


async def server_only(interaction: discord.Interaction) -> None:
    await interaction.response.send_message(
        embed=EmbedFactory.error(
            "Server Only",
            "This command can only be used inside a server.",
        ),
        ephemeral=True,
    )


# --------------------------------------------------
# CREATE MODAL
# --------------------------------------------------

def submit_rank_text(row: sqlite3.Row) -> str:
    """A submission's rank range as the create form wants it."""

    low, high = row["rank_min"], row["rank_max"]

    if low is None and high is None:
        return "any"

    if high is None:
        return f"{low}+"

    if low is None:
        return f"-{high}"

    return f"{low}-{high}"


class CreateTournamentModal(discord.ui.Modal, title="Create tournament"):
    name_input = discord.ui.TextInput(
        label="Tournament name",
        placeholder="osu!Romania Winter Cup 2026",
        max_length=100,
    )

    format_input = discord.ui.TextInput(
        label="Format (include NvN)",
        placeholder="1v1 double elimination, 2v2, 3v3...",
        max_length=60,
    )

    rank_input = discord.ui.TextInput(
        label="Global rank range",
        placeholder="10000-50000, 10000+, -5000 or any",
        default="any",
        max_length=30,
    )

    deadline_input = discord.ui.TextInput(
        label="Registration deadline (Romania time)",
        placeholder="DD.MM.YYYY HH:MM - optional if already ongoing",
        required=False,
        max_length=20,
    )

    links_input = discord.ui.TextInput(
        label="Links (forum, Main Sheet, Discord, signup)",
        placeholder=(
            "Paste one link per line. I sort them automatically."
        ),
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=1000,
    )

    def __init__(
        self,
        cog: "Tournaments",
        *,
        beginner_friendly: bool,
        start_date: datetime | None,
        status: str,
        submission: sqlite3.Row | None = None,
        team_size: int | None = None,
        prize_pool: str | None = None,
        bracket_size: int | None = None,
    ) -> None:
        super().__init__()

        self.prize_pool = (prize_pool or "").strip()[:300] or None
        self.bracket_size = bracket_size

        self.cog = cog
        self.beginner_friendly = beginner_friendly
        self.start_date = start_date
        self.status = status
        self.submission_id = submission["id"] if submission else None

        # Players in a team: not always the NvN of the format (a 4v4
        # tournament can have teams of 8). Empty = same as the format.
        self.team_size_override = team_size or (
            submission["team_size"] if submission else None
        )

        # The fields are shared by every modal of this class, so every
        # field is set each time: a suggestion's values must not show
        # up in the next person's blank form.
        links = (
            [
                value
                for value in (
                    submission["forum_url"],
                    submission["sheet_url"],
                    submission["discord_url"],
                    submission["signup_url"],
                )
                if value
            ]
            if submission
            else []
        )
        self.name_input.default = submission["name"] if submission else None
        self.format_input.default = (
            submission["format"] if submission else None
        )
        self.rank_input.default = (
            submit_rank_text(submission) if submission else "any"
        )
        self.deadline_input.default = (
            submission["deadline"] if submission else None
        )
        self.links_input.default = "\n".join(links) or None

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ) -> None:
        guild = interaction.guild
        member = interaction.user

        if guild is None or not isinstance(member, discord.Member):
            await server_only(interaction)
            return

        # ---- read and validate what was typed ----------------------

        try:
            format_text, team_size = db.parse_format(
                self.format_input.value
            )

            if self.team_size_override is not None:
                team_size = db.check_team_size(self.team_size_override)

            rank_min, rank_max = db.parse_rank_range(
                self.rank_input.value
            )
            discord_url, link_text = db.split_discord(
                self.links_input.value or ""
            )
            forum_url, sheet_url, signup_url = db.classify_links(
                link_text
            )

            now = datetime.now(timezone.utc)
            deadline_text = (self.deadline_input.value or "").strip()

            if self.status == "registration":
                if not deadline_text:
                    raise db.TournamentInputError(
                        "A registration deadline is required for a "
                        "tournament that is still open. (For one "
                        "that is already running, use "
                        "`status: Already ongoing` in the command.)"
                    )

                deadline = db.parse_local_datetime(deadline_text)

                if deadline <= now:
                    raise db.TournamentInputError(
                        "The registration deadline is in the past. "
                        "If registration is already closed, run "
                        "`/tournament create` with "
                        "`status: Already ongoing`."
                    )

                if (
                    self.start_date is not None
                    and self.start_date < deadline
                ):
                    raise db.TournamentInputError(
                        "The tournament cannot start before "
                        "the registration deadline."
                    )

            else:
                # Already running: registration closed in the past,
                # and the deadline may simply be unknown.
                deadline = (
                    db.parse_local_datetime(deadline_text)
                    if deadline_text
                    else now
                )

                if deadline > now:
                    raise db.TournamentInputError(
                        "An ongoing tournament cannot have a "
                        "registration deadline in the future."
                    )

        except db.TournamentInputError as error:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Could Not Create Tournament",
                    f"{error}\n\nRun `/tournament create` again "
                    "to retry.",
                ),
                ephemeral=True,
            )
            return

        # ---- which channels does this tournament go to? ------------

        targets = db.brackets_for_range(rank_min, rank_max)
        covered = ", ".join(db.bracket_label(b) for b in targets)

        if not member_can_manage(member, targets):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Outside Your Range",
                    (
                        "You can only create tournaments inside the "
                        "rank range(s) you are staff of. "
                        f"This tournament covers: **{covered}**."
                    ),
                ),
                ephemeral=True,
            )
            return

        config = db.get_brackets(guild.id)

        channels: dict[str, discord.TextChannel] = {}
        problems: list[str] = []

        for bracket in targets:
            settings = config.get(bracket)
            label = db.bracket_label(bracket)

            channel = (
                guild.get_channel(settings["posts_channel_id"])
                if settings and settings["posts_channel_id"]
                else None
            )

            if not isinstance(channel, discord.TextChannel):
                problems.append(
                    f"**{label}**: no posts channel is set up "
                    "(an administrator needs to run "
                    "`/tournament setup`)."
                )
                continue

            missing = missing_post_permissions(channel, guild)

            if missing:
                problems.append(
                    f"{channel.mention}: I am missing **{missing}**."
                )
                continue

            channels[bracket] = channel

        if problems:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Could Not Create Tournament",
                    "\n".join(problems),
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)

        # ---- save and post -----------------------------------------

        tournament_id = db.create_tournament(
            db.NewTournament(
                guild_id=guild.id,
                name=self.name_input.value.strip(),
                format=format_text,
                team_size=team_size,
                rank_min=rank_min,
                rank_max=rank_max,
                beginner_friendly=self.beginner_friendly,
                registration_deadline=deadline,
                start_date=self.start_date,
                forum_url=forum_url,
                sheet_url=sheet_url,
                signup_url=signup_url,
                created_by=member.id,
                status=self.status,
            )
        )

        details = {"discord_url": discord_url}

        if self.prize_pool:
            details["prize_pool"] = self.prize_pool

        if self.bracket_size:
            importer.set_bracket(tournament_id, self.bracket_size)

        if self.submission_id is not None:
            suggestion = submit.get_submission(self.submission_id)
            details["prize_pool"] = (
                suggestion["prize_pool"] or details.get("prize_pool")
            )

            if suggestion["bracket_size"] and suggestion[
                "bracket_size"
            ].isdigit():
                importer.set_bracket(
                    tournament_id,
                    int(suggestion["bracket_size"]),
                )

        db.set_details(tournament_id, **details)

        row = db.get_tournament(tournament_id, guild.id)
        embed = build_tournament_embed(row)

        sent: list[tuple[str, discord.Message]] = []

        try:
            for bracket, channel in channels.items():
                role_id = config[bracket]["ping_role_id"]

                # A "new tournament" ping makes no sense for one
                # that is already running.
                role = (
                    guild.get_role(role_id)
                    if role_id and self.status == "registration"
                    else None
                )

                message = await channel.send(
                    content=role.mention if role else None,
                    embed=embed,
                    view=build_post_view(row, bracket),
                    allowed_mentions=(
                        discord.AllowedMentions(roles=[role])
                        if role
                        else discord.AllowedMentions.none()
                    ),
                )
                sent.append((bracket, message))

        except (discord.Forbidden, discord.HTTPException):
            # Do not leave half a tournament behind.
            for _, message in sent:
                try:
                    await message.delete()
                except discord.HTTPException:
                    pass

            db.delete_tournament(tournament_id)

            await interaction.followup.send(
                embed=EmbedFactory.error(
                    "Could Not Post Tournament",
                    "Discord refused one of the announcement "
                    "messages, so nothing was saved. "
                    "Please try again.",
                ),
                ephemeral=True,
            )
            return

        for bracket, message in sent:
            db.add_post(
                tournament_id,
                bracket,
                message.channel.id,
                message.id,
            )

        await self.cog.refresh_hubs(guild, targets)

        if self.submission_id is not None:
            await self.cog.finish_submission(
                guild,
                self.submission_id,
                "approved",
                member,
                tournament_id=tournament_id,
            )

        links = "\n".join(
            f"• {db.bracket_label(bracket)}: {message.jump_url}"
            for bracket, message in sent
        )

        await interaction.followup.send(
            embed=EmbedFactory.success(
                "Tournament Created",
                (
                    f"**{row['name']}** is now tournament "
                    f"**#{tournament_id}**.\n\n{links}\n\n"
                    f"Add the lineup later with "
                    f"`/tournament lineup`."
                ),
            ),
            ephemeral=True,
        )

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
    ) -> None:
        print(
            "[TOURNAMENTS] Create modal error: "
            f"{type(error).__name__}: {error}"
        )

        embed = EmbedFactory.error(
            "Unexpected Error",
            "Something went wrong while creating the tournament.",
        )

        if interaction.response.is_done():
            await interaction.followup.send(
                embed=embed,
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                embed=embed,
                ephemeral=True,
            )


# --------------------------------------------------
# EDIT MODAL
# --------------------------------------------------

class EditTournamentModal(discord.ui.Modal, title="Edit tournament"):
    name_input = discord.ui.TextInput(
        label="Tournament name",
        max_length=100,
    )

    format_input = discord.ui.TextInput(
        label="Format (include NvN)",
        max_length=60,
    )

    rank_input = discord.ui.TextInput(
        label="Global rank range",
        max_length=30,
    )

    deadline_input = discord.ui.TextInput(
        label="Registration deadline (Romania time)",
        placeholder="DD.MM.YYYY HH:MM",
        required=False,
        max_length=20,
    )

    links_input = discord.ui.TextInput(
        label="Links (forum, Main Sheet, Discord, signup)",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=1000,
    )

    def __init__(
        self,
        cog: "Tournaments",
        row: sqlite3.Row,
        *,
        team_size: int | None,
        prize_pool: str | None,
        bracket_size: int | None,
    ) -> None:
        super().__init__()

        self.cog = cog
        self.tournament_id = row["id"]
        self.team_size = team_size
        self.prize_pool = prize_pool
        self.bracket_size = bracket_size

        self.name_input.default = row["name"]
        self.format_input.default = row["format"]
        self.rank_input.default = db_rank_text(row)
        self.deadline_input.default = db.local_text(
            row["registration_deadline"]
        )
        self.links_input.default = (
            "\n".join(
                value
                for value in (
                    row["forum_url"],
                    row["sheet_url"],
                    row["discord_url"],
                    row["signup_url"],
                )
                if value
            )
            or None
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guild, member = interaction.guild, interaction.user

        if guild is None or not isinstance(member, discord.Member):
            await server_only(interaction)
            return

        row = db.get_tournament(self.tournament_id, guild.id)

        async def refuse(text: str) -> None:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Could Not Edit Tournament",
                    f"{text}\n\nRun `/tournament edit` again to retry.",
                ),
                ephemeral=True,
            )

        if row is None or row["status"] == "cancelled":
            await refuse("That tournament no longer exists or was cancelled.")
            return

        if not member_can_manage(member, tournament_brackets(row)):
            await refuse(
                "You can only manage tournaments inside the rank "
                "range(s) you are staff of."
            )
            return

        try:
            format_text, size_in_format = db.parse_format(
                self.format_input.value
            )
            rank_min, rank_max = db.parse_rank_range(self.rank_input.value)
            discord_url, link_text = db.split_discord(
                self.links_input.value or ""
            )
            forum_url, sheet_url, signup_url = db.classify_links(link_text)

            # ---- team size: not tied to the NvN of the format -------
            # (a 4v4 tournament can have teams of 8). It only follows
            # the format when it always did, i.e. it equalled the old NvN.
            if self.team_size is not None:
                team_size = db.check_team_size(self.team_size)
            else:
                team_size = row["team_size"]
                old_size = db.parse_format(row["format"])[1] if (
                    re.search(r"\d\s*v\s*\d", row["format"])
                ) else None

                if old_size == row["team_size"] and (
                    size_in_format != old_size
                ):
                    team_size = size_in_format

            # ---- the posts live in the channels of the rank range ----
            if set(db.brackets_for_range(rank_min, rank_max)) != set(
                tournament_brackets(row)
            ):
                raise db.TournamentInputError(
                    "That rank range belongs to different rank brackets "
                    "than the tournament is posted in, so its "
                    "announcements would have to move. Keep it inside the "
                    "same brackets, or cancel this tournament and create "
                    "a new one."
                )

            # ---- deadline -------------------------------------------
            deadline_text = (self.deadline_input.value or "").strip()
            current_text = db.local_text(row["registration_deadline"])
            deadline = datetime.fromisoformat(row["registration_deadline"])

            if deadline_text:
                if deadline_text != current_text:
                    deadline = db.parse_local_datetime(deadline_text)

                    if (
                        row["status"] == "registration"
                        and deadline <= datetime.now(timezone.utc)
                    ):
                        raise db.TournamentInputError(
                            "The new registration deadline is in the past."
                        )
            elif row["status"] == "registration":
                raise db.TournamentInputError(
                    "A tournament that is still open needs a "
                    "registration deadline."
                )

            if self.bracket_size is not None and not (
                2 <= self.bracket_size <= 256
            ):
                raise db.TournamentInputError(
                    "`bracket_size` must be between 2 and 256."
                )

            name = self.name_input.value.strip()
        except db.TournamentInputError as error:
            await refuse(str(error))
            return

        # ---- what changed ------------------------------------------
        new = {
            "name": name,
            "format": format_text,
            "team_size": team_size,
            "rank_min": rank_min,
            "rank_max": rank_max,
            "registration_deadline": deadline.isoformat(),
            "forum_url": forum_url,
            "sheet_url": sheet_url,
            "signup_url": signup_url,
            "discord_url": discord_url,
        }
        labels = {
            "name": "name",
            "format": "format",
            "team_size": "team size",
            "rank_min": "rank range",
            "rank_max": "rank range",
            "registration_deadline": "registration deadline",
            "forum_url": "forum link",
            "sheet_url": "Main Sheet",
            "signup_url": "signup link",
            "discord_url": "Discord link",
        }
        changed = {
            column: value
            for column, value in new.items()
            if row[column] != value
        }
        changes = list(dict.fromkeys(labels[c] for c in changed))

        await interaction.response.defer(ephemeral=True)

        db.update_tournament(row["id"], changed)

        if "registration_deadline" in changed and deadline > (
            datetime.fromisoformat(row["registration_deadline"])
        ):
            db.reset_reminders(row["id"])

        prize = (self.prize_pool or "").strip()

        if prize:
            changes += db.set_details(
                row["id"],
                prize_pool=None if prize == "-" else prize,
                clear_prize=prize == "-",
            )

        if self.bracket_size is not None:
            importer.set_bracket(row["id"], self.bracket_size)
            changes.append("bracket size")

        if not changes:
            await interaction.followup.send(
                embed=EmbedFactory.info(
                    "Nothing Changed",
                    "Everything was already as you typed it.",
                ),
                ephemeral=True,
            )
            return

        fresh = db.get_tournament(row["id"], guild.id)
        updated, failed = await self.cog.refresh_posts(guild, fresh)
        await self.cog.refresh_hubs(guild, tournament_brackets(fresh))

        note = f"Updated: **{', '.join(changes)}**.\n"
        note += f"Re-rendered **{updated}** announcement post(s)."

        if failed:
            note += (
                f"\n⚠️ **{failed}** post(s) could not be updated "
                "(deleted, or I lack permission)."
            )

        if "team size" in changes and db.get_entries(row["id"]):
            note += (
                "\nThe team size changed: check the lineup with "
                "`/tournament lineup`."
            )

        await interaction.followup.send(
            embed=EmbedFactory.success("Tournament Updated", note),
            ephemeral=True,
        )

    async def on_error(self, interaction, error) -> None:
        print(
            "[TOURNAMENTS] Edit modal error: "
            f"{type(error).__name__}: {error}"
        )
        embed = EmbedFactory.error(
            "Unexpected Error",
            "Something went wrong while editing the tournament.",
        )

        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(
                embed=embed, ephemeral=True
            )


def db_rank_text(row: sqlite3.Row) -> str:
    """A tournament's rank range as the forms want it typed."""

    low, high = row["rank_min"], row["rank_max"]

    if low is None and high is None:
        return "any"

    if high is None:
        return f"{low}+"

    if low is None:
        return f"-{high}"

    return f"{low}-{high}"


# --------------------------------------------------
# LINEUP MODAL
# --------------------------------------------------

class LineupModal(discord.ui.Modal, title="Edit lineup"):
    def __init__(
        self,
        cog: "Tournaments",
        row: sqlite3.Row,
        current_text: str,
    ) -> None:
        super().__init__()

        self.cog = cog
        self.tournament_id = row["id"]
        self.team_size = row["team_size"]

        if self.team_size == 1:
            label = "Lineup (one player per line)"
            placeholder = "Player one\nPlayer two\nPlayer three"
        else:
            label = "Lineup (Team: player1, player2)"
            placeholder = (
                "Team name: player1, player2\n"
                "Other team: player3, player4"
            )

        # Created here (not on the class) because the label and
        # placeholder depend on the tournament.
        self.lineup_input = discord.ui.TextInput(
            label=label,
            placeholder=placeholder,
            style=discord.TextStyle.paragraph,
            default=current_text or None,
            required=False,
            max_length=db.LINEUP_EDITOR_LIMIT,
        )

        self.add_item(self.lineup_input)

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ) -> None:
        guild = interaction.guild

        if guild is None:
            await server_only(interaction)
            return

        # Looking up players can take a while.
        await interaction.response.defer(ephemeral=True)

        text = self.lineup_input.value or ""

        row = db.get_tournament(self.tournament_id, guild.id)

        if row is None or row["status"] == "cancelled":
            await interaction.followup.send(
                embed=EmbedFactory.error(
                    "Tournament Unavailable",
                    "This tournament no longer exists or was "
                    "cancelled.",
                ),
                ephemeral=True,
            )
            return

        try:
            parsed = db.parse_lineup_text(text, self.team_size)

            names = [
                name for line in parsed for name in line.names
            ]

            resolved, unresolved = await db.resolve_players(
                names,
                OsuAPI.get_user,
            )

            if unresolved:
                shown = ", ".join(f"`{name}`" for name in unresolved)

                raise db.TournamentInputError(
                    "I could not find these osu! players: "
                    f"{shown}. Check the spelling."
                )

            entries = db.build_entries(parsed, resolved)

        except db.TournamentInputError as error:
            await interaction.followup.send(
                embed=EmbedFactory.error(
                    "Lineup Not Saved",
                    f"{error}\n\nNothing was changed. "
                    "Your text is below so you can fix it and "
                    "run `/tournament lineup` again.",
                ),
                ephemeral=True,
            )

            # The modal closes on submit, so give the text back.
            if text and len(text) <= 1900:
                await interaction.followup.send(
                    f"```\n{text}\n```",
                    ephemeral=True,
                )

            return

        before = db.get_entries(self.tournament_id)

        db.replace_lineup(self.tournament_id, entries)

        updated, failed = await self.cog.refresh_posts(guild, row)
        await self.cog.refresh_hubs(guild, tournament_brackets(row))

        saved = db.get_entries(self.tournament_id)
        count, _, _ = db.lineup_display(saved, self.team_size)
        noun = "players" if self.team_size == 1 else "teams"

        change = social.lineup_change_embed(
            row,
            db.diff_lineups(before, saved),
            count,
            noun,
        )

        if change is not None and row["status"] in db.ACTIVE_STATUSES:
            social.notify_followers(
                self.cog.bot,
                self.tournament_id,
                change,
            )

        note = f"Updated **{updated}** announcement post(s)."

        if failed:
            note += (
                f"\n⚠️ I could not update **{failed}** post(s) "
                "(deleted, or I lost access to the channel)."
            )

        await interaction.followup.send(
            embed=EmbedFactory.success(
                "Lineup Saved",
                (
                    f"**{row['name']}** now has **{count}** "
                    f"{noun}.\n{note}"
                ),
            ),
            ephemeral=True,
        )

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
    ) -> None:
        print(
            "[TOURNAMENTS] Lineup modal error: "
            f"{type(error).__name__}: {error}"
        )

        embed = EmbedFactory.error(
            "Unexpected Error",
            "Something went wrong while saving the lineup.",
        )

        if interaction.response.is_done():
            await interaction.followup.send(
                embed=embed,
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                embed=embed,
                ephemeral=True,
            )


# --------------------------------------------------
# TOURNAMENT PROFILE
# --------------------------------------------------

def _percent(value: float | None) -> str:
    return f"{value * 100:.0f}%" if value is not None else "—"


def profile_embed(profile: stats.Profile) -> discord.Embed:
    embed = discord.Embed(
        title=f"🏆 Tournament Profile — {profile.username}",
        url=f"https://osu.ppy.sh/users/{profile.osu_id}",
        color=discord.Color.gold(),
    )
    embed.set_thumbnail(url=f"https://a.ppy.sh/{profile.osu_id}")

    overview = [f"**{profile.tournaments}** tournament(s)"]

    if profile.titles:
        overview.append(f"🥇 **{profile.titles}** title(s)")

    if profile.matches:
        record = (
            f"**{profile.wins}W–{profile.losses}L** in "
            f"{profile.matches} match(es)"
        )

        if profile.win_rate is not None:
            record += f" ({_percent(profile.win_rate)})"

        overview.append(record)

    if profile.maps_decided:
        overview.append(
            f"Maps won: **{profile.maps_won}/{profile.maps_decided}** "
            f"({_percent(profile.map_win_rate)})"
        )

    if profile.listed:
        overview.append(
            f"Listed for **{profile.listed}** more match(es) "
            "without playing"
        )

    embed.add_field(
        name="Overview",
        value="\n".join(overview),
        inline=False,
    )

    if profile.best_finish:
        embed.add_field(
            name="Best finish",
            value=profile.best_finish,
            inline=False,
        )

    recent = []

    for item in profile.history[:8]:
        line = f"**{item.name}**"

        if item.team:
            line += f" — {item.team}"

        _, finish = stats.finish_text(item)

        if finish:
            line += f" — {finish}"

        recent.append(line)

    if recent:
        embed.add_field(
            name="Tournaments",
            value="\n".join(recent)[:1000],
            inline=False,
        )

    embed.set_footer(
        text="Pick a tournament below for the details, or get the "
        "full list of matches as a text file."
    )

    return embed


def tournament_detail_embed(
    profile: stats.Profile,
    item,
    lines,
) -> discord.Embed:
    embed = discord.Embed(
        title=f"{item.name} — {profile.username}",
        color=discord.Color.gold(),
    )

    facts = []

    if item.team:
        facts.append(f"Team: **{item.team}**")

    _, finish = stats.finish_text(item)

    if finish:
        facts.append(finish)

    if item.matches or item.wins or item.losses:
        facts.append(
            f"Record: **{item.wins}W–{item.losses}L** in "
            f"{item.matches} match(es)"
        )

    if item.listed:
        facts.append(
            f"Listed for **{item.listed}** match(es) without playing"
        )

    if item.qualifier:
        facts.append("Played in the qualifiers")

    format_label = importer.bracket_label(
        item.bracket_type,
        item.group_stage,
        item.swiss_stage,
    )

    if format_label:
        facts.append(f"Format: {format_label}")

    if item.imported is False and not lines:
        facts.append(
            "Hosted through this bot: only the lineup is stored."
        )

    embed.description = "\n".join(facts) or "No details stored."

    text_lines = [stats.match_line_text(line) for line in lines]
    chunks = stats.chunk_lines(text_lines)

    for index, chunk in enumerate(chunks[:3]):
        embed.add_field(
            name="Matches" if index == 0 else "Matches (cont.)",
            value=chunk,
            inline=False,
        )

    return embed


def tournament_detail_pages(
    profile: stats.Profile,
    item,
    lines,
) -> list[discord.Embed]:
    """The detail embed, then more pages when there are many matches."""

    first = tournament_detail_embed(profile, item, lines)
    chunks = stats.chunk_lines([stats.match_line_text(l) for l in lines])
    pages = [first]

    for start in range(3, len(chunks), 3):
        embed = discord.Embed(
            title=f"{item.name} — {profile.username}",
            color=discord.Color.gold(),
        )

        for index, chunk in enumerate(chunks[start : start + 3]):
            embed.add_field(
                name="Matches (cont.)" if index == 0 else "\u200b",
                value=chunk,
                inline=False,
            )

        pages.append(embed)

    return pages


def _participant_finish(
    participant: wiki_data.Participant,
    teams: int | None,
) -> str:
    if participant.placement == 1:
        return "🥇 Winner"

    if participant.placement == 2:
        return "🥈 Runner-up"

    if participant.round_reached:
        return f"Reached {participant.round_reached}"

    return ""


def wiki_player_lines(page: wiki_data.Wiki) -> list[str]:
    """The wiki's Romanian players, one line per team."""

    row = page.tournament
    groups: dict[str, list[wiki_data.Participant]] = {}

    for participant in page.participants:
        key = participant.team or participant.username
        groups.setdefault(key, []).append(participant)

    lines = []

    for key, members in groups.items():
        names = ", ".join(member.username for member in members)
        finish = next(
            (
                text
                for text in (
                    _participant_finish(member, row["teams"])
                    for member in members
                )
                if text
            ),
            "",
        )

        # Solo tournaments: a player's own name is not a team.
        is_team = bool(members[0].team) and not all(
            db.normalize_name(member.team or "")
            == db.normalize_name(member.username)
            for member in members
        )
        head = f"**{key}** — {names}" if is_team else f"**{names}**"
        lines.append(head + (f" · {finish}" if finish else ""))

    return lines


def wiki_pages(page: wiki_data.Wiki) -> list[discord.Embed]:
    """The wiki embed, then more pages for the teams it cut off."""

    first = wiki_embed(page)
    chunks = stats.chunk_lines(wiki_player_lines(page))
    pages = [first]

    for start in range(3, len(chunks), 3):
        embed = discord.Embed(
            title=f"📖 {page.tournament['name']}",
            color=discord.Color.gold(),
        )

        for index, chunk in enumerate(chunks[start : start + 3]):
            embed.add_field(
                name="🇷🇴 Romanian players (cont.)" if index == 0 else "\u200b",
                value=chunk,
                inline=False,
            )

        pages.append(embed)

    return pages


def wiki_embed(page: wiki_data.Wiki) -> discord.Embed:
    row = page.tournament

    embed = discord.Embed(
        title=f"📖 {row['name']}",
        description=page.description or None,
        color=discord.Color.gold(),
    )

    facts = []

    if page.host:
        facts.append(f"**Host:** {page.host}")

    if row["division"]:
        facts.append(f"**Division:** {row['division']}")

    if not row["imported"]:
        facts.append(f"**Format:** {row['format']}")
        facts.append(f"**Team size:** {row['team_size']}")

    bracket = bracket_size_text(row)
    format_label = importer.bracket_label(
        row["bracket_type"],
        bool(row["group_stage"]),
        bool(row["swiss_stage"]),
    )

    if bracket and row["group_stage"] and format_label:
        bracket = f"{bracket} + group stage"

    if bracket and row["swiss_stage"]:
        bracket = f"Swiss stage + {bracket}"

    if bracket:
        facts.append(f"**Bracket size:** {bracket}")

    if not row["imported"] or (
        row["rank_min"] is not None or row["rank_max"] is not None
    ):
        facts.append(
            "**Rank range:** "
            + db.format_rank_range(row["rank_min"], row["rank_max"])
        )

    if row["prize_pool"]:
        facts.append(f"**Prize pool:** {row['prize_pool']}")

    when = row["start_date"] or row["registration_deadline"]

    if when:
        try:
            facts.append(f"**Date:** {discord_timestamp(when, 'D')}")
        except ValueError:
            pass

    if not row["imported"]:
        facts.append(f"**Status:** {row['status'].title()}")

    if facts:
        embed.add_field(
            name="Details",
            value="\n".join(facts),
            inline=False,
        )

    for title, name, players, medal in (
        ("🥇 Winner", page.winner, page.winner_players, "winner"),
        ("🥈 Runner-up", page.runner_up, page.runner_up_players, "runner"),
    ):
        if not name:
            continue

        value = f"**{name}**"

        if players:
            value += "\n🇷🇴 " + ", ".join(players)

        embed.add_field(name=title, value=value[:1024], inline=True)

    if page.siblings:
        embed.add_field(
            name="Other divisions",
            value="\n".join(
                f"**{division or name}**"
                + (f" — 🥇 {winner}" if winner else "")
                for name, division, winner in page.siblings
            )[:1024],
            inline=False,
        )

    if page.stages:
        embed.add_field(
            name="Stages",
            value=", ".join(
                f"{stage} ({count})" for stage, count in page.stages
            )[:1024],
            inline=False,
        )

    # Romanian players, grouped by team.
    lines = wiki_player_lines(page)

    chunks = stats.chunk_lines(lines)

    for index, chunk in enumerate(chunks[:3]):
        embed.add_field(
            name=(
                "🇷🇴 Romanian players"
                if index == 0
                else "🇷🇴 Romanian players (cont.)"
            ),
            value=chunk,
            inline=False,
        )

    shown = sum(chunk.count("\n") + 1 for chunk in chunks[:3])

    if len(lines) > shown:
        embed.add_field(
            name="…",
            value=f"and {len(lines) - shown} more team(s): use ▶ below.",
            inline=False,
        )

    links = []

    for label, url in (
        ("Forum post", row["forum_url"]),
        ("Main Sheet", row["sheet_url"]),
        ("Discord", row["discord_url"]),
        ("Sign-up", row["signup_url"]),
    ):
        if url:
            links.append(f"[{label}]({url})")

    links.extend(f"[{label}]({url})" for label, url in page.links)

    if links:
        embed.add_field(
            name="Links",
            value=" · ".join(links)[:1024],
            inline=False,
        )

    footer = []

    if page.matches:
        footer.append(f"{page.matches} matches · {page.maps} maps stored")

    if page.winner_manual:
        footer.append("winner set by an admin")

    if footer:
        embed.set_footer(text=" • ".join(footer))

    return embed


WIKI_PER_PAGE = 15


def wiki_index_embed(
    entries: list,
    page: int = 0,
) -> discord.Embed:
    pages = max(1, -(-len(entries) // WIKI_PER_PAGE))
    page = min(max(page, 0), pages - 1)
    lines = []

    for row, winner in entries[
        page * WIKI_PER_PAGE : (page + 1) * WIKI_PER_PAGE
    ]:
        parts = [f"**{row['name']}**"]
        when = row["start_date"] or row["registration_deadline"]

        if when:
            try:
                parts.append(discord_timestamp(when, "d"))
            except ValueError:
                pass

        if winner:
            parts.append(f"🥇 {winner}")

        lines.append("• " + " — ".join(parts))

    embed = discord.Embed(
        title="📖 Tournament Wiki",
        description="\n".join(lines)
        or "No tournaments yet. Admins can add past ones with "
        "`/tournament import`.",
        color=discord.Color.gold(),
    )
    embed.set_footer(
        text=f"Page {page + 1}/{pages} · {len(entries)} tournaments · "
        "Open one with /tournament-wiki and pick its name."
    )

    return embed


def history_line(item) -> str:
    """One line of a player's tournament history."""

    parts = [f"**{item.name}**"]

    if item.first_played:
        try:
            parts.append(discord_timestamp(item.first_played, "d"))
        except ValueError:
            pass

    if item.team:
        parts.append(item.team)

    if item.placement in (1, 2):
        parts.append(
            "🥇 Winner" if item.placement == 1 else "🥈 Runner-up"
        )
    elif item.round_reached:
        parts.append(
            f"reached {item.round_reached}"
            + (f" of {item.teams} teams" if item.teams else "")
        )

    if (
        item.qualifier
        and not item.matches
        and not item.round_reached
        and not item.placement
    ):
        parts.append("did not get past qualifiers")

    return "• " + " — ".join(parts)


class WikiIndexView(discord.ui.View):
    """Pages of the wiki's list of tournaments."""

    def __init__(self, entries: list) -> None:
        super().__init__(timeout=300)
        self.entries = entries
        self.page = 0
        self.pages = max(1, -(-len(entries) // WIKI_PER_PAGE))
        self._sync()

    def _sync(self) -> None:
        self.first.disabled = self.previous.disabled = self.page <= 0
        self.last.disabled = self.next.disabled = (
            self.page >= self.pages - 1
        )

    async def _show(self, interaction: discord.Interaction, page: int):
        self.page = min(max(page, 0), self.pages - 1)
        self._sync()
        await interaction.response.edit_message(
            embed=wiki_index_embed(self.entries, self.page), view=self
        )

    @discord.ui.button(label="⏮", style=discord.ButtonStyle.secondary)
    async def first(self, interaction, button) -> None:
        await self._show(interaction, 0)

    @discord.ui.button(label="Previous", style=discord.ButtonStyle.secondary)
    async def previous(self, interaction, button) -> None:
        await self._show(interaction, self.page - 1)

    @discord.ui.button(label="Next", style=discord.ButtonStyle.secondary)
    async def next(self, interaction, button) -> None:
        await self._show(interaction, self.page + 1)

    @discord.ui.button(label="⏭", style=discord.ButtonStyle.secondary)
    async def last(self, interaction, button) -> None:
        await self._show(interaction, self.pages - 1)


async def resolve_romanian_names(
    names: list[str],
) -> dict[str, tuple[int, str]]:
    """
    Look up players a sheet lists under a Romanian team and keep the
    ones that really are Romanian: normalised name -> (osu id, name).
    """

    found: dict[str, tuple[int, str]] = {}

    for name in names[:importer.MAX_NAME_LOOKUPS]:
        user = await OsuAPI.get_user(name)

        if user and (
            user.get("country_code")
            or (user.get("country") or {}).get("code")
        ) == importer.HOME_COUNTRY:
            found[db.normalize_name(name)] = (
                int(user["id"]),
                str(user.get("username") or name),
            )

        await asyncio.sleep(0.3)

    return found


PICKER_SIZE = 25  # options a select menu can hold


class TournamentPicker(discord.ui.Select):
    def __init__(self, profile: stats.Profile, page: int = 0):
        self.profile = profile

        options = []
        start = page * PICKER_SIZE

        for item in profile.history[start : start + PICKER_SIZE]:
            _, finish = stats.finish_text(item)
            record = (
                f"{item.wins}W-{item.losses}L"
                if item.wins or item.losses
                else ""
            )
            description = " · ".join(
                part for part in (finish, record) if part
            )

            options.append(
                discord.SelectOption(
                    label=item.name[:100],
                    value=str(item.tournament_id),
                    description=description[:100] or None,
                )
            )

        total = max(1, -(-len(profile.history) // PICKER_SIZE))
        label = (
            f" ({page + 1}/{total})" if total > 1 else ""
        )

        super().__init__(
            placeholder="See what they did in a tournament…" + label,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        tournament_id = int(self.values[0])

        item = next(
            (
                entry
                for entry in self.profile.history
                if entry.tournament_id == tournament_id
            ),
            None,
        )

        if item is None:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Not Found",
                    "I could not find that tournament.",
                ),
                ephemeral=True,
            )
            return

        lines = importer.match_lines(
            self.profile.osu_id,
            tournament_id,
        )

        await send_pages(
            interaction,
            tournament_detail_pages(self.profile, item, lines),
            ephemeral=True,
        )


class ProfileView(discord.ui.View):
    def __init__(self, profile: stats.Profile):
        super().__init__(timeout=900)

        self.profile = profile
        self.pick_page = 0
        self.pick_pages = max(1, -(-len(profile.history) // PICKER_SIZE))
        self.picker = TournamentPicker(profile)
        self.add_item(self.picker)

        # Past 25 tournaments the menu is turned page by page.
        if self.pick_pages == 1:
            self.remove_item(self.older)
            self.remove_item(self.newer)
        else:
            self._sync_pick()

    def _sync_pick(self) -> None:
        self.newer.disabled = self.pick_page <= 0
        self.older.disabled = self.pick_page >= self.pick_pages - 1

    async def _turn_menu(
        self, interaction: discord.Interaction, step: int
    ) -> None:
        self.pick_page = min(
            max(self.pick_page + step, 0), self.pick_pages - 1
        )
        self.remove_item(self.picker)
        self.picker = TournamentPicker(self.profile, self.pick_page)
        self.add_item(self.picker)
        self._sync_pick()
        await interaction.response.edit_message(view=self)

    @discord.ui.button(
        label="Newer",
        emoji="◀",
        style=discord.ButtonStyle.secondary,
        row=1,
    )
    async def newer(self, interaction, button) -> None:
        await self._turn_menu(interaction, -1)

    @discord.ui.button(
        label="Older",
        emoji="▶",
        style=discord.ButtonStyle.secondary,
        row=1,
    )
    async def older(self, interaction, button) -> None:
        await self._turn_menu(interaction, 1)

    @discord.ui.button(
        label="All tournaments",
        emoji="📜",
        style=discord.ButtonStyle.secondary,
        row=1,
    )
    async def all_tournaments(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        title = f"Tournament History — {self.profile.username}"

        def page_embed(text: str, page: int, pages: int) -> discord.Embed:
            return EmbedFactory.info(title, text)

        await send_pages(
            interaction,
            line_pages(
                [history_line(i) for i in self.profile.history],
                page_embed,
                per_page=12,
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="Match list (.txt)",
        emoji="📄",
        style=discord.ButtonStyle.secondary,
    )
    async def match_list(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        lines = importer.match_lines(self.profile.osu_id)

        if not lines:
            await interaction.response.send_message(
                embed=EmbedFactory.info(
                    "No Matches",
                    "I have no stored matches for this player.",
                ),
                ephemeral=True,
            )
            return

        data = stats.match_list_text(lines).encode("utf-8")

        await interaction.response.send_message(
            content=(
                f"**{len(lines)}** match(es) for "
                f"**{self.profile.username}**:"
            ),
            file=discord.File(
                io.BytesIO(data),
                filename=(
                    f"tournament-matches-{self.profile.osu_id}.txt"
                ),
            ),
            ephemeral=True,
        )


# --------------------------------------------------
# COG
# --------------------------------------------------

class LeaderboardView(discord.ui.View):
    """Pages of the skill leaderboard."""

    PER_PAGE = 15

    def __init__(self, rows, owner_id: int) -> None:
        super().__init__(timeout=300)
        self.rows = rows
        self.owner_id = owner_id
        self.page = 0
        self._sync()

    @property
    def pages(self) -> int:
        return max(1, -(-len(self.rows) // self.PER_PAGE))

    def _sync(self) -> None:
        self.previous.disabled = self.page <= 0
        self.next.disabled = self.page >= self.pages - 1

    def embed(self) -> discord.Embed:
        start = self.page * self.PER_PAGE
        lines = [
            f"`{place:>3}.` **{name}** — {skill.rating_text(rating)} "
            f"· {rating.tier}"
            for place, name, rating in self.rows[start : start + self.PER_PAGE]
        ]
        lines += [
            "",
            "\\* An estimate that can still change a lot (under "
            f"{skill.PROVISIONAL_BELOW} scores).",
        ]

        embed = EmbedFactory.info("Skill Leaderboard", "\n".join(lines))
        embed.set_footer(
            text=f"Page {self.page + 1}/{self.pages} · "
            f"{len(self.rows)} players"
        )

        return embed

    async def _turn(self, interaction: discord.Interaction, step: int):
        self.page = min(max(self.page + step, 0), self.pages - 1)
        self._sync()
        await interaction.response.edit_message(
            embed=self.embed(), view=self
        )

    @discord.ui.button(label="Previous", style=discord.ButtonStyle.secondary)
    async def previous(self, interaction, button) -> None:
        await self._turn(interaction, -1)

    @discord.ui.button(label="Next", style=discord.ButtonStyle.secondary)
    async def next(self, interaction, button) -> None:
        await self._turn(interaction, 1)


class SkillView(discord.ui.View):
    """/tournament-skill: overview, best scores and how it works."""

    def __init__(self, username, osu_id, everyone, info) -> None:
        super().__init__(timeout=600)
        self.username = username
        self.osu_id = osu_id
        self.everyone = everyone
        self.info = info
        self.rating = info.rating
        self._titles: dict[int, str] = {}

    def _title(self) -> str:
        return f"Skill Rating — {self.username}"

    def overview(self) -> discord.Embed:
        rating, info = self.rating, self.info
        lines = [
            f"# {rating.tier}",
            f"Rating **{skill.rating_text(rating)}** "
            f"(± {info.margin}) · average player **{skill.CENTER}**.",
            f"**{rating.scores}** scores on **{info.maps}** maps in "
            f"**{info.tournaments}** tournaments.",
            f"Average rating of the players they were up against: "
            f"**{info.field_rating}**.",
        ]

        if info.percentile is not None:
            lines.append(
                f"Above **{info.percentile:.0f}%** of the players with "
                f"{skill.PROVISIONAL_BELOW}+ scores."
            )

        if info.next_tier and not rating.provisional:
            lines.append(
                f"**{info.points_to_next}** points to {info.next_tier}."
            )

        if rating.provisional:
            lines.append(
                f"\\* An estimate: players are Unranked until "
                f"**{skill.PROVISIONAL_BELOW}** scores, and the rating "
                "stays near the average and can change a lot until "
                "there is more data."
            )

        mods = sorted(
            (item for item in rating.mods.items() if item[1][0] >= 3),
            key=lambda item: -item[1][1],
        )

        if mods:
            lines += ["", "**Compared to their own level, by mod**"]
            lines += [
                f"`{bucket:>4}` {change:+.1f}% ({count} scores)"
                for bucket, (count, change) in mods[:8]
            ]

        return EmbedFactory.info(self._title(), "\n".join(lines))

    async def best(self) -> discord.Embed:
        scores = await asyncio.to_thread(
            skill.best_scores, self.everyone, self.osu_id, 5
        )

        if not scores:
            return EmbedFactory.info(self._title(), "No scores yet.")

        lines = []

        for index, item in enumerate(scores, start=1):
            if item.beatmap_id not in self._titles:
                try:
                    data = await OsuAPI.get_beatmap(item.beatmap_id)
                except Exception:
                    data = None

                if data:
                    mapset = data.get("beatmapset") or {}
                    self._titles[item.beatmap_id] = (
                        f"{mapset.get('artist', '?')} - "
                        f"{mapset.get('title', '?')} "
                        f"[{data.get('version', '?')}]"
                    )
                else:
                    self._titles[item.beatmap_id] = (
                        f"Beatmap {item.beatmap_id}"
                    )

            source = await asyncio.to_thread(
                skill.score_source,
                self.osu_id,
                item.beatmap_id,
                item.score,
            )
            where = None

            if source:
                where = source.tournament
                url = skill.match_url(source.mp_id)

                if source.stage:
                    where += f" · {source.stage}"

                if url:
                    where += f" · [match]({url})"

            lines.append(
                f"**{index}.** "
                f"[{self._titles[item.beatmap_id][:70]}]"
                f"(https://osu.ppy.sh/b/{item.beatmap_id}) "
                f"`{item.bucket}`\n"
                f"{item.score:,} · **{item.above_expected:+.0f}%** vs "
                f"their rating · {item.above_typical:+.0f}% vs the typical "
                f"score · #{item.place} of {item.field}"
                + (f"\n*{where}*" if where else "")
            )

        lines += [
            "",
            "Ranked by how far each score beat what their rating "
            "predicts on that map and mod, not by raw score.",
        ]

        return EmbedFactory.info(
            f"Best Performances — {self.username}", "\n".join(lines)
        )

    def explain(self) -> discord.Embed:
        info = self.info

        text = (
            "**What a score is compared with**\n"
            "Every score ever stored on the same beatmap with the same "
            "mods, from any tournament. A map needs at least "
            f"{skill.MIN_PLAYERS_PER_MAP} different players to count. "
            "Failed scores and extra mods like NF are ignored, and only a "
            "player's best score on a map is used.\n\n"
            "**Strong fields count for more**\n"
            "Map difficulty and player skill are worked out together. A "
            "map only strong players were given has a high typical score, "
            "so a good score there is not inflated, and beating a strong "
            "field moves your rating more than beating a weak one.\n\n"
            "**Few scores stay near average**\n"
            "A new player's rating is pulled towards "
            f"{skill.CENTER}, as if {skill.PRIOR_SCORES:.0f} average "
            f"scores were added. Under {skill.PROVISIONAL_BELOW} scores "
            "they are Unranked and shown with a `*`.\n\n"
            "**The scale**\n"
            f"{skill.CENTER} is the average player and "
            f"{skill.SPREAD} points is one standard deviation. Tiers follow "
            "the Romanian players themselves: of the rated players, "
            "roughly the lowest 24% are Bronze, then Silver 21%, Gold "
            "18%, Platinum 14%, Diamond 10%, Master 8% and the top 5% "
            "Grandmaster. Every tier has four divisions (1 lowest, 4 "
            "highest). Current starts: "
            + ", ".join(
                f"{name} {floor}" for name, floor in skill.tier_starts()
            )
            + ".\n\n"
            "**Valid scores only**\n"
            "Only scores set with NoFail and ScoreV2 count, as in "
            "tournaments. Anything else, an impossible score, or a "
            "map outside the tournament's mappool (a warmup) is "
            "ignored everywhere.\n\n"
            "**Checking every score**\n"
            "**Every score** lists each stored score with its match link "
            "and its points: how far that score moved the rating "
            "compared with a typical score of the field (the rating is "
            f"{skill.CENTER} plus the sum of all points, minus the "
            "average player's offset). **Score file (.txt)** has the "
            "same list as a file.\n\n"
            "**Your numbers**\n"
            f"Rating {skill.rating_text(self.rating)} ± {info.margin}: the "
            "true value is within that range about two times out of "
            "three, and the range shrinks with more scores. The mod lines "
            "show where a player is better or worse than their own level, "
            "not how they compare with others."
        )

        return EmbedFactory.info("How the Skill Rating Works", text)

    async def _swap(self, interaction, embed_or_coro) -> None:
        await interaction.response.defer()
        embed = (
            await embed_or_coro
            if asyncio.iscoroutine(embed_or_coro)
            else embed_or_coro
        )
        await interaction.edit_original_response(embed=embed, view=self)

    @discord.ui.button(label="Overview", style=discord.ButtonStyle.primary)
    async def show_overview(self, interaction, button) -> None:
        await self._swap(interaction, self.overview())

    @discord.ui.button(label="Best scores", style=discord.ButtonStyle.secondary)
    async def show_best(self, interaction, button) -> None:
        await self._swap(interaction, self.best())

    @discord.ui.button(label="How it works", style=discord.ButtonStyle.secondary)
    async def show_explain(self, interaction, button) -> None:
        await self._swap(interaction, self.explain())

    @discord.ui.button(
        label="Every score",
        emoji="🔎",
        style=discord.ButtonStyle.secondary,
        row=1,
    )
    async def show_ledger(self, interaction, button) -> None:
        await interaction.response.defer(ephemeral=True)
        rows = await asyncio.to_thread(
            skill.score_ledger, self.everyone, self.osu_id
        )
        view = LedgerView(
            self.username, self.osu_id, self.everyone, rows,
            interaction.user.id,
        )
        await interaction.followup.send(
            embed=await view.embed(), view=view, ephemeral=True
        )

    @discord.ui.button(
        label="Score file (.txt)",
        emoji="📄",
        style=discord.ButtonStyle.secondary,
        row=1,
    )
    async def ledger_file(self, interaction, button) -> None:
        await interaction.response.defer(ephemeral=True)
        rows = await asyncio.to_thread(
            skill.score_ledger, self.everyone, self.osu_id
        )
        titles = await map_titles(
            list(dict.fromkeys(r.beatmap_id for r in rows))
        )
        text = skill.ledger_text(
            self.username, self.everyone, self.osu_id, rows, titles
        )
        await interaction.followup.send(
            content=(
                f"**{len(rows)}** stored score(s) for "
                f"**{self.username}**, each with its match link and what "
                "it did to the rating:"
            ),
            file=discord.File(
                io.BytesIO(text.encode("utf-8")),
                filename=f"skill-scores-{self.osu_id}.txt",
            ),
            ephemeral=True,
        )


class LedgerView(discord.ui.View):
    """Every score of a player with its match link and its effect."""

    PER_PAGE = 6
    SORTS = {
        "new": "Newest first",
        "gain": "Biggest gain",
        "loss": "Biggest loss",
        "off": "Not counted",
    }

    def __init__(self, username, osu_id, everyone, rows, owner_id) -> None:
        super().__init__(timeout=600)
        self.username = username
        self.osu_id = osu_id
        self.everyone = everyone
        self.all_rows = rows
        self.owner_id = owner_id
        self.mode = "new"
        self.page = 0
        self.rows = rows
        self.add_item(LedgerSort(self))
        self._sync()

    @property
    def pages(self) -> int:
        return max(1, -(-len(self.rows) // self.PER_PAGE))

    def _sort(self) -> None:
        rows = self.all_rows

        if self.mode == "gain":
            rows = sorted(
                (r for r in rows if r.counted), key=lambda r: -r.points
            )
        elif self.mode == "loss":
            rows = sorted(
                (r for r in rows if r.counted), key=lambda r: r.points
            )
        elif self.mode == "off":
            rows = [r for r in rows if not r.counted]

        self.rows = rows
        self.page = 0

    def _sync(self) -> None:
        self.first.disabled = self.previous.disabled = self.page <= 0
        self.last.disabled = self.next.disabled = (
            self.page >= self.pages - 1
        )

    async def interaction_check(self, interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True

        await interaction.response.send_message(
            "Open your own copy with **Every score**.", ephemeral=True
        )

        return False

    async def embed(self) -> discord.Embed:
        start = self.page * self.PER_PAGE
        shown = self.rows[start : start + self.PER_PAGE]
        titles = await map_titles(
            list(dict.fromkeys(r.beatmap_id for r in shown))
        )
        blocks = []

        for row in shown:
            title = (titles.get(row.beatmap_id) or f"Beatmap {row.beatmap_id}")[:60]
            url = skill.match_url(row.mp_id)
            line = (
                f"[{title}](https://osu.ppy.sh/b/{row.beatmap_id}) "
                f"`{row.bucket}` · **{row.score:,}**\n"
                f"*{row.tournament}"
                + (f" · {row.stage}" if row.stage else "")
                + (f" · [match]({url})" if url else "")
                + "*\n"
            )

            if row.counted:
                line += (
                    f"**{row.points:+.2f} pts** · {row.vs_typical:+.0f}% vs "
                    f"typical · {row.vs_expected:+.0f}% vs rating · "
                    f"#{row.place} of {row.field}"
                )
            else:
                line += f"⚪ {row.status}"

            blocks.append(line)

        totals = skill.ledger_totals(
            self.everyone, self.osu_id, self.all_rows
        )
        footer = f"{self.SORTS[self.mode]} · page {self.page + 1}/{self.pages}"

        if totals:
            footer += (
                f" · {skill.CENTER} {totals[0]:+.1f} {-totals[1]:+.1f} "
                "= rating"
            )

        embed = EmbedFactory.info(
            f"Every Score — {self.username}",
            "\n\n".join(blocks) or "No scores in this view.",
        )
        embed.set_footer(text=footer)

        return embed

    async def _show(self, interaction, page: int) -> None:
        self.page = min(max(page, 0), self.pages - 1)
        self._sync()
        await interaction.response.edit_message(
            embed=await self.embed(), view=self
        )

    @discord.ui.button(label="⏮", style=discord.ButtonStyle.secondary, row=1)
    async def first(self, interaction, button) -> None:
        await self._show(interaction, 0)

    @discord.ui.button(label="◀", style=discord.ButtonStyle.primary, row=1)
    async def previous(self, interaction, button) -> None:
        await self._show(interaction, self.page - 1)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.primary, row=1)
    async def next(self, interaction, button) -> None:
        await self._show(interaction, self.page + 1)

    @discord.ui.button(label="⏭", style=discord.ButtonStyle.secondary, row=1)
    async def last(self, interaction, button) -> None:
        await self._show(interaction, self.pages - 1)


class LedgerSort(discord.ui.Select):
    def __init__(self, view: "LedgerView") -> None:
        self.ledger = view
        super().__init__(
            placeholder="Sort and filter…",
            options=[
                discord.SelectOption(label=label, value=key)
                for key, label in LedgerView.SORTS.items()
            ],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        self.ledger.mode = self.values[0]
        self.ledger._sort()
        self.ledger._sync()
        await interaction.response.edit_message(
            embed=await self.ledger.embed(), view=self.ledger
        )


# --------------------------------------------------
# SUGGESTED TOURNAMENTS (review in the staff channel)
# --------------------------------------------------

STATUS_NAMES = {
    "registration": "Registration open",
    "ongoing": "Already ongoing",
    "finished": "Already finished",
}


def submission_embed(
    row: sqlite3.Row,
    *,
    position: int | None = None,
    votes: int = 0,
    note: str | None = None,
) -> discord.Embed:
    lines = ["⏳ **In the queue**, waiting for staff to review it."]

    if position is not None:
        lines.append(f"Queue position: **#{position}**")

    lines.append(
        f"👍 **{votes}** "
        + ("supporter" if votes == 1 else "supporters")
        + " — press the button if you would play it."
    )
    embed = discord.Embed(
        title=f"⏳ {row['name']}",
        description="\n".join(lines),
        color=discord.Color.orange(),
    )

    try:
        embed.timestamp = datetime.fromisoformat(
            row["created_at"]
        ).replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        pass
    has_rank = row["rank_min"] is not None or row["rank_max"] is not None
    size = row["team_size"]

    if size is None and row["format"]:
        match = re.search(r"(\d+)\s*v", row["format"], re.IGNORECASE)
        size = match.group(1) if match else None

    embed.add_field(name="Name", value=row["name"], inline=False)
    embed.add_field(
        name="Rank range",
        value=(
            db.format_rank_range(row["rank_min"], row["rank_max"])
            if has_rank
            else "any / not found"
        ),
    )
    embed.add_field(name="Format", value=row["format"] or "not found")
    embed.add_field(
        name="Team size",
        value=str(size) if size else "not found",
    )
    embed.add_field(
        name="Bracket size",
        value=row["bracket_size"] or "not found",
    )
    embed.add_field(
        name="Prize pool",
        value=row["prize_pool"] or "not found",
    )
    embed.add_field(
        name="Status",
        value=STATUS_NAMES.get(row["status"], row["status"]),
    )

    if row["deadline"]:
        embed.add_field(name="Registration deadline", value=row["deadline"])

    links = [f"[Forum post]({row['forum_url']})"]

    if row["sheet_url"]:
        links.append(f"[Main Sheet]({row['sheet_url']})")

    if row["discord_url"]:
        links.append(f"[Discord]({row['discord_url']})")

    if row["signup_url"]:
        links.append(f"[Sign up]({row['signup_url']})")

    embed.add_field(name="Links", value=" · ".join(links), inline=False)
    embed.add_field(
        name="Suggested by",
        value=f"<@{row['submitted_by']}>",
    )

    if note:
        embed.add_field(name="Decision", value=note, inline=False)

    embed.set_footer(text=f"Suggestion #{row['id']} · queued")

    return embed


def can_review(
    member: discord.Member,
    row: sqlite3.Row,
) -> bool:
    return member_can_manage(
        member,
        db.brackets_for_range(row["rank_min"], row["rank_max"]),
    )


class ReviewFinishedModal(discord.ui.Modal, title="Review before import"):
    """Check and fix a finished tournament's details, then import it."""

    name = discord.ui.TextInput(label="Tournament name", max_length=100)
    sheet = discord.ui.TextInput(label="Google Sheet link", max_length=300)
    forum = discord.ui.TextInput(
        label="Forum link", required=False, max_length=300
    )

    def __init__(self, submission_id: int, row) -> None:
        super().__init__()
        self.submission_id = submission_id
        self.name.default = row["name"]
        self.sheet.default = row["sheet_url"]
        self.forum.default = row["forum_url"]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guild, member = interaction.guild, interaction.user
        row = submit.get_submission(self.submission_id)
        cog = interaction.client.get_cog("Tournaments")

        if (
            guild is None
            or not isinstance(member, discord.Member)
            or row is None
            or row["guild_id"] != guild.id
            or row["state"] != "pending"
            or not member.guild_permissions.administrator
        ):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Not Possible",
                    "This suggestion was already decided, or you "
                    "cannot decide it.",
                ),
                ephemeral=True,
            )
            return

        name = self.name.value.strip() or row["name"]
        sheet_url = self.sheet.value.strip() or row["sheet_url"]
        forum_url = self.forum.value.strip() or row["forum_url"]

        ok = await cog.import_and_report(
            interaction, guild, member, sheet_url, name
        )

        if not ok:
            return

        found = wiki_data.search(guild.id, name, 5)
        match = next(
            (
                item
                for item in found
                if db.normalize_name(item["name"]) == db.normalize_name(name)
            ),
            None,
        )

        if match is not None and forum_url:
            with db.connect() as connection:
                connection.execute(
                    "UPDATE tournaments SET forum_url = ? "
                    "WHERE id = ? AND forum_url IS NULL",
                    (forum_url, match["id"]),
                )
                connection.commit()

        await cog.finish_submission(
            guild,
            row["id"],
            "approved",
            member,
            tournament_id=match["id"] if match else None,
        )


class ApproveSubmission(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"tournament:sub:approve:(?P<id>[0-9]+)",
):
    def __init__(self, submission_id: int):
        self.submission_id = submission_id

        super().__init__(
            discord.ui.Button(
                label="Approve",
                emoji="✅",
                style=discord.ButtonStyle.success,
                custom_id=f"tournament:sub:approve:{submission_id}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        guild, member = interaction.guild, interaction.user
        row = submit.get_submission(self.submission_id)

        if (
            guild is None
            or not isinstance(member, discord.Member)
            or row is None
            or row["guild_id"] != guild.id
        ):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Not Found", "I cannot find that suggestion."
                ),
                ephemeral=True,
            )
            return

        if row["state"] != "pending":
            await interaction.response.send_message(
                embed=EmbedFactory.info(
                    "Already Decided",
                    f"This suggestion was already {row['state']}.",
                ),
                ephemeral=True,
            )
            return

        if not can_review(member, row):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "No Permission",
                    "Only administrators and the staff of this "
                    "tournament's rank range can decide this.",
                ),
                ephemeral=True,
            )
            return

        cog = interaction.client.get_cog("Tournaments")

        if row["status"] == "finished":
            if not member.guild_permissions.administrator:
                await interaction.response.send_message(
                    embed=EmbedFactory.error(
                        "Administrators Only",
                        "Finished tournaments are imported from their "
                        "sheet, which only administrators can do.",
                    ),
                    ephemeral=True,
                )
                return

            await interaction.response.send_modal(
                ReviewFinishedModal(self.submission_id, row)
            )
            return

        # Open or running: the reviewer checks what the bot guessed in
        # the create form, then the tournament is posted as usual.
        await interaction.response.send_modal(
            CreateTournamentModal(
                cog,
                beginner_friendly=False,
                start_date=None,
                status=(
                    "registration"
                    if row["status"] == "registration"
                    else "ongoing"
                ),
                submission=row,
            )
        )


class RejectModal(discord.ui.Modal, title="Reject suggestion"):
    reason = discord.ui.TextInput(
        label="Reason (sent to the person who suggested it)",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=300,
    )

    def __init__(self, submission_id: int) -> None:
        super().__init__()
        self.submission_id = submission_id
        self.reason.default = None

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guild, member = interaction.guild, interaction.user
        row = submit.get_submission(self.submission_id)
        cog = interaction.client.get_cog("Tournaments")

        if (
            guild is None
            or not isinstance(member, discord.Member)
            or row is None
            or row["guild_id"] != guild.id
            or row["state"] != "pending"
            or not can_review(member, row)
        ):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Not Possible",
                    "This suggestion was already decided, or you "
                    "cannot decide it.",
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        await cog.finish_submission(
            guild,
            row["id"],
            "rejected",
            member,
            reason=(self.reason.value or "").strip() or None,
        )
        await interaction.followup.send(
            embed=EmbedFactory.success("Rejected", "Suggestion closed."),
            ephemeral=True,
        )


class RejectSubmission(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"tournament:sub:reject:(?P<id>[0-9]+)",
):
    def __init__(self, submission_id: int):
        self.submission_id = submission_id

        super().__init__(
            discord.ui.Button(
                label="Reject",
                emoji="✖️",
                style=discord.ButtonStyle.danger,
                custom_id=f"tournament:sub:reject:{submission_id}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        member = interaction.user
        row = submit.get_submission(self.submission_id)

        if (
            row is None
            or not isinstance(member, discord.Member)
            or row["state"] != "pending"
            or not can_review(member, row)
        ):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Not Possible",
                    "This suggestion was already decided, or you "
                    "cannot decide it.",
                ),
                ephemeral=True,
            )
            return

        await interaction.response.send_modal(
            RejectModal(self.submission_id)
        )


class VoteSubmission(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"tournament:sub:vote:(?P<id>[0-9]+)",
):
    def __init__(self, submission_id: int, votes: int = 0):
        self.submission_id = submission_id

        super().__init__(
            discord.ui.Button(
                label=f"I would play this ({votes})",
                emoji="👍",
                style=discord.ButtonStyle.secondary,
                custom_id=f"tournament:sub:vote:{submission_id}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        row = submit.get_submission(self.submission_id)

        if row is None or row["state"] != "pending":
            await interaction.response.send_message(
                embed=EmbedFactory.info(
                    "Closed", "This suggestion was already decided."
                ),
                ephemeral=True,
            )
            return

        if row["submitted_by"] == interaction.user.id:
            await interaction.response.send_message(
                embed=EmbedFactory.info(
                    "Your Own Suggestion",
                    "You cannot vote for your own suggestion.",
                ),
                ephemeral=True,
            )
            return

        submit.toggle_vote(self.submission_id, interaction.user.id)
        votes = submit.vote_count(self.submission_id)
        position = (
            submit.queue_position(row["guild_id"], row["id"])
        )

        await interaction.response.edit_message(
            embed=submission_embed(row, position=position, votes=votes),
            view=review_view(row["id"], votes),
        )


def review_view(submission_id: int, votes: int = 0) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(VoteSubmission(submission_id, votes))
    view.add_item(ApproveSubmission(submission_id))
    view.add_item(RejectSubmission(submission_id))

    return view


class Tournaments(commands.Cog):
    tournament = app_commands.Group(
        name="tournament",
        description="Tournament commands.",
        guild_ids=[GUILD_ID],
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.import_lock = asyncio.Lock()
        self.hub_tick = 0
        self.sync_running = False
        self.feed_running = False
        db.ensure_tables()

    async def cog_load(self) -> None:
        # Buttons survive restarts: Discord sends the click, and the
        # custom_id tells us which tournament it belongs to.
        self.bot.add_dynamic_items(
            FollowButton,
            LineupButton,
            UnfollowButton,
            LFTButton,
            LFTDoneButton,
            ApproveSubmission,
            RejectSubmission,
            VoteSubmission,
            HubSelect,
            HubPageButton,
        )

        self.background_loop.start()

    async def cog_unload(self) -> None:
        self.background_loop.cancel()

    @tasks.loop(seconds=60)
    async def background_loop(self) -> None:
        """Deadline reminders and expiring old LFT posts."""

        self.hub_tick += 1

        try:
            await social.run_reminders(self.bot)
            await social.expire_lft(self.bot)

            # Deadlines pass without any command, so the boards
            # are re-rendered now and then (about every 10 minutes).
            if self.hub_tick % HUB_REFRESH_EVERY == 0:
                for guild in self.bot.guilds:
                    await self.refresh_hubs(
                        guild, list(db.get_brackets(guild.id))
                    )

            # Sheets of open and running tournaments (lineup, pool,
            # schedule, finished lobbies) in their own task: reading a
            # sheet and fetching lobbies is slow.
            if (
                not self.sync_running
                and self.hub_tick % tlive.SYNC_FEED_EVERY == 0
            ):
                social.spawn(self.run_live_sync(self.hub_tick))

            # Every minute: matches about to start, and live updates.
            if not self.feed_running:
                social.spawn(self.run_feed_tick())

        except Exception as error:
            # One bad pass must not stop the loop.
            print(
                "[TOURNAMENTS] Background loop error: "
                f"{type(error).__name__}: {error}"
            )

    @background_loop.before_loop
    async def before_background_loop(self) -> None:
        await self.bot.wait_until_ready()

    async def run_live_sync(self, tick: int) -> None:
        """Sync the sheets that are due: running tournaments every few
        minutes, tournaments still taking registrations less often."""

        self.sync_running = True

        try:
            for row in tlive.syncable():
                if (
                    row["status"] == "ongoing"
                    or tick % tlive.SYNC_LINEUP_EVERY == 0
                ):
                    await tlive.sync_tournament(
                        self.bot,
                        row,
                        resolve_romanian_names,
                        self.refresh_posts,
                        map_titles,
                    )
        finally:
            self.sync_running = False

    async def run_feed_tick(self) -> None:
        self.feed_running = True

        try:
            for guild in self.bot.guilds:
                await tlive.feed_tick(self.bot, guild, map_titles)
        finally:
            self.feed_running = False

    # --------------------------------------------------
    # SHARED
    # --------------------------------------------------

    async def refresh_posts(
        self,
        guild: discord.Guild,
        row: sqlite3.Row,
    ) -> tuple[int, int]:
        """
        Re-render every announcement post of a tournament.

        Returns (updated, failed).
        """

        embed = build_tournament_embed(
            row,
            db.get_entries(row["id"]),
        )

        updated = 0
        failed = 0

        for post in db.get_posts(row["id"]):
            channel = guild.get_channel(post["channel_id"])

            if not isinstance(channel, discord.TextChannel):
                failed += 1
                continue

            try:
                await channel.get_partial_message(
                    post["message_id"]
                ).edit(
                    embed=embed,
                    view=build_post_view(row, post["bracket"]),
                )
                updated += 1

            except (
                discord.NotFound,
                discord.Forbidden,
                discord.HTTPException,
            ):
                failed += 1

        return updated, failed

    async def after_status_change(
        self,
        row: sqlite3.Row,
        status: str,
    ) -> None:
        """DM followers and close LFT posts after a status change."""

        social.notify_followers(
            self.bot,
            row["id"],
            social.status_change_embed(row, status),
        )

        if status != "registration":
            await social.expire_lft(self.bot)

    @staticmethod
    def hub_embeds(guild_id: int, bracket: str):
        """(items, embeds) of a hub board. Blocking: run in a thread."""

        items = db.active_tournaments(guild_id, bracket)
        scope = db.Scope(guild_id, bracket)
        summary = scene_stats.overview(scope)
        review = submit.get_settings(guild_id)
        embeds = hub.build_hub(
            db.bracket_label(bracket),
            items,
            hub.recent_results(guild_id, bracket),
            review["review_channel_id"] if review else None,
            fact=scene_stats.fun_fact(summary),
            cards=scene_stats.hub_cards(scope, summary),
            schedule=tlive.schedule_text(guild_id, None, bracket),
        )

        return items, embeds

    async def refresh_hubs(
        self,
        guild: discord.Guild,
        brackets,
    ) -> None:
        """
        Re-render the #tournament-hub board of the given brackets.

        The public Scene board lists every active tournament, so it
        is refreshed every time. A board whose message was deleted
        is posted again. Problems here never block the command that
        triggered the refresh.
        """

        config = db.get_brackets(guild.id)

        for bracket in {*brackets, db.SCENE}:
            settings = config.get(bracket)

            if not settings or not settings["hub_channel_id"]:
                continue

            channel = guild.get_channel(settings["hub_channel_id"])

            if not isinstance(channel, discord.TextChannel):
                continue

            # The statistics read the database and refit the ratings,
            # which takes a while: keep that off the event loop.
            items, embeds = await asyncio.to_thread(
                self.hub_embeds, guild.id, bracket
            )
            view = hub_view(bracket, [item.row for item in items])

            if settings["hub_message_id"]:
                try:
                    await channel.get_partial_message(
                        settings["hub_message_id"]
                    ).edit(content=None, embeds=embeds, view=view)
                    continue

                except discord.NotFound:
                    pass

                except (discord.Forbidden, discord.HTTPException):
                    continue

            try:
                message = await channel.send(embeds=embeds, view=view)

            except (discord.Forbidden, discord.HTTPException):
                continue

            db.set_hub_message(guild.id, bracket, message.id)

    async def load_manageable(
        self,
        interaction: discord.Interaction,
        tournament_id: int,
    ) -> sqlite3.Row | None:
        """
        Fetch a tournament the member may manage. Sends the error
        message itself and returns None when that is not possible.
        """

        guild = interaction.guild
        member = interaction.user

        if guild is None or not isinstance(member, discord.Member):
            await server_only(interaction)
            return None

        row = db.get_tournament(tournament_id, guild.id)

        if row is None:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Tournament Not Found",
                    f"There is no tournament #{tournament_id} "
                    "on this server.",
                ),
                ephemeral=True,
            )
            return None

        if not member_can_manage(member, tournament_brackets(row)):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Missing Permission",
                    "You can only manage tournaments inside the "
                    "rank range(s) you are staff of.",
                ),
                ephemeral=True,
            )
            return None

        return row

    async def tournament_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[int]]:
        guild = interaction.guild
        member = interaction.user

        if guild is None or not isinstance(member, discord.Member):
            return []

        is_admin = member.guild_permissions.administrator
        staff_of = member_staff_brackets(member)

        choices: list[app_commands.Choice[int]] = []

        for row in db.search_tournaments(guild.id, current):
            if not db.can_manage(
                is_admin=is_admin,
                staff_of=staff_of,
                needed=tournament_brackets(row),
            ):
                continue

            choices.append(
                app_commands.Choice(
                    name=f"#{row['id']} {row['name']}"[:100],
                    value=row["id"],
                )
            )

            if len(choices) >= 25:
                break

        return choices

    # --------------------------------------------------
    # SETUP (administrators)
    # --------------------------------------------------

    @tournament.command(
        name="setup",
        description="Configure a rank bracket's channels and roles.",
    )
    @app_commands.describe(
        bracket="The rank bracket to configure.",
        posts_channel="Channel where its tournaments are announced.",
        staff_role="Staff of this bracket (not used for the Scene).",
        ping_role="Role members can opt in to for pings.",
        lft_channel="Looking-for-team channel (used by a later update).",
        hub_channel=(
            "#tournament-hub: where the active-tournaments board "
            "is kept up to date."
        ),
    )
    @app_commands.choices(bracket=BRACKET_CHOICES)
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_bracket(
        self,
        interaction: discord.Interaction,
        bracket: app_commands.Choice[str],
        posts_channel: discord.TextChannel,
        staff_role: discord.Role | None = None,
        ping_role: discord.Role | None = None,
        lft_channel: discord.TextChannel | None = None,
        hub_channel: discord.TextChannel | None = None,
    ) -> None:
        guild = interaction.guild

        if guild is None:
            await server_only(interaction)
            return

        # Acknowledge at once: anything slow on the bot (a refit of the
        # ratings, say) must not eat the 3 seconds Discord allows.
        await interaction.response.defer(ephemeral=True)

        key = bracket.value

        if key == db.SCENE and staff_role is not None:
            await interaction.followup.send(
                embed=EmbedFactory.error(
                    "No Staff Role Needed",
                    "Open tournaments in the Tournament Scene are "
                    "managed by administrators only.",
                ),
                ephemeral=True,
            )
            return

        for role in (staff_role, ping_role):
            if role is not None and role.is_default():
                await interaction.followup.send(
                    embed=EmbedFactory.error(
                        "Invalid Role",
                        "The `@everyone` role cannot be used here.",
                    ),
                    ephemeral=True,
                )
                return

        if ping_role is not None and (
            ping_role.managed or ping_role >= guild.me.top_role
        ):
            await interaction.followup.send(
                embed=EmbedFactory.error(
                    "Role Too High",
                    (
                        f"I cannot give out {ping_role.mention}. "
                        "Move my bot role above it first."
                    ),
                ),
                ephemeral=True,
            )
            return

        for channel in (posts_channel, hub_channel):
            if channel is None:
                continue

            missing = missing_post_permissions(channel, guild)

            if missing:
                await interaction.followup.send(
                    embed=EmbedFactory.error(
                        "Missing Channel Permission",
                        f"In {channel.mention} I am missing "
                        f"**{missing}**.",
                    ),
                    ephemeral=True,
                )
                return

        db.save_bracket(
            guild.id,
            key,
            staff_role_id=staff_role.id if staff_role else None,
            posts_channel_id=posts_channel.id,
            lft_channel_id=lft_channel.id if lft_channel else None,
            ping_role_id=ping_role.id if ping_role else None,
            hub_channel_id=hub_channel.id if hub_channel else None,
        )

        await interaction.followup.send(
            embed=EmbedFactory.success(
                f"{db.bracket_label(key)} Configured",
                self.describe_bracket(
                    guild,
                    db.get_brackets(guild.id)[key],
                ),
            ),
            ephemeral=True,
        )

        # Answer first (Discord wants a reply within 3 seconds),
        # then post or move the hub board.
        if hub_channel is not None:
            await self.refresh_hubs(guild, [key])

    @tournament.command(
        name="config",
        description="Show how every rank bracket is configured.",
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def show_config(
        self,
        interaction: discord.Interaction,
    ) -> None:
        guild = interaction.guild

        if guild is None:
            await server_only(interaction)
            return

        config = db.get_brackets(guild.id)

        embed = EmbedFactory.info("Tournament Setup")

        for key, label in db.BRACKET_LABELS.items():
            settings = config.get(key)

            embed.add_field(
                name=label,
                value=(
                    self.describe_bracket(guild, settings)
                    if settings
                    else "Not configured yet."
                ),
                inline=False,
            )

        await interaction.response.send_message(
            embed=embed,
            ephemeral=True,
        )

    def describe_bracket(
        self,
        guild: discord.Guild,
        settings: sqlite3.Row,
    ) -> str:
        def mention_channel(channel_id: int | None) -> str:
            return f"<#{channel_id}>" if channel_id else "not set"

        def mention_role(role_id: int | None) -> str:
            return f"<@&{role_id}>" if role_id else "not set"

        lines = [
            f"**Posts channel:** "
            f"{mention_channel(settings['posts_channel_id'])}",
            f"**Ping role:** {mention_role(settings['ping_role_id'])}",
            f"**LFT channel:** "
            f"{mention_channel(settings['lft_channel_id'])}",
            f"**Hub channel:** "
            f"{mention_channel(settings['hub_channel_id'])}",
        ]

        if settings["bracket"] != db.SCENE:
            lines.insert(
                0,
                f"**Staff role:** "
                f"{mention_role(settings['staff_role_id'])}",
            )

        return "\n".join(lines)

    # --------------------------------------------------
    # CREATE (staff of the range, administrators)
    # --------------------------------------------------

    @tournament.command(
        name="create",
        description="Post a new tournament announcement.",
    )
    @app_commands.describe(
        beginner_friendly="Mark the tournament as beginner friendly.",
        start=(
            "Start date (optional): "
            "DD.MM.YYYY HH:MM, Romania time."
        ),
        status=(
            "Pick 'Already ongoing' for a tournament whose "
            "registration has already closed."
        ),
        team_size=(
            "Players in a team, if different from the format "
            "(a 4v4 tournament can have teams of 8)."
        ),
        prize_pool="What can be won.",
        bracket_size="Players or teams in the bracket, e.g. 32.",
    )
    @app_commands.choices(
        status=[
            app_commands.Choice(
                name="Registration open",
                value="registration",
            ),
            app_commands.Choice(
                name="Already ongoing (registration closed)",
                value="ongoing",
            ),
        ]
    )
    async def create(
        self,
        interaction: discord.Interaction,
        beginner_friendly: bool = False,
        start: str | None = None,
        status: str = "registration",
        team_size: int | None = None,
        prize_pool: str | None = None,
        bracket_size: int | None = None,
    ) -> None:
        member = interaction.user

        if interaction.guild is None or not isinstance(
            member, discord.Member
        ):
            await server_only(interaction)
            return

        if not (
            member.guild_permissions.administrator
            or member_staff_brackets(member)
        ):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Missing Permission",
                    "Only tournament staff and administrators can "
                    "create tournaments.",
                ),
                ephemeral=True,
            )
            return

        if team_size is not None:
            try:
                db.check_team_size(team_size)
            except db.TournamentInputError as error:
                await interaction.response.send_message(
                    embed=EmbedFactory.error("Invalid Team Size", str(error)),
                    ephemeral=True,
                )
                return

        if bracket_size is not None and not 2 <= bracket_size <= 256:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Invalid Bracket Size",
                    "`bracket_size` must be between 2 and 256.",
                ),
                ephemeral=True,
            )
            return

        start_date = None

        if start:
            try:
                start_date = db.parse_local_datetime(start)

            except db.TournamentInputError as error:
                await interaction.response.send_message(
                    embed=EmbedFactory.error(
                        "Invalid Start Date",
                        str(error),
                    ),
                    ephemeral=True,
                )
                return

            # A tournament that is already running has started.
            if (
                status == "registration"
                and start_date <= datetime.now(timezone.utc)
            ):
                await interaction.response.send_message(
                    embed=EmbedFactory.error(
                        "Invalid Start Date",
                        "The start date is in the past. If the "
                        "tournament is already running, use "
                        "`status: Already ongoing`.",
                    ),
                    ephemeral=True,
                )
                return

        await interaction.response.send_modal(
            CreateTournamentModal(
                self,
                beginner_friendly=beginner_friendly,
                start_date=start_date,
                status=status,
                team_size=team_size,
                prize_pool=prize_pool,
                bracket_size=bracket_size,
            )
        )

    # --------------------------------------------------
    # LINEUP
    # --------------------------------------------------

    @tournament.command(
        name="lineup",
        description="Add or edit a tournament's lineup.",
    )
    @app_commands.describe(
        tournament_id="Pick the tournament from the list.",
    )
    async def lineup(
        self,
        interaction: discord.Interaction,
        tournament_id: int,
    ) -> None:
        row = await self.load_manageable(interaction, tournament_id)

        if row is None:
            return

        if row["status"] == "cancelled":
            await interaction.response.send_message(
                embed=EmbedFactory.warning(
                    "Tournament Cancelled",
                    f"Tournament #{tournament_id} was cancelled, "
                    "so its lineup cannot be edited.",
                ),
                ephemeral=True,
            )
            return

        current = db.lineup_to_text(
            db.get_entries(tournament_id),
            row["team_size"],
        )

        if len(current) > db.LINEUP_EDITOR_LIMIT:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Lineup Too Large",
                    "This lineup is too long for the editor "
                    f"({db.LINEUP_EDITOR_LIMIT} characters).",
                ),
                ephemeral=True,
            )
            return

        await interaction.response.send_modal(
            LineupModal(self, row, current)
        )

    # --------------------------------------------------
    # EDIT
    # --------------------------------------------------

    @tournament.command(
        name="edit",
        description="Edit a tournament's details and update its posts.",
    )
    @app_commands.describe(
        tournament_id="Pick the tournament from the list.",
        team_size="New team size (players per team).",
        prize_pool="New prize pool (use - to clear).",
        bracket_size="Players or teams in the bracket, e.g. 32.",
    )
    async def edit_tournament(
        self,
        interaction: discord.Interaction,
        tournament_id: int,
        team_size: int | None = None,
        prize_pool: str | None = None,
        bracket_size: int | None = None,
    ) -> None:
        row = await self.load_manageable(interaction, tournament_id)

        if row is None:
            return

        if row["status"] == "cancelled":
            await interaction.response.send_message(
                embed=EmbedFactory.warning(
                    "Tournament Cancelled",
                    f"Tournament #{tournament_id} was cancelled.",
                ),
                ephemeral=True,
            )
            return

        await interaction.response.send_modal(
            EditTournamentModal(
                self,
                row,
                team_size=team_size,
                prize_pool=prize_pool,
                bracket_size=bracket_size,
            )
        )

    # --------------------------------------------------
    # CANCEL
    # --------------------------------------------------

    @tournament.command(
        name="cancel",
        description="Cancel a tournament and mark its posts as cancelled.",
    )
    @app_commands.describe(
        tournament_id="Pick the tournament from the list.",
    )
    async def cancel(
        self,
        interaction: discord.Interaction,
        tournament_id: int,
    ) -> None:
        row = await self.load_manageable(interaction, tournament_id)

        if row is None:
            return

        if row["status"] == "cancelled":
            await interaction.response.send_message(
                embed=EmbedFactory.warning(
                    "Already Cancelled",
                    f"Tournament #{tournament_id} was already "
                    "cancelled.",
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)

        db.cancel_tournament(tournament_id)

        guild = interaction.guild
        updated, failed = await self.refresh_posts(
            guild,
            db.get_tournament(tournament_id, guild.id),
        )
        await self.refresh_hubs(guild, tournament_brackets(row))
        await self.after_status_change(row, "cancelled")

        note = f"Updated **{updated}** announcement post(s)."

        if failed:
            note += (
                f"\n⚠️ I could not update **{failed}** post(s) "
                "(deleted, or I lost access to the channel)."
            )

        await interaction.followup.send(
            embed=EmbedFactory.success(
                "Tournament Cancelled",
                f"**{row['name']}** (#{tournament_id}) has been "
                f"cancelled.\n{note}",
            ),
            ephemeral=True,
        )

    # --------------------------------------------------
    # STATUS
    # --------------------------------------------------

    @tournament.command(
        name="status",
        description="Mark a tournament as open, ongoing or finished.",
    )
    @app_commands.describe(
        tournament_id="Pick the tournament from the list.",
        status="The new status.",
    )
    @app_commands.choices(
        status=[
            app_commands.Choice(
                name="Registration open",
                value="registration",
            ),
            app_commands.Choice(name="Ongoing", value="ongoing"),
            app_commands.Choice(name="Finished", value="finished"),
        ]
    )
    async def change_status(
        self,
        interaction: discord.Interaction,
        tournament_id: int,
        status: str,
    ) -> None:
        row = await self.load_manageable(interaction, tournament_id)

        if row is None:
            return

        if row["status"] == "cancelled":
            await interaction.response.send_message(
                embed=EmbedFactory.warning(
                    "Tournament Cancelled",
                    f"Tournament #{tournament_id} was cancelled, "
                    "so its status cannot change.",
                ),
                ephemeral=True,
            )
            return

        if row["status"] == status:
            await interaction.response.send_message(
                embed=EmbedFactory.warning(
                    "Nothing To Change",
                    f"Tournament #{tournament_id} already has this "
                    "status.",
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)

        db.set_status(tournament_id, status)

        guild = interaction.guild
        updated, failed = await self.refresh_posts(
            guild,
            db.get_tournament(tournament_id, guild.id),
        )
        await self.refresh_hubs(guild, tournament_brackets(row))
        await self.after_status_change(row, status)

        note = f"Updated **{updated}** announcement post(s)."

        if failed:
            note += (
                f"\n⚠️ I could not update **{failed}** post(s) "
                "(deleted, or I lost access to the channel)."
            )

        await interaction.followup.send(
            embed=EmbedFactory.success(
                "Status Changed",
                f"**{row['name']}** (#{tournament_id}) is now "
                f"**{status}**.\n{note}",
            ),
            ephemeral=True,
        )

    @cancel.autocomplete("tournament_id")
    @lineup.autocomplete("tournament_id")
    @edit_tournament.autocomplete("tournament_id")
    @change_status.autocomplete("tournament_id")
    async def tournament_id_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[int]]:
        return await self.tournament_autocomplete(
            interaction,
            current,
        )

    # --------------------------------------------------
    # NOTIFY / FOLLOWING / REFRESH
    # --------------------------------------------------

    @tournament.command(
        name="notify",
        description="DM everyone following a tournament (stream, results, news).",
    )
    @app_commands.describe(
        tournament_id="Pick the tournament from the list.",
        kind="What kind of update this is.",
        message="What you want to tell the followers.",
        link="Optional link (stream, match, sheet...).",
    )
    @app_commands.choices(
        kind=[
            app_commands.Choice(name="Stream", value="stream"),
            app_commands.Choice(
                name="Qualifier results",
                value="qualifier",
            ),
            app_commands.Choice(name="Match result", value="match"),
            app_commands.Choice(name="News", value="news"),
        ]
    )
    async def notify(
        self,
        interaction: discord.Interaction,
        tournament_id: int,
        kind: str,
        message: app_commands.Range[str, 1, 1500],
        link: str | None = None,
    ) -> None:
        row = await self.load_manageable(interaction, tournament_id)

        if row is None:
            return

        if row["status"] not in db.ACTIVE_STATUSES:
            await interaction.response.send_message(
                embed=EmbedFactory.warning(
                    "Tournament Not Active",
                    "Updates can only be sent for tournaments in "
                    "registration or ongoing.",
                ),
                ephemeral=True,
            )
            return

        link = (link or "").strip() or None

        if link and (
            len(link) > 300
            or not link.startswith(("http://", "https://"))
        ):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Invalid Link",
                    "The link must start with `http://` or "
                    "`https://` (max 300 characters).",
                ),
                ephemeral=True,
            )
            return

        followers = len(db.get_followers(tournament_id))

        social.notify_followers(
            self.bot,
            tournament_id,
            social.staff_update_embed(row, kind, message, link),
        )

        await interaction.response.send_message(
            embed=EmbedFactory.success(
                "Update Sent",
                f"Sending to **{followers}** follower(s) of "
                f"**{row['name']}**. DMs go out slowly in the "
                "background, so it can take a little while."
                if followers
                else f"Nobody follows **{row['name']}** yet, so "
                "nothing was sent.",
            ),
            ephemeral=True,
        )

    @tournament.command(
        name="following",
        description="List the tournaments you follow.",
    )
    async def following(
        self,
        interaction: discord.Interaction,
    ) -> None:
        guild = interaction.guild

        if guild is None:
            await server_only(interaction)
            return

        rows = db.followed_tournaments(guild.id, interaction.user.id)

        if not rows:
            await interaction.response.send_message(
                embed=EmbedFactory.info(
                    "Following",
                    "You do not follow any active tournament. "
                    "Press **🔔 Follow** on a tournament post to "
                    "get DMs about it.",
                ),
                ephemeral=True,
            )
            return

        lines = []

        for row in rows:
            when = (
                f" • closes "
                f"{discord_timestamp(row['registration_deadline'], 'R')}"
                if row["status"] == "registration"
                else " • ongoing"
            )
            lines.append(f"**{row['name']}** (#{row['id']}){when}")

        await send_pages(
            interaction,
            line_pages(
                lines,
                lambda text, page, pages: EmbedFactory.info(
                    "Tournaments You Follow", text
                ),
                per_page=15,
            ),
            ephemeral=True,
        )

    @tournament.command(
        name="refresh",
        description="Re-render a tournament's posts (adds missing buttons).",
    )
    @app_commands.describe(
        tournament_id="Pick the tournament from the list.",
    )
    async def refresh(
        self,
        interaction: discord.Interaction,
        tournament_id: int,
    ) -> None:
        row = await self.load_manageable(interaction, tournament_id)

        if row is None:
            return

        await interaction.response.defer(ephemeral=True)

        updated, failed = await self.refresh_posts(
            interaction.guild,
            row,
        )
        await self.refresh_hubs(
            interaction.guild,
            tournament_brackets(row),
        )

        note = f"Updated **{updated}** post(s)."

        if failed:
            note += f"\n⚠️ Could not update **{failed}** post(s)."

        await interaction.followup.send(
            embed=EmbedFactory.success(
                "Refreshed",
                f"**{row['name']}** (#{tournament_id}) was "
                f"re-rendered with the latest buttons.\n{note}",
            ),
            ephemeral=True,
        )

    @tournament.command(
        name="feed",
        description="Channel where matches are announced and followed live (admins).",
    )
    @app_commands.describe(
        channel="Channel for match announcements and live results.",
        off="Switch the match feed off.",
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def feed(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None,
        off: bool = False,
    ) -> None:
        guild = interaction.guild

        if guild is None:
            await server_only(interaction)
            return

        current = tlive.get_feed_channel(guild.id)

        if off:
            tlive.clear_feed_channel(guild.id)
            await interaction.response.send_message(
                embed=EmbedFactory.success(
                    "Match Feed Off",
                    "Matches are no longer announced. Schedules and "
                    "results are still collected for the hub.",
                ),
                ephemeral=True,
            )
            return

        if channel is None:
            text = (
                f"Posting to <#{current}>."
                if current
                else "Not active. Pick a `channel` to switch it on."
            )
            await interaction.response.send_message(
                embed=EmbedFactory.info("Match Feed", text),
                ephemeral=True,
            )
            return

        permissions = channel.permissions_for(guild.me)

        if not (permissions.send_messages and permissions.embed_links):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "No Access",
                    f"I need to send messages and embeds in {channel.mention}.",
                ),
                ephemeral=True,
            )
            return

        tlive.set_feed_channel(guild.id, channel.id)

        await interaction.response.send_message(
            embed=EmbedFactory.success(
                "Match Feed On",
                f"Romanian matches of running tournaments are announced "
                f"in {channel.mention} shortly before they start (with "
                "the stream when the sheet names it) and the message is "
                "updated after every map until the result. Tournaments "
                "need their sheet link and `GOOGLE_API_KEY` for this.",
            ),
            ephemeral=True,
        )

    @notify.autocomplete("tournament_id")
    @refresh.autocomplete("tournament_id")
    async def notify_tournament_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[int]]:
        return await self.tournament_autocomplete(
            interaction,
            current,
        )

    # --------------------------------------------------
    # IMPORT / HISTORY
    # --------------------------------------------------

    @tournament.command(
        name="import",
        description="Import a past tournament from its Google Sheet (admins).",
    )
    @app_commands.describe(
        sheet_url="Public Google Sheet of the tournament (mp links inside).",
        name="Tournament name, e.g. 6 Digit World Cup 2025.",
        bracket="Bracket type (leave empty to guess it from the sheet).",
        group_stage="The tournament had a group stage after qualifiers.",
        swiss_stage="The tournament had a Swiss stage (also detected from the sheet).",
    )
    @app_commands.choices(
        bracket=[
            app_commands.Choice(name=label, value=key)
            for key, (label, _) in importer.BRACKET_TYPES.items()
        ]
    )
    async def import_sheet(
        self,
        interaction: discord.Interaction,
        sheet_url: str,
        name: app_commands.Range[str, 3, 100],
        bracket: str | None = None,
        group_stage: bool = False,
        swiss_stage: bool = False,
    ) -> None:
        member = interaction.user
        guild = interaction.guild

        if guild is None or not isinstance(member, discord.Member):
            await server_only(interaction)
            return

        if not member.guild_permissions.administrator:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "No Permission",
                    "Only administrators can import tournaments.",
                ),
                ephemeral=True,
            )
            return

        await self.import_and_report(
            interaction,
            guild,
            member,
            sheet_url,
            name,
            bracket,
            group_stage,
            swiss_stage,
        )

    async def import_and_report(
        self,
        interaction: discord.Interaction,
        guild: discord.Guild,
        member: discord.Member,
        sheet_url: str,
        name: str,
        bracket: str | None = None,
        group_stage: bool = False,
        swiss_stage: bool = False,
    ) -> bool:
        """
        Run an import for an administrator and tell them how it went.
        True when it finished without an error.
        """

        api_key = os.getenv("GOOGLE_API_KEY")

        if not api_key:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Google API Key Missing",
                    "Add `GOOGLE_API_KEY=...` to the bot's `.env` "
                    "(a Google Cloud API key with the Google Sheets "
                    "API enabled) and restart the bot.",
                ),
                ephemeral=True,
            )
            return False

        if self.import_lock.locked():
            await interaction.response.send_message(
                embed=EmbedFactory.warning(
                    "Import Running",
                    "Another import is still running. Wait for it "
                    "to finish first.",
                ),
                ephemeral=True,
            )
            return False

        await interaction.response.defer(ephemeral=True)

        ok = False

        async with self.import_lock:
            try:
                embed = await self.run_import(
                    interaction,
                    guild,
                    sheet_url,
                    name,
                    api_key,
                    bracket,
                    group_stage,
                    swiss_stage,
                )
                ok = True
            except importer.SheetImportError as error:
                embed = EmbedFactory.error("Import Failed", str(error))
            except Exception as error:
                print(
                    "[TOURNAMENTS] Import error: "
                    f"{type(error).__name__}: {error}"
                )
                embed = EmbedFactory.error(
                    "Import Failed",
                    "Something went wrong during the import. "
                    "Nothing was saved for the matches that were "
                    "not finished; you can run it again safely.",
                )

        try:
            await interaction.followup.send(embed=embed, ephemeral=True)
        except discord.HTTPException:
            # The interaction token lasts 15 minutes; a long import
            # can outlive it.
            if interaction.channel is not None:
                await interaction.channel.send(
                    content=member.mention,
                    embed=embed,
                    allowed_mentions=discord.AllowedMentions(
                        users=[member]
                    ),
                )

        return ok

    async def run_import(
        self,
        interaction: discord.Interaction,
        guild: discord.Guild,
        sheet_url: str,
        name: str,
        api_key: str,
        bracket: str | None = None,
        group_stage: bool = False,
        swiss_stage: bool = False,
    ) -> discord.Embed:
        sheet_id = importer.parse_sheet_id(sheet_url)
        known_names, id_names = importer.known_player_names()
        title, scan = await sheet.read_sheet(
            sheet_id,
            api_key,
            known_names,
            id_names,
            resolve_romanian_names,
            sheet.resolve_beatmapsets,
        )
        links = scan.links

        if not links:
            raise importer.SheetImportError(
                "I found no osu! match links in that sheet."
            )

        if len(links) > importer.MAX_MATCHES:
            raise importer.SheetImportError(
                f"That sheet has {len(links)} match links; the limit "
                f"for one import is {importer.MAX_MATCHES}."
            )

        known = importer.known_player_ids()
        summaries = []
        skipped = 0
        failed: list[int] = []

        listed_only = 0

        for index, link in enumerate(links, start=1):
            tab, stage, match_id = link.tab, link.stage, link.match_id
            if index % 20 == 0:
                try:
                    await interaction.edit_original_response(
                        embed=EmbedFactory.info(
                            "Importing…",
                            f"Match {index}/{len(links)} of "
                            f"**{name}**.",
                        )
                    )
                except discord.HTTPException:
                    pass

            data = await importer.fetch_match(
                match_id,
                OsuAPI.api_get,
            )

            if data is None:
                failed.append(match_id)
                await asyncio.sleep(0.4)
                continue

            summary = importer.summarize_match(
                data,
                stage=stage,
                qualifier=(
                    importer.is_qualifier_tab(tab)
                    or stage == importer.QUALIFIERS
                ),
                known_ids=known,
                listed=scan.listed_for(link, known_names, id_names),
                keep_all=True,
            )

            if summary is None:
                skipped += 1
            else:
                sheet.apply_sheet_result(summary, link)
                summary.mp_id = match_id
                summaries.append(summary)
                listed_only += sum(
                    1 for player in summary.players if not player.played
                )

            await asyncio.sleep(0.4)

        if not summaries:
            return EmbedFactory.warning(
                "Nothing To Import",
                f"Read **{len(links)}** match links from "
                f"*{title}*, but none had finished osu!standard maps"
                + (
                    f" ({len(failed)} could not be fetched)."
                    if failed
                    else "."
                ),
            )

        # Tournaments with divisions (D1 / D2 / D3, Division 1 / 2) become
        # one tournament per division: each has its own bracket, field,
        # winner and placements.
        groups: dict[str | None, list] = {}

        for summary in summaries:
            groups.setdefault(summary.division, []).append(summary)

        divided = any(division is not None for division in groups)
        replaced: list[int] = []

        # Tournaments that already hold these matches (an earlier
        # import, or one created from o!TR).
        overlap = [
            row
            for row in otr.tournaments_with_matches(
                guild.id,
                [summary.mp_id for summary in summaries],
            )
            if row["imported"]
        ]

        if divided:
            stale = {row["id"] for row in overlap if row["series"] is None}
            old = importer.find_imported(guild.id, name)

            if old is not None and old["series"] is None:
                stale.add(old["id"])

            # Earlier imports that merged the divisions into one
            # tournament are replaced by one tournament per division.
            for stale_id in sorted(stale):
                db.delete_tournament(stale_id)
                replaced.append(stale_id)

        results = []

        for division in sorted(groups, key=lambda item: item or ""):
            full_name = (
                f"{name} — {division}"
                if divided and division
                else name
            )
            existing = importer.find_imported(guild.id, full_name)

            if existing is None and not divided and overlap:
                # The matches are already stored under another name
                # (created from o!TR): fill that tournament in.
                existing = db.get_tournament(overlap[0]["id"], guild.id)

                if existing is not None:
                    importer.adopt_tournament(
                        existing["id"],
                        full_name,
                        sheet_url,
                    )

            tournament_id = (
                existing["id"]
                if existing
                else importer.create_imported(
                    guild.id,
                    full_name,
                    sheet_url,
                    interaction.user.id,
                    series=name if divided else None,
                    division=division,
                )
            )

            stage_counts: dict[str, int] = {}

            for link in links:
                if divided and link.division != division:
                    continue

                stage_counts[link.stage] = (
                    stage_counts.get(link.stage, 0) + 1
                )

            stats = importer.store_matches(
                tournament_id,
                groups[division],
                stage_counts,
                # 'Total Teams' on the team list, when the sheet says so
                # (a Swiss stage has more teams than the bracket).
                None if divided else scan.total_teams,
                scan.roster_for(division) if divided else scan.roster,
                bracket,
                group_stage,
                swiss_stage,
            )

            pool_size = 0

            if scan.pools:
                pool_size = pools.store_pool(
                    tournament_id,
                    pools.pool_for_division(scan.pools, division),
                )

            stats["pool"] = pool_size

            with db.connect() as connection:
                winner, runner_up = wiki_data.final_result(
                    connection,
                    tournament_id,
                )

            results.append(
                (full_name, tournament_id, existing, stats,
                 stage_counts, winner, runner_up)
            )

        lines = []

        if replaced:
            lines.append(
                "♻️ Replaced "
                + ", ".join(f"#{item}" for item in replaced)
                + f" (an earlier import of **{name}** that mixed the "
                "divisions together) with one tournament per division."
            )
            lines.append("")

        for full_name, tournament_id, existing, stats, _, winner, runner_up in results:
            lines.append(
                f"**{full_name}** — #{tournament_id} "
                f"({'updated' if existing else 'new'}): "
                f"{stats['matches']} matches "
                f"({stats['romanian_matches']} with Romanian players), "
                f"{stats['players']} Romanian player(s)"
                + (f", field of {stats['teams']}" if stats["teams"] else "")
                + (
                    f", 🥇 {winner}"
                    + (f" over {runner_up}" if runner_up else "")
                    if winner
                    else ", no winner found"
                )
            )

        total_games = sum(item[3]["games"] for item in results)
        total_matches = sum(item[3]["matches"] for item in results)
        listed_total = listed_only

        lines += [
            "",
            f"• Match links in the sheet: **{len(links)}**",
            f"• Matches saved: **{total_matches}** · maps stored: "
            f"**{total_games}**",
            f"• Skipped (no finished maps / not osu!standard): "
            f"**{skipped}**",
            f"• Players found in the team list: **{len(scan.roster)}**",
            f"• Listed for a match without playing: **{listed_total}**",
            (
                "• Mappool: "
                + ", ".join(
                    f"**{item[3]['pool']}** maps for {item[0]}"
                    for item in results
                    if item[3].get("pool")
                )
                + " (scores on other maps of a match, like warmups, "
                "are not counted)"
                if any(item[3].get("pool") for item in results)
                else "• Mappool: no Mappool tab with beatmap links found, "
                "so warmups cannot be told apart."
            ),
        ]

        if failed:
            shown = ", ".join(str(item) for item in failed[:10])
            more = f" and {len(failed) - 10} more" if len(failed) > 10 else ""
            lines.append(
                f"• ⚠️ Could not fetch **{len(failed)}**: "
                f"{shown}{more}. Run the import again to retry."
            )

        if any(item[3]["teams_estimated"] for item in results):
            lines.append(
                "• Field sizes were guessed from the stage names; pick "
                "a `bracket` type if one is wrong."
            )

        unknown: dict[str, int] = {}

        for item in results:
            for stage, count in item[4].items():
                if importer.normalize_stage(stage) is None:
                    unknown[stage] = unknown.get(stage, 0) + count

        if unknown:
            shown = ", ".join(
                f"{stage} ({count})" for stage, count in unknown.items()
            )
            lines.append(
                "• ⚠️ No stage names found in: "
                f"{shown}. Those matches show the tab name as their "
                "stage."
            )

        lines.append("")
        lines.append(
            "Check it with `/tournament history` or `/tournament-wiki`."
        )

        return EmbedFactory.success("Tournament Imported", "\n".join(lines))

    # --------------------------------------------------
    # o!TR (administrators)
    # --------------------------------------------------

    async def otr_guard(
        self,
        interaction: discord.Interaction,
    ) -> str | None:
        """The o!TR API key, or None after telling the user why not."""

        member = interaction.user

        if interaction.guild is None or not isinstance(
            member, discord.Member
        ):
            await server_only(interaction)
            return None

        if not member.guild_permissions.administrator:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "No Permission",
                    "Only administrators can use o!TR imports.",
                ),
                ephemeral=True,
            )
            return None

        key = os.getenv("OTR_API_KEY")

        if not key:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "o!TR Key Missing",
                    "Add `OTR_API_KEY=...` (an o!TR API key) to the "
                    "bot's `.env` and restart the bot.",
                ),
                ephemeral=True,
            )
            return None

        if self.import_lock.locked():
            await interaction.response.send_message(
                embed=EmbedFactory.warning(
                    "Import Running",
                    "Another import is still running. Wait for it "
                    "to finish first.",
                ),
                ephemeral=True,
            )
            return None

        return key

    async def otr_deliver(
        self,
        interaction: discord.Interaction,
        embed: discord.Embed,
        file: discord.File | None = None,
    ) -> None:
        kwargs = {"embed": embed, "ephemeral": True}

        if file is not None:
            kwargs["file"] = file

        try:
            await interaction.followup.send(**kwargs)
        except discord.HTTPException:
            # The interaction token lasts 15 minutes.
            if interaction.channel is not None:
                kwargs.pop("ephemeral")
                await interaction.channel.send(
                    content=interaction.user.mention, **kwargs
                )

    @tournament.command(
        name="otr-preview",
        description="See which tournaments o!TR has for Romanian players (admins).",
    )
    async def otr_preview(
        self,
        interaction: discord.Interaction,
    ) -> None:
        key = await self.otr_guard(interaction)

        if key is None:
            return

        await interaction.response.defer(ephemeral=True)

        async with self.import_lock:
            try:
                embed, file = await self.run_otr_preview(
                    interaction,
                    otr.OtrClient(key),
                )
            except otr.OtrError as error:
                embed, file = EmbedFactory.error("o!TR Error", str(error)), None
            except Exception as error:
                print(
                    "[TOURNAMENTS] o!TR preview error: "
                    f"{type(error).__name__}: {error}"
                )
                embed, file = EmbedFactory.error(
                    "o!TR Preview Failed",
                    "Something went wrong. Nothing was imported; you "
                    "can run it again.",
                ), None

        await self.otr_deliver(interaction, embed, file)

    async def run_otr_preview(
        self,
        interaction: discord.Interaction,
        client: otr.OtrClient,
    ) -> tuple[discord.Embed, discord.File | None]:
        player_ids = otr.romanian_player_ids()

        if not player_ids:
            return EmbedFactory.warning(
                "No Players",
                "I know no Romanian players yet (link accounts or add "
                "players first).",
            ), None

        async def progress(done: int, total: int) -> None:
            try:
                await interaction.edit_original_response(
                    embed=EmbedFactory.info(
                        "Asking o!TR…",
                        f"Player {done}/{total}.",
                    )
                )
            except discord.HTTPException:
                pass

        found, with_history = await otr.discover(
            client,
            player_ids,
            progress,
        )
        otr.save_catalog(found)

        rows = otr.catalog()
        everything = otr.catalog(verified_only=False)

        by_status: dict[str, int] = {}

        for item in found.values():
            label = otr.STATUS_NAMES.get(item.verification, "?")
            by_status[label] = by_status.get(label, 0) + 1

        verified = [row for row in rows]
        new = [row for row in verified if row["tournament_id"] is None]
        dates = sorted(
            row["start_time"][:10]
            for row in verified
            if row["start_time"]
        )

        lines = [
            f"• Players asked: **{len(player_ids)}** "
            f"(**{with_history}** are in o!TR)",
            f"• Tournaments found: **{len(found)}** — "
            + ", ".join(
                f"{count} {label}" for label, count in by_status.items()
            ),
            f"• Verified, not imported yet: **{len(new)}** "
            f"of {len(verified)}",
        ]

        if dates:
            lines.append(f"• Dates: {dates[0]} → {dates[-1]}")

        top = sorted(
            verified,
            key=lambda row: row["ro_players"],
            reverse=True,
        )[:8]

        if top:
            lines.append("")
            lines.append("**Most Romanian players:**")
            lines.extend(
                f"• {row['name']} — {row['ro_players']} player(s)"
                for row in top
            )

        lines += [
            "",
            "Nothing was imported. Run `/tournament otr-sync` to "
            "import the verified ones (it is safe to run again; it "
            "continues where it stopped). The attached list has every "
            "tournament found.",
        ]

        text = "\n".join(
            f"{(row['start_time'] or '??')[:10]} | {row['name']}"
            + (f" ({row['abbreviation']})" if row["abbreviation"] else "")
            + f" | {'#' + format(row['rank_min'], ',') + '+' if row['rank_min'] else 'open'}"
            + f" | {row['ro_players']} RO | "
            + otr.STATUS_NAMES.get(row["verification"], "?")
            + (" | imported" if row["tournament_id"] else "")
            for row in everything
        )

        return (
            EmbedFactory.success("o!TR Preview", "\n".join(lines)),
            discord.File(
                io.BytesIO((text + "\n").encode("utf-8")),
                filename="otr-tournaments.txt",
            ),
        )

    @tournament.command(
        name="otr-sync",
        description="Import tournaments found by o!TR (admins).",
    )
    @app_commands.describe(
        limit="How many tournaments to import in this run.",
        include_unverified="Also import tournaments o!TR has not verified.",
    )
    async def otr_sync(
        self,
        interaction: discord.Interaction,
        limit: app_commands.Range[int, 1, 200] = 20,
        include_unverified: bool = False,
    ) -> None:
        key = await self.otr_guard(interaction)

        if key is None:
            return

        await interaction.response.defer(ephemeral=True)

        async with self.import_lock:
            try:
                embed = await self.run_otr_sync(
                    interaction,
                    otr.OtrClient(key),
                    limit,
                    include_unverified,
                )
            except otr.OtrError as error:
                embed = EmbedFactory.error("o!TR Error", str(error))
            except Exception as error:
                print(
                    "[TOURNAMENTS] o!TR sync error: "
                    f"{type(error).__name__}: {error}"
                )
                embed = EmbedFactory.error(
                    "o!TR Sync Failed",
                    "Something went wrong. Tournaments finished before "
                    "the error are saved; run it again to continue.",
                )

        await self.otr_deliver(interaction, embed)

    async def run_otr_sync(
        self,
        interaction: discord.Interaction,
        client: otr.OtrClient,
        limit: int,
        include_unverified: bool,
    ) -> discord.Embed:
        guild = interaction.guild
        rows = otr.catalog(
            only_new=True,
            verified_only=not include_unverified,
            limit=limit,
        )

        if not rows:
            return EmbedFactory.info(
                "Nothing To Sync",
                "No new tournaments in the o!TR list. Run "
                "`/tournament otr-preview` to look again.",
            )

        added: list[str] = []
        linked = empty = 0
        empty_notes: list[str] = []
        failed: list[str] = []
        matches = maps = 0
        field_note = ""

        for index, row in enumerate(rows, start=1):
            try:
                await interaction.edit_original_response(
                    embed=EmbedFactory.info(
                        "Importing from o!TR…",
                        f"{index}/{len(rows)}: **{row['name']}**",
                    )
                )
            except discord.HTTPException:
                pass

            detail = await client.tournament(row["otr_id"])

            if detail is None:
                failed.append(row["name"])
                continue

            await client.fill_matches(detail)

            if not field_note:
                field_note = otr.game_fields(detail)

            romanian = {
                int(value)
                for value in (row["players"] or "").split(",")
                if value
            }
            outcome, tournament_id, stats = otr.sync_one(
                guild.id,
                interaction.user.id,
                row,
                detail,
                romanian,
            )

            if outcome == "new":
                added.append(f"#{tournament_id} {row['name']}")
                matches += stats["matches"]
                maps += stats["games"]
            elif outcome == "linked":
                linked += 1
            else:
                empty += 1

                if len(empty_notes) < 6:
                    empty_notes.append(
                        f"{row['name']} ({otr.describe(detail)})"
                    )

        remaining = len(
            otr.catalog(
                only_new=True,
                verified_only=not include_unverified,
            )
        )

        lines = [
            f"• Imported: **{len(added)}** tournaments "
            f"({matches} matches, {maps} maps)",
            f"• Already stored (e.g. from a sheet), now linked: "
            f"**{linked}**",
            f"• No usable matches: **{empty}**",
        ]

        if empty_notes:
            lines.append("  e.g. " + "; ".join(empty_notes))

        if failed:
            lines.append(
                f"• ⚠️ Could not fetch **{len(failed)}**: "
                + ", ".join(failed[:8])
            )

        if field_note:
            lines.append(f"• o!TR map {field_note}"[:900])

        if added:
            lines.append("")
            lines.extend(f"• {name}" for name in added[:12])

            if len(added) > 12:
                lines.append(f"… and {len(added) - 12} more")

        lines += [
            "",
            f"**{remaining}** more waiting."
            + (" Run `/tournament otr-sync` again." if remaining else ""),
            "Stages, placements and winners come from a sheet: use "
            "`/tournament import` with the same tournament name.",
        ]

        return EmbedFactory.success("o!TR Sync", "\n".join(lines))

    @tournament.command(
        name="history",
        description="Show the tournaments a player has played in.",
    )
    @app_commands.describe(
        player="osu! username (leave empty for yourself).",
    )
    async def history(
        self,
        interaction: discord.Interaction,
        player: str | None = None,
    ) -> None:
        if player:
            found = importer.find_player(player)

            if found is None:
                await interaction.response.send_message(
                    embed=EmbedFactory.info(
                        "No History",
                        f"I have no tournament history for "
                        f"**{player}** yet.",
                    ),
                    ephemeral=True,
                )
                return

            osu_id, username = found["osu_id"], found["osu_username"]

        else:
            account = db.get_linked_account(interaction.user.id)

            if account is None:
                await interaction.response.send_message(
                    embed=EmbedFactory.error(
                        "Not Linked",
                        "Link your osu! account with `/link`, or give "
                        "an osu! username.",
                    ),
                    ephemeral=True,
                )
                return

            osu_id, username = account["osu_id"], account["osu_username"]

        items = importer.player_history(osu_id)

        if not items:
            await interaction.response.send_message(
                embed=EmbedFactory.info(
                    "No History",
                    f"I have no tournament history for "
                    f"**{username}** yet.",
                ),
                ephemeral=True,
            )
            return

        footer = (
            f"{len(items)} tournament(s) • "
            "from imported and hosted tournaments"
        )

        def page_embed(text: str, page: int, pages: int) -> discord.Embed:
            embed = EmbedFactory.info(
                f"Tournament History — {username}", text
            )
            embed.set_footer(text=footer)

            return embed

        await send_pages(
            interaction,
            line_pages(
                [history_line(item) for item in items],
                page_embed,
                per_page=12,
            ),
        )

    @tournament.command(
        name="inspect",
        description="Show how the bot reads an osu! match (admins).",
    )
    @app_commands.describe(
        match="Match link or id, e.g. https://osu.ppy.sh/community/matches/123",
    )
    async def inspect_match(
        self,
        interaction: discord.Interaction,
        match: str,
    ) -> None:
        member = interaction.user

        if not isinstance(member, discord.Member) or (
            not member.guild_permissions.administrator
        ):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "No Permission",
                    "Only administrators can inspect matches.",
                ),
                ephemeral=True,
            )
            return

        ids = importer.extract_match_ids(match) or (
            [int(match.strip())] if match.strip().isdigit() else []
        )

        if not ids:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Invalid Match",
                    "Give an osu! match link or its number.",
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)

        data = await importer.fetch_match(ids[0], OsuAPI.api_get)

        if data is None:
            await interaction.followup.send(
                embed=EmbedFactory.error(
                    "Match Not Found",
                    "The osu! API returned nothing for that match "
                    "(wrong id, or it was deleted).",
                ),
                ephemeral=True,
            )
            return

        lines = importer.explain_match(
            data,
            importer.known_player_ids(),
        )

        text = "\n".join(lines)

        if len(text) > 4000:
            text = text[:3990].rsplit("\n", 1)[0] + "\n…"

        await interaction.followup.send(
            embed=EmbedFactory.info(f"Match {ids[0]}", text),
            ephemeral=True,
        )

    # --------------------------------------------------
    # SUGGESTED TOURNAMENTS
    # --------------------------------------------------

    @tournament.command(
        name="review-setup",
        description="Choose the queue channel for suggested tournaments.",
    )
    @app_commands.describe(
        channel="Queue channel: suggestions wait here until staff decide.",
        ping_role="Role to ping for each new suggestion (optional).",
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def review_setup(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        ping_role: discord.Role | None = None,
    ) -> None:
        guild = interaction.guild

        if guild is None:
            await server_only(interaction)
            return

        missing = missing_post_permissions(channel, guild)

        if missing:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Missing Channel Permission",
                    f"In {channel.mention} I am missing **{missing}**.",
                ),
                ephemeral=True,
            )
            return

        if ping_role is not None and ping_role.is_default():
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Invalid Role",
                    "The `@everyone` role cannot be used here.",
                ),
                ephemeral=True,
            )
            return

        submit.save_settings(
            guild.id,
            channel.id,
            ping_role.id if ping_role else None,
        )

        await interaction.response.send_message(
            embed=EmbedFactory.success(
                "Review Channel Set",
                f"Suggested tournaments will be posted in "
                f"{channel.mention}"
                + (f" and ping {ping_role.mention}." if ping_role else "."),
            ),
            ephemeral=True,
        )

    @tournament.command(
        name="submit",
        description="Suggest a tournament from its osu! forum post.",
    )
    @app_commands.describe(
        forum_link="Link to the tournament's osu! forum post.",
        sheet_link="Its Google Sheet (needed for a finished tournament).",
        status="Is it open for registration, running or finished?",
        deadline=(
            "Registration deadline, DD.MM.YYYY HH:MM Romania time "
            "(if the post does not make it clear)."
        ),
        name="Optional: the tournament's name (else read from the post).",
        rank_range="Optional: e.g. 1000-9999, 4 digit, 10000+ or any.",
        format="Optional: e.g. 1v1 double elimination, 2v2.",
        bracket_size="Optional: players/teams in the bracket, e.g. 32.",
        prize_pool="Optional: what can be won.",
        discord_link="Optional: the tournament's Discord server invite.",
        signup_link="Optional: where to sign up, if not the forum post.",
        team_size="Optional: players in a team (e.g. 8 for a 4v4 cup).",
    )
    @app_commands.choices(
        status=[
            app_commands.Choice(name=label, value=key)
            for key, label in STATUS_NAMES.items()
        ]
    )
    async def submit_tournament(
        self,
        interaction: discord.Interaction,
        forum_link: str,
        sheet_link: str | None = None,
        status: str = "registration",
        deadline: str | None = None,
        name: str | None = None,
        rank_range: str | None = None,
        format: str | None = None,
        bracket_size: int | None = None,
        prize_pool: str | None = None,
        discord_link: str | None = None,
        signup_link: str | None = None,
        team_size: int | None = None,
    ) -> None:
        guild, member = interaction.guild, interaction.user

        if guild is None or not isinstance(member, discord.Member):
            await server_only(interaction)
            return

        async def refuse(title: str, text: str) -> None:
            await interaction.followup.send(
                embed=EmbedFactory.error(title, text), ephemeral=True
            )

        await interaction.response.defer(ephemeral=True)

        settings = submit.get_settings(guild.id)
        channel = (
            guild.get_channel(settings["review_channel_id"])
            if settings and settings["review_channel_id"]
            else None
        )

        if not isinstance(channel, discord.TextChannel):
            await refuse(
                "Not Set Up",
                "Suggestions are not set up on this server yet. Ask an "
                "administrator to run `/tournament review-setup`.",
            )
            return

        if interaction.channel_id != channel.id:
            await refuse(
                "Wrong Channel",
                f"Send suggestions in {channel.mention}, where everyone "
                "can see the queue.",
            )
            return

        topic = submit.topic_id(forum_link)

        if topic is None:
            await refuse(
                "Not A Forum Post",
                "Give me the link of the tournament's post on the osu! "
                "forum, like `https://osu.ppy.sh/community/forums/"
                "topics/123456`.",
            )
            return

        known = submit.existing_tournament(guild.id, topic)

        if known:
            await refuse(
                "Already Added",
                f"**{known}** is already in the tournament list.",
            )
            return

        if submit.pending_topic(guild.id, topic):
            await refuse(
                "Already Suggested",
                "Someone already suggested this one; staff will look "
                "at it.",
            )
            return

        if (
            submit.pending_for(guild.id, member.id)
            >= submit.MAX_PENDING_PER_USER
        ):
            await refuse(
                "Too Many Suggestions",
                f"You already have {submit.MAX_PENDING_PER_USER} "
                "suggestions waiting. Wait for staff to decide them.",
            )
            return

        try:
            data = await OsuAPI.api_get(
                f"forums/topics/{topic}", params={"limit": 1}
            )
        except Exception:
            data = None

        info = submit.parse_topic(data, topic)

        if info is None:
            await refuse(
                "Could Not Read The Post",
                "I could not read that forum post. It may be private or "
                "deleted, or the osu! API is not answering. Try again "
                "in a moment.",
            )
            return

        try:
            sheet_found, discord_found, signup_found = submit.sort_links(
                info.links
            )

            if sheet_link:
                _, sheet_given, _ = db.classify_links(sheet_link)

                if sheet_given is None:
                    raise db.TournamentInputError(
                        "`sheet_link` must be a Google Sheets link."
                    )

                sheet_found = sheet_given

            rank_min = rank_max = None
            rank_source = (rank_range or "").strip()

            if rank_source:
                try:
                    rank_min, rank_max = db.parse_rank_range(rank_source)
                except db.TournamentInputError:
                    # "4 digit", "#1000 - #9999" and the like.
                    guessed = submit.rank_text(rank_source)

                    if guessed is None:
                        raise

                    rank_min, rank_max = db.parse_rank_range(guessed)
            elif info.rank_text:
                rank_min, rank_max = db.parse_rank_range(info.rank_text)

            format_text = info.format_text

            if format and format.strip():
                format_text, _ = db.parse_format(format)

            if deadline:
                db.parse_local_datetime(deadline)

            if discord_link:
                discord_given = db.split_discord(discord_link)[0]

                if discord_given is None:
                    raise db.TournamentInputError(
                        "`discord_link` must be a Discord invite "
                        "(`https://discord.gg/...`)."
                    )

                discord_link = discord_given

            if signup_link and not signup_link.strip().lower().startswith(
                ("http://", "https://")
            ):
                raise db.TournamentInputError(
                    "`signup_link` must start with `http://` or "
                    "`https://`."
                )

            if bracket_size is not None and not 2 <= bracket_size <= 256:
                raise db.TournamentInputError(
                    "`bracket_size` must be between 2 and 256."
                )

            if team_size is not None:
                db.check_team_size(team_size)

            if name is not None and not 3 <= len(name.strip()) <= 100:
                raise db.TournamentInputError(
                    "`name` must be 3 to 100 characters."
                )
        except db.TournamentInputError as error:
            await refuse("Check Your Input", str(error))
            return

        if status == "finished" and not sheet_found:
            await refuse(
                "Sheet Needed",
                "A finished tournament is added from its Google Sheet. "
                "Add `sheet_link`, or paste the sheet in the forum post "
                "first.",
            )
            return

        submission_id = submit.create_submission(
            guild.id,
            member.id,
            topic=topic,
            forum_url=f"https://osu.ppy.sh/community/forums/topics/{topic}",
            sheet_url=sheet_found,
            signup_url=(signup_link or "").strip() or signup_found,
            discord_url=discord_link or discord_found,
            prize_pool=(prize_pool or "").strip()[:300] or info.prize_pool,
            bracket_size=(
                str(bracket_size)
                if bracket_size
                else (
                    str(info.bracket_size) if info.bracket_size else None
                )
            ),
            team_size=team_size or info.team_size,
            name=(name or "").strip() or info.name[:100],
            format_text=format_text,
            rank_min=rank_min,
            rank_max=rank_max,
            deadline=(deadline or "").strip() or None,
            status=status,
        )
        row = submit.get_submission(submission_id)

        role = (
            guild.get_role(settings["review_role_id"])
            if settings["review_role_id"]
            else None
        )

        try:
            message = await channel.send(
                content=role.mention if role else None,
                embed=submission_embed(
                    row,
                    position=submit.queue_position(
                        guild.id, submission_id
                    ),
                ),
                view=review_view(submission_id),
                allowed_mentions=(
                    discord.AllowedMentions(roles=[role])
                    if role
                    else discord.AllowedMentions.none()
                ),
            )
        except (discord.Forbidden, discord.HTTPException):
            submit.delete_submission(submission_id)
            await refuse(
                "Could Not Send",
                "I could not post in the review channel. Tell an "
                "administrator.",
            )
            return

        submit.set_review_message(
            submission_id, message.channel.id, message.id
        )

        await interaction.followup.send(
            embed=EmbedFactory.success(
                "Suggestion Sent",
                f"**{row['name']}** is in the queue "
                f"(**{submit.pending_count(guild.id)}** waiting): "
                f"{message.jump_url}\n"
                "Everyone can see it and vote for it. I will message "
                "you when staff decide.",
            ),
            ephemeral=True,
        )

    async def refresh_queue(self, guild: discord.Guild) -> None:
        """Update the queue positions shown on the waiting posts."""

        for place, row in enumerate(submit.queue(guild.id), start=1):
            channel = guild.get_channel(row["review_channel_id"] or 0)

            if not isinstance(channel, discord.TextChannel) or not row[
                "review_message_id"
            ]:
                continue

            try:
                message = await channel.fetch_message(
                    row["review_message_id"]
                )
                await message.edit(
                    embed=submission_embed(
                        row,
                        position=place,
                        votes=submit.vote_count(row["id"]),
                    )
                )
            except discord.HTTPException:
                pass

    async def finish_submission(
        self,
        guild: discord.Guild,
        submission_id: int,
        state: str,
        decider: discord.Member,
        *,
        tournament_id: int | None = None,
        reason: str | None = None,
    ) -> None:
        """
        Close a suggestion: take it out of the queue (its post is
        deleted) and tell the author.
        """

        if not submit.decide(
            submission_id, state, decider.id, tournament_id, reason
        ):
            return

        row = submit.get_submission(submission_id)
        channel = guild.get_channel(row["review_channel_id"] or 0)

        if isinstance(channel, discord.TextChannel) and row[
            "review_message_id"
        ]:
            try:
                message = await channel.fetch_message(
                    row["review_message_id"]
                )
                await message.delete()
            except discord.HTTPException:
                pass

        await self.refresh_queue(guild)

        text = (
            f"Your suggestion **{row['name']}** was approved and is "
            "now in the tournament list. Thank you!"
            if state == "approved"
            else f"Your suggestion **{row['name']}** was not added."
            + (f"\nReason: {reason}" if reason else "")
        )
        author = guild.get_member(row["submitted_by"])

        delivered = False

        if author is not None:
            try:
                await author.send(text)
                delivered = True
            except discord.HTTPException:
                pass

        if not delivered:
            # DMs closed: say it in the channel for a few minutes.
            if isinstance(channel, discord.TextChannel):
                try:
                    await channel.send(
                        f"<@{row['submitted_by']}> {text}",
                        delete_after=300,
                        allowed_mentions=discord.AllowedMentions(
                            users=[discord.Object(row["submitted_by"])]
                        ),
                    )
                except discord.HTTPException:
                    pass

    # --------------------------------------------------
    # PROFILE
    # --------------------------------------------------

    @app_commands.command(
        name="tournament-profile",
        description="A player's tournament record and history.",
    )
    @app_commands.describe(
        player="osu! username (leave empty for yourself).",
    )
    async def tournament_profile(
        self,
        interaction: discord.Interaction,
        player: str | None = None,
    ) -> None:
        if player:
            found = importer.find_player(player)

            if found is None:
                await interaction.response.send_message(
                    embed=EmbedFactory.info(
                        "No Tournament Profile",
                        f"I have no tournament history for "
                        f"**{player}** yet.",
                    ),
                    ephemeral=True,
                )
                return

            osu_id, username = found["osu_id"], found["osu_username"]

        else:
            account = db.get_linked_account(interaction.user.id)

            if account is None:
                await interaction.response.send_message(
                    embed=EmbedFactory.error(
                        "Not Linked",
                        "Link your osu! account with `/link`, or give "
                        "an osu! username.",
                    ),
                    ephemeral=True,
                )
                return

            osu_id, username = account["osu_id"], account["osu_username"]

        profile = stats.build_profile(osu_id, username)

        if profile is None:
            await interaction.response.send_message(
                embed=EmbedFactory.info(
                    "No Tournament Profile",
                    f"I have no tournament history for "
                    f"**{username}** yet.",
                ),
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            embed=profile_embed(profile),
            view=ProfileView(profile),
        )

    # --------------------------------------------------
    # SKILL RATING
    # --------------------------------------------------

    @app_commands.command(
        name="tournament-skill",
        description="A player's tournament skill rating.",
    )
    @app_commands.describe(
        player="osu! username (leave empty for yourself).",
    )
    async def tournament_skill(
        self,
        interaction: discord.Interaction,
        player: str | None = None,
    ) -> None:
        if player:
            found = importer.find_player(player)

            if found is None:
                await interaction.response.send_message(
                    embed=EmbedFactory.info(
                        "No Rating",
                        f"I have no tournament scores for **{player}** yet.",
                    ),
                    ephemeral=True,
                )
                return

            osu_id, username = found["osu_id"], found["osu_username"]

        else:
            account = db.get_linked_account(interaction.user.id)

            if account is None:
                await interaction.response.send_message(
                    embed=EmbedFactory.error(
                        "Not Linked",
                        "Link your osu! account with `/link`, or give "
                        "an osu! username.",
                    ),
                    ephemeral=True,
                )
                return

            osu_id, username = account["osu_id"], account["osu_username"]

        await interaction.response.defer()

        everyone = await asyncio.to_thread(skill.ratings)
        rating = everyone.get(osu_id)

        if rating is None:
            await interaction.followup.send(
                embed=EmbedFactory.info(
                    "No Rating Yet",
                    f"**{username}** has no scores on maps that enough "
                    f"other players also played "
                    f"(at least {skill.MIN_PLAYERS_PER_MAP}). More "
                    "imported tournaments change that.",
                )
            )
            return

        info = await asyncio.to_thread(skill.details, everyone, osu_id)
        view = SkillView(username, osu_id, everyone, info)
        await interaction.followup.send(
            embed=view.overview(), view=view
        )

    @app_commands.command(
        name="tournament-leaderboard",
        description="Romanian players ranked by tournament skill rating.",
    )
    async def tournament_leaderboard(
        self,
        interaction: discord.Interaction,
    ) -> None:
        await interaction.response.defer()

        rows = await asyncio.to_thread(skill.leaderboard)

        if not rows:
            await interaction.followup.send(
                embed=EmbedFactory.info(
                    "Leaderboard",
                    "Nobody has enough tournament scores yet "
                    f"(at least {skill.LEADERBOARD_MIN_SCORES}).",
                )
            )
            return

        view = LeaderboardView(rows, interaction.user.id)
        await interaction.followup.send(embed=view.embed(), view=view)

    # --------------------------------------------------
    # WIKI
    # --------------------------------------------------

    @app_commands.command(
        name="tournament-wiki",
        description="Details, winners and Romanian players of a tournament.",
    )
    @app_commands.describe(
        tournament="Tournament to look up (leave empty to list them).",
    )
    async def tournament_wiki(
        self,
        interaction: discord.Interaction,
        tournament: int | None = None,
    ) -> None:
        guild = interaction.guild

        if guild is None:
            await server_only(interaction)
            return

        # Answer within Discord's 3 seconds first; the lookups can be slow
        # when the bot is busy.
        await interaction.response.defer()

        if tournament is None:
            entries = await asyncio.to_thread(
                wiki_data.index, guild.id, 500
            )
            await interaction.followup.send(
                embed=wiki_index_embed(entries),
                view=WikiIndexView(entries) if len(entries) > WIKI_PER_PAGE
                else discord.utils.MISSING,
            )
            return

        row = await asyncio.to_thread(wiki_data.get, guild.id, tournament)

        if row is None:
            await interaction.followup.send(
                embed=EmbedFactory.error(
                    "Not Found",
                    "I could not find that tournament. Pick one from "
                    "the suggestions.",
                ),
                ephemeral=True,
            )
            return

        page = await asyncio.to_thread(wiki_data.build, row)
        await send_pages(interaction, wiki_pages(page))

    @tournament.command(
        name="wiki-edit",
        description="Edit a tournament's wiki page (admins).",
    )
    @app_commands.describe(
        tournament="Tournament to edit.",
        name="New name.",
        description="About the tournament (use - to clear).",
        host="Who hosted it (use - to clear).",
        winner="Winner, if the bot cannot work it out (use - to clear).",
        runner_up="Runner-up (use - to clear).",
        teams="Number of teams or players.",
        prize_pool="Prize pool (use - to clear).",
        discord_link="Discord server invite (use - to clear).",
        bracket="Bracket type.",
        group_stage="There was a group stage.",
        swiss_stage="There was a Swiss stage.",
        link_label="Name of a link to add, e.g. Stream VOD.",
        link_url="Address of the link to add.",
        remove_link="Name of a link to remove.",
    )
    @app_commands.choices(
        bracket=[
            app_commands.Choice(name=label, value=key)
            for key, (label, _) in importer.BRACKET_TYPES.items()
        ]
    )
    async def wiki_edit(
        self,
        interaction: discord.Interaction,
        tournament: int,
        name: str | None = None,
        description: str | None = None,
        host: str | None = None,
        winner: str | None = None,
        runner_up: str | None = None,
        teams: int | None = None,
        prize_pool: str | None = None,
        discord_link: str | None = None,
        bracket: str | None = None,
        group_stage: bool | None = None,
        swiss_stage: bool | None = None,
        link_label: str | None = None,
        link_url: str | None = None,
        remove_link: str | None = None,
    ) -> None:
        member = interaction.user
        guild = interaction.guild

        if guild is None or not isinstance(member, discord.Member):
            await server_only(interaction)
            return

        if not member.guild_permissions.administrator:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "No Permission",
                    "Only administrators can edit the wiki.",
                ),
                ephemeral=True,
            )
            return

        problem = wiki_data.check_edit(
            name=name,
            description=description,
            host=host,
            winner=winner,
            runner_up=runner_up,
            teams=teams,
            link_label=link_label,
            remove_link=remove_link,
        )

        if problem:
            await interaction.response.send_message(
                embed=EmbedFactory.error("Invalid Value", problem),
                ephemeral=True,
            )
            return

        row = wiki_data.get(guild.id, tournament)

        if row is None:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Not Found",
                    "I could not find that tournament.",
                ),
                ephemeral=True,
            )
            return

        if bool(link_label) != bool(link_url):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Link Incomplete",
                    "Give both `link_label` and `link_url` to add a "
                    "link.",
                ),
                ephemeral=True,
            )
            return

        if link_url and not link_url.strip().lower().startswith(
            ("http://", "https://")
        ):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Invalid Link",
                    "The link must start with `http://` or `https://`.",
                ),
                ephemeral=True,
            )
            return

        if discord_link and discord_link.strip() != "-" and not (
            db.split_discord(discord_link)[0]
        ):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Invalid Link",
                    "That is not a Discord invite "
                    "(`https://discord.gg/...`).",
                ),
                ephemeral=True,
            )
            return

        changes = wiki_data.edit_facts(
            tournament,
            name=name,
            teams=teams,
            bracket_type=bracket,
            group_stage=group_stage,
            swiss_stage=swiss_stage,
        )
        changes += db.set_details(
            tournament,
            prize_pool=(
                prize_pool if prize_pool and prize_pool.strip() != "-"
                else None
            ),
            clear_prize=bool(prize_pool) and prize_pool.strip() == "-",
            discord_url=(
                db.split_discord(discord_link)[0] if discord_link else None
            ),
            clear_discord=bool(discord_link) and discord_link.strip() == "-",
        )
        changes += wiki_data.edit(
            tournament,
            member.id,
            description=description,
            host=host,
            winner=winner,
            runner_up=runner_up,
            add_link=(link_label, link_url) if link_label else None,
            remove_link=remove_link,
        )

        row = wiki_data.get(guild.id, tournament)

        if not changes:
            await interaction.response.send_message(
                embed=EmbedFactory.info(
                    "Nothing Changed",
                    "Give at least one field to change.",
                ),
                ephemeral=True,
            )
            return

        await send_pages(
            interaction,
            wiki_pages(wiki_data.build(row)),
            ephemeral=True,
            content="Updated: " + ", ".join(changes) + ".",
        )

    @app_commands.command(
        name="tournament-pool",
        description="A tournament's mappool with stats, or all pools.",
    )
    @app_commands.describe(
        tournament="Tournament (leave empty for the stats of all pools).",
        label="Name this pool, e.g. Week 12 (admins; use - to clear).",
    )
    async def tournament_pool(
        self,
        interaction: discord.Interaction,
        tournament: int | None = None,
        label: str | None = None,
    ) -> None:
        guild = interaction.guild

        if guild is None:
            await server_only(interaction)
            return

        await interaction.response.defer()

        if tournament is None:
            data = await asyncio.to_thread(pool_stats.global_pools, guild.id)
            titles = await map_titles(pool_stats.global_ids(data))
            await interaction.followup.send(
                embed=pool_stats.global_embed(data, titles)
            )
            return

        row = wiki_data.get(guild.id, tournament)

        if row is None:
            await interaction.followup.send(
                embed=EmbedFactory.error(
                    "Not Found",
                    "I could not find that tournament. Pick one from "
                    "the suggestions.",
                ),
                ephemeral=True,
            )
            return

        if label is not None:
            member = interaction.user

            if not (
                isinstance(member, discord.Member)
                and member.guild_permissions.administrator
            ):
                await interaction.followup.send(
                    embed=EmbedFactory.error(
                        "Missing Permission",
                        "Only administrators can label a pool.",
                    ),
                    ephemeral=True,
                )
                return

            pool_stats.set_label(
                row["id"], None if label.strip() == "-" else label
            )

        pool = await asyncio.to_thread(pool_stats.tournament_pool, row["id"])

        if not pool.maps:
            await interaction.followup.send(
                embed=EmbedFactory.warning(
                    "No Pool Stored",
                    f"**{row['name']}** has no mappool yet. Run "
                    "`/tournament import` again with its sheet: the "
                    "Mappool tab is read from there.",
                ),
                ephemeral=True,
            )
            return

        stages = pool.stages
        first = stages[0] if len(stages) > 1 else None
        titles = await map_titles(pool_stats.listed_ids(pool, first))
        await interaction.followup.send(
            embed=pool_stats.pool_embed(row["name"], pool, first, titles),
            view=PoolView(row["name"], pool)
            if len(stages) > 1
            else discord.utils.MISSING,
        )

    @tournament_pool.autocomplete("tournament")
    @tournament_wiki.autocomplete("tournament")
    @wiki_edit.autocomplete("tournament")
    async def wiki_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[int]]:
        if interaction.guild is None:
            return []

        return [
            app_commands.Choice(
                name=f"#{row['id']} {row['name']}"[:100],
                value=row["id"],
            )
            for row in wiki_data.search(interaction.guild.id, current)
        ]

    # --------------------------------------------------
    # PINGS (everyone, opt-in)
    # --------------------------------------------------

    @tournament.command(
        name="pings",
        description="Opt in or out of tournament pings.",
    )
    @app_commands.describe(
        bracket="Which tournament pings to switch on or off.",
    )
    @app_commands.choices(bracket=BRACKET_CHOICES)
    async def pings(
        self,
        interaction: discord.Interaction,
        bracket: app_commands.Choice[str],
    ) -> None:
        guild = interaction.guild
        member = interaction.user

        if guild is None or not isinstance(member, discord.Member):
            await server_only(interaction)
            return

        key = bracket.value
        label = db.bracket_label(key)
        settings = db.get_brackets(guild.id).get(key)

        role = (
            guild.get_role(settings["ping_role_id"])
            if settings and settings["ping_role_id"]
            else None
        )

        if role is None:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Pings Not Available",
                    f"There is no ping role set up for **{label}** "
                    "yet.",
                ),
                ephemeral=True,
            )
            return

        # Digit brackets are private, so only people who can see
        # the bracket's channel may opt in.
        if key != db.SCENE:
            channel = (
                guild.get_channel(settings["posts_channel_id"])
                if settings["posts_channel_id"]
                else None
            )

            if (
                channel is None
                or not channel.permissions_for(member).view_channel
            ):
                await interaction.response.send_message(
                    embed=EmbedFactory.error(
                        "No Access",
                        f"You can only get **{label}** pings if "
                        "you have access to that rank range.",
                    ),
                    ephemeral=True,
                )
                return

        if role.managed or role >= guild.me.top_role:
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Cannot Change Role",
                    "I cannot give out that role. Please tell an "
                    "administrator.",
                ),
                ephemeral=True,
            )
            return

        try:
            if role in member.roles:
                await member.remove_roles(
                    role,
                    reason="Tournament pings opt-out",
                )
                title = "Pings Off"
                text = (
                    f"You will no longer be pinged for **{label}** "
                    "tournaments."
                )
            else:
                await member.add_roles(
                    role,
                    reason="Tournament pings opt-in",
                )
                title = "Pings On"
                text = (
                    f"You will now be pinged for **{label}** "
                    "tournaments. Run the command again to turn "
                    "it off."
                )

        except (discord.Forbidden, discord.HTTPException):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Cannot Change Role",
                    "Discord refused the role change. Please tell "
                    "an administrator.",
                ),
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            embed=EmbedFactory.success(title, text),
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Tournaments(bot))
