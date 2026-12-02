"""Counts messages per day and channel for the website's server stats.

Only numbers are stored: no message text, no author.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import datetime, timezone

import discord
from discord.ext import commands, tasks

from utils import tournaments as db


class SiteStats(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.pending: Counter[tuple[str, int]] = Counter()
        self.flush.start()

    def cog_unload(self) -> None:
        self.flush.cancel()
        self._write()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.guild is None or message.author.bot:
            return

        day = datetime.now(timezone.utc).date().isoformat()
        self.pending[(day, message.channel.id)] += 1

    def _write(self) -> None:
        if not self.pending:
            return

        batch, self.pending = self.pending, Counter()

        try:
            with db.connect() as conn:
                conn.executemany(
                    "INSERT INTO message_stats (day, channel_id, messages) VALUES (?, ?, ?) "
                    "ON CONFLICT (day, channel_id) DO UPDATE SET messages = messages + excluded.messages",
                    [(day, channel, count) for (day, channel), count in batch.items()],
                )
                conn.commit()
        except Exception:
            self.pending.update(batch)  # try again next minute

    @tasks.loop(seconds=60)
    async def flush(self) -> None:
        await asyncio.to_thread(self._write)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(SiteStats(bot))
