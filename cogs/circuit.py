"""
/circuit: the Romanian tournament circuit (see utils/circuit.py).

Points are calculated by the bot from the stored tournaments; staff add
what it cannot know (staff roles, hosts, qualifier sizes, adjustments).
"""

from __future__ import annotations

import asyncio
import io
import os
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks
from dotenv import load_dotenv

from cogs.tournaments import member_can_manage, tournament_brackets
from utils import circuit
from utils import scene_stats
from utils import tournament_skill as skill
from utils import tournament_wiki as wiki_data
from utils import tournaments as db
from utils.embeds import EmbedFactory
from utils.osu_api import OsuAPI
from views.paging import line_pages, send_pages

load_dotenv()

GUILD_ID = int(os.getenv("GUILD_ID"))
PER_PAGE = 10

ROLE_CHOICES = [
    app_commands.Choice(name=name.title(), value=name)
    for name in [*circuit.STAFF_ROLES, "host"]
]
ROUND_CHOICES = [
    app_commands.Choice(name=name.title(), value=name)
    for name in ("winner", "final", "semifinal", "quarterfinal")
] + [app_commands.Choice(name="Remove my entry", value="clear")]


def category_choices() -> list[app_commands.Choice[str]]:
    return [
        app_commands.Choice(name=item["label"], value=item["key"])
        for item in circuit.load_rules()["categories"]
    ]


async def calculate(guild_id: int) -> circuit.Circuit:
    ranks = await asyncio.to_thread(scene_stats.known_ranks)

    return await asyncio.to_thread(circuit.compute, guild_id, None, None, ranks)


def linked_osu_id(discord_id: int) -> int | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT osu_id FROM osu_accounts WHERE discord_id = ?", (discord_id,)
        ).fetchone()

    return row["osu_id"] if row else None


def find_player(
    member: discord.Member | None, osu_name: str | None
) -> tuple[int, str] | None:
    """A player by Discord member (linked account) or osu! username."""

    if member is not None:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT osu_id, osu_username FROM osu_accounts WHERE discord_id = ?",
                (member.id,),
            ).fetchone()

        return (row["osu_id"], row["osu_username"]) if row else None

    if osu_name:
        wanted = db.normalize_name(osu_name)

        for osu_id, name in skill.romanian_names().items():
            if db.normalize_name(name) == wanted:
                return osu_id, name

        with db.connect() as conn:
            for row in conn.execute(
                "SELECT DISTINCT osu_id, osu_username FROM tournament_match_players"
            ):
                if db.normalize_name(row["osu_username"]) == wanted:
                    return row["osu_id"], row["osu_username"]

    return None


async def not_found(interaction: discord.Interaction, what: str) -> None:
    await interaction.response.send_message(
        embed=EmbedFactory.error(
            "Not Found",
            f"I could not find {what}. For a player, pick a Discord member "
            "with a linked account or type the exact osu! username as the "
            "bot has it stored.",
        ),
        ephemeral=True,
    )


