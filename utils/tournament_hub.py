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


def tournament_list(
    items: list[db.HubItem],
    now: datetime | None = None,
) -> discord.Embed | None:
    """A compact list: status, title and when registration closes."""

    if not items:
        return None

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

    return discord.Embed(
        title="📋 Active tournaments",
        description="\n\n".join(lines)[:4000],
        color=discord.Color.blue(),
    )


def header(
    label: str,
    items: list[db.HubItem],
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
        description="\n\n".join(sections),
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
    cards: list[discord.Embed] | None = None,
) -> list[discord.Embed]:
    """
    The embeds of one hub message: header, the list of active
    tournaments, stat cards and recent results. Optional parts are
    dropped from the end when the message would be too long.
    """

    listing = tournament_list(items, now)
    recent = results_embed(results)
    optional = [*(cards or [])]

    if recent is not None:
        optional.append(recent)

    base = [header(label, items, submit_channel_id, now, fact)]

    if listing is not None:
        base.append(listing)

    embeds = base + optional

    while len(embeds) > len(base) and (
        sum(_size(e) for e in embeds) > CHARACTER_BUDGET
        or len(embeds) > 10
    ):
        embeds.pop()

    return embeds
