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
BEST_OF_CHOICES = [app_commands.Choice(name=f"Best of {n}", value=n) for n in minicup.BEST_OF]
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


STATUS_WORDS = {
    "registration": "Registration open",
    "ongoing": "In progress",
    "finished": "Finished",
    "cancelled": "Cancelled",
}

RULES = (
    "1. Stable client only\n"
    "2. Be on time: you have 10 minutes to get into the lobby\n"
    "3. Type `.ready` when the autohost asks for it\n"
    "4. Follow the bot's instructions"
)


def channel_mention(channel_id: int | None) -> str:
    return f"<#{channel_id}>" if channel_id else "its thread"


def stats_lines(tid: int, who: dict[int, str], texts: dict[int, tuple[int, str]]) -> list[str]:
    """What happened in a finished cup: the numbers, the final, the closest match, the biggest upset."""

    played = [
        m for m in minicup.matches(tid)
        if m["winner"] is not None and m["player_a"] is not None and m["player_b"] is not None
    ]
    rounds = minicup.total_rounds(tid)
    maps = sum((m["score_a"] or 0) + (m["score_b"] or 0) for m in played)
    head = f"**{len(who)}** players · **{len(played)}** matches"
    lines = [head + (f" · **{maps}** maps" if maps else "")]

    def show(m) -> str:
        win = m["winner"]
        lose = m["player_b"] if win == m["player_a"] else m["player_a"]
        left, right = (
            (m["score_a"], m["score_b"]) if win == m["player_a"] else (m["score_b"], m["score_a"])
        )
        score = f" {left}-{right} " if left is not None else " beat "

        return f"**{who.get(win, '?')}**{score}{who.get(lose, '?')}"

    final = next((m for m in played if m["round"] == rounds), None)

    if final is not None:
        lines.append(f"Final: {show(final)}")

    scored = [m for m in played if m["score_a"] is not None and m["score_b"] is not None]

    if scored:
        close = min(scored, key=lambda m: (abs(m["score_a"] - m["score_b"]), -m["round"]))
        lines.append(f"Closest match: {minicup.stage_of(tid, close['round'])}, {show(close)}")

    best = None

    for m in played:
        win = m["winner"]
        lose = m["player_b"] if win == m["player_a"] else m["player_a"]

        if win in texts and lose in texts:
            gap = texts[lose][0] - texts[win][0]

            if gap > 0 and (best is None or gap > best[0]):
                best = (gap, m)

    if best is not None:
        lines.append(f"Biggest upset: {show(best[1])} (by {best[0]} skill rating)")

    return lines


def build_signup_embed(tid: int, with_image: bool = False) -> discord.Embed:
    """The main message of a cup: info, rules and players; after the draw also the progress."""

    with db.connect() as conn:
        cup = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tid,)).fetchone()

    lineup = minicup.players(tid)
    texts = rating_texts([r["osu_id"] for r in lineup])
    who = {r["osu_id"]: r["osu_username"] for r in lineup}
    status = cup["status"]
    open_ = status == "registration"
    champion = minicup.champion(tid)
    settings = minicup.config(cup["guild_id"])
    live = status == "ongoing"

    if open_:
        intro = f'Click the **Join** button below to sign up for "{cup["name"]}".'
    elif status == "cancelled":
        intro = "This Mini Cup was cancelled."
    elif status == "finished" and champion is not None:
        intro = f"🏆 **{who.get(champion, '?')}** won the Mini Cup! Here is what happened."
    elif status == "finished":
        intro = "This Mini Cup is over."
    else:
        intro = "Sign-up is closed. The bracket below updates after every match."

    embed = discord.Embed(
        title=f"🏆 {cup['name']}",
        description=intro,
        color=GOLD if status in ("registration", "ongoing") else GREY,
    )

    if with_image:
        embed.set_image(url="attachment://minicup.png")

    embed.add_field(name="Bracket", value="Single Elimination", inline=True)
    embed.add_field(name="Matches", value=f"Best of {minicup.best_of(tid)}", inline=True)
    embed.add_field(name="Team Size", value="1", inline=True)
    embed.add_field(name="Participants", value=str(len(lineup)), inline=True)
    embed.add_field(name="Starting", value=stamp(cup["start_date"]), inline=True)
    embed.add_field(name="Status", value=STATUS_WORDS.get(status, status), inline=True)

    if live:
        pending = minicup.open_matches(tid)

        if pending:
            first = min(m["round"] for m in pending)
            shown = [m for m in pending if m["round"] == first][:5]
            lines = []

            for m in shown:
                thread = minicup.get_thread(tid, m["round"], m["slot"])
                lines.append(
                    minicup.match_label(m, who, minicup.total_rounds(tid))
                    + (f" · <#{thread['thread_id']}>" if thread and thread["thread_id"] else "")
                )

            if len(pending) > len(shown):
                lines.append(f"…and {len(pending) - len(shown)} more")

            embed.add_field(
                name=f"▶️ Now playing: {minicup.stage_of(tid, first)}",
                value="\n".join(lines)[:FIELD_LIMIT],
                inline=False,
            )

    if status == "finished" and champion is not None:
        first, second, thirds = minicup.podium(tid)
        podium = [f"🥇 **{who.get(first, '?')}**"]

        if second is not None:
            podium.append(f"🥈 {who.get(second, '?')}")

        if thirds:
            podium.append("🥉 " + ", ".join(who.get(p, "?") for p in thirds))

        embed.add_field(name="🏆 Podium", value="\n".join(podium), inline=False)
        embed.add_field(
            name="📊 Stats", value="\n".join(stats_lines(tid, who, texts))[:FIELD_LIMIT], inline=False
        )

    if status in ("registration", "ongoing"):
        embed.add_field(name="Rules", value="These are the standard rules:\n" + RULES, inline=False)
        embed.add_field(
            name="Information",
            value=(
                "• Counts for the Circuit: the winner gets **+3** points on top.\n"
                "• Random seeds, no player limit, every round is played the same day.\n"
                f"• Every match gets its own thread in "
                f"{channel_mention(settings['matches_channel_id'] if settings else None)}; "
                f"results appear in {channel_mention(settings['results_channel_id'] if settings else None)}.\n"
                "• Wrong result? The other player presses **Dispute** under it and a mod steps in."
            ),
            inline=False,
        )

    if lineup and status in ("registration", "ongoing"):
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
    elif status == "registration":
        embed.add_field(name="🎮 Players", value="Nobody yet. Be the first!", inline=False)

    if status in ("registration", "ongoing"):
        embed.set_footer(text="Skill rating from stored tournament scores (* = still provisional)")
    else:
        embed.set_footer(text="osu!Romania")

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


