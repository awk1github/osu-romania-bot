from __future__ import annotations

import sqlite3
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
DATABASE_DIR = BASE_DIR / "database"
DATABASE_PATH = DATABASE_DIR / "bot.db"


SCHEMA = """
CREATE TABLE IF NOT EXISTS osu_accounts (
    discord_id INTEGER PRIMARY KEY,
    osu_id INTEGER NOT NULL,
    osu_username TEXT NOT NULL,
    pp REAL,
    global_rank INTEGER,
    country_rank INTEGER,
    accuracy REAL,
    avatar_url TEXT,
    country_code TEXT,
    last_updated TEXT,
    achievements_enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS guild_settings (
    guild_id INTEGER PRIMARY KEY,
    achievement_channel_id INTEGER,
    achievements_enabled INTEGER NOT NULL DEFAULT 1,
    autorole_id INTEGER,
    autorole_enabled INTEGER NOT NULL DEFAULT 0,
    welcome_channel_id INTEGER,
    welcome_enabled INTEGER NOT NULL DEFAULT 0,
    leave_channel_id INTEGER,
    leave_enabled INTEGER NOT NULL DEFAULT 0,
    rank_roles_enabled INTEGER NOT NULL DEFAULT 0,
    rank_1_999_role_id INTEGER,
    rank_1000_9999_role_id INTEGER,
    rank_10000_99999_role_id INTEGER,
    rank_100000_999999_role_id INTEGER,
    rank_1000000_plus_role_id INTEGER
);

CREATE TABLE IF NOT EXISTS osu_oauth_states (
    state TEXT PRIMARY KEY,
    discord_id INTEGER NOT NULL,
    guild_id INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_osu_accounts_osu_id
ON osu_accounts (osu_id);

CREATE TABLE IF NOT EXISTS osu_counties (
    osu_id INTEGER PRIMARY KEY,
    osu_username TEXT NOT NULL,
    county_code TEXT NOT NULL,
    county_name TEXT NOT NULL,
    county_rank INTEGER,
    pp REAL,
    global_rank INTEGER,
    country_rank INTEGER,
    avatar_url TEXT,
    last_updated TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS achievement_snapshots (
    osu_id INTEGER PRIMARY KEY,
    total_pp REAL,
    global_rank INTEGER,
    country_rank INTEGER,
    top_score_id INTEGER,
    top_score_pp REAL,
    top_10_json TEXT NOT NULL DEFAULT '[]',
    initialized INTEGER NOT NULL DEFAULT 0,
    last_checked TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS achievement_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    osu_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    event_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS warnings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    moderator_id INTEGER NOT NULL,
    reason TEXT NOT NULL,
    date TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_osu_accounts_osu_id
ON osu_accounts (osu_id);

CREATE INDEX IF NOT EXISTS idx_osu_counties_county_rank
ON osu_counties (county_code, county_rank);

CREATE INDEX IF NOT EXISTS idx_achievement_events_osu_id
ON achievement_events (osu_id);

CREATE INDEX IF NOT EXISTS idx_warnings_user_id
ON warnings (user_id);

-- --------------------------------------------------
-- TOURNAMENTS
-- All dates are stored as UTC ISO-8601 strings
-- (e.g. 2026-12-10T18:00:00+00:00).
-- --------------------------------------------------

-- One row per rank bracket: '4digit', '5digit', '6digit' or 'scene'
-- (the public Tournament Scene, used for open-rank tournaments).
CREATE TABLE IF NOT EXISTS tournament_brackets (
    guild_id INTEGER NOT NULL,
    bracket TEXT NOT NULL
        CHECK (bracket IN ('4digit', '5digit', '6digit', 'scene')),
    staff_role_id INTEGER,
    posts_channel_id INTEGER,
    lft_channel_id INTEGER,
    ping_role_id INTEGER,
    -- The #tournament-hub board: one message the bot keeps updated.
    hub_channel_id INTEGER,
    hub_message_id INTEGER,
    PRIMARY KEY (guild_id, bracket)
);

CREATE TABLE IF NOT EXISTS tournaments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    format TEXT NOT NULL,
    team_size INTEGER NOT NULL DEFAULT 1,
    rank_min INTEGER,
    rank_max INTEGER,
    beginner_friendly INTEGER NOT NULL DEFAULT 0,
    registration_deadline TEXT NOT NULL,
    start_date TEXT,
    forum_url TEXT,
    sheet_url TEXT,
    signup_url TEXT,
    status TEXT NOT NULL DEFAULT 'registration'
        CHECK (status IN (
            'registration',
            'ongoing',
            'finished',
            'cancelled'
        )),
    reminded_24h INTEGER NOT NULL DEFAULT 0,
    reminded_1h INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    -- 1 for tournaments added with /tournament import (history of
    -- tournaments that were not hosted through the bot).
    imported INTEGER NOT NULL DEFAULT 0,
    -- Size of the field (teams or players), when known.
    teams INTEGER,
    -- Imported tournaments: bracket type key (see BRACKET_TYPES in
    -- utils/tournament_import.py) and whether there was a group stage.
    bracket_type TEXT,
    group_stage INTEGER NOT NULL DEFAULT 0,
    -- Whether there was a Swiss stage.
    swiss_stage INTEGER NOT NULL DEFAULT 0,
    -- Imported tournaments with divisions: one tournament per division,
    -- sharing the series name (the name without the division).
    series TEXT,
    division TEXT,
    -- o!TR tournament this was synced from (or matches), if any.
    otr_id INTEGER
);

-- Tournaments o!TR knows Romanian players played in (see utils/otr.py).
CREATE TABLE IF NOT EXISTS otr_catalog (
    otr_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    abbreviation TEXT,
    forum_url TEXT,
    rank_min INTEGER,
    lobby_size INTEGER NOT NULL DEFAULT 1,
    start_time TEXT,
    end_time TEXT,
    verification INTEGER NOT NULL DEFAULT 0,
    ro_players INTEGER NOT NULL DEFAULT 0,
    -- comma separated osu ids of those players
    players TEXT,
    -- the stored tournament, once imported or matched
    tournament_id INTEGER
        REFERENCES tournaments (id) ON DELETE SET NULL
);

-- A tournament can be announced in several channels (one per rank
-- bracket it covers), so every announcement message is stored here.
CREATE TABLE IF NOT EXISTS tournament_posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    bracket TEXT NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    UNIQUE (tournament_id, bracket)
);

-- The lineup: one row per registered player.
CREATE TABLE IF NOT EXISTS tournament_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    osu_id INTEGER NOT NULL,
    osu_username TEXT NOT NULL,
    team_name TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0,
    round_reached TEXT,
    placement INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (tournament_id, osu_id)
);

-- Players the sheet lists in the same team as a Romanian player, so a
-- lineup can show the whole team. Not known to be Romanian (no flag).
CREATE TABLE IF NOT EXISTS tournament_teammates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    team_name TEXT NOT NULL,
    name TEXT NOT NULL,
    UNIQUE (tournament_id, team_name, name)
);

CREATE TABLE IF NOT EXISTS tournament_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    mp_id INTEGER NOT NULL,
    stage TEXT,
    played_at TEXT,
    -- Lobby title, e.g. 'RSC2: (Team A) vs (Team B)'.
    name TEXT,
    -- 'match' (two sides, a winner) or 'qualifier' (scores only).
    kind TEXT NOT NULL DEFAULT 'match',
    team_a TEXT,
    team_b TEXT,
    points_a INTEGER,
    points_b INTEGER,
    UNIQUE (tournament_id, mp_id)
);

-- How many matches the sheet lists per stage (all teams, not just
-- the Romanian ones). Used to work out the size of a tournament.
CREATE TABLE IF NOT EXISTS tournament_stages (
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    stage TEXT NOT NULL,
    matches INTEGER NOT NULL,
    PRIMARY KEY (tournament_id, stage)
);

-- Extra information an administrator adds to a tournament's wiki page
-- (/tournament wiki-edit). Winner and runner-up override what the
-- bot works out from the final match.
CREATE TABLE IF NOT EXISTS tournament_wiki (
    tournament_id INTEGER PRIMARY KEY
        REFERENCES tournaments (id) ON DELETE CASCADE,
    description TEXT,
    host TEXT,
    winner TEXT,
    runner_up TEXT,
    -- JSON list of [label, url] pairs.
    links TEXT,
    updated_by INTEGER,
    updated_at TEXT
);

-- The players who actually played in a match. side is 'a' or 'b'
-- (NULL in qualifier lobbies).
CREATE TABLE IF NOT EXISTS tournament_match_players (
    match_id INTEGER NOT NULL
        REFERENCES tournament_matches (id) ON DELETE CASCADE,
    osu_id INTEGER NOT NULL,
    osu_username TEXT NOT NULL,
    country_code TEXT,
    side TEXT,
    -- 0 when the player is listed for the match in the tournament
    -- sheet (their team played) but never scored in the lobby.
    played INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (match_id, osu_id)
);

-- One row per map played. winner is 'a', 'b' or NULL (tie/unknown).
CREATE TABLE IF NOT EXISTS tournament_match_games (
    match_id INTEGER NOT NULL
        REFERENCES tournament_matches (id) ON DELETE CASCADE,
    game_id INTEGER NOT NULL,
    beatmap_id INTEGER NOT NULL,
    mods TEXT,
    winner TEXT,
    played_at TEXT,
    PRIMARY KEY (match_id, game_id)
);

-- The maps of a tournament's mappool, read from the Mappool tab of its
-- sheet. Scores on other maps of a match (warmups) are not counted.
-- stage is '' when the sheet does not say.
CREATE TABLE IF NOT EXISTS tournament_pool_maps (
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    stage TEXT NOT NULL DEFAULT '',
    beatmap_id INTEGER NOT NULL,
    slot TEXT,
    PRIMARY KEY (tournament_id, stage, beatmap_id)
);

-- A name for a stored pool, e.g. 'Week 12' for weekly pools.
CREATE TABLE IF NOT EXISTS tournament_pool_info (
    tournament_id INTEGER PRIMARY KEY
        REFERENCES tournaments (id) ON DELETE CASCADE,
    label TEXT
);

-- The circuit (utils/circuit.py): per-tournament settings, staff roles,
-- manual adjustments, rounds entered by hand, the category each player
-- was locked into for the season, and the mappers of pool maps.
CREATE TABLE IF NOT EXISTS circuit_tournaments (
    tournament_id INTEGER PRIMARY KEY
        REFERENCES tournaments (id) ON DELETE CASCADE,
    counts INTEGER NOT NULL DEFAULT 1,
    multiplier REAL NOT NULL DEFAULT 1,
    has_qualifiers INTEGER,
    qualifier_players INTEGER,
    bracket_slots INTEGER
);

CREATE TABLE IF NOT EXISTS circuit_staff (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    osu_id INTEGER NOT NULL,
    osu_username TEXT NOT NULL,
    role TEXT NOT NULL,
    added_by INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (tournament_id, osu_id, role)
);

CREATE TABLE IF NOT EXISTS circuit_adjustments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    season TEXT NOT NULL,
    osu_id INTEGER NOT NULL,
    osu_username TEXT NOT NULL,
    points REAL NOT NULL,
    reason TEXT,
    added_by INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS circuit_seeds (
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    osu_id INTEGER NOT NULL,
    seed INTEGER NOT NULL,
    PRIMARY KEY (tournament_id, osu_id)
);

CREATE TABLE IF NOT EXISTS circuit_rounds (
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    osu_id INTEGER NOT NULL,
    round TEXT NOT NULL,
    PRIMARY KEY (tournament_id, osu_id)
);

CREATE TABLE IF NOT EXISTS circuit_players (
    season TEXT NOT NULL,
    osu_id INTEGER NOT NULL,
    rank_at_lock INTEGER,
    category TEXT NOT NULL,
    PRIMARY KEY (season, osu_id)
);

CREATE TABLE IF NOT EXISTS circuit_creators (
    beatmap_id INTEGER PRIMARY KEY,
    creator_ids TEXT NOT NULL
);

-- The channel where matches are announced and followed live.
CREATE TABLE IF NOT EXISTS guild_feed (
    guild_id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL
);

-- 0 until the first sheet sync has stored the lobbies that already
-- exist (they are not announced one by one).
CREATE TABLE IF NOT EXISTS tournament_sync (
    tournament_id INTEGER PRIMARY KEY
        REFERENCES tournaments (id) ON DELETE CASCADE,
    baselined INTEGER NOT NULL DEFAULT 0
);

-- A match posted in the feed channel: its message, lobby and state
-- (announced -> live -> done, or expired).
CREATE TABLE IF NOT EXISTS feed_matches (
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    match_key TEXT NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER,
    mp_id INTEGER,
    state TEXT NOT NULL DEFAULT 'announced',
    PRIMARY KEY (tournament_id, match_key)
);

-- Matches of the sheet's schedule tabs.
CREATE TABLE IF NOT EXISTS tournament_schedule (
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    match_key TEXT NOT NULL,
    stage TEXT,
    when_utc TEXT,
    has_time INTEGER NOT NULL DEFAULT 1,
    team1 TEXT,
    team2 TEXT,
    romanian INTEGER NOT NULL DEFAULT 0,
    played INTEGER NOT NULL DEFAULT 0,
    mp_id INTEGER,
    twitch TEXT,
    PRIMARY KEY (tournament_id, match_key)
);

-- Mini Cups run by the bot (utils/minicup.py): one row per bracket match,
-- round 1 = the first round. Players are osu ids; NULL = not known yet
-- (or a bye in round 1). The winner moves into the next round's row.
CREATE TABLE IF NOT EXISTS minicup_matches (
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    round INTEGER NOT NULL,
    slot INTEGER NOT NULL,
    player_a INTEGER,
    player_b INTEGER,
    winner INTEGER,
    score_a INTEGER,
    score_b INTEGER,
    mp_id INTEGER,
    when_utc TEXT,
    PRIMARY KEY (tournament_id, round, slot)
);

-- The Discord messages of a Mini Cup: the sign-up message (kind 'signup',
-- with the Join button) and the bracket message (kind 'bracket').
CREATE TABLE IF NOT EXISTS minicup_posts (
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    PRIMARY KEY (tournament_id, kind)
);

-- Settings of a Mini Cup: the length of every match (best of N maps).
CREATE TABLE IF NOT EXISTS minicup_settings (
    tournament_id INTEGER PRIMARY KEY
        REFERENCES tournaments (id) ON DELETE CASCADE,
    best_of INTEGER NOT NULL DEFAULT 7
);

-- Where the bot runs the Mini Cups of a server: the channel that gets a
-- thread per match, the channel that gets the results, and the mod role
-- that is called when a result is disputed.
CREATE TABLE IF NOT EXISTS minicup_config (
    guild_id INTEGER PRIMARY KEY,
    matches_channel_id INTEGER,
    results_channel_id INTEGER,
    mod_role_id INTEGER
);

-- The Discord side of a match: its thread, the first message in it, the
-- result message (with the Dispute button) and who entered the result
-- (NULL = staff). One row per match that has a thread or a result message.
CREATE TABLE IF NOT EXISTS minicup_threads (
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    round INTEGER NOT NULL,
    slot INTEGER NOT NULL,
    thread_id INTEGER,
    start_message_id INTEGER,
    result_channel_id INTEGER,
    result_message_id INTEGER,
    submitted_by INTEGER,
    disputed_by INTEGER,
    corrected INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (tournament_id, round, slot)
);

-- Lobbies already handled by the live feed (posted or baselined).
CREATE TABLE IF NOT EXISTS tournament_feed_posted (
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    mp_id INTEGER NOT NULL,
    PRIMARY KEY (tournament_id, mp_id)
);

CREATE TABLE IF NOT EXISTS tournament_match_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER NOT NULL
        REFERENCES tournament_matches (id) ON DELETE CASCADE,
    game_id INTEGER NOT NULL,
    beatmap_id INTEGER NOT NULL,
    osu_id INTEGER NOT NULL,
    score INTEGER NOT NULL,
    accuracy REAL,
    mods TEXT,
    team TEXT,
    passed INTEGER NOT NULL DEFAULT 1,
    UNIQUE (match_id, game_id, osu_id)
);

-- Players who pressed "Follow" on a tournament and get DMs about it.
-- Tournaments members suggest with /tournament submit; staff approve
-- them in the review channel.
CREATE TABLE IF NOT EXISTS tournament_submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    submitted_by INTEGER NOT NULL,
    topic_id INTEGER,
    forum_url TEXT NOT NULL,
    sheet_url TEXT,
    signup_url TEXT,
    name TEXT NOT NULL,
    format TEXT,
    rank_min INTEGER,
    rank_max INTEGER,
    deadline TEXT,
    team_size INTEGER,
    prize_pool TEXT,
    discord_url TEXT,
    bracket_size TEXT,
    -- 'registration', 'ongoing' or 'finished'
    status TEXT NOT NULL DEFAULT 'registration',
    -- 'pending', 'approved' or 'rejected'
    state TEXT NOT NULL DEFAULT 'pending',
    review_channel_id INTEGER,
    review_message_id INTEGER,
    tournament_id INTEGER,
    decided_by INTEGER,
    reason TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Members' votes of support for a suggestion in the queue.
CREATE TABLE IF NOT EXISTS tournament_submission_votes (
    submission_id INTEGER NOT NULL
        REFERENCES tournament_submissions (id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL,
    PRIMARY KEY (submission_id, user_id)
);

CREATE TABLE IF NOT EXISTS tournament_review_settings (
    guild_id INTEGER PRIMARY KEY,
    review_channel_id INTEGER,
    review_role_id INTEGER
);

CREATE TABLE IF NOT EXISTS tournament_follows (
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    discord_id INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (tournament_id, discord_id)
);

-- "Looking for team" posts made with the LFT button.
CREATE TABLE IF NOT EXISTS tournament_lft (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tournament_id INTEGER NOT NULL
        REFERENCES tournaments (id) ON DELETE CASCADE,
    bracket TEXT NOT NULL,
    discord_id INTEGER NOT NULL,
    osu_id INTEGER NOT NULL,
    channel_id INTEGER,
    message_id INTEGER,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'found', 'expired')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- A player can only have one open LFT post per tournament.
CREATE UNIQUE INDEX IF NOT EXISTS idx_tournament_lft_one_open
ON tournament_lft (tournament_id, discord_id)
WHERE status = 'open';

CREATE INDEX IF NOT EXISTS idx_tournament_follows_user
ON tournament_follows (discord_id);

CREATE INDEX IF NOT EXISTS idx_tournaments_status_deadline
ON tournaments (status, registration_deadline);

CREATE INDEX IF NOT EXISTS idx_tournament_entries_osu_id
ON tournament_entries (osu_id);

CREATE INDEX IF NOT EXISTS idx_tournament_match_players_osu_id
ON tournament_match_players (osu_id);

-- The website: news posts written by staff, and message counts per day
-- and channel (counts only, never message content) for the server stats.
CREATE TABLE IF NOT EXISTS site_text (
    lang TEXT NOT NULL,
    path TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_by INTEGER,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (lang, path)
);

CREATE TABLE IF NOT EXISTS site_news (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    author_id INTEGER NOT NULL,
    author_name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS message_stats (
    day TEXT NOT NULL,
    channel_id INTEGER NOT NULL,
    messages INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, channel_id)
);

-- Live streams (cogs/streams.py): the live role, announcement channel,
-- and the latest stream post of each member.
CREATE TABLE IF NOT EXISTS stream_settings (
    guild_id INTEGER PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0,
    role_id INTEGER,
    channel_id INTEGER,
    ping_role_id INTEGER,
    osu_only INTEGER NOT NULL DEFAULT 0,
    linked_only INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS stream_announcements (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    url TEXT,
    title TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    PRIMARY KEY (guild_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_tournament_match_scores_osu_id
ON tournament_match_scores (osu_id);
"""

def initialize_database() -> None:
    DATABASE_DIR.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(DATABASE_PATH, timeout=30) as connection:
        # Write-ahead logging: readers (hub statistics, leaderboards)
        # no longer block writers (achievement snapshots, settings),
        # which was causing "database is locked". The mode is stored in
        # the database file, so every connection benefits.
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(SCHEMA)
        connection.commit()

    print(f"Database initialized successfully: {DATABASE_PATH}")


if __name__ == "__main__":
    initialize_database()