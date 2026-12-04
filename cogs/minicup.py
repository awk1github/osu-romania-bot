"""
/minicup: monthly 1v1 Mini Cups run by the bot.

Staff create a cup, players sign up with /minicup join, staff draw the
bracket (random seeds, any number of players) and enter the results.
The Circuit points follow from the stored cup (see utils/minicup.py).
"""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from cogs.tournaments import member_staff_brackets
from utils import minicup
from utils import tournament_import as importer
from utils import tournament_live as live
from utils import tournaments as db
from utils.embeds import EmbedFactory
from utils.osu_api import OsuAPI
from views.paging import line_pages, send_pages

load_dotenv()

GUILD_ID = int(os.getenv("GUILD_ID"))


def stamp(value: str | None) -> str:
    """A Discord timestamp ('<t:…:F>') for a stored ISO time."""

    if not value:
        return "TBA"

    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return "TBA"

    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)

    return f"<t:{int(moment.timestamp())}:F> (<t:{int(moment.timestamp())}:R>)"


async def reply(interaction: discord.Interaction, embed: discord.Embed, *, ephemeral: bool = True) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(embed=embed, ephemeral=ephemeral)
    else:
        await interaction.response.send_message(embed=embed, ephemeral=ephemeral)


def cup_title(row) -> str:
    return f"#{row['id']} {row['name']}"


