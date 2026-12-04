"""
/minicup: monthly 1v1 Mini Cups run by the bot.

Staff create a cup, players sign up with /minicup join, staff draw the
bracket (random seeds, any number of players) and enter the results.
The Circuit points follow from the stored cup (see utils/minicup.py).
"""

from __future__ import annotations

import asyncio
import io
import os
import traceback
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from cogs.tournaments import member_staff_brackets
from utils import minicup
from utils import tournament_import as importer
from utils import tournament_live as live
from utils import tournament_skill as skill
from utils import tournaments as db
from utils.embeds import EmbedFactory
from utils.osu_api import OsuAPI
from views.paging import line_pages, send_pages

load_dotenv()

GUILD_ID = int(os.getenv("GUILD_ID"))

GOLD = 0xF1C40F
GREY = 0x95A5A6
FIELD_LIMIT = 1000        # a field may hold 1024 characters
PLAYER_FIELDS = 3         # more players are summarised ("+N more")
BRACKET_CHARS = 5400      # a message may hold 6000 characters of embeds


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


# --------------------------------------------------
# MESSAGES
# --------------------------------------------------

def rating_texts(osu_ids: list[int]) -> dict[int, tuple[int, str]]:
    """osu id -> (rating, '1034* · Silver 2') for players that have one."""

    out: dict[int, tuple[int, str]] = {}

    if not osu_ids:
        return out

    # The rating only decorates the message: a failure here must never
    # stop the message from being posted.
    try:
        found = skill.ratings()

        for osu_id in osu_ids:
            rating = found.get(osu_id)

            if rating is not None:
                out[osu_id] = (rating.rating, f"{skill.rating_text(rating)} · {rating.tier}")
    except Exception as error:  # noqa: BLE001
        print(f"[minicup] could not read the skill ratings: {error!r}")

    return out


def chunk_fields(lines: list[str]) -> tuple[list[str], int]:
    """Cut lines into field texts; returns them and how many lines did not fit."""

    fields: list[str] = []
    current: list[str] = []
    size = 0
    used = 0

    for line in lines:
        if size + len(line) + 1 > FIELD_LIMIT:
            fields.append("\n".join(current))
            current, size = [], 0

            if len(fields) == PLAYER_FIELDS:
                return fields, len(lines) - used

        current.append(line)
        size += len(line) + 1
        used += 1

    if current:
        fields.append("\n".join(current))

    return fields, 0


def build_signup_embed(tid: int, with_image: bool = False) -> discord.Embed:
    """The sign-up message: the cup, how to join and who is in."""

    with db.connect() as conn:
        cup = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tid,)).fetchone()

    lineup = minicup.players(tid)
    texts = rating_texts([r["osu_id"] for r in lineup])
    status = cup["status"]
    open_ = status == "registration"

    if open_:
        intro = (
            "A 1v1 tournament for Romanian osu! players. Everyone can play, there is "
            "no player limit and the whole bracket is played in one day.\n\n"
            "Press **Join** below to sign up. You need a linked account (`/link`)."
        )
    elif status == "cancelled":
        intro = "This Mini Cup was cancelled."
    elif status == "finished":
        intro = "This Mini Cup is over. See the bracket message for the results."
    else:
        intro = "Sign-up is closed and the bracket is drawn. Good luck to everyone!"

    embed = discord.Embed(
        title=f"🏆 {cup['name']}",
        description=intro,
        color=GOLD if open_ else GREY,
    )
    if with_image:
        embed.set_image(url="attachment://minicup.png")

    embed.add_field(name="🗓️ Starts", value=stamp(cup["start_date"]), inline=True)
    embed.add_field(name="👥 Players", value=str(len(lineup)), inline=True)
    embed.add_field(
        name="📋 Format",
        value=(
            "1v1, single elimination\nRandom seeds, no player limit\n"
            "All brackets played the same day\nStreamed and hosted by an osu! bot"
        ),
        inline=False,
    )
    embed.add_field(
        name="🏅 Circuit",
        value="Counts like every tournament, and the winner gets **+3** points on top.",
        inline=False,
    )
    embed.add_field(name="🆘 Problems", value="If anything goes wrong, contact the mods.", inline=False)

    if lineup:
        seeded = any(r["sort_order"] for r in lineup)
        ordered = sorted(
            lineup,
            key=lambda r: (r["sort_order"] or 10**9) if seeded
            else (-texts[r["osu_id"]][0] if r["osu_id"] in texts else 10**6, r["osu_username"].lower()),
        )
        lines = []

        for position, r in enumerate(ordered, start=1):
            label = texts[r["osu_id"]][1] if r["osu_id"] in texts else "no rating yet"
            lines.append(f"`{r['sort_order'] if seeded else position}.` **{r['osu_username']}** · {label}")

        fields, hidden = chunk_fields(lines)

        for index, text in enumerate(fields):
            embed.add_field(
                name=("🎮 Seeds and skill rating" if seeded else "🎮 Players and skill rating")
                if index == 0 else "\u200b",
                value=text,
                inline=False,
            )

        if hidden:
            embed.add_field(
                name="\u200b", value=f"…and {hidden} more (`/minicup players`).", inline=False
            )
    else:
        embed.add_field(name="🎮 Players", value="Nobody yet. Be the first!", inline=False)

    embed.set_footer(
        text=(
            "Skill rating from stored tournament scores (* = still provisional)"
            if open_ or lineup else "osu!Romania"
        )
    )

    return embed