def files_of(pngs: dict[str, bytes]) -> list[discord.File]:
    return [discord.File(io.BytesIO(data), filename=name) for name, data in pngs.items()]


def build_hub(tid: int) -> tuple[list[discord.Embed], dict[str, bytes]]:
    """
    The one message of a cup: the banner with the info, and under it the
    bracket picture once the cup is drawn. Pictures that cannot be drawn
    are left out (the text still tells everything except the bracket).
    """

    pngs: dict[str, bytes] = {}
    banner = make_png(minicup.banner_png, tid)

    if banner:
        pngs["minicup.png"] = banner

    embeds = [build_signup_embed(tid, with_image=banner is not None)]

    if minicup.has_bracket(tid):
        bracket = make_png(minicup.bracket_png, tid)

        if bracket:
            pngs["bracket.png"] = bracket
            picture = discord.Embed(color=embeds[0].color)
            picture.set_image(url="attachment://bracket.png")
            embeds.append(picture)
        else:
            embeds[0].add_field(
                name="Bracket", value="The picture could not be drawn: use `/minicup bracket`.", inline=False
            )

    return embeds, pngs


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


class ScoreButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"minicup:score:(?P<t>[0-9]+):(?P<r>[0-9]+):(?P<s>[0-9]+)",
):
    def __init__(self, tid: int, round_number: int, slot: int) -> None:
        self.key = (tid, round_number, slot)
        super().__init__(
            discord.ui.Button(
                label="Submit score",
                emoji="📝",
                style=discord.ButtonStyle.primary,
                custom_id=f"minicup:score:{tid}:{round_number}:{slot}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["t"]), int(match["r"]), int(match["s"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.client.get_cog("Minicup").open_score(interaction, *self.key)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        await report_error(interaction, error)


class DisputeButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"minicup:dispute:(?P<t>[0-9]+):(?P<r>[0-9]+):(?P<s>[0-9]+)",
):
    def __init__(self, tid: int, round_number: int, slot: int) -> None:
        self.key = (tid, round_number, slot)
        super().__init__(
            discord.ui.Button(
                label="Dispute",
                emoji="⚠️",
                style=discord.ButtonStyle.danger,
                custom_id=f"minicup:dispute:{tid}:{round_number}:{slot}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["t"]), int(match["r"]), int(match["s"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.client.get_cog("Minicup").do_dispute(interaction, *self.key)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        await report_error(interaction, error)


def one_button_view(button: discord.ui.DynamicItem) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(button)

    return view


class ScoreModal(discord.ui.Modal):
    """The form of the Submit score button: the maps each player won."""

    def __init__(self, key: tuple[int, int, int], name_a: str, name_b: str, best_of: int) -> None:
        super().__init__(title="Submit match score", timeout=600)
        self.key = key
        need = minicup.wins_needed(best_of)
        self.first = discord.ui.TextInput(
            label=name_a[:45], placeholder=f"Maps won (best of {best_of}: the winner has {need})",
            min_length=1, max_length=2,
        )
        self.second = discord.ui.TextInput(
            label=name_b[:45], placeholder="Maps won", min_length=1, max_length=2,
        )
        self.add_item(self.first)
        self.add_item(self.second)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.client.get_cog("Minicup").submit_score(
            interaction, *self.key, self.first.value, self.second.value
        )

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        await report_error(interaction, error)


def signup_view(tid: int, open_: bool = True) -> discord.ui.View | None:
    """Join and Leave while sign-up is open; the website links always (when the site is public)."""

    view = discord.ui.View(timeout=None)

    if open_:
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

    return view if view.children else None


def is_staff(member) -> bool:
    return isinstance(member, discord.Member) and (
        member.guild_permissions.administrator or bool(member_staff_brackets(member))
    )


RED = 0xE74C3C


def build_result_embed(tid: int, round_number: int, slot: int) -> discord.Embed:
    """The message in the results channel (also shows a dispute or a removed result)."""

    with db.connect() as conn:
        cup = conn.execute("SELECT * FROM tournaments WHERE id = ?", (tid,)).fetchone()

    who = minicup.names(tid)
    m = minicup.get_match(tid, round_number, slot)
    row = minicup.get_thread(tid, round_number, slot)
    stage = minicup.stage_of(tid, round_number)
    embed = discord.Embed(title=f"{cup['name']} · {stage} #{slot}", color=GOLD)

    if m is None or m["winner"] is None:
        embed.color = GREY
        embed.description = (
            f"{who.get(m['player_a'], '?')} vs {who.get(m['player_b'], '?')}\n"
            "The result was removed by a mod. The match is played again."
            if m else "This match no longer exists."
        )

        return embed

    win = m["winner"]
    lose = m["player_b"] if win == m["player_a"] else m["player_a"]
    left, right = (m["score_a"], m["score_b"]) if win == m["player_a"] else (m["score_b"], m["score_a"])
    embed.description = (
        f"🏆 **{who.get(win, '?')}**  {left}–{right}  {who.get(lose, '?')}"
        if left is not None else f"🏆 **{who.get(win, '?')}** won against {who.get(lose, '?')}"
    )

    if row is not None and row["thread_id"]:
        embed.add_field(name="Match thread", value=f"<#{row['thread_id']}>", inline=True)

    if row is not None and row["corrected"]:
        by = "✏️ Corrected by a mod"
    elif row is not None and row["submitted_by"]:
        by = f"Submitted by <@{row['submitted_by']}>"
    else:
        by = "Entered by a mod"

    embed.add_field(name="Result", value=by, inline=True)

    if row is not None and row["disputed_by"]:
        embed.color = RED
        embed.add_field(
            name="⚠️ Disputed",
            value=f"<@{row['disputed_by']}> says this result is wrong. A mod will look at it in the match thread.",
            inline=False,
        )

    return embed


def build_match_embed(tid: int, m, who: dict[int, str], results_id: int | None) -> discord.Embed:
    """The first message of a match thread: what to do and how to send the result."""

    stage = minicup.stage_of(tid, m["round"])
    best = minicup.best_of(tid)
    need = minicup.wins_needed(best)
    embed = discord.Embed(
        title=f"{stage} #{m['slot']}: {who.get(m['player_a'], '?')} vs {who.get(m['player_b'], '?')}",
        description=f"**Best of {best}**: the first player to win **{need}** maps wins the match.",
        color=GOLD,
    )

    if m["when_utc"]:
        embed.add_field(name="Match time", value=stamp(m["when_utc"]), inline=False)

    embed.add_field(
        name="Before the match",
        value=(
            "Say hi here and agree on a time if the round has no start time yet. "
            "Share your in-game name with your opponent.\n\n"
            "These are the standard rules:\n" + RULES
        ),
        inline=False,
    )
    embed.add_field(
        name="When the match is over",
        value=(
            "Either player presses **Submit score** below and enters the maps each player won. "
            f"The result is posted in {channel_mention(results_id)}."
        ),
        inline=False,
    )
    embed.add_field(
        name="Wrong result?",
        value=(
            f"The other player presses **Dispute** under the result in {channel_mention(results_id)}. "
            "A mod will come to this thread to sort it out."
        ),
        inline=False,
    )

    return embed


class Minicup(commands.Cog):
    group = app_commands.Group(
        name="minicup",
        description="Monthly 1v1 Mini Cups: sign up, bracket and results.",
        guild_ids=[GUILD_ID],
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.locks: dict[int, asyncio.Lock] = {}

    async def cog_load(self) -> None:
        # The buttons keep working after a restart: the custom_id says which cup and match.
        self.bot.add_dynamic_items(JoinButton, LeaveButton, ScoreButton, DisputeButton)

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        # Without this a failure after the command was acknowledged leaves
        # Discord showing "thinking…" forever.
        await report_error(interaction, error)

    def lock(self, tid: int) -> asyncio.Lock:
        """One thing at a time per cup, so two results never create the same thread twice."""

        return self.locks.setdefault(tid, asyncio.Lock())

    # ---------------- messages ----------------

    async def channel_of(self, channel_id: int | None):
        if not channel_id:
            return None

        try:
            return self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return None

    async def fetch_post(self, tid: int, kind: str):
        post = await asyncio.to_thread(minicup.get_post, tid, kind)

        if post is None:
            return None

        channel = await self.channel_of(post["channel_id"])

        if channel is None:
            return None

        try:
            return await channel.fetch_message(post["message_id"])
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return None

    async def refresh_hub(self, tid: int) -> None:
        """Bring the cup's message up to date: info, rules, players, bracket, results."""

        message = await self.fetch_post(tid, "signup")

        if message is None:
            return

        try:
            embeds, pngs = await asyncio.to_thread(build_hub, tid)
            cup = await asyncio.to_thread(
                lambda: minicup.get_cup(tid, message.guild.id if message.guild else GUILD_ID)
            )
            open_ = cup is not None and cup["status"] == "registration"
            await message.edit(
                embeds=embeds, attachments=files_of(pngs), view=signup_view(tid, open_)
            )
        except discord.HTTPException as error:
            print(f"[minicup] could not update the message of cup {tid}: {error!r}")

    # ---------------- match threads, scores, disputes ----------------

    async def ensure_threads(
        self, tid: int, guild_id: int, *, report_off: bool = False
    ) -> list[str]:
        """A thread for every match that has both players and none yet. Returns problems to show."""

        cfg = await asyncio.to_thread(minicup.config, guild_id)

        if cfg is None or not cfg["matches_channel_id"]:
            return (
                ["Match threads are off: an admin has to run `/minicup setup` first."]
                if report_off else []
            )

        channel = await self.channel_of(cfg["matches_channel_id"])

        if channel is None:
            return ["The matches channel is gone. Run `/minicup setup` again."]

        who = await asyncio.to_thread(minicup.names, tid)
        pending = await asyncio.to_thread(minicup.open_matches, tid)
        ids = await asyncio.to_thread(
            minicup.discord_ids, [x for m in pending for x in (m["player_a"], m["player_b"])]
        )
        notes: list[str] = []

        for m in pending:
            row = await asyncio.to_thread(minicup.get_thread, tid, m["round"], m["slot"])

            if row is not None and row["thread_id"]:
                continue

            try:
                stage = await asyncio.to_thread(minicup.stage_of, tid, m["round"])
                thread = await channel.create_thread(
                    name=f"{stage} #{m['slot']} · {who.get(m['player_a'], '?')} vs {who.get(m['player_b'], '?')}"[:100],
                    type=discord.ChannelType.public_thread,
                    auto_archive_duration=1440,
                    reason="Mini Cup match",
                )
                await asyncio.to_thread(
                    minicup.save_thread, tid, m["round"], m["slot"], thread_id=thread.id
                )
                await self.post_match_start(thread, tid, m, who, ids, cfg)
            except discord.Forbidden:
                notes.append(
                    f"I may not create threads in {channel.mention}. It needs **Create Public Threads**, "
                    "**Send Messages in Threads** and **Manage Threads** for me."
                )
                break
            except discord.HTTPException as error:
                notes.append(f"A match thread could not be created (HTTP {error.status}).")

        return notes

    async def post_match_start(self, thread, tid: int, m, who, ids, cfg) -> None:
        """The first message of a thread: pings, how it works, and the Submit score button."""

        embed = build_match_embed(tid, m, who, cfg["results_channel_id"] if cfg else None)
        pings = " ".join(
            f"<@{ids[p]}>" if p in ids else f"**{who.get(p, '?')}**"
            for p in (m["player_a"], m["player_b"])
        )
        sent = await thread.send(
            content=f"{pings}\nYour match is ready. Good luck!",
            embed=embed,
            view=one_button_view(ScoreButton(tid, m["round"], m["slot"])),
            allowed_mentions=discord.AllowedMentions(users=True),
        )
        await asyncio.to_thread(
            minicup.save_thread, tid, m["round"], m["slot"], start_message_id=sent.id
        )

    async def drop_thread(self, tid: int, round_number: int, slot: int, *, keep_row: bool = False) -> None:
        row = await asyncio.to_thread(minicup.get_thread, tid, round_number, slot)

        if row is None:
            return

        thread = await self.channel_of(row["thread_id"])

        if thread is not None:
            try:
                await thread.delete()
            except discord.HTTPException:
                pass

        if not keep_row:
            await asyncio.to_thread(minicup.delete_thread_row, tid, round_number, slot)

    async def drop_all_threads(self, tid: int) -> None:
        for row in await asyncio.to_thread(minicup.threads, tid):
            await self.drop_thread(tid, row["round"], row["slot"])

    async def post_result(self, guild_id: int, tid: int, round_number: int, slot: int) -> None:
        """Send or update the result message in the results channel."""

        cfg = await asyncio.to_thread(minicup.config, guild_id)
        channel = await self.channel_of(cfg["results_channel_id"]) if cfg else None

        if channel is None:
            return

        embed = await asyncio.to_thread(build_result_embed, tid, round_number, slot)
        row = await asyncio.to_thread(minicup.get_thread, tid, round_number, slot)
        match = await asyncio.to_thread(minicup.get_match, tid, round_number, slot)
        # The button is only there while a result stands and nobody disputed it yet.
        open_dispute = (
            match is not None and match["winner"] is not None
            and not (row and row["disputed_by"])
        )
        view = one_button_view(DisputeButton(tid, round_number, slot)) if open_dispute else None
        old = None

        if row is not None and row["result_message_id"]:
            old_channel = await self.channel_of(row["result_channel_id"])

            if old_channel is not None:
                try:
                    old = await old_channel.fetch_message(row["result_message_id"])
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    old = None

        try:
            if old is not None:
                await old.edit(embed=embed, view=view)
            else:
                sent = await channel.send(embed=embed, view=view)
                await asyncio.to_thread(
                    minicup.save_thread, tid, round_number, slot,
                    result_channel_id=sent.channel.id, result_message_id=sent.id,
                )
        except discord.HTTPException as error:
            print(f"[minicup] could not post the result: {error!r}")

    async def finish_thread(self, tid: int, round_number: int, slot: int) -> None:
        """After a result: remove the button, say what was entered, close the thread."""

        row = await asyncio.to_thread(minicup.get_thread, tid, round_number, slot)
        thread = await self.channel_of(row["thread_id"]) if row else None

        if thread is None:
            return

        match = await asyncio.to_thread(minicup.get_match, tid, round_number, slot)
        who = await asyncio.to_thread(minicup.names, tid)

        try:
            if row["start_message_id"]:
                start = await thread.fetch_message(row["start_message_id"])
                await start.edit(view=None)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass

        win = match["winner"]
        lose = match["player_b"] if win == match["player_a"] else match["player_a"]
        left, right = (
            (match["score_a"], match["score_b"]) if win == match["player_a"]
            else (match["score_b"], match["score_a"])
        )
        score = f" {left}–{right} against " if left is not None else " won against "
        text = f"{'✏️ A mod corrected the result: ' if row['corrected'] else '✅ Result: '}**{who.get(win, '?')}**{score}{who.get(lose, '?')}."

        try:
            await thread.send(text + " Thanks for playing!")
            await thread.edit(archived=True)
        except discord.HTTPException:
            pass

    async def after_result(
        self, guild_id: int, tid: int, round_number: int, slot: int,
        *, submitter: int | None, corrected: bool = False,
    ) -> list[str]:
        """Everything that follows a result. Call with the cup's lock held."""

        await asyncio.to_thread(
            minicup.save_thread, tid, round_number, slot,
            submitted_by=submitter, disputed_by=None, corrected=int(corrected),
        )
        await self.post_result(guild_id, tid, round_number, slot)
        await self.finish_thread(tid, round_number, slot)
        notes = await self.ensure_threads(tid, guild_id)
        await self.refresh_hub(tid)
        champion = await asyncio.to_thread(minicup.champion, tid)
        rounds = await asyncio.to_thread(minicup.total_rounds, tid)

        if champion is not None and round_number == rounds and not corrected:
            await self.announce_champion(guild_id, tid)

        return notes

    async def announce_champion(self, guild_id: int, tid: int) -> None:
        cfg = await asyncio.to_thread(minicup.config, guild_id)
        channel = await self.channel_of(cfg["results_channel_id"]) if cfg else None

        if channel is None:
            return

        who = await asyncio.to_thread(minicup.names, tid)
        first, second, thirds = await asyncio.to_thread(minicup.podium, tid)
        lines = [f"🥇 **{who.get(first, '?')}**"]

        if second is not None:
            lines.append(f"🥈 {who.get(second, '?')}")

        if thirds:
            lines.append("🥉 " + ", ".join(who.get(p, "?") for p in thirds))

        with db.connect() as conn:
            cup = conn.execute("SELECT name FROM tournaments WHERE id = ?", (tid,)).fetchone()

        post = await asyncio.to_thread(minicup.get_post, tid, "signup")
        link = (
            f"\n[Bracket and stats](https://discord.com/channels/{guild_id}/{post['channel_id']}/{post['message_id']})"
            if post else ""
        )

        try:
            await channel.send(
                embed=discord.Embed(
                    title=f"🏆 {cup['name']} is over",
                    description="\n".join(lines) + link,
                    color=GOLD,
                )
            )
        except discord.HTTPException:
            pass

    async def open_score(self, interaction: discord.Interaction, tid: int, round_number: int, slot: int) -> None:
        """Submit score button: ask for the maps each player won."""

        m = await asyncio.to_thread(minicup.get_match, tid, round_number, slot)

        if m is None or m["player_a"] is None or m["player_b"] is None:
            await reply(interaction, EmbedFactory.error("Not Ready", "This match is not ready yet."))
            return

        if m["winner"] is not None:
            await reply(
                interaction,
                EmbedFactory.error(
                    "Already Submitted",
                    "This match has a result. If it is wrong, press **Dispute** under it in the results channel.",
                ),
            )
            return

        account = await asyncio.to_thread(lambda: _account(interaction.user.id))

        if not (is_staff(interaction.user) or (account and account["osu_id"] in (m["player_a"], m["player_b"]))):
            await reply(
                interaction,
                EmbedFactory.error("Not Your Match", "Only the two players and the staff can submit this score."),
            )
            return

        who = await asyncio.to_thread(minicup.names, tid)
        best = await asyncio.to_thread(minicup.best_of, tid)
        await interaction.response.send_modal(
            ScoreModal((tid, round_number, slot), who.get(m["player_a"], "Player 1"), who.get(m["player_b"], "Player 2"), best)
        )

    async def submit_score(
        self, interaction: discord.Interaction, tid: int, round_number: int, slot: int,
        text_a: str, text_b: str,
    ) -> None:
        await interaction.response.defer(ephemeral=True)

        try:
            score_a, score_b = int(text_a.strip()), int(text_b.strip())
        except ValueError:
            await reply(interaction, EmbedFactory.error("Invalid Score", "Write the maps each player won as numbers."))
            return

        m = await asyncio.to_thread(minicup.get_match, tid, round_number, slot)

        if m is None or m["player_a"] is None or m["player_b"] is None:
            await reply(interaction, EmbedFactory.error("Not Ready", "This match is not ready yet."))
            return

        account = await asyncio.to_thread(lambda: _account(interaction.user.id))
        is_player = bool(account) and account["osu_id"] in (m["player_a"], m["player_b"])

        if not (is_player or is_staff(interaction.user)):
            await reply(interaction, EmbedFactory.error("Not Your Match", "Only the two players and the staff can submit this score."))
            return

        best = await asyncio.to_thread(minicup.best_of, tid)

        try:
            side = minicup.check_score(best, score_a, score_b)
        except minicup.MinicupError as error:
            await reply(interaction, EmbedFactory.error("Check The Score", str(error)))
            return

        winner = m["player_a"] if side == 0 else m["player_b"]

        async with self.lock(tid):
            fresh = await asyncio.to_thread(minicup.get_match, tid, round_number, slot)

            if fresh["winner"] is not None:
                await reply(interaction, EmbedFactory.error("Already Submitted", "Someone just sent the result of this match."))
                return

            try:
                await asyncio.to_thread(
                    minicup.record_result, tid, round_number, slot, winner, score_a, score_b
                )
            except minicup.MinicupError as error:
                await reply(interaction, EmbedFactory.error("Cannot Save", str(error)))
                return

            await self.after_result(
                interaction.guild_id, tid, round_number, slot,
                submitter=interaction.user.id if is_player else None,
            )

        who = await asyncio.to_thread(minicup.names, tid)
        await reply(
            interaction,
            EmbedFactory.success(
                "Result Saved",
                f"**{who.get(winner, '?')}** won {max(score_a, score_b)}-{min(score_a, score_b)}. "
                "Your opponent can dispute the result if it is wrong.",
            ),
        )

    async def do_dispute(self, interaction: discord.Interaction, tid: int, round_number: int, slot: int) -> None:
        """Dispute button: call a mod to the match thread."""

        row = await asyncio.to_thread(minicup.get_thread, tid, round_number, slot)
        m = await asyncio.to_thread(minicup.get_match, tid, round_number, slot)

        if m is None or m["winner"] is None:
            await reply(interaction, EmbedFactory.error("Nothing To Dispute", "This match has no result right now."))
            return

        account = await asyncio.to_thread(lambda: _account(interaction.user.id))
        is_player = bool(account) and account["osu_id"] in (m["player_a"], m["player_b"])

        if not (is_player or is_staff(interaction.user)):
            await reply(interaction, EmbedFactory.error("Not Your Match", "Only the players of this match can dispute the result."))
            return

        if row is not None and row["disputed_by"]:
            await reply(interaction, EmbedFactory.info("Already Disputed", "A mod has already been called."))
            return

        if row is not None and row["submitted_by"] == interaction.user.id:
            await reply(
                interaction,
                EmbedFactory.error(
                    "You Sent This Result",
                    "You entered this score yourself. If it was a mistake, ask a mod in the match thread.",
                ),
            )
            return

        await interaction.response.defer(ephemeral=True)
        await asyncio.to_thread(
            minicup.save_thread, tid, round_number, slot, disputed_by=interaction.user.id
        )
        await self.post_result(interaction.guild_id, tid, round_number, slot)
        cfg = await asyncio.to_thread(minicup.config, interaction.guild_id)
        role = f"<@&{cfg['mod_role_id']}>" if cfg and cfg["mod_role_id"] else "Mods"
        ids = await asyncio.to_thread(minicup.discord_ids, [m["player_a"], m["player_b"]])
        pings = " ".join(f"<@{i}>" for i in ids.values())
        thread = await self.channel_of(row["thread_id"]) if row else None
        target = thread or interaction.channel
        note = (
            f"{role} {pings}\n⚠️ {interaction.user.mention} disputes the result of this match. "
            "Both players: tell the mod what happened here (screenshots help)."
        )

        try:
            if thread is not None:
                await thread.edit(archived=False)

            await target.send(
                note,
                allowed_mentions=discord.AllowedMentions(users=True, roles=True),
            )
        except discord.HTTPException as error:
            print(f"[minicup] could not call the mods: {error!r}")

        await reply(
            interaction,
            EmbedFactory.success(
                "Mod Called",
                f"A mod was called in {thread.mention}." if thread is not None else "The mods were called.",
            ),
        )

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
            await self.refresh_hub(cup)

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
            await self.refresh_hub(cup)

    # ---------------- helpers ----------------

    async def staff_only(self, interaction: discord.Interaction) -> bool:
        if is_staff(interaction.user):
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
        best_of="How long every match is (default: best of 7).",
    )
    @app_commands.choices(best_of=BEST_OF_CHOICES)
    async def create(
        self,
        interaction: discord.Interaction,
        date: str,
        name: str | None = None,
        best_of: int = minicup.DEFAULT_BEST_OF,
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

        await interaction.response.defer()
        title = (name or "").strip() or f"Mini Cup #{await asyncio.to_thread(minicup.next_number, interaction.guild_id)}"
        tid = await asyncio.to_thread(
            minicup.create_cup, interaction.guild_id, title[:80], start, interaction.user.id, best_of
        )
        embeds, pngs = await asyncio.to_thread(build_hub, tid)
        message = await interaction.followup.send(
            embeds=embeds, view=signup_view(tid), wait=True, files=files_of(pngs)
        )
        await asyncio.to_thread(minicup.set_post, tid, "signup", message.channel.id, message.id)
        cfg = await asyncio.to_thread(minicup.config, interaction.guild_id)

        if cfg is None:
            await interaction.followup.send(
                embed=EmbedFactory.info(
                    "One More Step",
                    "Match threads and results are not set up yet. An admin can run "
                    "`/minicup setup` before the draw.",
                ),
                ephemeral=True,
            )

    @group.command(
        name="post",
        description="Post the message of a Mini Cup again, with its bracket and threads (staff).",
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

        await asyncio.to_thread(minicup.delete_post, cup, "bracket")
        embeds, pngs = await asyncio.to_thread(build_hub, cup)
        open_ = row["status"] == "registration"
        sent = await interaction.channel.send(
            embeds=embeds, view=signup_view(cup, open_), files=files_of(pngs)
        )
        await asyncio.to_thread(minicup.set_post, cup, "signup", sent.channel.id, sent.id)
        notes: list[str] = []

        if row["status"] == "ongoing":
            async with self.lock(cup):
                notes = await self.ensure_threads(cup, interaction.guild_id, report_off=True)
                await self.refresh_hub(cup)

        await reply(
            interaction,
            EmbedFactory.success("Posted", "The message is in this channel." + "".join(f"\n{n}" for n in notes)),
        )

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
            await self.refresh_hub(cup)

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

        async with self.lock(cup):
            try:
                if redo:
                    # the old threads belong to the old bracket
                    count = await asyncio.to_thread(minicup.redraw, cup)
                    await self.drop_all_threads(cup)
                else:
                    count = await asyncio.to_thread(minicup.draw, cup)
            except minicup.MinicupError as error:
                await reply(interaction, EmbedFactory.error("Cannot Draw", str(error)))
                return

            await self.refresh_hub(cup)
            notes = await self.ensure_threads(cup, interaction.guild_id, report_off=True)
            await self.refresh_hub(cup)

        post = await asyncio.to_thread(minicup.get_post, cup, "signup")
        rounds = await asyncio.to_thread(minicup.total_rounds, cup)
        link = (
            f"\n[Open the message](https://discord.com/channels/{interaction.guild_id}/"
            f"{post['channel_id']}/{post['message_id']})"
            if post else ""
        )
        made = len(await asyncio.to_thread(minicup.threads, cup))
        await reply(
            interaction,
            EmbedFactory.success(
                "Bracket Drawn",
                f"{count} players, {rounds} round(s), random seeds. The bracket is now in the Mini Cup "
                f"message and updates with every result. {made} match thread(s) created.{link}"
                + "".join(f"\n⚠️ {n}" for n in notes),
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
        await self.refresh_hub(cup)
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

        async with self.lock(cup):
            before = await asyncio.to_thread(minicup.get_match, cup, round_number, slot)
            corrected = before is not None and before["winner"] is not None

            try:
                done = await asyncio.to_thread(
                    minicup.record_result, cup, round_number, slot, winner_id, score_a, score_b, mp_id
                )
            except minicup.MinicupError as error:
                await reply(interaction, EmbedFactory.error("Cannot Save", str(error)))
                return

            thread_notes = await self.after_result(
                interaction.guild_id, cup, round_number, slot, submitter=None, corrected=corrected
            )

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
        notes.extend(thread_notes)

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

    @group.command(
        name="setup",
        description="Choose the channels for match threads and results (admin).",
    )
    @app_commands.describe(
        matches="Channel where every match gets its own thread.",
        results="Channel where the results are posted.",
        mod_role="Role that is called when a result is disputed.",
    )
    async def setup_channels(
        self,
        interaction: discord.Interaction,
        matches: discord.TextChannel,
        results: discord.TextChannel,
        mod_role: discord.Role | None = None,
    ) -> None:
        member = interaction.user

        if not (isinstance(member, discord.Member) and member.guild_permissions.administrator):
            await reply(interaction, EmbedFactory.error("Missing Permission", "Only administrators can do this."))
            return

        await asyncio.to_thread(
            minicup.set_config, interaction.guild_id, matches.id, results.id, mod_role.id if mod_role else None
        )
        problems = []
        me = interaction.guild.me if interaction.guild else None

        if me is not None:
            have = matches.permissions_for(me)

            for flag, label in (
                ("view_channel", "View Channel"),
                ("create_public_threads", "Create Public Threads"),
                ("send_messages_in_threads", "Send Messages in Threads"),
                ("manage_threads", "Manage Threads"),
            ):
                if not getattr(have, flag):
                    problems.append(f"{matches.mention}: I need **{label}**.")

            have = results.permissions_for(me)

            for flag, label in (
                ("view_channel", "View Channel"),
                ("send_messages", "Send Messages"),
                ("embed_links", "Embed Links"),
            ):
                if not getattr(have, flag):
                    problems.append(f"{results.mention}: I need **{label}**.")

        text = (
            f"Match threads: {matches.mention}\nResults: {results.mention}\n"
            f"Mod role: {mod_role.mention if mod_role else 'none (disputes say \"Mods\" without a ping)'}"
        )

        if problems:
            text += "\n\n⚠️ Fix these permissions first:\n" + "\n".join(problems)

        await reply(interaction, EmbedFactory.success("Mini Cup Channels Saved", text))

    @group.command(name="bestof", description="Change how long the matches of a Mini Cup are (staff).")
    @app_commands.describe(cup="The Mini Cup.", length="Best of how many maps.")
    @app_commands.choices(length=BEST_OF_CHOICES)
    async def bestof(self, interaction: discord.Interaction, cup: int, length: int) -> None:
        if not await self.staff_only(interaction):
            return

        row = await self.find_cup(interaction, cup)

        if row is None:
            return

        if row["status"] in ("finished", "cancelled") or await asyncio.to_thread(minicup.has_results, cup):
            await reply(
                interaction,
                EmbedFactory.error("Too Late", "The match length cannot change once a result is entered."),
            )
            return

        await interaction.response.defer(ephemeral=True)
        await asyncio.to_thread(minicup.set_best_of, cup, length)
        await self.refresh_hub(cup)
        await reply(interaction, EmbedFactory.success("Saved", f"**{row['name']}** is now best of {length}."))

    @bestof.autocomplete("cup")
    async def _bestof_ac(self, interaction, current):
        return await self.cup_autocomplete(interaction, current)

    @group.command(
        name="reopen",
        description="Take a result back so the match can be played or entered again (staff).",
    )
    @app_commands.describe(cup="The Mini Cup.", match="The match.")
    async def reopen(self, interaction: discord.Interaction, cup: int, match: str) -> None:
        if not await self.staff_only(interaction):
            return

        row = await self.find_cup(interaction, cup)

        if row is None:
            return

        try:
            round_number, slot = (int(x) for x in match.split(":"))
        except ValueError:
            await reply(interaction, EmbedFactory.error("Pick From The List", "Choose the match from the suggestions."))
            return

        await interaction.response.defer(ephemeral=True)

        async with self.lock(cup):
            try:
                following = await asyncio.to_thread(minicup.clear_result, cup, round_number, slot)
            except minicup.MinicupError as error:
                await reply(interaction, EmbedFactory.error("Cannot Reopen", str(error)))
                return

            if following is not None:
                # the winner left the next match, so its thread is no longer right
                await self.drop_thread(cup, *following)

            await asyncio.to_thread(
                minicup.save_thread, cup, round_number, slot,
                submitted_by=None, disputed_by=None, corrected=0,
            )
            await self.post_result(interaction.guild_id, cup, round_number, slot)
            thread_row = await asyncio.to_thread(minicup.get_thread, cup, round_number, slot)
            thread = await self.channel_of(thread_row["thread_id"]) if thread_row else None

            if thread is not None:
                m = await asyncio.to_thread(minicup.get_match, cup, round_number, slot)
                who = await asyncio.to_thread(minicup.names, cup)
                ids = await asyncio.to_thread(minicup.discord_ids, [m["player_a"], m["player_b"]])
                cfg = await asyncio.to_thread(minicup.config, interaction.guild_id)

                try:
                    await thread.edit(archived=False)
                    await self.post_match_start(thread, cup, m, who, ids, cfg)
                except discord.HTTPException:
                    pass
            elif thread_row is not None:
                await asyncio.to_thread(minicup.save_thread, cup, round_number, slot, thread_id=None)
                await self.ensure_threads(cup, interaction.guild_id)

            await self.refresh_hub(cup)

        await reply(
            interaction,
            EmbedFactory.success("Result Removed", "The match is open again. Players can submit the score, or use `/minicup result`."),
        )

    @reopen.autocomplete("cup")
    async def _reopen_cup_ac(self, interaction, current):
        return await self.cup_autocomplete(interaction, current)

    @reopen.autocomplete("match")
    async def _reopen_match_ac(self, interaction: discord.Interaction, current: str):
        cup = _namespace_int(interaction, "cup")

        if cup is None:
            return []

        who = await asyncio.to_thread(minicup.names, cup)
        rounds = await asyncio.to_thread(minicup.total_rounds, cup)
        rows = await asyncio.to_thread(minicup.matches, cup)
        current = current.lower()
        out = []

        for m in rows:
            if m["winner"] is None or m["player_a"] is None or m["player_b"] is None:
                continue

            label = minicup.match_label(m, who, rounds)

            if current in label.lower():
                out.append(app_commands.Choice(name=label[:100], value=f"{m['round']}:{m['slot']}"))

        return out[:25]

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
        await self.refresh_hub(cup)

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