class Minicup(commands.Cog):
    group = app_commands.Group(
        name="minicup",
        description="Monthly 1v1 Mini Cups: sign up, bracket and results.",
        guild_ids=[GUILD_ID],
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ---------------- helpers ----------------

    async def staff_only(self, interaction: discord.Interaction) -> bool:
        member = interaction.user

        if isinstance(member, discord.Member) and (
            member.guild_permissions.administrator or member_staff_brackets(member)
        ):
            return True

        await reply(
            interaction,
            EmbedFactory.error(
                "Missing Permission",
                "Only tournament staff and administrators can do this.",
            ),
        )

        return False

    async def find_cup(self, interaction: discord.Interaction, cup: int):
        row = await asyncio.to_thread(minicup.get_cup, cup, interaction.guild_id)

        if row is None:
            await reply(
                interaction,
                EmbedFactory.error("Not Found", "Pick a Mini Cup from the list."),
            )

        return row

    async def cup_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[int]]:
        rows = await asyncio.to_thread(minicup.cups, interaction.guild_id)
        current = current.lower()

        return [
            app_commands.Choice(name=cup_title(r)[:100], value=r["id"])
            for r in rows
            if current in r["name"].lower() or current in str(r["id"])
        ][:25]

    # ---------------- everyone ----------------

    @group.command(name="list", description="The Mini Cups (open ones first).")
    async def list_cups(self, interaction: discord.Interaction) -> None:
        rows = await asyncio.to_thread(minicup.cups, interaction.guild_id)

        if not rows:
            await reply(interaction, EmbedFactory.info("Mini Cups", "There is no Mini Cup yet."))
            return

        order = {"registration": 0, "ongoing": 1, "finished": 2, "cancelled": 3}
        rows = sorted(rows, key=lambda r: order.get(r["status"], 9))
        lines = []

        for r in rows:
            count = len(await asyncio.to_thread(minicup.players, r["id"]))
            status = {"registration": "registration open", "ongoing": "running"}.get(
                r["status"], r["status"]
            )
            lines.append(
                f"**{cup_title(r)}** · {status} · {count} player(s) · {stamp(r['start_date'])}"
            )

        await send_pages(
            interaction,
            line_pages(
                lines,
                lambda text, page, pages: EmbedFactory.info(
                    "Mini Cups", text + (f"\n\nPage {page}/{pages}" if pages > 1 else "")
                ),
                per_page=10,
            ),
            ephemeral=True,
        )

    @group.command(name="join", description="Sign up for a Mini Cup (needs /link).")
    @app_commands.describe(cup="The Mini Cup.")
    async def join(self, interaction: discord.Interaction, cup: int) -> None:
        row = await self.find_cup(interaction, cup)

        if row is None:
            return

        if row["status"] != "registration":
            await reply(
                interaction,
                EmbedFactory.error("Registration Closed", "This Mini Cup is not open for sign-up."),
            )
            return

        account = await asyncio.to_thread(
            lambda: _account(interaction.user.id)
        )

        if account is None:
            await reply(
                interaction,
                EmbedFactory.error(
                    "Link Your Account",
                    "Use `/link` to verify your osu! account first, then sign up again.",
                ),
            )
            return

        added = await asyncio.to_thread(minicup.register, cup, account["osu_id"], account["osu_username"])
        count = len(await asyncio.to_thread(minicup.players, cup))
        await reply(
            interaction,
            EmbedFactory.success(
                "You Are In" if added else "Already Signed Up",
                f"**{account['osu_username']}** is signed up for **{row['name']}**. "
                f"{count} player(s) so far.",
            ),
        )

    @join.autocomplete("cup")
    async def _join_ac(self, interaction, current):
        return await self.cup_autocomplete(interaction, current)

    @group.command(name="leave", description="Take yourself out of a Mini Cup.")
    @app_commands.describe(cup="The Mini Cup.")
    async def leave(self, interaction: discord.Interaction, cup: int) -> None:
        row = await self.find_cup(interaction, cup)

        if row is None:
            return

        if row["status"] != "registration":
            await reply(
                interaction,
                EmbedFactory.error(
                    "Too Late", "The bracket is drawn. Ask the staff if you cannot play."
                ),
            )
            return

        account = await asyncio.to_thread(lambda: _account(interaction.user.id))
        removed = bool(account) and await asyncio.to_thread(
            minicup.unregister, cup, account["osu_id"]
        )
        await reply(
            interaction,
            EmbedFactory.success("Removed", "You are no longer signed up.")
            if removed
            else EmbedFactory.error("Not Signed Up", "You were not signed up for this Mini Cup."),
        )

    @leave.autocomplete("cup")
    async def _leave_ac(self, interaction, current):
        return await self.cup_autocomplete(interaction, current)

    @group.command(name="players", description="Who is signed up (with seeds after the draw).")
    @app_commands.describe(cup="The Mini Cup.")
    async def players(self, interaction: discord.Interaction, cup: int) -> None:
        row = await self.find_cup(interaction, cup)

        if row is None:
            return

        lineup = await asyncio.to_thread(minicup.players, cup)

        if not lineup:
            await reply(interaction, EmbedFactory.info(cup_title(row), "Nobody is signed up yet."))
            return

        lines = [
            (f"`{r['sort_order']}` " if r["sort_order"] else "• ") + r["osu_username"]
            for r in lineup
        ]
        await send_pages(
            interaction,
            line_pages(
                lines,
                lambda text, page, pages: EmbedFactory.info(
                    f"{row['name']}: {len(lineup)} player(s)",
                    text + (f"\n\nPage {page}/{pages}" if pages > 1 else ""),
                ),
                per_page=25,
            ),
            ephemeral=True,
        )

    @players.autocomplete("cup")
    async def _players_ac(self, interaction, current):
        return await self.cup_autocomplete(interaction, current)

    @group.command(name="bracket", description="The bracket and results so far.")
    @app_commands.describe(cup="The Mini Cup.")
    async def bracket(self, interaction: discord.Interaction, cup: int) -> None:
        row = await self.find_cup(interaction, cup)

        if row is None:
            return

        has = await asyncio.to_thread(minicup.has_bracket, cup)

        if not has:
            await reply(
                interaction,
                EmbedFactory.info(
                    cup_title(row),
                    "The bracket is not drawn yet. Sign up with `/minicup join`.",
                ),
            )
            return

        lines = await asyncio.to_thread(minicup.bracket_lines, cup)
        await send_pages(
            interaction,
            line_pages(
                lines,
                lambda text, page, pages: EmbedFactory.info(
                    f"{row['name']}: bracket", text + (f"\n\nPage {page}/{pages}" if pages > 1 else "")
                ),
                per_page=25,
            ),
        )

    @bracket.autocomplete("cup")
    async def _bracket_ac(self, interaction, current):
        return await self.cup_autocomplete(interaction, current)

    # ---------------- staff ----------------

    @group.command(name="create", description="Open a new Mini Cup (staff).")
    @app_commands.describe(
        date="Start: DD.MM.YYYY HH:MM, Romania time.",
        name="Name (default: Mini Cup #<number>).",
    )
    async def create(
        self, interaction: discord.Interaction, date: str, name: str | None = None
    ) -> None:
        if not await self.staff_only(interaction):
            return

        try:
            start = db.parse_local_datetime(date)
        except db.TournamentInputError as error:
            await reply(interaction, EmbedFactory.error("Invalid Date", str(error)))
            return

        if start <= datetime.now(timezone.utc):
            await reply(interaction, EmbedFactory.error("Invalid Date", "That date is in the past."))
            return

        title = (name or "").strip() or f"Mini Cup #{await asyncio.to_thread(minicup.next_number, interaction.guild_id)}"
        tid = await asyncio.to_thread(
            minicup.create_cup, interaction.guild_id, title[:80], start, interaction.user.id
        )
        await interaction.response.send_message(
            embed=EmbedFactory.success(
                f"{title} is open",
                f"**Starts:** {stamp(start.isoformat())}\n"
                "**Format:** 1v1, all brackets played the same day, random seeds, "
                "no player limit. Matches are streamed.\n\n"
                f"Sign up with `/minicup join` (pick **#{tid} {title}**). "
                "You need a linked account (`/link`).",
            )
        )

    @group.command(name="remove", description="Take a player out before the draw (staff).")
    @app_commands.describe(cup="The Mini Cup.", member="The Discord member.")
    async def remove(
        self, interaction: discord.Interaction, cup: int, member: discord.Member
    ) -> None:
        if not await self.staff_only(interaction):
            return

        row = await self.find_cup(interaction, cup)

        if row is None:
            return

        if await asyncio.to_thread(minicup.has_bracket, cup):
            await reply(
                interaction,
                EmbedFactory.error(
                    "Already Drawn", "The bracket exists. Use `/minicup result` for a player who cannot play."
                ),
            )
            return

        account = await asyncio.to_thread(lambda: _account(member.id))
        removed = bool(account) and await asyncio.to_thread(
            minicup.unregister, cup, account["osu_id"]
        )
        await reply(
            interaction,
            EmbedFactory.success("Removed", f"{member.mention} is out of **{row['name']}**.")
            if removed
            else EmbedFactory.error("Not Signed Up", "That member is not in this Mini Cup."),
        )

    @remove.autocomplete("cup")
    async def _remove_ac(self, interaction, current):
        return await self.cup_autocomplete(interaction, current)

    @group.command(name="draw", description="Close sign-up and draw the bracket (staff).")
    @app_commands.describe(cup="The Mini Cup.", redo="Draw again (only while no result is entered).")
    async def draw(
        self, interaction: discord.Interaction, cup: int, redo: bool = False
    ) -> None:
        if not await self.staff_only(interaction):
            return

        row = await self.find_cup(interaction, cup)

        if row is None:
            return

        if row["status"] in ("finished", "cancelled"):
            await reply(interaction, EmbedFactory.error("Closed", "This Mini Cup is over."))
            return

        try:
            count = await asyncio.to_thread(
                minicup.redraw if redo else minicup.draw, cup
            )
        except minicup.MinicupError as error:
            await reply(interaction, EmbedFactory.error("Cannot Draw", str(error)))
            return

        rounds = await asyncio.to_thread(minicup.total_rounds, cup)
        lines = await asyncio.to_thread(minicup.bracket_lines, cup)
        await send_pages(
            interaction,
            line_pages(
                lines,
                lambda text, page, pages: EmbedFactory.success(
                    f"{row['name']}: bracket drawn",
                    (f"{count} players, {rounds} round(s), random seeds.\n\n" if page == 1 else "")
                    + text
                    + (f"\n\nPage {page}/{pages}" if pages > 1 else ""),
                ),
                per_page=25,
            ),
        )

    @draw.autocomplete("cup")
    async def _draw_ac(self, interaction, current):
        return await self.cup_autocomplete(interaction, current)

    @group.command(name="schedule", description="Set when a round starts (staff).")
    @app_commands.describe(
        cup="The Mini Cup.",
        round="Round number (1 = first round).",
        time="DD.MM.YYYY HH:MM, Romania time.",
    )
    async def schedule(
        self, interaction: discord.Interaction, cup: int, round: app_commands.Range[int, 1, 12], time: str
    ) -> None:
        if not await self.staff_only(interaction):
            return

        row = await self.find_cup(interaction, cup)

        if row is None:
            return

        rounds = await asyncio.to_thread(minicup.total_rounds, cup)

        if not rounds:
            await reply(interaction, EmbedFactory.error("Not Drawn", "Draw the bracket first."))
            return

        if round > rounds:
            await reply(interaction, EmbedFactory.error("No Such Round", f"This cup has {rounds} round(s)."))
            return

        try:
            when = db.parse_local_datetime(time)
        except db.TournamentInputError as error:
            await reply(interaction, EmbedFactory.error("Invalid Time", str(error)))
            return

        await asyncio.to_thread(minicup.set_round_time, cup, round, when)
        stage = await asyncio.to_thread(minicup.stage_of, cup, round)
        await reply(
            interaction,
            EmbedFactory.success("Schedule Saved", f"**{stage}** starts {stamp(when.isoformat())}. The website calendar is updated."),
            ephemeral=False,
        )

    @schedule.autocomplete("cup")
    async def _schedule_ac(self, interaction, current):
        return await self.cup_autocomplete(interaction, current)

    @group.command(name="result", description="Enter the result of a match (staff).")
    @app_commands.describe(
        cup="The Mini Cup.",
        match="The match.",
        winner="The winner.",
        score="Maps won, e.g. 5-3 (first player first).",
        lobby="Link of the multiplayer lobby (needed for the match to count in the Circuit).",
    )
    async def result(
        self,
        interaction: discord.Interaction,
        cup: int,
        match: str,
        winner: str,
        score: str | None = None,
        lobby: str | None = None,
    ) -> None:
        if not await self.staff_only(interaction):
            return

        row = await self.find_cup(interaction, cup)

        if row is None:
            return

        try:
            round_number, slot = (int(x) for x in match.split(":"))
            winner_id = int(winner)
        except ValueError:
            await reply(interaction, EmbedFactory.error("Pick From The List", "Choose the match and the winner from the suggestions."))
            return

        score_a = score_b = None

        if score:
            try:
                left, right = score.replace(" ", "").split("-")
                score_a, score_b = int(left), int(right)
            except ValueError:
                await reply(interaction, EmbedFactory.error("Invalid Score", "Write the score as `5-3`."))
                return

        mp_id = None

        if lobby:
            found = importer.extract_match_ids(lobby)

            if not found:
                await reply(interaction, EmbedFactory.error("Invalid Lobby", "Give the multiplayer link (osu.ppy.sh/community/matches/…)."))
                return

            mp_id = found[0]

        await interaction.response.defer()

        try:
            done = await asyncio.to_thread(
                minicup.record_result, cup, round_number, slot, winner_id, score_a, score_b, mp_id
            )
        except minicup.MinicupError as error:
            await reply(interaction, EmbedFactory.error("Cannot Save", str(error)))
            return

        who = await asyncio.to_thread(minicup.names, cup)
        rounds = await asyncio.to_thread(minicup.total_rounds, cup)
        stage = await asyncio.to_thread(minicup.stage_of, cup, round_number)
        notes = []

        if mp_id:
            notes.append(await self.import_lobby(cup, done, stage, who))
        else:
            notes.append(
                "No lobby linked: the win counts for the bracket, but the match gives no "
                "Circuit points for playing (add the lobby with the same command)."
            )

        champion = await asyncio.to_thread(minicup.champion, cup)
        text = (
            f"**{who.get(winner_id, winner_id)}** won {stage} #{slot}"
            + (f" ({score_a}-{score_b})" if score_a is not None else "")
            + "."
        )

        if round_number < rounds:
            text += f"\nThey move on to **{await asyncio.to_thread(minicup.stage_of, cup, round_number + 1)}**."

        if champion is not None and round_number == rounds:
            text = f"🏆 **{who.get(champion, champion)}** won **{row['name']}**!\n" + text

        await interaction.followup.send(
            embed=EmbedFactory.success(f"{row['name']}: result saved", text + "\n\n" + "\n".join(notes))
        )

    async def import_lobby(self, cup: int, match, stage: str, who: dict[int, str]) -> str:
        """Store the lobby's maps and scores so the match counts in the Circuit."""

        try:
            data = await importer.fetch_match(match["mp_id"], OsuAPI.api_get)

            if data is None:
                return "The lobby could not be read from osu!, so it was not stored."

            known = await asyncio.to_thread(importer.known_player_ids)
            summary = importer.summarize_match(
                data, stage=stage, qualifier=False, known_ids=known, listed={}, keep_all=True
            )

            if summary is None:
                return "The lobby has no usable maps, so it was not stored."

            summary.mp_id = match["mp_id"]
            summary.team_a = summary.team_a or who.get(match["player_a"])
            summary.team_b = summary.team_b or who.get(match["player_b"])
            await asyncio.to_thread(live.store_live_match, cup, summary)

            return "Lobby stored: maps and scores count for the Circuit."
        except Exception as error:  # noqa: BLE001 - the result itself is already saved
            return f"The result is saved, but the lobby could not be stored ({type(error).__name__})."

    @result.autocomplete("cup")
    async def _result_cup_ac(self, interaction, current):
        return await self.cup_autocomplete(interaction, current)

    @result.autocomplete("match")
    async def _result_match_ac(self, interaction: discord.Interaction, current: str):
        cup = _namespace_int(interaction, "cup")

        if cup is None:
            return []

        ms = await asyncio.to_thread(minicup.matches, cup)
        who = await asyncio.to_thread(minicup.names, cup)
        rounds = await asyncio.to_thread(minicup.total_rounds, cup)
        current = current.lower()
        ready = [m for m in ms if m["player_a"] is not None and m["player_b"] is not None]
        ready.sort(key=lambda m: (m["winner"] is not None, m["round"], m["slot"]))

        return [
            app_commands.Choice(
                name=(("✓ " if m["winner"] is not None else "") + minicup.match_label(m, who, rounds))[:100],
                value=f"{m['round']}:{m['slot']}",
            )
            for m in ready
            if current in minicup.match_label(m, who, rounds).lower()
        ][:25]

    @result.autocomplete("winner")
    async def _result_winner_ac(self, interaction: discord.Interaction, current: str):
        cup = _namespace_int(interaction, "cup")
        raw = str(getattr(interaction.namespace, "match", "") or "")

        if cup is None or ":" not in raw:
            return []

        try:
            round_number, slot = (int(x) for x in raw.split(":"))
        except ValueError:
            return []

        who = await asyncio.to_thread(minicup.names, cup)
        found = next(
            (m for m in await asyncio.to_thread(minicup.matches, cup)
             if m["round"] == round_number and m["slot"] == slot),
            None,
        )

        if found is None:
            return []

        return [
            app_commands.Choice(name=who.get(p, str(p))[:100], value=str(p))
            for p in (found["player_a"], found["player_b"])
            if p is not None and current.lower() in who.get(p, "").lower()
        ]

    @group.command(name="cancel", description="Cancel a Mini Cup (staff).")
    @app_commands.describe(cup="The Mini Cup.")
    async def cancel(self, interaction: discord.Interaction, cup: int) -> None:
        if not await self.staff_only(interaction):
            return

        row = await self.find_cup(interaction, cup)

        if row is None:
            return

        def work() -> None:
            with db.connect() as conn:
                conn.execute("UPDATE tournaments SET status = 'cancelled' WHERE id = ?", (cup,))
                conn.commit()

        await asyncio.to_thread(work)
        await reply(
            interaction,
            EmbedFactory.success("Cancelled", f"**{row['name']}** is cancelled and gone from the calendar."),
            ephemeral=False,
        )

    @cancel.autocomplete("cup")
    async def _cancel_ac(self, interaction, current):
        return await self.cup_autocomplete(interaction, current)


def _account(discord_id: int):
    with db.connect() as conn:
        return conn.execute(
            "SELECT osu_id, osu_username FROM osu_accounts WHERE discord_id = ?",
            (discord_id,),
        ).fetchone()


def _namespace_int(interaction: discord.Interaction, key: str) -> int | None:
    try:
        return int(getattr(interaction.namespace, key))
    except (TypeError, ValueError, AttributeError):
        return None


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Minicup(bot))