def make_png(builder, tid: int) -> bytes | None:
    """A picture, or None when it cannot be drawn (the text version is used then)."""

    try:
        return builder(tid)
    except Exception as error:  # noqa: BLE001
        print(f"[minicup] could not draw the picture: {error!r}")

        return None


def attach(png: bytes | None, name: str) -> dict:
    """Keyword arguments that send a picture with a message."""

    return {"file": discord.File(io.BytesIO(png), filename=name)} if png else {}


def attachments(png: bytes | None, name: str) -> list:
    return [discord.File(io.BytesIO(png), filename=name)] if png else []


def build_signup(tid: int) -> tuple[discord.Embed, bytes | None]:
    """The sign-up embed with its banner picture."""

    png = make_png(minicup.banner_png, tid)

    return build_signup_embed(tid, with_image=png is not None), png


def build_bracket(tid: int) -> tuple[list[discord.Embed], bytes | None]:
    """
    The bracket message: a picture of the whole bracket with the status,
    what is next and, at the end, the podium. Without a picture it falls
    back to the text version.
    """

    png = make_png(minicup.bracket_png, tid)

    if png is None:
        return build_bracket_embeds(tid), None

    embed = build_bracket_embeds(tid, text_rounds=False)[0]
    embed.set_image(url="attachment://bracket.png")
    first, second, thirds = minicup.podium(tid)

    if first is not None:
        who = minicup.names(tid)
        lines = [f"🥇 **{who.get(first, '?')}**"]

        if second is not None:
            lines.append(f"🥈 {who.get(second, '?')}")

        if thirds:
            lines.append("🥉 " + ", ".join(who.get(p, "?") for p in thirds))

        embed.add_field(name="🏆 Podium", value="\n".join(lines), inline=False)

    return [embed], png


def build_bracket_embeds(tid: int, text_rounds: bool = True) -> list[discord.Embed]:
    """The bracket message: what is next, then every round with its results."""

    with db.connect() as conn:
        cup = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tid,)).fetchone()

    who = minicup.names(tid)
    rounds = minicup.total_rounds(tid)
    champion = minicup.champion(tid)
    pending = minicup.open_matches(tid)
    lineup = len(who)

    if cup["status"] == "cancelled":
        head = "This Mini Cup was cancelled."
    elif champion is not None:
        head = f"🏆 **{who.get(champion, '?')}** won the Mini Cup!"
    elif pending:
        first = min(m["round"] for m in pending)
        head = (
            f"Now playing: **{minicup.stage_of(tid, first)}**. "
            f"{len(pending)} match(es) ready to play."
        )
    else:
        head = "Waiting for results."

    first_embed = discord.Embed(
        title=f"🏆 {cup['name']}: bracket and results",
        description=head,
        color=GOLD if champion is None and cup["status"] != "cancelled" else GREY,
    )

    if pending and champion is None:
        shown = pending[:6]
        text = "\n".join(
            minicup.match_label(m, who, rounds)
            + (f" · {stamp(m['when_utc'])}" if m["when_utc"] else "")
            for m in shown
        )

        if len(pending) > len(shown):
            text += f"\n…and {len(pending) - len(shown)} more"

        first_embed.add_field(name="▶️ Up next", value=text[:FIELD_LIMIT], inline=False)

    first_embed.set_footer(text=f"{lineup} players · {rounds} round(s) · winners in bold")
    embeds = [first_embed]

    if not text_rounds:
        return embeds

    budget = BRACKET_CHARS - len(head) - 300
    page: list[str] = []
    size = 0
    skipped = 0

    for line in minicup.bracket_lines(tid):
        if len(embeds) >= 6 and size + len(line) > 3800:
            skipped += 1
            continue

        if size + len(line) + 1 > 3800 or budget - (size + len(line)) < 0:
            if budget - size < 400:
                skipped += 1
                continue

            embeds.append(discord.Embed(description="\n".join(page), color=GOLD))
            budget -= size
            page, size = [], 0

        page.append(line)
        size += len(line) + 1

    if page:
        embeds.append(discord.Embed(description="\n".join(page), color=GOLD))

    if skipped:
        embeds[-1].set_footer(text=f"{skipped} more line(s): use /minicup bracket for everything")

    return embeds


