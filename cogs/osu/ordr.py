import discord
import socketio
import requests
import os
from dotenv import load_dotenv
from discord import app_commands
from discord.ext import commands
from utils.ordr_config import config

load_dotenv()

ORDR_KEY = os.getenv("ORDR_KEY")

class Ordr(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(
        name="render",
        description="Render a replay"
    )
    @app_commands.describe(
        replay='osu! replay file',
        custom_skin='Either the name of a skin already on ordr or a custom skin ID',
    )
    @app_commands.checks.cooldown(1, 300.0, key=lambda i: i.user.id)
    async def render(
        self,
        interaction: discord.Interaction,
        replay: discord.Attachment,
        custom_skin: str = "YUGEN",
    ) -> None:

        if not replay.filename.endswith(".osr"):
            embed = discord.Embed(
                title="Error",
                description=(
                    "The replay file must be a .osr file!"
                ),
                color=discord.Color.blurple()
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        embed = discord.Embed(
            title="Adding replay...",
            description=(
                "Adding replay to queue, please wait!"
            ),
            color=discord.Color.blurple()
        )
        await interaction.response.send_message(embed=embed)

        sio = socketio.AsyncClient()
        await sio.connect(
            'https://apis.issou.best',
            socketio_path="/ordr/ws",
            transports=['websocket']
        )
        await sio.emit(event="bot_auth", data=ORDR_KEY)

        @sio.on("render_added_json")
        async def on_render_added(data) -> None:
            if render_id == data['renderID']:
                embed = discord.Embed(
                    title="Added replay to queue",
                    description=(
                        f"This shouldn't take long..."
                    ),
                    color=discord.Color.blurple()
                )
                embed.set_footer(text=f"Render ID: {data["renderID"]}")
                await interaction.edit_original_response(embed=embed)  

        @sio.on("render_progress_json")
        async def on_render_progress(data) -> None:
            if render_id == data['renderID']:
                embed = discord.Embed(
                    title="Replay is in progress",
                    description=(
                        f"Current progress: {data["progress"]}"
                    ),
                    color=discord.Color.blurple()
                )
                embed.set_footer(text=f"Render ID: {data["renderID"]}")
                await interaction.edit_original_response(embed=embed)

        @sio.on("render_failed_json")
        async def on_render_fail(data) -> None:
            if render_id == data['renderID']:
                embed = discord.Embed(
                    title="Replay render failed!",
                    description=(
                        f"The render failed with error code {data["errorCode"]} with the following reason: {data["errorMessage"]}"
                    ),
                    color=discord.Color.blurple()
                )
                embed.set_footer(text=f"Render ID: {data["renderID"]}")
                await interaction.edit_original_response(embed=embed)
                await sio.disconnect()

        @sio.on("render_done_json")
        async def on_render_finish(data) -> None:
            if render_id == data['renderID']:
                user_id = str(interaction.user.id)
                await interaction.edit_original_response(
                    content=f"{data["videoUrl"]} <@{user_id}>",
                    embed=None,
                    allowed_mentions=discord.AllowedMentions(users=True)
                )
                await sio.disconnect()

        # replay.url = linkul pentru fisier de la discord
        response = requests.post("https://apis.issou.best/ordr/renders", data=config(interaction.user.id, replay.url, ORDR_KEY, custom_skin))
        responseJson = response.json()
        if response.status_code == 201:
            render_id = responseJson["renderID"]
            embed = discord.Embed(
                title="Replay added!",
                description=(
                    f"Replay was added to queue!"
                ),
                color=discord.Color.blurple()
            )
            embed.set_footer(text=f"Render ID: {render_id}")
            await interaction.edit_original_response(embed=embed)
            await sio.wait()
        elif response.status_code == 400 or response.status_code == 401 or response.status_code == 403 or response.status_code == 500:
            embed = discord.Embed(
                title="Replay was not added!",
                description=(
                    f"{responseJson["message"]}"
                ),
                color=discord.Color.blurple()
            )
            await interaction.edit_original_response(embed=embed)
            await sio.disconnect()

    @render.error
    async def on_render_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.CommandOnCooldown):
            embed = discord.Embed(
                title="Cooldown",
                description=f"{str(error)}",
                color=discord.Color.blurple()
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
        else:
            raise error

async def setup(bot: commands.Bot):
    await bot.add_cog(Ordr(bot))