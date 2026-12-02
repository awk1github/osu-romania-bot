# 🇷🇴 osu!Romania Discord Bot

A Discord bot built for the **osu!Romania** community.

---

## Features

### 🎯 osu! Integration

- Link Discord accounts with osu! accounts using the official osu! OAuth API.
- Display detailed osu! profiles, recent plays, top plays, and server leaderboards.
- Automatic beatmap embeds when osu! beatmap links are shared.
- Supports the osu!standard game mode.

---

### 🏆 Achievement Tracking

- Automatically monitors linked players for new achievements.
- Announces:
  - New #1 personal bests.
  - New Top 5 plays.
  - Play PP milestones.
  - Total PP milestones.
  - Global rank milestones.
  - Romania rank milestones.
- Includes rich embeds with beatmap information, score details, PP gains, rank changes, and direct osu! links.
- Duplicate achievement detection prevents repeated announcements.

---

### 🛡️ Moderation

- Ban, unban, kick, timeout, and untimeout members.
- Bulk message deletion (purge).
- Complete warning system with support for adding, viewing, removing, and clearing warnings.
- Moderator action logging with consistent embed formatting.

---

## 🛠️ Built With

- Python 3.12
- discord.py 2.7
- SQLite
- osu! OAuth API v2
- aiohttp

---

## 📂 Project Structure

```
Discord Bot/
│
├── cogs/
│   ├── achievements.py
│   ├── moderation.py
│   └── server_settings.py
├── osu/
│   ├── leaderboard.py
│   ├── listeners.py
│   ├── osu.py
│   ├── profile.py
│   └── scores.py
│
├── utils/
│   ├── __init__.py
│   ├── beatmap_embed.py
│   ├── cache.py
│   ├── embeds.py
│   ├── osu_embed.py
│   ├── osu_api.py
│   ├── score_embed.py
│   └── server_embed.py
│
├── database/
│   ├── init_db.py
│   └── bot.db
│
├── .env
├── .gitignore
├── config.json
├── main.py
├── README.md
└── requirements.txt
```

---

## 📋 Slash Commands

### osu!

| Command | Description |
|---------|-------------|
| `/link` | Link your Discord account to your osu! account. |
| `/profile` | Display an osu! player's profile. |
| `/recent` | Show a player's most recent score. |
| `/top` | Display a player's top plays. |
| `/leaderboard` | View the server's osu! leaderboard. |

---

### Moderation

| Command | Description |
|---------|-------------|
| `/mod ban` | Ban a member from the server. |
| `/mod unban` | Unban a previously banned user. |
| `/mod kick` | Kick a member from the server. |
| `/mod timeout` | Timeout a member for a specified duration. |
| `/mod untimeout` | Remove a member's timeout. |
| `/mod purge` | Delete a specified number of messages. |

#### Warning Management

| Command | Description |
|---------|-------------|
| `/mod warn add` | Issue a warning to a member. |
| `/mod warn list` | View all warnings for a member. |
| `/mod warn remove` | Remove a warning by its ID. |
| `/mod warn clear` | Remove all warnings from a member. |

---

### Server Configuration

| Command | Description |
|---------|-------------|
| `/server achievements` | Configure the achievement announcement channel or disable announcements. |
| `/server autorole` | Configure the role automatically given to new members or disable autorole. |
| `/server welcome` | Configure the welcome message channel or disable welcome messages. |
| `/server leave` | Configure the leave message channel or disable leave messages. |

---

### Tournaments

