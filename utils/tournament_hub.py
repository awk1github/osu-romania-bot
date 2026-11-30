"""
The #tournament-hub board: one message made of a header, one card per
active tournament and the latest results of the bracket.

The cards hold what a player needs to decide whether to sign up:
status and deadline, format, team size, rank range, bracket size,
prize pool, lineup, start date and every link. `recent_results` reads
the database; the rest only builds embeds.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

import discord

from utils import scene_stats
from utils import tournaments as db
from utils import tournament_wiki as wiki
from utils.tournament_embed import bracket_size_text, discord_timestamp

MAX_CARDS = 8
MAX_RECENT = 5

# Discord allows 6000 characters over all the embeds of a message.
CHARACTER_BUDGET = 5600

SOON = 48 * 3600  # "closing soon" when less than this is left


# --------------------------------------------------
# RECENT RESULTS
# --------------------------------------------------

@dataclass(slots=True)
class Result:
    tournament_id: int
    name: str
    date: str | None
    winner: str | None


def recent_results(
    guild_id: int,
    bracket: str,
    limit: int = MAX_RECENT,
) -> list[Result]:
    """The latest finished tournaments of a bracket, newest first."""

    results: list[Result] = []

    with db.connect() as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM tournaments
            WHERE guild_id = ? AND status = 'finished'
            ORDER BY COALESCE(start_date, registration_deadline) DESC, id DESC
            """,
            (guild_id,),
        ).fetchall()

        for row in rows:
            if (
                bracket != db.SCENE
                and bracket
                not in db.brackets_for_range(row["rank_min"], row["rank_max"])
            ):
                continue

            info = connection.execute(
                "SELECT winner FROM tournament_wiki WHERE tournament_id = ?",
                (row["id"],),
            ).fetchone()
            winner = (info["winner"] if info else None) or (
                wiki.final_result(connection, row["id"])[0]
            )

            results.append(
                Result(
                    row["id"],
                    row["name"],
                    row["start_date"] or row["registration_deadline"],
                    winner,
                )
            )

            if len(results) >= limit:
                break

    return results


# --------------------------------------------------
# EMBEDS
# --------------------------------------------------

def status_of(
    row,
    now: datetime | None = None,
) -> tuple[str, str, discord.Color]:
    """(emoji, one line, colour) for a tournament's status."""

    now = now or datetime.now(timezone.utc)

    if row["status"] == "ongoing":
        return "▶️", "**Ongoing**: registration is closed", (
            discord.Color.blue()
        )

    deadline = datetime.fromisoformat(row["registration_deadline"])

    if deadline <= now:
        return "🔴", "**Registration closed**", discord.Color.red()

    when = discord_timestamp(row["registration_deadline"], "R")
    full = discord_timestamp(row["registration_deadline"], "f")

    if (deadline - now).total_seconds() < SOON:
        return "🟠", f"**Registration closes {when}** ({full})", (
            discord.Color.orange()
        )

    return "🟢", f"**Registration open**: closes {when} ({full})", (
        discord.Color.green()
    )


def links_of(row, post_url: str | None) -> str:
    links = []

    for label, url in (
        ("Announcement", post_url),
        ("Forum", row["forum_url"]),
        ("Main Sheet", row["sheet_url"]),
        ("Discord", row["discord_url"]),
        ("Sign up", row["signup_url"]),
    ):
        if url:
            links.append(f"[{label}]({url})")

    return " · ".join(links)


