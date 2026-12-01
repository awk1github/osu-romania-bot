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

MAX_LISTED = 12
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


def list_lines(
    items: list[db.HubItem],
    now: datetime | None = None,
) -> str:
    """A compact list: status, title and when registration closes."""

    lines = []

    for item in items[:MAX_LISTED]:
        row = item.row
        emoji, _, _ = status_of(row, now)
        name = row["name"][:70]
        title = f"[{name}]({item.post_url})" if item.post_url else name

        if row["status"] == "ongoing":
            when = "ongoing"
        elif emoji == "🔴":
            when = "registration closed"
        else:
            when = (
                "closes "
                + discord_timestamp(row["registration_deadline"], "R")
            )

        lines.append(f"{emoji} **{title}**\n\u2003{when}")

    if len(items) > MAX_LISTED:
        lines.append(f"*…and {len(items) - MAX_LISTED} more*")

    return "\n\n".join(lines)


def header(
    label: str,
    items: list[db.HubItem],
    submit_channel_id: int | None,
    now: datetime | None = None,
    fact: str | None = None,
    schedule: str | None = None,
) -> discord.Embed:
    now = now or datetime.now(timezone.utc)
    open_now = [
        item
        for item in items
        if item.row["status"] == "registration"
        and datetime.fromisoformat(item.row["registration_deadline"]) > now
    ]
    ongoing = [item for item in items if item.row["status"] == "ongoing"]
    sections = []

    if items:
        sections.append(
            f"🟢 **{len(open_now)}** open for registration\n"
            f"▶️ **{len(ongoing)}** ongoing"
        )
    else:
        sections.append("No active tournaments right now.")

    if open_now:
        soonest = min(
            open_now,
            key=lambda item: item.row["registration_deadline"],
        )
        sections.append(
            f"⏰ **Next deadline**\n{soonest.row['name']} "
            f"{discord_timestamp(soonest.row['registration_deadline'], 'R')}"
        )

    if items:
        sections.append(
            "📋 **Active tournaments**\n" + list_lines(items, now)
        )

    if fact:
        sections.append(f"💡 **Did you know?**\n{fact}")

    sections.append(
        "📊 Use the menu for a tournament's details and teams, "
        "and the buttons for scene stats."
    )

    if submit_channel_id:
        sections.append(
            f"➕ **Missing a tournament?** Send it in "
            f"<#{submit_channel_id}> with `/tournament submit`."
        )

    embed = discord.Embed(
        title=f"🏆 {label} Tournament Hub",
        description="\n\n".join(sections)[:4000],
        color=discord.Color.gold(),
    )
    # Always on the board: the next matches of the tournaments listed.
    embed.add_field(
        name="🗓️ Next matches",
        value=schedule or "No matches are scheduled yet.",
        inline=False,
    )
    embed.set_footer(text="osu!Romania • updates automatically")
    embed.timestamp = now

    return embed


def results_text(results: list[Result]) -> str | None:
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

        parts.append(
            f"🥇 {result.winner}" if result.winner else "winner not recorded"
        )
        lines.append("• " + " — ".join(parts))

    return "\n".join(lines)[:1000]


def _size(embed: discord.Embed) -> int:
    total = len(embed.title or "") + len(embed.description or "")
    total += len(embed.footer.text or "") if embed.footer else 0

    for field in embed.fields:
        total += len(field.name or "") + len(field.value or "")

    return total


def stats_embed(
    blocks: list[tuple[str, str, bool]] | None,
    results: list[Result],
) -> discord.Embed | None:
    """The second embed: stat blocks and the latest results."""

    embed = discord.Embed(
        title="📊 Scene at a glance", color=discord.Color.blue()
    )

    for title, text, inline in blocks or []:
        embed.add_field(name=title, value=text[:1000], inline=inline)

    recent = results_text(results)

    if recent:
        embed.add_field(name="📜 Recent results", value=recent, inline=False)

    return embed if embed.fields else None


def build_hub(
    label: str,
    items: list[db.HubItem],
    results: list[Result],
    submit_channel_id: int | None = None,
    now: datetime | None = None,
    fact: str | None = None,
    cards: list[tuple[str, str, bool]] | None = None,
    schedule: str | None = None,
) -> list[discord.Embed]:
    """
    The hub message: one embed with the overview and the list of
    tournaments, and one with the stats. The stats are dropped when
    the message would be too long.
    """

    embeds = [
        header(label, items, submit_channel_id, now, fact, schedule)
    ]
    stats = stats_embed(cards, results)

    if stats is not None and (
        sum(_size(e) for e in [*embeds, stats]) <= CHARACTER_BUDGET
    ):
        embeds.append(stats)

    return embeds