| Command | Description |
|---------|-------------|
| `/tournament setup` | Configure a rank bracket (4 Digit+, 5 Digit, 6 Digit or the public Tournament Scene): posts channel, staff role, ping role, LFT channel and the `#tournament-hub` channel where the bot keeps a board of active tournaments (Administrator only). |
| `/tournament config` | Show how every bracket is configured (Administrator only). |
| `/tournament create` | Post a tournament announcement in the channel of every rank bracket it covers (staff of those brackets and administrators). Open-rank tournaments are administrators only. Use `status: Already ongoing` for a tournament whose registration has already closed. `team_size` sets the players per team when it differs from the format (4v4 with teams of 8); `prize_pool` and `bracket_size` fill those details, and a Discord invite pasted in the links box is recognised. |
| `/tournament lineup` | Add or edit a tournament's lineup; every announcement post updates automatically (staff of the bracket(s) and administrators). |
| `/tournament edit` | Edit a tournament: a form pre-filled with its name, format, rank range, registration deadline and links (forum, Main Sheet, Discord, signup), plus the options `team_size`, `prize_pool` (`-` clears) and `bracket_size`. Team size is not tied to the format: a 4v4 tournament can have teams of 8. It follows the format's NvN only when it always was the same number. Staff of the tournament's rank range and administrators can use it; the announcement posts and the hub update themselves. The rank range must stay inside the same rank brackets, and a later deadline makes the reminders fire again. |
| `/tournament status` | Mark a tournament as registration open, ongoing or finished; posts and hub boards update automatically (staff of the bracket(s) and administrators). |
| `/tournament cancel` | Cancel a tournament and mark all its posts as cancelled (staff of the bracket(s) and administrators). |
| `/tournament pings` | Opt in or out of a bracket's tournament pings. |
| `/tournament notify` | DM everyone following a tournament: a stream, qualifier results, a match result or news, with an optional link (staff of the bracket(s) and administrators). |
| `/tournament following` | List the active tournaments you follow. |
| *Tournament hub* | The `#tournament-hub` board is two embeds: an overview (open/ongoing counts, next deadline, the compact list of active tournaments, a daily "💡 Did you know?", link to the submission queue) and a stats embed (top rated, in form over 90 days, scene pulse, latest results). The menu under it opens a tournament's full details and teams with the Follow / Looking-for-team buttons; the buttons open private stats pages: **Scene overview**, **Teams & standings** (standings from imported matches, strength preview from the members' skill ratings), **Players** (most active, win rate, maps won, win streak, highest score; all time and 90 days), **Records** (highest score and best match performance with their match links, closest and longest match, biggest upset) **Rankings** (top 10 by skill rating, rating movers over 30 days, newcomers), **Performances** (highest scores with the map, tournament and match link, and the best matches by match cost) and **Pools** (stats of all stored mappools: most reused and most played maps, highest average, average score by slot, labeled pools), **Head to head** (pick two players: ratings, direct matches with links, who won each map, and shared-map scores; a text file with every score is attached), and **My stats** (needs `/link`). The Tournament Scene hub lists only open-rank tournaments (restricted ones live in their digit hubs), while the *Next matches* block covers every tournament. Each digit hub's stats buttons only use tournaments that reach that bracket and only list players whose stored rank fits it (players with no stored rank are kept); the Scene's stats cover everything. Everything is based on the imported tournaments, counts only valid scores, and records come from matches with Romanian players. It re-renders after every change and every ~10 minutes. Team sizes are not limited. |
| `/tournament refresh` | Re-render a tournament's posts and hub boards, e.g. to add the buttons to an older post (staff of the bracket(s) and administrators). |
| `/tournament import` | Import a past tournament from its public Google Sheet: the bot reads every mp link in the sheet, fetches the matches from the osu! API and saves every match (the Romanian players' ones become their tournament history; the rest gives the wiki its winners and is data for the planned skill rating) (Administrator only; needs `GOOGLE_API_KEY` in `.env`). Stage names (Round of 16, Semifinals, ...) are read from headings in the sheet, and the field size is guessed from them; pick a `bracket` type (RO128, RO64, RO32, RO32 with 64 teams, RO16, RO16 with 32 teams) and `group_stage` to set it yourself. Players found in the sheet's team list are added to the lineup with their team, and matches their team played are saved for them even when they did not play the lobby. Tournaments with divisions (tabs named `D1 ...`, `Div 2 ...`, `Division 3 ...`) become one tournament per division (e.g. *Conyoh Cup VI — Division 2*), each with its own field, placements and winner; team names and scores are read from the sheet's own `team 1 | score | team 2` table when it has one. Safe to run again on the same tournament; run it again on tournaments imported earlier to also store their non-Romanian matches. |
| `/tournament inspect` | Show how the bot reads an osu! match (players, countries, sides, scores, and why it was kept or skipped) to debug imports (Administrator only). |
| `/tournament review-setup` | Choose the queue channel for suggested tournaments (a public channel where members send suggestions works well), and optionally a role to ping (Administrator only). |
| `/tournament submit` | Anyone can suggest a tournament by pasting its osu! forum link (and its Google Sheet; optional `name`, `rank_range`, `format`, `bracket_size`, `team_size`, `prize_pool`, `discord_link` and `signup_link` override what the bot reads from the post; `status` says whether it is open, running or finished, `deadline` sets the registration deadline). The bot reads the post through the osu! API and guesses the name, rank range (`4 digit`, `#1000-#9999`, `open rank`), format and team size, bracket size (`RO32`, `bracket size 64`), prize pool (the text under *Prize pool* / *Prizes*), the Main Sheet, the Discord invite and the signup link, then posts it publicly in the queue channel as a queued request (queue position, supporters count and a 👍 button anyone but the author can press, plus the staff Approve / Reject buttons). `/tournament submit` only works in the queue channel. A suggestion stays there until staff decide, then its post is deleted (the author gets a message, or a short note in the channel if their DMs are closed). Approving an open or running one opens the create form pre-filled so staff can fix anything before it is posted; approving a finished one imports it from its sheet (administrators only). Max 3 waiting suggestions per person. |
| `/tournament-profile` | A player's tournament profile: tournaments played, titles, match and map record, best finish and the list of tournaments. Pick a tournament in the menu to see every match they played there, or download the full match list as a text file. |
| *Website* | The `web/` folder is a static site (circuit table, every player's points with match links, rules, tournament list) that reads the bot's read-only `/api/v1/...` routes (`utils/web_api.py`, `utils/web_data.py`; results are calculated in a worker thread and cached 60 s). Deploy steps for Coolify with nginx on the host are in `web/README.md`. |
| `/circuit …` | The Romanian tournament circuit (Season 1: 1 Jan – 30 Jun 2027, rules and point values in `utils/circuit.py`, overridable with a `circuit_rules.json` file). Points are calculated by the bot from the stored tournaments, per rank category (1-999, 1,000-9,999, 10,000-99,999, 100,000+; the category is locked with `/circuit lock`): played +1 (a main-stage match; qualifier lobbies alone do not count), qualified +1/+2/+3 by how hard the cut was, first tournament +2, new format +1, active month +2, round reached (winner 8, final 5, semifinal 3, quarterfinal 2), qualifier seed (top 4 +2, top 5-8 +1, entered with `/circuit seed`), MVP (match cost +1 per match, zsum +3 per stage and +5 per tournament), clean sweep +1, top score of a stage +1, milestones (5/10/20 tournaments), staff roles 0.25 each with a halving for further roles in the same tournament, mapper +3 and host +5. `/circuit standings`, `player` (with a .txt of every point and its match link), `rules`, `todo`; staff: `staff-add`/`staff-remove`, `tournament` (counts, multiplier, qualifier size), `round`; admins: `adjust`, `lock`, `set-category`, `mappers`, `export` (CSV for Google Sheets). |
| `/tournament-skill` | A player's skill rating from every stored tournament score: each score is compared with everyone who played the same map with the same mods (in any tournament), strong fields count for more than weak ones, and few scores keep the rating near the average (Unranked below 30 scores). Buttons switch between an overview (rating ± margin, scores, maps, tournaments, strength of the opposition, percentile, points to the next tier), the player's best performances (the scores that beat their own rating by the most, each with its tournament, stage and match link) and an explanation of how the rating works. **Every score** pages through every stored score of the player with its match link, map link and its points (how many rating points that score added compared with a typical score on the map; sortable by newest, biggest gain, biggest loss and not counted, with the reason a score does not count), and **Score file (.txt)** sends the same list as a file with a check line (`1000 + sum of points - offset = rating`) so the rating can be re-added by hand. Only valid scores count (NoFail and ScoreV2 on, a sane score: anything above 1,300,000 is ignored, and a map of the tournament's pool: `/tournament import` reads the sheet's Mappool tab(s), and scores on other maps of a match, like warmups, are not counted; V2 is only required once the stored data shows it). Shows a tier: Unranked, then Bronze, Silver, Gold, Platinum, Diamond and Master with four divisions each (1 lowest to 4 highest) and Grandmaster. Tiers follow the rated Romanian players: roughly the lowest 24% are Bronze, then Silver 21%, Gold 18%, Platinum 14%, Diamond 10%, Master 8% and the top 5% Grandmaster, so a Bronze catch-all is impossible; the explanation page lists the current rating where each tier starts. With fewer than 20 rated players a fixed scale is used instead, and how they do per mod compared to their own level. |
| `/tournament-leaderboard` | Romanian players ranked by skill rating (at least 5 scores). Players with fewer than 30 scores are Unranked and show an estimated rating marked with `*`, which can still change a lot. |
| `/tournament history` | Show the tournaments (imported and hosted) a player has played in, with their placement. Long lists have ◀ ▶ page buttons (the same goes for `/tournament following`, a tournament's wiki teams and a player's matches in one tournament); `/tournament-profile` has an *All tournaments* button and *Newer / Older* buttons for its menu past 25 tournaments, and a post with a lineup too long for it gets a *📋 Full lineup* button. |
| `/tournament-pool` | The mappool of a tournament, read from the Mappool tab of its sheet by `/tournament import`: per map the slot, plays, players, average score and the best score with its player and match link, with a stage picker and the average score by slot (NM, HD, HR, DT, FM, TB). Without a tournament it shows the stats of all stored pools (maps reused across tournaments, most played, highest average, slot averages). Administrators can name a pool with `label` (e.g. Week 12; `-` clears). Pass rates are deliberately not shown (NoFail makes them meaningless). |
| `/tournament-wiki` | A tournament's page: details, winner and runner-up (worked out from the final), stages, the Romanian players by team, and links. Without a name it lists all tournaments with their winners, 15 per page with buttons. |
| `/tournament wiki-edit` | Add or change a wiki page's description, host, winner / runner-up (when the bot can't work them out), field size, bracket type, name and links (Administrator only; `-` clears a text field). Tournament posts and wiki pages show name, rank range, format, team size, bracket size, prize pool, the Main Sheet and the Discord invite. |
| `/tournament otr-preview` | Finds the tournaments Romanian players have played in via [o!TR](https://otr.stagec.net) and lists them in a text file. Saves only a catalog, imports nothing (Administrator only; needs `OTR_API_KEY` in `.env`). |
| `/tournament otr-sync` (also shows which fields o!TR gives each map, e.g. whether it flags warmups) | Imports the catalogued o!TR tournaments (`limit`, default 20, newest first; verified ones only unless `include_unverified`) with all their matches. o!TR has no stage names, so placements and winners need a sheet `/tournament import` with the same tournament name, which merges into the o!TR one (Administrator only). |

Tournament posts carry buttons:

- **🔔 Follow** – the bot DMs you the deadline reminders, lineup changes, status changes (started, finished, cancelled) and staff updates for that tournament. The follow is only saved when the confirmation DM could be delivered. Every DM has an **Unfollow** button.
- **🔎 Looking for team** (team tournaments, while registration is open) – asks a few questions and posts your LFT message in the bracket's LFT channel. Needs a linked osu! account (`/link`) and a rank inside the tournament's range. Press **Found a team** on the post when done; posts expire automatically when registration closes.

Deadline reminders are posted automatically in the bracket's posts channel (pinging the opt-in role) 24 hours and 1 hour before registration closes, and sent to followers by DM.

---

### Utility

| Command | Description |
|---------|-------------|
| `/testachievement` | Send a test achievement announcement (Administrator only). |

---

## 🔒 Security

The following files are ignored by Git:

- `.env`
- `.venv`
- `__pycache__/`
- `SQLite database`

Never share your Discord token or osu! client secret.

---

## 🤝 Contributing

Contributions, suggestions and bug reports are always welcome.

Feel free to open an issue or submit a pull request.

---

## 📄 License

This project is licensed under the MIT License.

---

<div align="center">

Made with ❤️ for the **osu!Romania** community.

</div>
## /help

`/help` opens a category menu (account, leaderboards, beatmaps, tournaments, stats hub, staff, automatic features, moderation, server settings) listing every command with its permission. The text lives in `PAGES` in `cogs/help.py`; update it when adding commands.

## Replay rendering (o!rdr)

`/render` takes an .osr file; a 🎬 **Render replay** button appears under `/recent` and `<rs` when osu! still has the online replay (`has_replay`, top 1000 of the map). Needs `ORDR_KEY` in the env. One render per user at a time, 5 minute cooldown (only started after a successful submit).

## Swiss stage

`/tournament import` and `/tournament wiki-edit` have an optional `swiss_stage` flag (like `group_stage`). A sheet tab or heading called Swiss / Swiss Stage / Swiss Round N is also detected automatically and counted as one "Swiss Stage" ranked after the qualifiers and before group stage and playoffs. Format shows as e.g. "Swiss stage + RO16".

## Schedule, match feed and automatic lineup

Tournaments with a Google Sheet link (open or ongoing; needs `GOOGLE_API_KEY`) are re-read by the bot every ~5 minutes while running (~30 when only taking registrations): new Romanian players in the team list join the lineup (posts re-rendered, followers told), the Mappool tab is stored, the schedule tabs are parsed and every finished lobby the sheet links is stored.

- **Hub**: a permanent *Next matches* block on every hub page lists the upcoming matches of all running tournaments, with the tournament and 🇷🇴 for Romanian players/teams.
- **Match feed**: `/tournament feed <channel>` (admins). About 20 minutes before a Romanian match its card is posted (with the stream if the sheet names exactly one Twitch channel or the row has one). Once the lobby exists (from the sheet's mp link, or found by team names among the latest osu! lobbies) the same message is edited after every map ("🔴 LIVE", picks named from the sheet mappool), and turns into the final result. If the lobby is only linked after the match, the result card is posted/edited then. osu! only reports a map when it ends, so "live" means map by map.
- Lobbies that exist when a tournament is first synced are saved quietly and not announced.
- Schedule times are read as UTC unless the cell names a zone; Discord shows them in each reader's own time zone.