def card(item: db.HubItem, now: datetime | None = None) -> discord.Embed:
    row = item.row
    emoji, line, color = status_of(row, now)
    description = [line]

    if row["beginner_friendly"]:
        description.append("🌱 Beginner friendly")

    embed = discord.Embed(
        title=f"{emoji} {row['name']}"[:256],
        url=item.post_url,
        description="\n".join(description),
        color=color,
    )

    noun = "players" if row["team_size"] == 1 else "teams"

    embed.add_field(name="Format", value=row["format"][:200], inline=True)
    embed.add_field(
        name="Team size", value=str(row["team_size"]), inline=True
    )
    embed.add_field(
        name="Rank range",
        value=db.format_rank_range(row["rank_min"], row["rank_max"]),
        inline=True,
    )

    bracket = bracket_size_text(row)

    if bracket:
        embed.add_field(name="Bracket size", value=bracket, inline=True)

    embed.add_field(
        name="Lineup",
        value=(
            f"{item.lineup_count} {noun}"
            if item.lineup_count
            else "not announced yet"
        ),
        inline=True,
    )

    if row["start_date"]:
        embed.add_field(
            name="Started" if row["status"] == "ongoing" else "Starts",
            value=discord_timestamp(row["start_date"], "R"),
            inline=True,
        )

    if row["prize_pool"]:
        embed.add_field(
            name="🎁 Prize pool",
            value=row["prize_pool"][:300],
            inline=False,
        )

    links = links_of(row, item.post_url)

    if links:
        embed.add_field(name="Links", value=links, inline=False)

    embed.set_footer(text=f"Tournament #{row['id']}")

    return embed


def header(
    label: str,
    items: list[db.HubItem],
    shown: int,
    submit_channel_id: int | None,
    now: datetime | None = None,
    fact: str | None = None,
) -> discord.Embed:
    now = now or datetime.now(timezone.utc)
    open_now = [
        item
        for item in items
        if item.row["status"] == "registration"
        and datetime.fromisoformat(item.row["registration_deadline"]) > now
    ]
    ongoing = [item for item in items if item.row["status"] == "ongoing"]
    lines = []

    if items:
        lines.append(
            f"🟢 **{len(open_now)}** open for registration · "
            f"▶️ **{len(ongoing)}** ongoing"
        )
    else:
        lines.append("No active tournaments right now.")

    if open_now:
        soonest = min(
            open_now,
            key=lambda item: item.row["registration_deadline"],
        )
        lines.append(
            f"⏰ Next deadline: **{soonest.row['name']}** "
            f"{discord_timestamp(soonest.row['registration_deadline'], 'R')}"
        )

    if len(items) > shown:
        lines.append(f"*{len(items) - shown} more not shown below.*")

    if items:
        lines.append(
            "Pick a tournament in the menu under the board for its "
            "details and teams, or open a stats page with the buttons."
        )

    if fact:
        lines.append(f"💡 {fact}")

    if submit_channel_id:
        lines.append(
            f"Know a tournament that is missing? Send it in "
            f"<#{submit_channel_id}> with `/tournament submit`."
        )

    embed = discord.Embed(
        title=f"🏆 {label} Tournament Hub",
        description="\n".join(lines),
        color=discord.Color.gold(),
    )
    embed.set_footer(text="osu!Romania • updates automatically")
    embed.timestamp = now

    return embed


def results_embed(results: list[Result]) -> discord.Embed | None:
    if not results:
        return None

    lines = []

    for result in results:
        parts = [f"**{result.name}**"]

        if result.date:
            try:
                parts.append(discord_timestamp(result.date, "d"))
            except ValueError:
                pass

        parts.append(f"🥇 {result.winner}" if result.winner else "winner not recorded")
        lines.append("• " + " — ".join(parts))

    return discord.Embed(
        title="📜 Recent results",
        description="\n".join(lines)[:4000],
        color=discord.Color.dark_grey(),
    )


def _size(embed: discord.Embed) -> int:
    total = len(embed.title or "") + len(embed.description or "")
    total += len(embed.footer.text or "") if embed.footer else 0

    for field in embed.fields:
        total += len(field.name or "") + len(field.value or "")

    return total


def build_hub(
    label: str,
    items: list[db.HubItem],
    results: list[Result],
    submit_channel_id: int | None = None,
    now: datetime | None = None,
    fact: str | None = None,
) -> list[discord.Embed]:
    """
    The embeds of one hub message: header, cards, recent results.
    Cards are dropped from the end when the message would be too long.
    """

    recent = results_embed(results)
    cards = [card(item, now) for item in items[:MAX_CARDS]]

    def assemble(count: int) -> list[discord.Embed]:
        embeds = [
            header(label, items, count, submit_channel_id, now, fact),
            *cards[:count],
        ]

        if recent is not None:
            embeds.append(recent)

        return embeds

    count = len(cards)

    while count > 0 and sum(_size(e) for e in assemble(count)) > CHARACTER_BUDGET:
        count -= 1

    return assemble(count)