async def report_error(interaction: discord.Interaction, error: BaseException) -> None:
    """Log the real error and tell the person something went wrong."""

    real = getattr(error, "original", None) or error
    traceback.print_exception(type(real), real, real.__traceback__)
    embed = EmbedFactory.error(
        "Something Went Wrong",
        f"`{type(real).__name__}`. The staff can see the details in the bot's log.",
    )

    try:
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)
    except discord.HTTPException:
        pass


class JoinButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"minicup:join:(?P<id>[0-9]+)",
):
    def __init__(self, tid: int) -> None:
        self.tid = tid
        super().__init__(
            discord.ui.Button(
                label="Join",
                emoji="✅",
                style=discord.ButtonStyle.success,
                custom_id=f"minicup:join:{tid}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.client.get_cog("Minicup").do_join(interaction, self.tid)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        await report_error(interaction, error)


class LeaveButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"minicup:leave:(?P<id>[0-9]+)",
):
    def __init__(self, tid: int) -> None:
        self.tid = tid
        super().__init__(
            discord.ui.Button(
                label="Leave",
                style=discord.ButtonStyle.secondary,
                custom_id=f"minicup:leave:{tid}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.client.get_cog("Minicup").do_leave(interaction, self.tid)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        await report_error(interaction, error)


def signup_view(tid: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(JoinButton(tid))
    view.add_item(LeaveButton(tid))
    site = (os.getenv("WEB_PUBLIC_URL") or "").strip().rstrip("/")

    if site.startswith("https://"):
        view.add_item(
            discord.ui.Button(label="Mini Cup page", style=discord.ButtonStyle.link, url=f"{site}/minicups.html")
        )
        view.add_item(
            discord.ui.Button(label="Calendar", style=discord.ButtonStyle.link, url=f"{site}/calendar.html")
        )

    return view


class Minicup(commands.Cog):
    group = app_commands.Group(
        name="minicup",
        description="Monthly 1v1 Mini Cups: sign up, bracket and results.",
        guild_ids=[GUILD_ID],
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        # The buttons keep working after a restart: the custom_id says which cup.
        self.bot.add_dynamic_items(JoinButton, LeaveButton)

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        # Without this a failure after the command was acknowledged leaves
        # Discord showing "thinking…" forever.
        await report_error(interaction, error)

    # ---------------- messages ----------------

    async def fetch_post(self, tid: int, kind: str):
        post = await asyncio.to_thread(minicup.get_post, tid, kind)

        if post is None:
            return None

        try:
            channel = self.bot.get_channel(post["channel_id"]) or await self.bot.fetch_channel(
                post["channel_id"]
            )

            return await channel.fetch_message(post["message_id"])
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return None

    async def refresh_signup(self, tid: int) -> None:
        """Bring the sign-up message up to date (buttons only while open)."""

        message = await self.fetch_post(tid, "signup")

        if message is None:
            return

        try:
            embed, png = await asyncio.to_thread(build_signup, tid)
            cup = await asyncio.to_thread(
                lambda: minicup.get_cup(tid, message.guild.id if message.guild else GUILD_ID)
            )
            open_ = cup is not None and cup["status"] == "registration"
            await message.edit(
                embed=embed,
                attachments=attachments(png, "minicup.png"),
                view=signup_view(tid) if open_ else None,
            )
        except discord.HTTPException:
            pass

    async def refresh_bracket(self, tid: int, fallback=None) -> None:
        """Edit the bracket message, or post it (in `fallback`) if it is missing."""

        embeds, png = await asyncio.to_thread(build_bracket, tid)
        message = await self.fetch_post(tid, "bracket")

        try:
            if message is not None:
                await message.edit(embeds=embeds, attachments=attachments(png, "bracket.png"))
            elif fallback is not None:
                sent = await fallback.send(embeds=embeds, **attach(png, "bracket.png"))
                await asyncio.to_thread(minicup.set_post, tid, "bracket", sent.channel.id, sent.id)
        except discord.HTTPException:
            pass

    async def post_bracket(self, tid: int, fallback) -> None:
        """A new bracket message next to the sign-up message (the old one is removed)."""

        old = await self.fetch_post(tid, "bracket")

        if old is not None:
            try:
                await old.delete()
            except discord.HTTPException:
                pass

        await asyncio.to_thread(minicup.delete_post, tid, "bracket")
        signup = await self.fetch_post(tid, "signup")
        channel = signup.channel if signup is not None else fallback
        embeds, png = await asyncio.to_thread(build_bracket, tid)
        sent = await channel.send(embeds=embeds, **attach(png, "bracket.png"))
        await asyncio.to_thread(minicup.set_post, tid, "bracket", sent.channel.id, sent.id)

    # ---------------- sign-up (commands and buttons) ----------------

    async def do_join(self, interaction: discord.Interaction, cup: int) -> None:
        row = await self.find_cup(interaction, cup)

        if row is None:
            return

        if row["status"] != "registration":
            await reply(
                interaction,
                EmbedFactory.error("Registration Closed", "This Mini Cup is not open for sign-up."),
            )
            return

        account = await asyncio.to_thread(lambda: _account(interaction.user.id))

        if account is None:
            await reply(
                interaction,
                EmbedFactory.error(
                    "Link Your Account",
                    "Use `/link` to verify your osu! account first, then press Join again.",
                ),
            )
            return

        added = await asyncio.to_thread(
            minicup.register, cup, account["osu_id"], account["osu_username"]
        )
        count = len(await asyncio.to_thread(minicup.players, cup))
        await reply(
            interaction,
            EmbedFactory.success(
                "You Are In" if added else "Already Signed Up",
                f"**{account['osu_username']}** is signed up for **{row['name']}**. "
                f"{count} player(s) so far.",
            ),
        )

        if added:
            await self.refresh_signup(cup)

    async def do_leave(self, interaction: discord.Interaction, cup: int) -> None:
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

        if removed:
            await self.refresh_signup(cup)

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
        await self.do_join(interaction, cup)

    @join.autocomplete("cup")
    async def _join_ac(self, interaction, current):
        return await self.cup_autocomplete(interaction, current)

    @group.command(name="leave", description="Take yourself out of a Mini Cup.")
    @app_commands.describe(cup="The Mini Cup.")
    async def leave(self, interaction: discord.Interaction, cup: int) -> None:
        await self.do_leave(interaction, cup)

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

        await interaction.response.defer()
        embeds, png = await asyncio.to_thread(build_bracket, cup)

        if png is not None:
            await interaction.followup.send(embeds=embeds, **attach(png, "bracket.png"))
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
        await interaction.response.defer()
        embed, png = await asyncio.to_thread(build_signup, tid)
        message = await interaction.followup.send(
            embed=embed, view=signup_view(tid), wait=True, **attach(png, "minicup.png")
        )
        await asyncio.to_thread(minicup.set_post, tid, "signup", message.channel.id, message.id)

    @group.command(
        name="post",
        description="Post the sign-up (and bracket) message of a Mini Cup again (staff).",
    )
    @app_commands.describe(cup="The Mini Cup.")
    async def post(self, interaction: discord.Interaction, cup: int) -> None:
        if not await self.staff_only(interaction):
            return

        row = await self.find_cup(interaction, cup)

        if row is None:
            return

        await interaction.response.defer(ephemeral=True)

        for kind in ("signup", "bracket"):
            old = await self.fetch_post(cup, kind)

            if old is not None:
                try:
                    await old.delete()
                except discord.HTTPException:
                    pass

        embed, png = await asyncio.to_thread(build_signup, cup)
        open_ = row["status"] == "registration"
        sent = await interaction.channel.send(
            embed=embed, view=signup_view(cup) if open_ else None, **attach(png, "minicup.png")
        )
        await asyncio.to_thread(minicup.set_post, cup, "signup", sent.channel.id, sent.id)

        if await asyncio.to_thread(minicup.has_bracket, cup):
            await self.post_bracket(cup, interaction.channel)

        await reply(interaction, EmbedFactory.success("Posted", "The message is in this channel."))

    @post.autocomplete("cup")
    async def _post_ac(self, interaction, current):
        return await self.cup_autocomplete(interaction, current)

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

        if removed:
            await self.refresh_signup(cup)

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

        await interaction.response.defer(ephemeral=True)

        try:
            count = await asyncio.to_thread(
                minicup.redraw if redo else minicup.draw, cup
            )
        except minicup.MinicupError as error:
            await reply(interaction, EmbedFactory.error("Cannot Draw", str(error)))
            return

        await self.refresh_signup(cup)
        await self.post_bracket(cup, interaction.channel)
        post = await asyncio.to_thread(minicup.get_post, cup, "bracket")
        rounds = await asyncio.to_thread(minicup.total_rounds, cup)
        link = (
            f"\n[Open the bracket](https://discord.com/channels/{interaction.guild_id}/"
            f"{post['channel_id']}/{post['message_id']})"
            if post else ""
        )
        await reply(
            interaction,
            EmbedFactory.success(
                "Bracket Drawn",
                f"{count} players, {rounds} round(s), random seeds. The bracket message is posted "
                f"and updates with every result.{link}",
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
        await self.refresh_bracket(cup, interaction.channel)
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
        await self.refresh_bracket(cup, interaction.channel)

        if champion is not None:
            await self.refresh_signup(cup)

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
        await self.refresh_signup(cup)

        if await asyncio.to_thread(minicup.has_bracket, cup):
            await self.refresh_bracket(cup)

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
