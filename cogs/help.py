from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

COLOR = discord.Color.blurple()
EMBED_LIMIT = 4000

# Each page: key -> (emoji, label, summary, [(field title, text), ...])
# Keep this in sync when commands are added or removed.
PAGES: dict[str, tuple[str, str, str, list[tuple[str, str]]]] = {
    "start": (
        "📖", "Start here",
        "The osu!Romania bot connects the server to osu!: profiles, scores, "
        "leaderboards, rank roles, and a full tournament system with stats. "
        "Pick a category below to see every command.",
        [
            ("Getting started", (
                "1. `/link` your osu! account (it is verified, no one can "
                "link someone else's).\n"
                "2. Try `/profile`, `/recent` and `/leaderboard`.\n"
                "3. Look at `/tournament-wiki` and `/tournament-skill` for "
                "the competitive scene."
            )),
            ("Categories", (
                "👤 Account & profiles\n"
                "🏆 Leaderboards & counties\n"
                "🗺️ Beatmaps & chat shortcuts\n"
                "🏟️ Tournaments (everyone)\n"
                "📊 Tournament stats hub\n"
                "🏅 Tournament circuit\n"
                "🏆 Mini Cups\n"
                "🛠️ Tournament staff & admins\n"
                "🔔 Automatic features\n"
                "🛡️ Moderation\n"
                "⚙️ Server settings"
            )),
        ],
    ),
    "account": (
        "👤", "Account & profiles",
        "Link your account once and the bot knows who you are everywhere.",
        [
            ("Account", (
                "`/link` — Verify and link your osu! account\n"
                "`/unlink` — Remove the link\n"
                "`/refresh-rank` — Re-check your global rank and update your "
                "rank role"
            )),
            ("Profiles", (
                "`/profile` — Your linked profile\n"
                "`/profile username:<player>` — Any osu! player\n"
                "`/profile member:<member>` — A linked Discord member\n"
                "`/osu <username>` — Quick osu! player lookup"
            )),
            ("Scores", (
                "`/recent [username]` — Most recent play (yours if empty)\n"
                "`/top [username]` — Best plays (yours if empty)"
            )),
            ("Replays (o!rdr)", (
                "`/render <replay.osr> [custom_skin]` — Render a replay "
                "file into a video\n"
                "🎬 **Render replay** button — shown under `/recent` / `<rs` "
                "when osu! still has the replay (top 1000 of the map's "
                "leaderboard); the bot downloads it and renders it for you.\n"
                "One render at a time, 5 minute cooldown per user."
            )),
        ],
    ),
    "boards": (
        "🏆", "Leaderboards & counties",
        "Rankings of Romanian players on the server and per county.",
        [
            ("Commands", (
                "`/leaderboard [page]` — osu!Romania server leaderboard of "
                "linked players\n"
                "`/county leaderboard <county> [page]` — Leaderboard of one "
                "Romanian county\n"
                "`/county sync` — Update all county leaderboards "
                "(**Administrator**)"
            )),
            ("Rank roles", (
                "Linked members automatically get a role matching their "
                "global rank (1–999, 1k–9.9k, 10k–99k, 100k–999k, 1M+), kept "
                "up to date by the bot. Use `/refresh-rank` to update yours "
                "right away. Admins set the roles with `/server rankroles`."
            )),
        ],
    ),
    "maps": (
        "🗺️", "Beatmaps & chat shortcuts",
        "Things that work just by typing in chat.",
        [
            ("Beatmap links", (
                "Post an `osu.ppy.sh/beatmaps/…` or `/beatmapsets/…#mode/…` "
                "link and the bot replies with the map's info and the server "
                "leaderboard for it."
            )),
            ("Chat commands", (
                "`<rs [username]` — Recent play, same as `/recent` (with the "
                "Render button when available)\n"
                "`<c [username]` — Compare: reply to a message with a beatmap "
                "link to see that player's score on the map"
            )),
        ],
    ),
    "tournaments": (
        "🏟️", "Tournaments (everyone)",
        "Find tournaments, follow them, look up players and past results.",
        [
            ("Browse & follow", (
                "Tournament announcements are posted per rank bracket with "
                "buttons to **follow** (DMs for stream, results, news). "
                "Looking-for-team posts have *Looking for team* / *Found a "
                "team* buttons.\n"
                "`/tournament following` — Tournaments you follow\n"
                "`/tournament pings` — Opt in or out of a bracket's ping role"
            )),
            ("Players & history", (
                "`/tournament history [player]` — Tournaments a player has "
                "played in\n"
                "`/tournament-profile [player]` — Tournament record and "
                "history\n"
                "`/tournament-skill [player]` — Skill rating, tier and rank"
            )),
            ("Wiki & rankings", (
                "`/tournament-wiki [tournament]` — Details, winners and "
                "Romanian players (list if empty)\n"
                "`/tournament-leaderboard` — Romanian players by skill rating\n"
                "`/tournament-pool [tournament]` — A mappool with map stats; "
                "empty shows stats across all pools"
            )),
            ("Suggest a tournament", (
                "`/tournament submit <forum_link>` — Suggest a tournament "
                "from its osu! forum post (add the Google Sheet for finished "
                "ones). Staff review it in a queue before it goes public."
            )),
        ],
    ),
    "hub": (
        "📊", "Tournament stats hub",
        "The #tournament-hub board is kept up to date by the bot and has "
        "a menu and buttons for every page.",
        [
            ("Pages", (
                "(stats pages use only the hub's own bracket; the Scene hub lists open-rank tournaments only)\n"
                "**Overview** — scene totals, active tournaments, fun fact, "
                "a permanent **Next matches** block (upcoming matches of "
                "every running tournament, 🇷🇴 on Romanian players)\n"
                "**Teams** — rosters and standings of ongoing/upcoming "
                "tournaments\n"
                "**Players** — players of the moment and top performers\n"
                "**Records** — biggest scores, upsets, match records "
                "(Romanian players only)\n"
                "**Rankings** — movers and newcomers\n"
                "**Performances** — best scores (map, tournament, match "
                "link) and best matches by match cost\n"
                "**Pools** — mappool stats per stage and global\n"
                "**Versus** — head to head between two players with a "
                "full text report\n"
                "**My stats** — your own numbers (needs `/link`)"
            )),
            ("How stats are calculated", (
                "• Only **valid scores** count: NoFail on, at most 1,300,000 "
                "points (and ScoreV2 once the data uses it); warmups outside "
                "a stored pool are ignored.\n"
                "• **Skill rating**: 1000 + 200·z from a fit of every score "
                "against map difficulty and player skill. Under 30 scores = "
                "unranked `*`, leaderboard needs 5+.\n"
                "• **Tiers**: Bronze 1 → Grandmaster, set by percentile among "
                "established Romanian players.\n"
                "• **Match cost**: 2/(n+2) · Σ (score / map average)."
            )),
        ],
    ),
    "circuit": (
        "🏅", "Tournament circuit",
        "Players earn points in tournaments during a season; the best of "
        "every rank category meet in a final. Points are calculated by the "
        "bot from the stored tournaments.",
        [
            ("Everyone", (
                "`/circuit rules` — How points are earned\n"
                "`/circuit standings [category]` — The table\n"
                "`/circuit player [member]` — A player's points by rule, "
                "with a file listing every point and its match link\n"
                "`/circuit todo` — Tournaments missing information"
            )),
            ("Staff of a bracket / admins", (
                "`/circuit staff-add` / `staff-remove` — Referee, mappooler, "
                "caster, streamer, playtester, host (you cannot give "
                "yourself points)\n"
                "`/circuit tournament` — Counts or not, multiplier, "
                "qualifier size\n"
                "`/circuit round` — Set the round a player reached\n"
                "`/circuit seed` — Enter a qualifier seed (top 8 earn points)"
            )),
            ("Administrator", (
                "`/circuit adjust` — Points by hand (with a reason)\n"
                "`/circuit lock` / `set-category` — Rank categories\n"
                "`/circuit mappers` — Look up pool mappers\n"
                "`/circuit export` — CSV for Google Sheets"
            )),
        ],
    ),
    "minicup": (
        "🏆", "Mini Cups",
        "Monthly 1v1 tournaments run by the bot: random seeds, any number "
        "of players, the whole bracket in one day. Winning one adds +3 to "
        "your Circuit points on top of the normal points.",
        [
            ("Everyone", (
                "`/minicup list` — Mini Cups, open ones first\n"
                "`/minicup join` — Sign up (or press **Join** on the cup's message; needs `/link`)\n"
                "`/minicup leave` — Take yourself out before the draw\n"
                "`/minicup players` — Who is signed up, with seeds after the draw\n"
                "`/minicup bracket` — A picture of the bracket with the results"
            )),
            ("Staff of a bracket / admins", (
                "`/minicup setup` — (admin, once) Pick the channels for match threads and results, and the mod role for disputes\n"
                "`/minicup create` — Open a Mini Cup (date in Romania time, best of 3-15): one message with banner, Join button, info, rules and players with their skill rating\n"
                "`/minicup bestof` — Change the match length before the first result\n"
                "`/minicup remove` — Take a player out before the draw\n"
                "`/minicup draw` — Close sign-up, draw random seeds, put the bracket on the "
                "cup's message and open a thread per match "
                "(`redo` draws again while no result is entered)\n"
                "`/minicup schedule` — Set when a round starts; shown on the "
                "website calendar\n"
                "`/minicup result` — Enter a match: winner, score and the "
                "lobby link (the lobby makes the match count for the Circuit)\n"
                "`/minicup reopen` — Take a result back (for example after a dispute)\n"
                "`/minicup post` — Post the cup's message again (with bracket and missing threads)\n"
                "`/minicup cancel` — Cancel a Mini Cup"
            )),
        ],
    ),
    "staff": (
        "🛠️", "Tournament staff & admins",
        "Staff of a bracket and administrators. Some need **Administrator**.",
        [
            ("Managing tournaments (staff of the bracket / admins)", (
                "`/tournament create` — Post an announcement\n"
                "`/tournament lineup` — Add or edit the lineup\n"
                "`/tournament edit` — Edit details and update posts\n"
                "`/tournament status` — Open / ongoing / finished\n"
                "`/tournament cancel` — Cancel and mark posts\n"
                "`/tournament notify` — DM followers (stream, results, news)\n"
                "`/tournament refresh` — Re-render posts (adds missing buttons)"
            )),
            ("Data & wiki (**Administrator**)", (
                "`/tournament import` — Import a past tournament from its "
                "Google Sheet (also reads its Mappool tab)\n"
                "`/tournament feed [channel] [off]` — Match feed channel: "
                "Romanian matches are announced shortly before they start "
                "(with the stream link if the sheet has one) and the "
                "message is updated after every map until the result, with "
                "every pick named from the sheet's mappool\n"
                "`/tournament otr-preview` — Tournaments o!TR has for "
                "Romanians\n"
                "`/tournament otr-sync` — Import them\n"
                "`/tournament inspect <match>` — How the bot reads a match\n"
                "`/tournament wiki-edit` — Edit a wiki page (name, host, "
                "winner, links…)\n"
                "`/tournament-pool <tournament> label:` — Name a pool, "
                "e.g. Week 12"
            )),
            ("Setup (**Administrator**)", (
                "`/tournament setup` — Channels and roles of a rank bracket "
                "(posts, staff, ping, LFT, hub)\n"
                "`/tournament config` — Show every bracket's setup\n"
                "`/tournament review-setup` — Queue channel for suggested "
                "tournaments"
            )),
        ],
    ),
    "auto": (
        "🔔", "Automatic features",
        "Things the bot does on its own.",
        [
            ("Running in the background", (
                "• **Rank roles** are refreshed for linked members.\n"
                "• **Achievements** (every 15 min): new top plays, pp and "
                "rank milestones are announced in the achievement channel.\n"
                "• **Sheets** of tournaments with a link are re-read: new "
                "Romanian players join the lineup (followers told), pools "
                "and schedules are stored, finished lobbies are saved.\n"
                "• **Match feed** (if set with `/tournament feed`) announces "
                "and follows Romanian matches.\n"
                "• **Tournament hub** refreshes itself; reminders and "
                "deadlines are tracked and followers notified.\n"
                "• **Live streams**: members who are streaming get the "
                "live role (shown at the top of the member list) and their "
                "stream is posted in the streams channel.\n"
                "• **Welcome / leave messages** and **autorole** for new "
                "members.\n"
                "• **Beatmap link embeds** and `<rs` / `<c` shortcuts."
            )),
        ],
    ),
    "mod": (
        "🛡️", "Moderation",
        "Each command needs the matching Discord permission.",
        [
            ("Actions", (
                "`/mod purge <amount>` — Delete messages "
                "(*Manage Messages*)\n"
                "`/mod timeout <member> <minutes> [reason]` — "
                "(*Moderate Members*)\n"
                "`/mod untimeout <member>` — (*Moderate Members*)\n"
                "`/mod kick <member> [reason]` — (*Kick Members*)\n"
                "`/mod ban <member> [reason]` — (*Ban Members*)\n"
                "`/mod unban <user_id>` — (*Ban Members*)"
            )),
            ("Warnings (*Moderate Members*)", (
                "`/warn add <member> <reason>`\n"
                "`/warn list <member>`\n"
                "`/warn remove <warning_id>`\n"
                "`/warn clear <member>`"
            )),
        ],
    ),
    "server": (
        "⚙️", "Server settings",
        "All `/server` commands need **Administrator**. Leave the option "
        "empty to switch a feature off.",
        [
            ("Messages & roles", (
                "`/server welcome [channel]` — Welcome messages\n"
                "`/server leave [channel]` — Leave messages\n"
                "`/server autorole [role]` — Role given to new members\n"
                "`/server achievements [channel]` — Achievement "
                "announcements"
            )),
            ("Rank roles", (
                "`/server rankroles` — Set the roles for each global-rank "
                "range\n"
                "`/server rankroles-disable` — Turn it off\n"
                "`/server rankroles-refresh` — Refresh every linked member"
            )),
            ("Live streams", (
                "`/streams setup <role> <channel> [ping_role] [osu_only] "
                "[linked_only] [move_to_top]` — Live role + stream posts\n"
                "`/streams status` — Settings and who is live\n"
                "`/streams refresh` — Re-check everyone now\n"
                "`/streams disable` — Turn it off"
            )),
        ],
    ),
}


def build_embed(key: str) -> discord.Embed:
    emoji, label, summary, fields = PAGES[key]
    embed = discord.Embed(
        title=f"{emoji} {label}", description=summary, color=COLOR
    )
    for name, text in fields:
        embed.add_field(name=name, value=text[:1024], inline=False)
    embed.set_footer(text="Use the menu below to switch category.")
    return embed


class HelpSelect(discord.ui.Select):
    def __init__(self, current: str) -> None:
        super().__init__(
            placeholder="Choose a category",
            options=[
                discord.SelectOption(
                    label=label, value=key, emoji=emoji, default=key == current
                )
                for key, (emoji, label, _s, _f) in PAGES.items()
            ],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        key = self.values[0]
        await interaction.response.edit_message(
            embed=build_embed(key), view=HelpView(key)
        )


class HelpView(discord.ui.View):
    def __init__(self, current: str = "start") -> None:
        super().__init__(timeout=600)
        self.add_item(HelpSelect(current))


class Help(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(
        name="help",
        description="Every command and feature of the bot."
    )
    async def help(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=build_embed("start"), view=HelpView("start"), ephemeral=True
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(Help(bot))
