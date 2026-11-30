import os
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from utils import tournaments as db
from utils.embeds import EmbedFactory
from utils.tournament_embed import build_tournament_embed

load_dotenv()

GUILD_ID = int(os.getenv("GUILD_ID"))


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
        placeholder=db.DATE_HELP,
        max_length=20,
    )

    links_input = discord.ui.TextInput(
        label="Links (forum, Google Sheet, signup)",
        placeholder=(
            "Paste one link per line. I sort them automatically."
        ),
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=1000,
    )

    def __init__(
        self,
        *,
        beginner_friendly: bool,
        start_date: datetime | None,
    ) -> None:
        super().__init__()

        self.beginner_friendly = beginner_friendly
        self.start_date = start_date

    async def on_submit(
        self,
        interaction: discord.Interaction,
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

        try:
            format_text, team_size = db.parse_format(
                self.format_input.value
            )
            rank_min, rank_max = db.parse_rank_range(
                self.rank_input.value
            )
            deadline = db.parse_local_datetime(
                self.deadline_input.value
            )
            forum_url, sheet_url, signup_url = db.classify_links(
                self.links_input.value or ""
            )

            if deadline <= datetime.now(timezone.utc):
                raise db.TournamentInputError(
                    "The registration deadline is in the past."
                )

            if (
                self.start_date is not None
                and self.start_date < deadline
            ):
                raise db.TournamentInputError(
                    "The tournament cannot start before "
                    "the registration deadline."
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

        await interaction.response.defer(ephemeral=True)

        settings = db.get_settings(guild.id)

        channel = None

        if settings is not None and settings["announce_channel_id"]:
            channel = guild.get_channel(
                settings["announce_channel_id"]
            )

        if channel is None:
            channel = interaction.channel

        permissions = channel.permissions_for(guild.me)

        if not (
            permissions.send_messages and permissions.embed_links
        ):
            await interaction.followup.send(
                embed=EmbedFactory.error(
                    "Missing Channel Permission",
                    (
                        f"I need **Send Messages** and **Embed "
                        f"Links** in <#{channel.id}>."
                    ),
                ),
                ephemeral=True,
            )
            return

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
                created_by=interaction.user.id,
            )
        )

        row = db.get_tournament(tournament_id, guild.id)

        try:
            message = await channel.send(
                embed=build_tournament_embed(row)
            )

        except (discord.Forbidden, discord.HTTPException):
            # Do not leave a tournament in the database
            # that nobody can see.
            db.delete_tournament(tournament_id)

            await interaction.followup.send(
                embed=EmbedFactory.error(
                    "Could Not Post Tournament",
                    "Discord refused the announcement message, "
                    "so nothing was saved. Please try again.",
                ),
                ephemeral=True,
            )
            return

        db.set_post_location(
            tournament_id,
            channel.id,
            message.id,
        )

        await interaction.followup.send(
            embed=EmbedFactory.success(
                "Tournament Created",
                (
                    f"**{row['name']}** is now live as "
                    f"tournament **#{tournament_id}**: "
                    f"{message.jump_url}"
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


class Tournaments(commands.Cog):
    tournament = app_commands.Group(
        name="tournament",
        description="Tournament commands.",
        guild_ids=[GUILD_ID],
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        db.ensure_tables()

    # --------------------------------------------------
    # PERMISSIONS
    # --------------------------------------------------

    async def ensure_manager(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        """
        Allow administrators and members with the tournament
        manager role. Sends the error message itself and returns
        False when the member is not allowed.
        """

        guild = interaction.guild
        member = interaction.user

        if guild is None or not isinstance(member, discord.Member):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Server Only",
                    "This command can only be used inside a server.",
                ),
                ephemeral=True,
            )
            return False

        if member.guild_permissions.administrator:
            return True

        settings = db.get_settings(guild.id)

        if (
            settings is None
            or not settings["manager_role_id"]
        ):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Tournaments Not Set Up",
                    "An administrator needs to run "
                    "`/tournament setup` first.",
                ),
                ephemeral=True,
            )
            return False

        if any(
            role.id == settings["manager_role_id"]
            for role in member.roles
        ):
            return True

        await interaction.response.send_message(
            embed=EmbedFactory.error(
                "Missing Permission",
                "Only tournament managers and administrators "
                "can use this command.",
            ),
            ephemeral=True,
        )
        return False

    # --------------------------------------------------
    # SETUP
    # --------------------------------------------------

    @tournament.command(
        name="setup",
        description="Set the tournament manager role and channel.",
    )
    @app_commands.describe(
        manager_role="Members with this role can manage tournaments.",
        channel="Channel where tournaments are announced.",
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_tournaments(
        self,
        interaction: discord.Interaction,
        manager_role: discord.Role,
        channel: discord.TextChannel,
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

        if manager_role.is_default():
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Invalid Role",
                    "The `@everyone` role cannot be the manager role.",
                ),
                ephemeral=True,
            )
            return

        permissions = channel.permissions_for(guild.me)

        if not (
            permissions.send_messages and permissions.embed_links
        ):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Missing Channel Permission",
                    (
                        f"I need **Send Messages** and **Embed "
                        f"Links** in {channel.mention}."
                    ),
                ),
                ephemeral=True,
            )
            return

        db.save_settings(guild.id, manager_role.id, channel.id)

        await interaction.response.send_message(
            embed=EmbedFactory.success(
                "Tournaments Configured",
                (
                    f"**Manager role:** {manager_role.mention}\n"
                    f"**Announcement channel:** {channel.mention}"
                ),
            ),
            ephemeral=True,
        )

    # --------------------------------------------------
    # CREATE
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
    )
    async def create(
        self,
        interaction: discord.Interaction,
        beginner_friendly: bool = False,
        start: str | None = None,
    ) -> None:
        if not await self.ensure_manager(interaction):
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

            if start_date <= datetime.now(timezone.utc):
                await interaction.response.send_message(
                    embed=EmbedFactory.error(
                        "Invalid Start Date",
                        "The start date is in the past.",
                    ),
                    ephemeral=True,
                )
                return

        await interaction.response.send_modal(
            CreateTournamentModal(
                beginner_friendly=beginner_friendly,
                start_date=start_date,
            )
        )

    # --------------------------------------------------
    # CANCEL
    # --------------------------------------------------

    @tournament.command(
        name="cancel",
        description="Cancel a tournament and mark its post as cancelled.",
    )
    @app_commands.describe(
        tournament_id="The number shown in the post footer.",
    )
    async def cancel(
        self,
        interaction: discord.Interaction,
        tournament_id: int,
    ) -> None:
        if not await self.ensure_manager(interaction):
            return

        guild = interaction.guild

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

        updated_post = False

        if row["channel_id"] and row["message_id"]:
            channel = guild.get_channel(row["channel_id"])

            if isinstance(channel, discord.abc.Messageable):
                try:
                    message = await channel.fetch_message(
                        row["message_id"]
                    )
                    await message.edit(
                        embed=build_tournament_embed(
                            db.get_tournament(
                                tournament_id,
                                guild.id,
                            )
                        )
                    )
                    updated_post = True

                except (
                    discord.NotFound,
                    discord.Forbidden,
                    discord.HTTPException,
                ):
                    pass

        note = (
            "The announcement post was updated."
            if updated_post
            else "I could not update the announcement post "
            "(it may have been deleted)."
        )

        await interaction.followup.send(
            embed=EmbedFactory.success(
                "Tournament Cancelled",
                f"**{row['name']}** (#{tournament_id}) has been "
                f"cancelled. {note}",
            ),
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Tournaments(bot))