class Circuit(commands.Cog):
    group = app_commands.Group(
        name="circuit",
        description="The Romanian tournament circuit.",
        guild_ids=[GUILD_ID],
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.season_lock_loop.start()

    async def cog_unload(self) -> None:
        self.season_lock_loop.cancel()

    @tasks.loop(hours=1)
    async def season_lock_loop(self) -> None:
        """
        Locks every known Romanian player into the category of their
        rank on the first day of the season (the first check on or after
        the start date). Nobody is locked twice; `/circuit lock` still
        adds players who show up later.
        """

        try:
            rules = circuit.load_rules()
            today = datetime.now(timezone.utc).date().isoformat()

            if not circuit.season_is_running(rules, today):
                return

            if await asyncio.to_thread(circuit.season_has_locks, rules):
                return

            ranks = await asyncio.to_thread(scene_stats.known_ranks)
            names = await asyncio.to_thread(skill.romanian_names)
            added = await asyncio.to_thread(
                circuit.lock_categories, rules, ranks, list(names)
            )
            print(f"[circuit] season start: {added} player(s) locked into their category")
        except Exception as error:  # noqa: BLE001 - the loop must keep running
            print(f"[circuit] automatic lock failed: {error!r}")

    @season_lock_loop.before_loop
    async def _before_season_lock(self) -> None:
        await self.bot.wait_until_ready()

    # ---------------- helpers ----------------

    async def tournament_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[int]]:
        guild = interaction.guild

        if guild is None:
            return []

        rows = await asyncio.to_thread(wiki_data.search, guild.id, current, 25)

        return [
            app_commands.Choice(name=f"#{row['id']} {row['name']}"[:100], value=row["id"])
            for row in rows
        ]

    async def can_edit(
        self, interaction: discord.Interaction, tournament_id: int
    ):
        """The tournament row when the user may change its circuit data."""

        guild, member = interaction.guild, interaction.user
        row = wiki_data.get(guild.id, tournament_id) if guild else None

        if (
            guild is None
            or not isinstance(member, discord.Member)
            or row is None
        ):
            await interaction.response.send_message(
                embed=EmbedFactory.error("Not Found", "I cannot find that tournament."),
                ephemeral=True,
            )
            return None

        if not (
            member.guild_permissions.administrator
            or member_can_manage(member, tournament_brackets(row))
        ):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "No Permission",
                    "Only administrators and the staff of this tournament's "
                    "rank range can change this.",
                ),
                ephemeral=True,
            )
            return None

        return row

    async def admin_only(self, interaction: discord.Interaction) -> bool:
        member = interaction.user

        if isinstance(member, discord.Member) and member.guild_permissions.administrator:
            return True

        await interaction.response.send_message(
            embed=EmbedFactory.error("Administrators Only", "Only administrators can do this."),
            ephemeral=True,
        )

        return False

    # ---------------- everyone ----------------

    @group.command(name="rules", description="How circuit points are earned.")
    async def rules(self, interaction: discord.Interaction) -> None:
        rules = circuit.load_rules()
        await interaction.response.send_message(
            embed=EmbedFactory.info("Circuit Points", circuit.rules_text(rules)),
            ephemeral=True,
        )

    @group.command(name="standings", description="The circuit table.")
    @app_commands.describe(category="Rank category (all of them when empty).")
    @app_commands.choices(category=category_choices())
    async def standings(
        self,
        interaction: discord.Interaction,
        category: app_commands.Choice[str] | None = None,
    ) -> None:
        if interaction.guild is None:
            return

        await interaction.response.defer()
        data = await calculate(interaction.guild.id)
        rules = data.rules
        season = rules["season"]
        keys = [category.value] if category else [c["key"] for c in rules["categories"]]
        pages = []

        for key in keys + ([None] if not category and data.category_table(None) else []):
            table = data.category_table(key)
            label = circuit.category_label(key, rules)
            lines = [
                f"`{place:>2}.` **{row.name}** · {circuit.points_text(row.points)} pts"
                f" · {row.tournaments} tournament(s)"
                for place, row in enumerate(table, start=1)
            ] or ["Nobody has points here yet."]
            pages += line_pages(
                lines,
                lambda text, page, total, label=label: self._table_embed(
                    label, text, season, page, total, data
                ),
                per_page=PER_PAGE,
            )

        await send_pages(interaction, pages)

    @staticmethod
    def _table_embed(label, text, season, page, total, data) -> discord.Embed:
        embed = EmbedFactory.info(f"Circuit · {season['name']} · {label}", text)
        footer = f"{season['start']} to {season['end']}"

        if data.missing:
            footer += f" · {len(data.missing)} tournament(s) need info (/circuit todo)"

        embed.set_footer(text=footer)

        return embed

    @group.command(name="player", description="A player's circuit points.")
    @app_commands.describe(member="Discord member (linked account).", osu_name="Or an osu! username.")
    async def player(
        self,
        interaction: discord.Interaction,
        member: discord.Member | None = None,
        osu_name: str | None = None,
    ) -> None:
        if interaction.guild is None:
            return

        if member is None and not osu_name:
            member = interaction.user if isinstance(interaction.user, discord.Member) else None

        found = find_player(member, osu_name)

        if found is None:
            await not_found(interaction, "that player")
            return

        await interaction.response.defer(ephemeral=True)
        data = await calculate(interaction.guild.id)
        osu_id, name = found
        standing = data.standings.get(osu_id)

        if standing is None:
            await interaction.followup.send(
                embed=EmbedFactory.info(
                    f"Circuit — {name}",
                    "No circuit points yet this season.",
                ),
                ephemeral=True,
            )
            return

        table = data.category_table(standing.category)
        place = 1 + next(i for i, r in enumerate(table) if r.osu_id == osu_id)
        by_rule = "\n".join(
            f"{circuit.RULE_LABELS.get(rule, rule)} · **{circuit.points_text(value)}**"
            for rule, value in sorted(standing.by_rule.items(), key=lambda kv: -kv[1])
        )
        embed = EmbedFactory.info(
            f"Circuit — {name}",
            f"**{circuit.points_text(standing.points)}** points · "
            f"**#{place}** of {len(table)} in "
            f"{circuit.category_label(standing.category, data.rules)} · "
            f"{standing.tournaments} tournament(s)\n\n{by_rule}",
        )
        embed.set_footer(
            text="The file lists every point with its match link."
            + ("" if standing.locked else " Category not locked yet.")
        )
        await interaction.followup.send(
            embed=embed,
            file=discord.File(
                io.BytesIO(circuit.ledger_text(data, osu_id).encode("utf-8")),
                filename=f"circuit-{osu_id}.txt",
            ),
            ephemeral=True,
        )

    @group.command(name="todo", description="Tournaments that still need information.")
    async def todo(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return

        await interaction.response.defer(ephemeral=True)
        data = await calculate(interaction.guild.id)
        lines = [f"`#{tid}` **{name}** · missing: {what}" for tid, name, what in data.missing]
        await interaction.followup.send(
            embed=EmbedFactory.info(
                "Circuit — Missing Information",
                "\n".join(lines[:40])
                or "Everything the bot needs is there.",
            ),
            ephemeral=True,
        )

    # ---------------- staff ----------------

    @group.command(
        name="tournament",
        description="Set what the circuit needs to know about a tournament.",
    )
    @app_commands.describe(
        tournament="Tournament.",
        counts="Does it count for the circuit?",
        multiplier="Points multiplier (default 1).",
        has_qualifiers="Did it have a qualifier stage with a cut?",
        qualifier_players="How many played the qualifiers.",
        bracket_slots="How many advanced to the bracket.",
    )
    async def tournament_settings(
        self,
        interaction: discord.Interaction,
        tournament: int,
        counts: bool | None = None,
        multiplier: app_commands.Range[float, 0, 5] | None = None,
        has_qualifiers: bool | None = None,
        qualifier_players: app_commands.Range[int, 1, 5000] | None = None,
        bracket_slots: app_commands.Range[int, 1, 5000] | None = None,
    ) -> None:
        row = await self.can_edit(interaction, tournament)

        if row is None:
            return

        changes = {
            "counts": None if counts is None else int(counts),
            "multiplier": multiplier,
            "has_qualifiers": None if has_qualifiers is None else int(has_qualifiers),
            "qualifier_players": qualifier_players,
            "bracket_slots": bracket_slots,
        }
        changes = {k: v for k, v in changes.items() if v is not None}

        with db.connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO circuit_tournaments (tournament_id) VALUES (?)",
                (tournament,),
            )

            if changes:
                conn.execute(
                    "UPDATE circuit_tournaments SET "
                    + ", ".join(f"{k} = ?" for k in changes)
                    + " WHERE tournament_id = ?",
                    (*changes.values(), tournament),
                )

            current = conn.execute(
                "SELECT * FROM circuit_tournaments WHERE tournament_id = ?",
                (tournament,),
            ).fetchone()
            conn.commit()

        await interaction.response.send_message(
            embed=EmbedFactory.success(
                row["name"],
                f"Counts: **{'yes' if current['counts'] else 'no'}** · multiplier "
                f"**×{current['multiplier']:g}** · qualifiers "
                f"**{current['has_qualifiers'] if current['has_qualifiers'] is not None else 'auto'}**"
                f" · qualifier players **{current['qualifier_players'] or 'auto'}**"
                f" · bracket slots **{current['bracket_slots'] or row['teams'] or 'unknown'}**",
            ),
            ephemeral=True,
        )

    @tournament_settings.autocomplete("tournament")
    async def _tournament_ac(self, interaction, current):
        return await self.tournament_autocomplete(interaction, current)

    @group.command(name="staff-add", description="Give a tournament role to a player.")
    @app_commands.describe(
        tournament="Tournament.", role="Role (Host is worth the most).",
        member="Discord member (linked account).", osu_name="Or an osu! username.",
    )
    @app_commands.choices(role=ROLE_CHOICES)
    async def staff_add(
        self,
        interaction: discord.Interaction,
        tournament: int,
        role: app_commands.Choice[str],
        member: discord.Member | None = None,
        osu_name: str | None = None,
    ) -> None:
        await self._staff(interaction, tournament, role.value, member, osu_name, add=True)

    @group.command(name="staff-remove", description="Remove a tournament role.")
    @app_commands.describe(
        tournament="Tournament.", role="Role.",
        member="Discord member (linked account).", osu_name="Or an osu! username.",
    )
    @app_commands.choices(role=ROLE_CHOICES)
    async def staff_remove(
        self,
        interaction: discord.Interaction,
        tournament: int,
        role: app_commands.Choice[str],
        member: discord.Member | None = None,
        osu_name: str | None = None,
    ) -> None:
        await self._staff(interaction, tournament, role.value, member, osu_name, add=False)

    async def _staff(self, interaction, tournament, role, member, osu_name, add: bool) -> None:
        row = await self.can_edit(interaction, tournament)

        if row is None:
            return

        found = find_player(member, osu_name)

        if found is None:
            await not_found(interaction, "that player")
            return

        osu_id, name = found
        user = interaction.user

        # Nobody gives themselves points (administrators may).
        if (
            add
            and linked_osu_id(user.id) == osu_id
            and not user.guild_permissions.administrator
        ):
            await interaction.response.send_message(
                embed=EmbedFactory.error(
                    "Not Allowed",
                    "You cannot give yourself staff points. Ask another staff "
                    "member or an administrator.",
                ),
                ephemeral=True,
            )
            return

        with db.connect() as conn:
            if add:
                conn.execute(
                    "INSERT OR IGNORE INTO circuit_staff "
                    "(tournament_id, osu_id, osu_username, role, added_by) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (tournament, osu_id, name, role, user.id),
                )
            else:
                conn.execute(
                    "DELETE FROM circuit_staff WHERE tournament_id = ? "
                    "AND osu_id = ? AND role = ?",
                    (tournament, osu_id, role),
                )

            conn.commit()

        await interaction.response.send_message(
            embed=EmbedFactory.success(
                "Staff Updated",
                f"**{name}** {'is now' if add else 'is no longer'} **{role}** "
                f"for **{row['name']}**.",
            ),
            ephemeral=True,
        )

    @staff_add.autocomplete("tournament")
    @staff_remove.autocomplete("tournament")
    async def _staff_ac(self, interaction, current):
        return await self.tournament_autocomplete(interaction, current)

    @group.command(name="round", description="Set the round a player reached by hand.")
    @app_commands.describe(
        tournament="Tournament.", round="Round reached.",
        member="Discord member (linked account).", osu_name="Or an osu! username.",
    )
    @app_commands.choices(round=ROUND_CHOICES)
    async def round_set(
        self,
        interaction: discord.Interaction,
        tournament: int,
        round: app_commands.Choice[str],
        member: discord.Member | None = None,
        osu_name: str | None = None,
    ) -> None:
        row = await self.can_edit(interaction, tournament)

        if row is None:
            return

        found = find_player(member, osu_name)

        if found is None:
            await not_found(interaction, "that player")
            return

        osu_id, name = found

        with db.connect() as conn:
            if round.value == "clear":
                conn.execute(
                    "DELETE FROM circuit_rounds WHERE tournament_id = ? AND osu_id = ?",
                    (tournament, osu_id),
                )
            else:
                conn.execute(
                    "INSERT INTO circuit_rounds (tournament_id, osu_id, round) "
                    "VALUES (?, ?, ?) ON CONFLICT(tournament_id, osu_id) "
                    "DO UPDATE SET round = excluded.round",
                    (tournament, osu_id, round.value),
                )

            conn.commit()

        await interaction.response.send_message(
            embed=EmbedFactory.success(
                "Round Saved",
                f"**{name}** in **{row['name']}**: **{round.name}**.",
            ),
            ephemeral=True,
        )

    @group.command(name="seed", description="Enter a player's qualifier seed.")
    @app_commands.describe(
        tournament="Tournament.", seed="Their seed: place by zsum in the qualifiers (1 = highest).",
        member="Discord member (linked account).", osu_name="Or an osu! username.",
    )
    async def seed(
        self,
        interaction: discord.Interaction,
        tournament: int,
        seed: app_commands.Range[int, 1, 5000],
        member: discord.Member | None = None,
        osu_name: str | None = None,
    ) -> None:
        row = await self.can_edit(interaction, tournament)

        if row is None:
            return

        found = find_player(member, osu_name)

        if found is None:
            await not_found(interaction, "that player")
            return

        osu_id, name = found

        with db.connect() as conn:
            conn.execute(
                "INSERT INTO circuit_seeds (tournament_id, osu_id, seed) "
                "VALUES (?, ?, ?) ON CONFLICT(tournament_id, osu_id) "
                "DO UPDATE SET seed = excluded.seed",
                (tournament, osu_id, seed),
            )
            conn.commit()

        await interaction.response.send_message(
            embed=EmbedFactory.success(
                "Seed Saved", f"**{name}** was seed **#{seed}** in **{row['name']}**."
            ),
            ephemeral=True,
        )

    @seed.autocomplete("tournament")
    async def _seed_ac(self, interaction, current):
        return await self.tournament_autocomplete(interaction, current)

    @round_set.autocomplete("tournament")
    async def _round_ac(self, interaction, current):
        return await self.tournament_autocomplete(interaction, current)

    # ---------------- administrators ----------------

    @group.command(name="adjust", description="Add or remove points by hand (admins).")
    @app_commands.describe(points="Points (negative to remove).", reason="Why.")
    async def adjust(
        self,
        interaction: discord.Interaction,
        points: app_commands.Range[float, -100, 100],
        reason: str,
        member: discord.Member | None = None,
        osu_name: str | None = None,
    ) -> None:
        if not await self.admin_only(interaction):
            return

        found = find_player(member, osu_name)

        if found is None:
            await not_found(interaction, "that player")
            return

        osu_id, name = found
        season = circuit.load_rules()["season"]["id"]

        with db.connect() as conn:
            conn.execute(
                "INSERT INTO circuit_adjustments "
                "(season, osu_id, osu_username, points, reason, added_by) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (season, osu_id, name, points, reason[:200], interaction.user.id),
            )
            conn.commit()

        await interaction.response.send_message(
            embed=EmbedFactory.success(
                "Adjustment Saved", f"**{name}**: {points:+g} points ({reason[:200]})"
            ),
            ephemeral=True,
        )

    @group.command(
        name="lock",
        description="Lock every player's category to their current rank (admins). Runs by itself on 1 Jan.",
    )
    async def lock(self, interaction: discord.Interaction) -> None:
        if not await self.admin_only(interaction) or interaction.guild is None:
            return

        await interaction.response.defer(ephemeral=True)
        rules = circuit.load_rules()
        data = await calculate(interaction.guild.id)
        ranks = await asyncio.to_thread(scene_stats.known_ranks)
        added = await asyncio.to_thread(
            circuit.lock_categories, rules, ranks, list(data.standings)
        )
        await interaction.followup.send(
            embed=EmbedFactory.success(
                "Categories Locked",
                f"{added} player(s) locked into the category of their current "
                "rank. Players already locked keep theirs.",
            ),
            ephemeral=True,
        )

    @group.command(name="set-category", description="Put a player in a category by hand (admins).")
    @app_commands.choices(category=category_choices())
    async def set_category(
        self,
        interaction: discord.Interaction,
        category: app_commands.Choice[str],
        member: discord.Member | None = None,
        osu_name: str | None = None,
    ) -> None:
        if not await self.admin_only(interaction):
            return

        found = find_player(member, osu_name)

        if found is None:
            await not_found(interaction, "that player")
            return

        circuit.set_category(circuit.load_rules(), found[0], category.value)
        await interaction.response.send_message(
            embed=EmbedFactory.success("Category Set", f"**{found[1]}** → {category.name}"),
            ephemeral=True,
        )

    @group.command(
        name="mappers",
        description="Look up who mapped the pool maps of this season (admins).",
    )
    async def mappers(self, interaction: discord.Interaction) -> None:
        if not await self.admin_only(interaction) or interaction.guild is None:
            return

        await interaction.response.defer(ephemeral=True)
        wanted = await asyncio.to_thread(
            circuit.pool_beatmaps_missing, interaction.guild.id
        )

        if not wanted:
            await interaction.followup.send(
                embed=EmbedFactory.info("Mappers", "Every pool map is already looked up."),
                ephemeral=True,
            )
            return

        found = await OsuAPI.get_beatmaps(wanted)
        saved = await asyncio.to_thread(circuit.save_creators, found, wanted)
        await interaction.followup.send(
            embed=EmbedFactory.success(
                "Mappers Saved",
                f"Looked up {saved} pool map(s); the API knew {len(found)} of them.",
            ),
            ephemeral=True,
        )

    @group.command(name="export", description="Export the table and every point as CSV (admins).")
    async def export(self, interaction: discord.Interaction) -> None:
        if not await self.admin_only(interaction) or interaction.guild is None:
            return

        await interaction.response.defer(ephemeral=True)
        data = await calculate(interaction.guild.id)
        await interaction.followup.send(
            content="Open them in Google Sheets with File → Import.",
            files=[
                discord.File(io.BytesIO(circuit.standings_csv(data).encode("utf-8")), "circuit-standings.csv"),
                discord.File(io.BytesIO(circuit.events_csv(data).encode("utf-8")), "circuit-points.csv"),
            ],
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Circuit(bot))
