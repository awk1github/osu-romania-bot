from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import discord

from utils.tournaments import (
    HubItem,
    format_rank_range,
    get_teammates,
    lineup_display,
)

HUB_MAX_TOURNAMENTS = 10


def discord_timestamp(value: str, style: str) -> str:
    """Turn a stored UTC ISO string into a Discord timestamp tag."""

    moment = datetime.fromisoformat(value)

    return f"<t:{int(moment.timestamp())}:{style}>"


def status_line(row: sqlite3.Row) -> str | None:
    """
    One line describing where a tournament stands, or None when
    there is nothing special to say (registration is open).
    """

    status = row["status"]

    if status == "cancelled":
        return "❌ **This tournament has been cancelled.**"

    if status == "finished":
        return "🏁 **Finished**"

    if status == "ongoing":
        return "▶️ **Ongoing** — registration is closed"

    deadline = datetime.fromisoformat(row["registration_deadline"])

    if deadline <= datetime.now(timezone.utc):
        return "🔴 **Registration closed**"

    return None


STATUS_COLORS = {
    "registration": "gold",
    "ongoing": "green",
    "finished": "dark_grey",
    "cancelled": "red",
}


def bracket_size_text(row: sqlite3.Row) -> str | None:
    """'RO32 · 32 players', or just one of them, or None."""

    keys = row.keys()
    label = None

    if "bracket_type" in keys and row["bracket_type"]:
        label = {
            "ro128": "RO128",
            "ro64": "RO64",
            "ro32": "RO32",
            "ro32_64": "RO32 (64 teams, 32 start in losers)",
            "ro16": "RO16",
            "ro16_32": "RO16 (32 teams, 16 start in losers)",
        }.get(row["bracket_type"])

    teams = row["teams"] if "teams" in keys else None
    noun = "players" if row["team_size"] == 1 else "teams"

    if label and teams:
        return f"{label} · {teams} {noun}"

    if label:
        return label

    return f"{teams} {noun}" if teams else None


def build_tournament_embed(
    row: sqlite3.Row,
    entries: list[sqlite3.Row] | None = None,
) -> discord.Embed:
    """
    Build the public announcement embed for a tournament row.

    `entries` is the stored lineup; pass it whenever the post is
    created or refreshed so the lineup is always up to date.
    """

    status = row["status"]
    cancelled = status == "cancelled"

    description_lines: list[str] = []

    line = status_line(row)

    if line:
        description_lines.append(line)

    if row["beginner_friendly"]:
        description_lines.append("🌱 **Beginner friendly**")

    embed = discord.Embed(
        title=f"🏆 {row['name']}",
        description="\n".join(description_lines) or None,
        color=getattr(discord.Color, STATUS_COLORS[status])(),
    )

    embed.add_field(
        name="Format",
        value=row["format"],
        inline=True,
    )

    embed.add_field(
        name="Rank range",
        value=format_rank_range(row["rank_min"], row["rank_max"]),
        inline=True,
    )

    embed.add_field(
        name="Team size",
        value=str(row["team_size"]),
        inline=True,
    )

    bracket = bracket_size_text(row)

    if bracket:
        embed.add_field(name="Bracket size", value=bracket, inline=True)

    if row["prize_pool"]:
        embed.add_field(
            name="Prize pool",
            value=row["prize_pool"][:1024],
            inline=False,
        )

    if status in ("registration", "cancelled"):
        embed.add_field(
            name="Registration deadline",
            value=(
                f"{discord_timestamp(row['registration_deadline'], 'F')}\n"
                f"{discord_timestamp(row['registration_deadline'], 'R')}"
            ),
            inline=False,
        )

    if row["start_date"]:
        embed.add_field(
            name=(
                "Started"
                if status in ("ongoing", "finished")
                else "Starts"
            ),
            value=(
                f"{discord_timestamp(row['start_date'], 'F')}\n"
                f"{discord_timestamp(row['start_date'], 'R')}"
            ),
            inline=False,
        )

    if not cancelled:
        count, chunks, hidden = lineup_display(
            entries or [],
            row["team_size"],
            get_teammates(row["id"]) if row["team_size"] != 1 else None,
        )

        noun = "players" if row["team_size"] == 1 else "teams"

        if not chunks:
            embed.add_field(
                name="Lineup",
                value="No lineup announced yet.",
                inline=False,
            )
        else:
            if hidden:
                chunks[-1] += f"\n*…and {hidden} more {noun}*"

            for index, chunk in enumerate(chunks):
                embed.add_field(
                    # Zero-width space: Discord needs a field name.
                    name=(
                        f"Lineup ({count} {noun})"
                        if index == 0
                        else "\u200b"
                    ),
                    value=chunk,
                    inline=False,
                )

    links = []

    if row["forum_url"]:
        links.append(f"[Forum post]({row['forum_url']})")

    if row["sheet_url"]:
        links.append(f"[Main Sheet]({row['sheet_url']})")

    if row["discord_url"]:
        links.append(f"[Discord]({row['discord_url']})")

    if row["signup_url"]:
        links.append(f"[Sign up]({row['signup_url']})")

    if links:
        embed.add_field(
            name="Links",
            value=" • ".join(links),
            inline=False,
        )

    embed.set_footer(text=f"osu!Romania • Tournament #{row['id']}")

    return embed


def build_hub_embed(
    label: str,
    items: list[HubItem],
) -> discord.Embed:
    """
    Build the board shown in a #tournament-hub channel: every
    active tournament with its status, lineup size and a link to
    its announcement post.
    """

    embed = discord.Embed(
        title=f"🏆 Active tournaments — {label}",
        description=(
            None if items else "No active tournaments right now."
        ),
        color=discord.Color.gold(),
    )

    for item in items[:HUB_MAX_TOURNAMENTS]:
        row = item.row

        lines: list[str] = []

        deadline = datetime.fromisoformat(row["registration_deadline"])

        if row["status"] == "ongoing":
            lines.append("▶️ Ongoing")
        elif deadline <= datetime.now(timezone.utc):
            lines.append("🔴 Registration closed")
        else:
            lines.append(
                "🟢 Registration closes "
                f"{discord_timestamp(row['registration_deadline'], 'R')}"
            )

        lines.append(
            f"{row['format']} • "
            f"{format_rank_range(row['rank_min'], row['rank_max'])}"
        )

        noun = "players" if row["team_size"] == 1 else "teams"

        lines.append(
            f"Lineup: {item.lineup_count} {noun}"
            if item.lineup_count
            else "Lineup: not announced yet"
        )

        if row["start_date"]:
            verb = "Started" if row["status"] == "ongoing" else "Starts"
            lines.append(
                f"{verb} {discord_timestamp(row['start_date'], 'R')}"
            )

        if item.post_url:
            lines.append(f"[Open post]({item.post_url})")

        embed.add_field(
            name=f"#{row['id']} · {row['name']}"[:256],
            value="\n".join(lines),
            inline=False,
        )

    hidden = len(items) - HUB_MAX_TOURNAMENTS

    if hidden > 0:
        embed.add_field(
            name="​",
            value=f"*…and {hidden} more active tournaments*",
            inline=False,
        )

    embed.set_footer(text="osu!Romania • updates automatically")

    return embed
