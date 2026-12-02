"""
Fill an empty local database with made-up (but realistic) tournament data, so
the website and the bot's statistics can be tried on a PC that has no real data.

    python tools/seed_demo.py                      # ~120 Romanian players, ~150 tournaments
    python tools/seed_demo.py --circuit-preview    # pretend it is April 2027, so Season 1 has points
    python tools/seed_demo.py --force              # replace data from an earlier run

Only the local database file is touched (database/bot.db unless --db says
otherwise). Nothing here is real: names, ids, scores and maps are invented.
The script refuses to write into a database that already holds tournaments,
unless --force is given, so it cannot overwrite your real data by accident.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Tables the script fills; --force empties them first.
OWNED_TABLES = [
    "tournament_schedule",
    "tournament_match_scores", "tournament_match_games", "tournament_match_players", "tournament_matches",
    "tournament_stages", "tournament_entries", "tournament_teammates", "tournament_pool_maps",
    "tournament_pool_info", "tournament_wiki", "circuit_tournaments", "circuit_staff", "tournaments",
    "osu_accounts", "osu_counties", "site_news", "message_stats",
]

SERIES = [
    "Carpathian Cup", "Black Sea Invitational", "Danube Open", "Transylvania Masters", "Bucharest Showdown",
    "Delta Cup", "Dacia Major", "Moldova Clash", "Banat Brawl", "Oltenia Open", "Maramures Cup", "Dobrogea Series",
]
GIVEN = [
    "Hadrian", "Emil", "Pavel", "Mihnea", "Ovid", "Horia", "Tudor", "Florin", "Sorin", "Petra", "Zoran", "Una", "Viorel",
    "Vlad", "Lia", "Alma", "Cezar", "Jax", "Voss", "Jora", "Grig", "Lucian", "Octav", "Xenia", "Wren", "Aurelian", "Dora",
    "Teo", "Radu", "Ilinca", "Kira", "Anca", "Bogdan", "Cosmin", "Dan", "Eli", "Fane", "Gabi", "Ion", "Matei", "Nico",
    "Oana", "Paul", "Rares", "Sara", "Toma", "Ursu", "Victor", "Zeno", "Andrei", "Bianca", "Catalin", "Darius", "Edi",
]
STYLE = ["", "_", "x", "o", "1", "7", "99", "xd", "osu", "_RO", "yt", "lol", "tm", "z", "k", "Q"]
FOREIGN_NAMES = [
    "Kasper", "Mateusz", "Lukas", "Jonas", "Tomek", "Ivan", "Dmitri", "Nikola", "Marek", "Peter", "Stefan", "Milos",
    "Jakub", "Anton", "Felix", "Oskar", "Elias", "Noah", "Liam", "Mason", "Ethan", "Luca", "Marco", "Pablo", "Diego",
]
FOREIGN_COUNTRIES = ["PL", "DE", "US", "RS", "BG", "HU", "UA", "MD", "CZ", "IT", "ES", "GB"]
COUNTIES = {"B": "București", "CJ": "Cluj", "TM": "Timiș", "IS": "Iași", "CT": "Constanța", "BV": "Brașov", "SB": "Sibiu",
            "DJ": "Dolj", "AG": "Argeș", "PH": "Prahova", "BH": "Bihor", "MS": "Mureș"}
MODS = {"NM": "NFV2", "HD": "HDNFV2", "HR": "HRNFV2", "DT": "DTNFV2", "FM": "NFV2", "TB": "NFV2"}
SLOTS = [("NM", 4), ("HD", 2), ("HR", 2), ("DT", 2), ("FM", 2), ("TB", 1)]
NEWS = [
    ("Circuitul osu!Romania: Sezonul 1 începe pe 1 ianuarie", "Regulamentul este gata. Primii 4 din fiecare categorie joacă finala la sfârșitul sezonului.\nToate turneele contează, iar punctele se calculează automat din meciurile stocate.", 1),
    ("Site-ul nou este online", "Clasamentul de rating, profilurile jucătorilor, pagini pentru fiecare turneu și mappool-uri. Spuneți-ne ce lipsește.", 0),
    ("Turneu nou: Carpathian Cup", "Înscrierile sunt deschise pentru toate rangurile de 4 digit.", 0),
    ("Mini cup în weekend", "Un mini cup rapid, deschis tuturor. Detalii pe Discord.", 0),
]


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


class Player:
    __slots__ = ("osu_id", "name", "country", "skill", "rank", "weight", "pp")

    def __init__(self, osu_id, name, country, skill, rank, weight, pp):
        self.osu_id, self.name, self.country, self.skill, self.rank, self.weight, self.pp = osu_id, name, country, skill, rank, weight, pp


def make_players(rnd: random.Random, ro_count: int, foreign_count: int) -> list[Player]:
    used: set[str] = set()

    def unique(base_pool, style=True):
        while True:
            name = rnd.choice(base_pool) + (rnd.choice(STYLE) if style else "") + (str(rnd.randint(2, 99)) if rnd.random() < 0.25 else "")
            if name not in used:
                used.add(name)
                return name

    players: list[Player] = []
    # ranks follow the real shape: few elite players, most in the 5-digit range
    shares = [(0.12, 80, 999), (0.30, 1000, 9999), (0.38, 10000, 99999), (0.20, 100000, 600000)]

    for index in range(ro_count):
        pick, acc = rnd.random(), 0.0
        for share, low, high in shares:
            acc += share
            if pick <= acc:
                break
        rank = int(math.exp(rnd.uniform(math.log(low), math.log(high))))
        skill = max(-2.6, min(2.6, 2.6 - 1.05 * math.log10(rank) + rnd.gauss(0, 0.28) - 0.1))
        weight = rnd.paretovariate(1.4)  # a few play everything, many play a little
        players.append(Player(3_100_000 + rnd.randint(0, 1_900_000) + index * 1000, unique(GIVEN), "RO", skill, rank, weight, round(2000 + 8200 * (1 - math.log10(rank) / 6) ** 2.2)))

    for index in range(foreign_count):
        rank = int(math.exp(rnd.uniform(math.log(200), math.log(300000))))
        skill = max(-2.6, min(2.6, 2.7 - 1.05 * math.log10(rank) + rnd.gauss(0, 0.3)))
        players.append(Player(8_000_000 + index * 997 + rnd.randint(0, 900), unique(FOREIGN_NAMES), rnd.choice(FOREIGN_COUNTRIES), skill, rank, rnd.paretovariate(1.8), 3000))

    return players


class Seeder:
    def __init__(self, conn, rnd, guild_id, players, today):
        self.c, self.rnd, self.guild, self.players, self.today = conn, rnd, guild_id, players, today
        self.mp = 91_000_000
        self.game = 500_000_000
        self.beatmap = 1_500_000
        self.scores: list[tuple] = []
        self.games: list[tuple] = []
        self.mplayers: list[tuple] = []
        self.counts = dict(tournaments=0, matches=0, scores=0, maps=0)

    # ---------------------------------------------------------------- scores
    def score(self, skill: float, diff: float) -> tuple[int, int]:
        value = 600_000 * math.exp(0.32 * (skill - diff) + self.rnd.gauss(0, 0.11))
        value = int(max(60_000, min(1_250_000, value)))
        passed = 0 if (self.rnd.random() < 0.015 and value < 450_000) else 1

        return (value if passed else value // 3), passed

    def new_pool(self, tid: int, stage: str, size: int) -> list[dict]:
        maps, slots = [], []
        for bucket, count in SLOTS:
            slots += [(bucket, i + 1) for i in range(count)]
        body, tie = slots[:-1], slots[-1]  # the tiebreaker always stays
        extra = [("NM", 5), ("HD", 3), ("HR", 3), ("DT", 3)]
        slots = (body[: size - 1] if size - 1 <= len(body) else body + extra[: size - 1 - len(body)]) + [tie]
        for bucket, number in slots:
            self.beatmap += self.rnd.randint(1, 40)
            maps.append({"id": self.beatmap, "bucket": bucket, "slot": f"{bucket}{number}", "diff": self.rnd.gauss(0.2 if bucket in ("DT", "HR", "TB") else 0, 0.3)})
            self.c.execute("INSERT OR IGNORE INTO tournament_pool_maps (tournament_id, stage, beatmap_id, slot) VALUES (?,?,?,?)", (tid, stage, self.beatmap, f"{bucket}{number}"))
        self.counts["maps"] += len(maps)

        return maps

    def play_game(self, mid: int, when: datetime, game_map: dict, a: list[Player], b: list[Player] | None, tag_a="blue", tag_b="red") -> str | None:
        self.game += 1
        totals = {"a": 0, "b": 0}
        rows = []
        for side, group, tag in (("a", a, tag_a), ("b", b or [], tag_b)):
            for player in group:
                points, passed = self.score(player.skill, game_map["diff"])
                totals[side] += points if passed else 0
                rows.append((mid, self.game, game_map["id"], player.osu_id, points, round(self.rnd.uniform(0.88, 0.99), 4), MODS[game_map["bucket"]], tag, passed))
        self.scores += rows
        winner = None if b is None else ("a" if totals["a"] >= totals["b"] else "b")
        self.games.append((mid, self.game, game_map["id"], MODS[game_map["bucket"]], winner, iso(when)))

        return winner

    def lobby(self, tid: int, mid_for: dict, stage: str, kind: str, when: datetime, a, b, label_a, label_b, pool, best_of: int):
        """One lobby (a match between two sides, or a qualifier lobby with b=None)."""
        self.mp += self.rnd.randint(5, 4000)
        self.c.execute(
            "INSERT INTO tournament_matches (tournament_id, mp_id, stage, played_at, name, kind, team_a, team_b, points_a, points_b) VALUES (?,?,?,?,?,?,?,?,NULL,NULL)",
            (tid, self.mp, stage, iso(when), f"{stage}: ({label_a}) vs ({label_b})" if b else f"{stage}: lobby", kind, label_a if b else None, label_b if b else None),
        )
        mid = self.c.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.counts["matches"] += 1
        sides = [("a", a)] + ([("b", b)] if b else [])
        for side, group in sides:
            for player in group:
                self.mplayers.append((mid, player.osu_id, player.name, player.country, side, 1))

        if b is None:
            for index, game_map in enumerate(pool):
                self.play_game(mid, when + timedelta(minutes=8 * index), game_map, a, None)
            return mid, None, None

        need, wins = best_of // 2 + 1, {"a": 0, "b": 0}
        picks = [m for m in pool if m["bucket"] != "TB"]
        index = 0
        while max(wins.values()) < need:
            tie_break = wins["a"] == wins["b"] == need - 1
            game_map = next(m for m in pool if m["bucket"] == "TB") if tie_break else picks[index % len(picks)]
            index += 1
            winner = self.play_game(mid, when + timedelta(minutes=7 * index), game_map, a, b)
            wins[winner] += 1
        self.c.execute("UPDATE tournament_matches SET points_a = ?, points_b = ? WHERE id = ?", (wins["a"], wins["b"], mid))

        return mid, wins["a"], wins["b"]

    # ------------------------------------------------------------ tournaments
    def tournament(self, name, start: datetime, size: int, team_size: int, rank_min, rank_max, state: str, series, division, mini=False):
        rnd = self.rnd
        deadline = start - timedelta(days=3)
        self.c.execute(
            """INSERT INTO tournaments (guild_id, name, format, team_size, rank_min, rank_max, beginner_friendly, registration_deadline, start_date,
               forum_url, sheet_url, signup_url, status, created_by, imported, teams, bracket_type, series, division)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (self.guild, name, f"{team_size}v{team_size}", team_size, rank_min, rank_max, 1 if rank_min and rank_min >= 10000 else 0, iso(deadline), iso(start),
             f"https://osu.ppy.sh/community/forums/topics/{rnd.randint(1_700_000, 2_100_000)}", None, None, state, 1, 1 if state == "finished" else 0,
             None, "single elimination", series, division),
        )
        tid = self.c.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.counts["tournaments"] += 1
        if state in ("registration", "cancelled"):
            self.c.execute("INSERT INTO tournament_pool_info (tournament_id, label) VALUES (?,?)", (tid, "Pool"))
            if state == "cancelled":
                return tid
            self.c.execute("UPDATE tournaments SET teams = ? WHERE id = ?", (rnd.randint(6, size // 2 or 6), tid))
            return tid

        # who plays: eligible Romanians (weighted by how active they are) and some foreign players
        eligible = [p for p in self.players if (rank_min is None or p.rank >= rank_min) and (rank_max is None or p.rank <= rank_max)]
        ro = [p for p in eligible if p.country == "RO"]
        foreign = [p for p in self.players if p.country != "RO"]
        slots = size * team_size
        ro_part = min(len(ro), max(3, int(slots * rnd.uniform(0.25, 0.55)))) if ro else 0
        chosen = []
        pool = ro[:]
        for _ in range(ro_part):
            weights = [p.weight for p in pool]
            pick = rnd.choices(pool, weights)[0]
            chosen.append(pick)
            pool.remove(pick)
        others = [p for p in foreign if (rank_min is None or p.rank >= rank_min) and (rank_max is None or p.rank <= rank_max)] or foreign
        chosen += rnd.sample(others, min(len(others), slots - len(chosen)))
        rnd.shuffle(chosen)
        # sides: single players or teams
        entrants = []
        for index in range(0, len(chosen) - len(chosen) % team_size, team_size):
            group = chosen[index:index + team_size]
            label = group[0].name if team_size == 1 else f"{rnd.choice(['Team', 'Squad', 'Crew'])} {group[0].name}"
            entrants.append({"label": label, "players": group, "skill": sum(p.skill for p in group) / len(group)})
        n = len(entrants)
        self.c.execute("UPDATE tournaments SET teams = ? WHERE id = ?", (n, tid))

        stage_log: dict[str, int] = {}
        reached: dict[str, str] = {}

        def play(stage, kind, when, a, b, pool_maps, best_of):
            self.lobby(tid, {}, stage, kind, when, a["players"] if a else [], b["players"] if b else None, a["label"] if a else None, b["label"] if b else None, pool_maps, best_of)
            stage_log[stage] = stage_log.get(stage, 0) + 1

        # qualifiers: lobbies of up to 16, all maps of the qualifier pool
        qpool = self.new_pool(tid, "Qualifiers", 10 if team_size == 1 else 8)
        order = entrants[:]
        rnd.shuffle(order)
        totals = {e["label"]: 0.0 for e in entrants}
        for number, index in enumerate(range(0, n, 16)):
            lobby = order[index:index + 16]
            when = start + timedelta(hours=3 * number)
            flat = [p for e in lobby for p in e["players"]]
            before = len(self.scores)
            mid, _, _ = self.lobby(tid, {}, "Qualifiers", "qualifier", when, flat, None, None, None, qpool, 0)
            stage_log["Qualifiers"] = stage_log.get("Qualifiers", 0) + 1
            by_player = {}
            for row in self.scores[before:]:
                by_player[row[3]] = by_player.get(row[3], 0) + row[4]
            for e in lobby:
                totals[e["label"]] = sum(by_player.get(p.osu_id, 0) for p in e["players"])
        ranked = sorted(entrants, key=lambda e: -totals[e["label"]])
        bracket = max(4, min(64, 2 ** int(math.log2(max(4, n * 0.6)))))
        advancing = ranked[:bracket]
        for e in ranked[bracket:]:
            reached[e["label"]] = "Qualifiers"

        # single-elimination bracket, seed 1 meets the last seed
        names = {64: "Round of 64", 32: "Round of 32", 16: "Round of 16", 8: "Quarterfinals", 4: "Semifinals", 2: "Finals"}
        round_start = start + timedelta(days=2)
        current, size_now, winner, runner = advancing, bracket, None, None
        while size_now >= 2:
            stage = names[size_now]
            stage_pool = self.new_pool(tid, stage, 12 if size_now > 4 else 14)
            best_of = {2: 13, 4: 11, 8: 9}.get(size_now, 9 if mini is False else 7)
            if mini:
                best_of = 7 if size_now > 2 else 9
            nxt = []
            half = len(current) // 2
            for slot in range(half):
                a, b = current[slot], current[len(current) - 1 - slot]
                when = round_start + timedelta(hours=slot * 1.2)
                play(stage, "match", when, a, b, stage_pool, best_of)
                row = self.c.execute("SELECT points_a, points_b FROM tournament_matches WHERE tournament_id = ? ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
                won, lost = (a, b) if row["points_a"] > row["points_b"] else (b, a)
                nxt.append(won)
                reached[lost["label"]] = stage
                if size_now == 2:
                    winner, runner = won, lost
            current, size_now = nxt, size_now // 2
            round_start += timedelta(days=rnd.choice([1, 2, 3, 7]))
            if state == "ongoing" and round_start > self.today:
                break
        else:
            for e in (winner,):
                reached[e["label"]] = "Finals"

        # entries, stages, wiki, circuit settings
        for e in entrants:
            for player in e["players"]:
                if player.country != "RO":
                    if team_size > 1:
                        self.c.execute("INSERT OR IGNORE INTO tournament_teammates (tournament_id, team_name, name) VALUES (?,?,?)", (tid, e["label"], player.name))
                    continue
                place = 1 if winner is e else 2 if runner is e else None
                self.c.execute(
                    "INSERT OR IGNORE INTO tournament_entries (tournament_id, osu_id, osu_username, team_name, sort_order, round_reached, placement) VALUES (?,?,?,?,?,?,?)",
                    (tid, player.osu_id, player.name, e["label"] if team_size > 1 else None, 0, reached.get(e["label"]), place))
        for stage, count in stage_log.items():
            self.c.execute("INSERT OR REPLACE INTO tournament_stages (tournament_id, stage, matches) VALUES (?,?,?)", (tid, stage, count))
        self.c.execute("INSERT OR REPLACE INTO tournament_pool_info (tournament_id, label) VALUES (?,?)", (tid, "Mini cup pool" if mini else "Official pool"))
        self.c.execute(
            "INSERT OR REPLACE INTO tournament_wiki (tournament_id, description, host, links, updated_by, updated_at) VALUES (?,?,?,?,?,?)",
            (tid, f"Demo tournament with {n} {'players' if team_size == 1 else 'teams'}, {bracket} in the bracket.", rnd.choice(GIVEN), json.dumps([["Challonge", f"https://challonge.com/demo{tid}"]]) if rnd.random() < 0.6 else "[]", 1, iso(start)))
        self.c.execute("INSERT OR REPLACE INTO circuit_tournaments (tournament_id, counts, multiplier, has_qualifiers, qualifier_players, bracket_slots) VALUES (?,?,?,?,?,?)",
                       (tid, 1, 1.5 if mini else 1.0, 1, n, bracket))
        roles = ["referee", "mappooler", "caster", "streamer", "playtester"]
        helpers = rnd.sample([p for p in self.players if p.country == "RO"], 3)
        for helper, role in zip(helpers, rnd.sample(roles, 3)):
            self.c.execute("INSERT OR IGNORE INTO circuit_staff (tournament_id, osu_id, osu_username, role) VALUES (?,?,?,?)", (tid, helper.osu_id, helper.name, role))

        return tid

    def flush(self):
        self.c.executemany("INSERT OR IGNORE INTO tournament_match_players (match_id, osu_id, osu_username, country_code, side, played) VALUES (?,?,?,?,?,?)", self.mplayers)
        self.c.executemany("INSERT OR IGNORE INTO tournament_match_games (match_id, game_id, beatmap_id, mods, winner, played_at) VALUES (?,?,?,?,?,?)", self.games)
        self.c.executemany("INSERT OR IGNORE INTO tournament_match_scores (match_id, game_id, beatmap_id, osu_id, score, accuracy, mods, team, passed) VALUES (?,?,?,?,?,?,?,?,?)", self.scores)
        self.counts["scores"] = len(self.scores)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", help="database file (default: the bot's own database/bot.db)")
    parser.add_argument("--players", type=int, default=120, help="Romanian players (default 120)")
    parser.add_argument("--foreign", type=int, default=90, help="foreign players who also enter (default 90)")
    parser.add_argument("--tournaments", type=int, default=150, help="finished tournaments (default 150)")
    parser.add_argument("--mini-cups", type=int, default=24, help="of them small mini cups (default 24)")
    parser.add_argument("--guild-id", type=int, help="server id the data belongs to (default: GUILD_ID from .env, else 1)")
    parser.add_argument("--seed", type=int, default=2027, help="random seed: the same seed gives the same data")
    parser.add_argument("--pretend-today", help="YYYY-MM-DD: treat this as today when deciding what is finished or upcoming")
    parser.add_argument("--circuit-preview", action="store_true", help="shortcut for --pretend-today 2027-04-15, so Season 1 already has points")
    parser.add_argument("--force", action="store_true", help="empty the tables this script fills, then seed")
    args = parser.parse_args()

    import init_db

    if args.db:
        init_db.DATABASE_PATH = Path(args.db)
    import utils.tournaments as t

    t.DATABASE_PATH = init_db.DATABASE_PATH
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass

    guild_id = args.guild_id or int(os.getenv("GUILD_ID", "0") or 0) or 1
    today_text = "2027-04-15" if args.circuit_preview else args.pretend_today
    today = datetime.fromisoformat(today_text).replace(tzinfo=timezone.utc) if today_text else datetime.now(timezone.utc)
    rnd = random.Random(args.seed)

    print(f"Database: {init_db.DATABASE_PATH}")
    t.ensure_tables()

    with t.connect() as conn:
        existing = conn.execute("SELECT COUNT(*) FROM tournaments").fetchone()[0]
        if existing and not args.force:
            print(f"This database already holds {existing} tournaments. Nothing was changed.\nRun with --force to replace the tables this script fills (osu_accounts, tournaments and what hangs off them).")
            return 1
        if args.force:
            for table in OWNED_TABLES:
                conn.execute(f"DELETE FROM {table}")

        players = make_players(rnd, args.players, args.foreign)
        for index, p in enumerate(p for p in players if p.country == "RO"):
            if rnd.random() < 0.85:
                conn.execute("INSERT OR REPLACE INTO osu_accounts (discord_id, osu_id, osu_username, pp, global_rank, country_rank, accuracy, avatar_url, country_code, last_updated) VALUES (?,?,?,?,?,?,?,?,?,?)",
                             (900_000_000_000_000_000 + index, p.osu_id, p.name, p.pp, p.rank, max(1, p.rank // 120), round(rnd.uniform(94, 99), 2), f"https://a.ppy.sh/{p.osu_id}", "RO", iso(today)))
            if rnd.random() < 0.55:
                code = rnd.choice(list(COUNTIES))
                conn.execute("INSERT OR REPLACE INTO osu_counties (osu_id, osu_username, county_code, county_name, county_rank, pp, global_rank, country_rank, avatar_url, last_updated) VALUES (?,?,?,?,?,?,?,?,?,?)",
                             (p.osu_id, p.name, code, COUNTIES[code], None, p.pp, p.rank, max(1, p.rank // 120), f"https://a.ppy.sh/{p.osu_id}", iso(today)))

        seeder = Seeder(conn, rnd, guild_id, players, today)
        first = datetime(2019, 6, 1, 17, tzinfo=timezone.utc)
        horizon = min(today, datetime(2027, 6, 20, tzinfo=timezone.utc)) - timedelta(days=4)
        span = (horizon - first).days
        counters: dict[str, int] = {}
        season_start = datetime(2027, 1, 2, tzinfo=timezone.utc)
        plan = []
        for index in range(args.tournaments):
            mini = index < args.mini_cups
            # activity grows over the years: more tournaments lately
            day = int(span * (rnd.random() ** 0.62))
            if season_start and horizon > season_start and rnd.random() < 0.3:
                # with a pretend 'today' inside the season, give it plenty to count
                day = (season_start - first).days + rnd.randint(0, max(1, (horizon - season_start).days))
            plan.append((first + timedelta(days=day, hours=rnd.randint(0, 5)), mini))
        plan.sort()
        for start, mini in plan:
            division = rnd.choices(["4 digit", "5 digit", "6 digit", None], [3, 3, 2, 5])[0]
            ranges = {"4 digit": (1000, 9999), "5 digit": (10000, 99999), "6 digit": (100000, None), None: (None, None)}
            low, high = ranges[division]
            series = "Mini Cup" if mini else rnd.choice(SERIES)
            counters[series] = counters.get(series, 0) + 1
            title = f"{series} #{counters[series]}" if mini else f"{series} {division + ' ' if division else ''}#{counters[series]}"
            team_size = 1 if mini else rnd.choices([1, 2, 3, 4], [70, 15, 10, 5])[0]
            size = rnd.choice([16, 20, 24]) if mini else rnd.choice([16, 24, 32, 32, 48, 64, 96, 128]) // (1 if team_size == 1 else team_size + 1)
            seeder.tournament(title, start, max(8, size), team_size, low, high, "finished", series, division, mini=mini)
        # one that is running right now, a few that are coming, one cancelled
        seeder.tournament("Dacia Major #1", today - timedelta(days=2), 32, 1, None, None, "ongoing", "Dacia Major", None)
        for offset, series in ((9, "Carpathian Cup"), (17, "Mini Cup"), (26, "Black Sea Invitational"), (41, "Danube Open"), (47, "Mini Cup"), (77, "Mini Cup")):
            seeder.tournament(f"{series} {'' if series == 'Mini Cup' else '4 digit '}#{counters.get(series, 0) + 1}", today + timedelta(days=offset), 32, 1, None if series == "Mini Cup" else 1000, None if series == "Mini Cup" else 9999, "registration", series, None)
        seeder.tournament("Moldova Clash #1", today - timedelta(days=40), 32, 1, None, None, "cancelled", "Moldova Clash", None)
        seeder.flush()

        # a schedule for what is running or coming (the calendar shows matches)
        ro_names = [p.name for p in players if p.country == "RO"]
        stage_names = ["Round of 16", "Quarterfinals", "Semifinals", "Finals"]
        for row in conn.execute("SELECT id, name, start_date, status FROM tournaments WHERE status IN ('ongoing', 'registration')").fetchall():
            start = datetime.fromisoformat(row["start_date"])
            mini = "mini cup" in row["name"].lower()
            made = 0
            if mini:
                for stage_index, stage in enumerate(stage_names):
                    for n in range([4, 4, 2, 1][stage_index]):
                        when = start.replace(hour=14, minute=0) + timedelta(hours=stage_index * 2, minutes=n * 25)
                        a, b = rnd.sample(ro_names, 2)
                        conn.execute("INSERT OR REPLACE INTO tournament_schedule (tournament_id, match_key, stage, when_utc, has_time, team1, team2, romanian, played, twitch) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                     (row["id"], f"{stage}-{n}", stage, iso(when), 1, a, b, 1, 0, "https://twitch.tv/osuromania"))
                continue
            for day in range(0, 30 if row["status"] == "ongoing" else 20):
                moment = start + timedelta(days=day)
                if rnd.random() < 0.45:
                    continue
                for n in range(rnd.randint(1, 3)):
                    when = moment.replace(hour=15 + n * 2, minute=rnd.choice([0, 30]))
                    stage = rnd.choice(["Round of 32", "Round of 16", "Quarterfinals"])
                    a, b = rnd.sample(ro_names + [p.name for p in players if p.country != "RO"][:30], 2)
                    conn.execute("INSERT OR REPLACE INTO tournament_schedule (tournament_id, match_key, stage, when_utc, has_time, team1, team2, romanian, played, twitch) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                 (row["id"], f"{stage}-{day}-{n}", stage, iso(when), 1, a, b, 1 if a in ro_names or b in ro_names else 0, 1 if when < today else 0, "https://twitch.tv/osuromania" if rnd.random() < 0.5 else None))

        for title, body, pinned in NEWS:
            conn.execute("INSERT INTO site_news (title, body, pinned, author_id, author_name, created_at) VALUES (?,?,?,?,?,?)", (title, body, pinned, 1, "Staff", iso(today - timedelta(days=rnd.randint(1, 20)))))
        for back in range(90):
            for channel in range(8):
                conn.execute("INSERT OR REPLACE INTO message_stats (day, channel_id, messages) VALUES (?,?,?)", ((today - timedelta(days=back)).date().isoformat(), 1000 + channel, int(rnd.gauss(60 / (channel + 1), 12)) + 3))
        conn.commit()

    counts = seeder.counts
    print(f"Done. Server id used: {guild_id} (make sure GUILD_ID in your .env is the same).")
    print(f"  Romanian players: {args.players}  foreign: {args.foreign}")
    print(f"  tournaments: {counts['tournaments']}  matches: {counts['matches']}  scores: {counts['scores']}  pool maps: {counts['maps']}")
    print(f"  'today' was {today.date()}" + ("  (Season 1 has points)" if today.year == 2027 else "  (Season 1 starts on 1 Jan, so the Circuit is still empty; use --circuit-preview to see it filled)"))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
