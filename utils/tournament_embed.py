from __future__ import annotations

import sqlite3
from datetime import datetime

import discord

from utils.tournaments import format_rank_range, lineup_display


def discord_timestamp(value: str, style: str) -> str:
    """Turn a stored UTC ISO string into a Discord timestamp tag."""

    moment = datetime.fromisoformat(value)

    return f"<t:{int(moment.timestamp())}:{style}>"


def build_tournament_embed(
    row: sqlite3.Row,
    entries: list[sqlite3.Row] | None = None,
) -> discord.Embed:
    """
    Build the public announcement embed for a tournament row.

    `entries` is the stored lineup; pass it whenever the post is
    created or refreshed so the lineup is always up to date.
    """

    cancelled = row["status"] == "cancelled"

    description_lines: list[str] = []

    if cancelled:
        description_lines.append(
            "❌ **This tournament has been cancelled.**"
        )

    if row["beginner_friendly"]:
        description_lines.append("🌱 **Beginner friendly**")

    embed = discord.Embed(
        title=f"🏆 {row['name']}",
        description="\n".join(description_lines) or None,
        color=(
            discord.Color.red()
            if cancelled
            else discord.Color.gold()
        ),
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
        name="Registration deadline",
        value=(
            f"{discord_timestamp(row['registration_deadline'], 'F')}\n"
            f"{discord_timestamp(row['registration_deadline'], 'R')}"
        ),
        inline=False,
    )

    if row["start_date"]:
        embed.add_field(
            name="Starts",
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
        links.append(f"[Schedule]({row['sheet_url']})")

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
