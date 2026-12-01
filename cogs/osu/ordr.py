from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from typing import Awaitable, Callable

import aiohttp
import discord
import socketio
from discord import app_commands
from discord.ext import commands

from utils.ordr_config import config
from utils.osu_api import OsuAPI

logger = logging.getLogger(__name__)

ORDR_API = "https://apis.issou.best/ordr/renders"
ORDR_WS = "https://apis.issou.best"
DEFAULT_SKIN = "YUGEN"
COOLDOWN_SECONDS = 300
RENDER_TIMEOUT = 25 * 60
MAX_REPLAY_BYTES = 5 * 1024 * 1024
PROGRESS_EDIT_EVERY = 4.0

# Fetches the replay: returns (bytes, None) or (None, reason).
Fetch = Callable[[], Awaitable[tuple[bytes | None, str | None]]]

_last_render: dict[int, float] = {}
_active: set[int] = set()


def _embed(title: str, text: str, footer: str | None = None) -> discord.Embed:
    embed = discord.Embed(
        title=title, description=text, color=discord.Color.blurple()
    )
    if footer:
        embed.set_footer(text=footer)
    return embed


def cooldown_left(user_id: int) -> int:
    last = _last_render.get(user_id)
    if last is None:
        return 0
    return max(0, int(COOLDOWN_SECONDS - (time.monotonic() - last)))


async def _edit(
    interaction: discord.Interaction,
    *,
    embed: discord.Embed | None = None,
    content: str | None = None,
    mention: bool = False,
) -> None:
    """Edit the status message. The interaction token lasts 15 minutes; after
    that, post a normal message in the channel instead."""
    try:
        await interaction.edit_original_response(
            content=content,
            embeds=[embed] if embed is not None else [],
            allowed_mentions=discord.AllowedMentions(users=mention),
        )
    except discord.HTTPException:
        channel = interaction.channel
        if channel is not None and (content or embed):
            try:
                await channel.send(
                    content=content,
                    embed=embed,
                    allowed_mentions=discord.AllowedMentions(users=mention),
                )
            except discord.HTTPException:
                logger.exception("Could not report the render result.")


async def run_render(
    interaction: discord.Interaction,
    fetch: Fetch,
    skin: str = DEFAULT_SKIN,
) -> None:
    """Send the initial status message, fetch the replay, submit it to
    o!rdr and report progress until it finishes. Never raises."""
    user_id = interaction.user.id
    key = os.getenv("ORDR_KEY")

    if not key:
        await interaction.response.send_message(
            embed=_embed("Not available", "Replay rendering is not set up."),
            ephemeral=True,
        )
        return

    left = cooldown_left(user_id)
    if left or user_id in _active:
        text = (
            "You already have a render running."
            if user_id in _active
            else f"Please wait {left // 60}m {left % 60}s before rendering again."
        )
        await interaction.response.send_message(
            embed=_embed("Cooldown", text), ephemeral=True
        )
        return

    _active.add(user_id)
    sio: socketio.AsyncClient | None = None

    try:
        await interaction.response.send_message(
            embed=_embed("Getting the replay...", "Please wait!")
        )

        data, reason = await fetch()
        if data is None:
            await _edit(
                interaction,
                embed=_embed("No replay", reason or "Replay unavailable."),
            )
            return

        if len(data) > MAX_REPLAY_BYTES:
            await _edit(
                interaction,
                embed=_embed("Replay too large", "The file is over 5 MB."),
            )
            return

        done = asyncio.Event()
        state: dict = {
            "id": None, "last": 0.0, "pending": [], "finished": False,
        }
        # socketio runs each event handler as its own task, so a slow
        # "progress" edit can land after "done" and bring the embed back.
        # Edits are serialised and nothing is edited once finished.
        edit_lock = asyncio.Lock()
        sio = socketio.AsyncClient()

        async def handle(kind: str, payload: dict) -> None:
            rid = payload.get("renderID")
            if state["id"] is None:
                state["pending"].append((kind, payload))
                return
            if rid != state["id"]:
                return
            footer = f"Render ID: {rid}"

            async with edit_lock:
                if state["finished"]:
                    return
                if kind in ("failed", "done"):
                    state["finished"] = True
                await apply(kind, payload, rid, footer)

        async def apply(kind: str, payload: dict, rid, footer: str) -> None:
            if kind == "added":
                await _edit(interaction, embed=_embed(
                    "Added replay to queue", "This shouldn't take long...",
                    footer))
            elif kind == "progress":
                now = time.monotonic()
                if now - state["last"] < PROGRESS_EDIT_EVERY:
                    return
                state["last"] = now
                await _edit(interaction, embed=_embed(
                    "Replay is in progress",
                    f"Current progress: {payload.get('progress', '?')}",
                    footer))
            elif kind == "failed":
                await _edit(interaction, embed=_embed(
                    "Replay render failed!",
                    f"Error {payload.get('errorCode', '?')}: "
                    f"{payload.get('errorMessage', 'unknown reason')}",
                    footer))
                done.set()
            elif kind == "done":
                await _edit(
                    interaction,
                    content=f"{payload.get('videoUrl')} <@{user_id}>",
                    embed=None,
                    mention=True,
                )
                done.set()

        for kind, event in (
            ("added", "render_added_json"),
            ("progress", "render_progress_json"),
            ("failed", "render_failed_json"),
            ("done", "render_done_json"),
        ):
            def make(k: str):
                async def _h(payload) -> None:
                    try:
                        await handle(k, payload or {})
                    except Exception:
                        logger.exception("o!rdr event handler failed")
                return _h
            sio.on(event, make(kind))

        try:
            await sio.connect(
                ORDR_WS, socketio_path="/ordr/ws", transports=["websocket"]
            )
            await sio.emit(event="bot_auth", data=key)
        except Exception:
            logger.exception("Could not connect to o!rdr")
            await _edit(interaction, embed=_embed(
                "o!rdr unavailable", "Could not reach o!rdr. Try again later."))
            return

        form = aiohttp.FormData()
        for name, value in config(user_id, None, key, skin).items():
            form.add_field(name, value)
        form.add_field(
            "replayFile", data, filename="replay.osr",
            content_type="application/octet-stream",
        )

        try:
            async with aiohttp.ClientSession() as http:
                async with http.post(
                    ORDR_API, data=form,
                    timeout=aiohttp.ClientTimeout(total=60),
                ) as response:
                    status = response.status
                    try:
                        body = await response.json(content_type=None)
                    except Exception:
                        body = {}
        except (aiohttp.ClientError, asyncio.TimeoutError):
            logger.exception("o!rdr submit failed")
            await _edit(interaction, embed=_embed(
                "Replay was not added!", "o!rdr did not answer in time."))
            return

        if status != 201 or not isinstance(body, dict) or "renderID" not in body:
            message = (body or {}).get("message") if isinstance(body, dict) else None
            await _edit(interaction, embed=_embed(
                "Replay was not added!",
                message or f"o!rdr answered with HTTP {status}."))
            return

        _last_render[user_id] = time.monotonic()
        state["id"] = body["renderID"]
        await _edit(interaction, embed=_embed(
            "Replay added!", "Replay was added to the queue!",
            f"Render ID: {state['id']}"))

        for kind, payload in state.pop("pending"):
            if payload.get("renderID") == state["id"]:
                await handle(kind, payload)

        try:
            await asyncio.wait_for(done.wait(), timeout=RENDER_TIMEOUT)
        except asyncio.TimeoutError:
            await _edit(interaction, embed=_embed(
                "Still rendering",
                "The render is taking very long. It will still appear on "
                "https://ordr.issou.best.",
                f"Render ID: {state['id']}"))

    except Exception:
        logger.exception("Replay render failed")
        await _edit(interaction, embed=_embed(
            "Something went wrong", "The render could not be completed."))
    finally:
        _active.discard(user_id)
        if sio is not None:
            try:
                await sio.disconnect()
            except Exception:
                pass


class RenderButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"ordr:render:(?P<score>\d+):(?P<legacy>\d+)",
):
    """Shown under a score whose online replay exists (top 1000 of its map)."""

    def __init__(self, score_id: int, legacy_id: int = 0) -> None:
        self.score_id = int(score_id)
        self.legacy_id = int(legacy_id or 0)
        super().__init__(
            discord.ui.Button(
                label="Render replay",
                emoji="🎬",
                style=discord.ButtonStyle.primary,
                custom_id=f"ordr:render:{self.score_id}:{self.legacy_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ) -> "RenderButton":
        return cls(int(match["score"]), int(match["legacy"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        async def fetch():
            return await OsuAPI.download_replay(
                self.score_id, self.legacy_id or None
            )

        await run_render(interaction, fetch)


def render_view(score: dict) -> discord.ui.View | None:
    """A view with the Render button, or None when osu! has no replay."""
    if not score.get("has_replay") or score.get("id") is None:
        return None

    view = discord.ui.View(timeout=None)
    view.add_item(
        RenderButton(score["id"], score.get("legacy_score_id") or 0)
    )
    return view


class Ordr(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self) -> None:
        self.bot.add_dynamic_items(RenderButton)

    @app_commands.command(
        name="render",
        description="Render a replay (.osr file) with o!rdr",
    )
    @app_commands.describe(
        replay="osu! replay file",
        custom_skin="Name of a skin already on o!rdr, or a custom skin ID",
    )
    async def render(
        self,
        interaction: discord.Interaction,
        replay: discord.Attachment,
        custom_skin: str = DEFAULT_SKIN,
    ) -> None:
        if not replay.filename.lower().endswith(".osr"):
            await interaction.response.send_message(
                embed=_embed("Error", "The replay file must be a .osr file!"),
                ephemeral=True,
            )
            return

        if replay.size > MAX_REPLAY_BYTES:
            await interaction.response.send_message(
                embed=_embed("Replay too large", "The file is over 5 MB."),
                ephemeral=True,
            )
            return

        async def fetch():
            try:
                return await replay.read(), None
            except discord.HTTPException:
                return None, "Could not read the attached file."

        await run_render(interaction, fetch, custom_skin)


async def setup(bot: commands.Bot):
    await bot.add_cog(Ordr(bot))
