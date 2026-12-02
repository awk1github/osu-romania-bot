#!/usr/bin/env python3
"""
Look at the website on your own computer, without the bot or a server.

    python web/dev_server.py                      # demo data, http://localhost:8000
    python web/dev_server.py --port 9000
    python web/dev_server.py --api http://localhost:8085   # a running bot's real data

The demo data is made up (invented players, tournaments and matches); it
only exists to show how every page looks with a full table. Needs nothing
but Python 3.9+. Edit the files in web/ and reload the page.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import types
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WEB = Path(__file__).resolve().parent
ROOT = WEB.parent
sys.path.insert(0, str(ROOT))

try:  # the circuit module imports aiohttp somewhere down the line
    import aiohttp  # noqa: F401
except ImportError:
    stub = types.ModuleType("aiohttp")
    stub.ClientError = Exception
    stub.ClientSession = object
    stub.ClientTimeout = lambda **kw: None
    sys.modules["aiohttp"] = stub

from utils import circuit  # noqa: E402  (the real rules and labels)

RULES = circuit.load_rules()
LABELS = circuit.RULE_LABELS
NAMES = (
    "Aurelian Voss Brindusa Cezar Dacian Elara Florin Gelu Hadrian Ilinca Jora "
    "Kira Lucian Mihnea Nadia Octav Pavel Rares Sorina Tudor Una Viorel Wren "
    "Xenia Yule Zoran Alma Bran Ciprian Dora Emil Faur Grig Horia Ivo Jax Lia "
    "Mara Nico Ovid Petra Radu Sasha Teo Ursu Vlad Wolf Zeno Anca"
).split()
STAGES = ["Qualifiers", "Round of 16", "Quarterfinals", "Semifinals", "Finals"]
CUPS = [
    "Carpathian Cup", "Danube Open", "Balkan Spring Cup", "Black Sea Invitational",
    "Transylvania Series", "Dacia Major", "Bucharest Blitz", "Wallachia Cup",
    "East Europe Cup", "Moldova Open", "Delta Cup", "Retezat Rumble",
]
BOUNDS = [(1, 999, 12), (1000, 9999, 14), (10000, 99999, 16), (100000, None, 14)]


def demo() -> dict:
    rnd = random.Random(7)
    season = RULES["season"]
    start = datetime.fromisoformat(season["start"]).replace(tzinfo=timezone.utc)
    tournaments = []

    for i in range(34):
        name = f"{rnd.choice(CUPS)} {2 + i // 12 if i >= 12 else ''}".strip()
        date = start + timedelta(days=rnd.randint(0, 170))
        tournaments.append(
            {
                "id": 100 + i, "name": f"{name} #{i + 1}", "format": rnd.choice(["1v1", "1v1", "2v2", "3v3"]),
                "team_size": 1, "status": "finished" if i > 2 else rnd.choice(["registration", "ongoing"]),
                "date": date.isoformat(), "teams": rnd.choice([16, 32, 32, 64]),
                "winner": rnd.choice(NAMES) if i > 2 else None, "series": None, "division": None,
                "forum_url": "https://osu.ppy.sh/community/forums/topics/1", "rank_min": None, "rank_max": None,
            }
        )

    categories, players, taken = [], {}, set()
    seq = 1_000_000

    for index, (low, high, count) in enumerate(BOUNDS):
        rows = []

        for _ in range(count):
            name = rnd.choice(NAMES) + rnd.choice(["", "_", "x", str(rnd.randint(1, 99))])

            while name in taken:
                name += "o"

            taken.add(name)
            seq += rnd.randint(11, 9999)
            n_tourn = rnd.randint(2, 16)
            by_rule: dict[str, float] = {"played": float(n_tourn)}
            by_rule["qualified"] = float(rnd.randint(0, n_tourn * 2))
            by_rule["activity_month"] = float(rnd.randint(1, 6) * 2)
            by_rule["round"] = float(rnd.choice([0, 2, 3, 5, 8, 10, 13, 16]))
            by_rule["new_format"] = float(rnd.randint(0, 3))
            by_rule["milestone"] = float(sum(v for k, v in RULES["points"]["milestones"].items() if n_tourn >= int(k)))

            for rule, chance, top in (
                ("mvp_match", 0.5, 4), ("mvp_stage", 0.3, 9), ("mvp_tournament", 0.15, 10),
                ("clean_sweep", 0.6, 5), ("top_score", 0.4, 4), ("seed", 0.25, 4),
                ("staff", 0.15, 1), ("host", 0.04, 5), ("mapper", 0.05, 6),
            ):
                if rnd.random() < chance:
                    by_rule[rule] = float(rnd.randint(1, top))

            by_rule = {k: v for k, v in by_rule.items() if v}
            total = round(sum(by_rule.values()), 2)
            rows.append({"osu_id": seq, "name": name, "points": total, "tournaments": n_tourn, "by_rule": by_rule})
            players[seq] = (name, by_rule, n_tourn, index)

        rows.sort(key=lambda r: (-r["points"], -r["tournaments"]))

        for place, row in enumerate(rows, start=1):
            row["place"] = place

        categories.append(
            {"key": RULES["categories"][index]["key"], "label": RULES["categories"][index]["label"],
             "min": low, "max": high, "players": rows}
        )

    overview = {
        "season": season, "categories": categories, "uncategorised": [], "missing_info": 3,
        "labels": LABELS, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }

    return {"overview": overview, "players": players, "categories": categories, "tournaments": tournaments}


def player_payload(data: dict, osu_id: int) -> dict | None:
    rnd = random.Random(osu_id)
    found = data["players"].get(osu_id)

    if not found:
        return None

    name, by_rule, n_tourn, index = found
    category = data["categories"][index]
    place = next(r["place"] for r in category["players"] if r["osu_id"] == osu_id)
    cups = rnd.sample(data["tournaments"], k=min(n_tourn, len(data["tournaments"])))
    events = []
    details = {
        "played": "Played", "qualified": "Qualified: 32 slots for 96 players (33%)",
        "activity_month": "Played in 2027-03", "round": "Reached: semifinal",
        "new_format": "First 2v2 tournament of the season", "milestone": "5 tournaments this season",
        "mvp_match": "Match cost 1.34 (Semifinals)", "mvp_stage": "Quarterfinals MVP: zsum 6.12 over 8 maps",
        "mvp_tournament": "Tournament MVP: zsum 14.30 over 21 maps", "clean_sweep": "Won 4-0 (Round of 16)",
        "top_score": "1,046,220 was the best score of Semifinals", "seed": "Qualifier seed #3",
        "staff": "Referee", "host": "Hosted the tournament", "mapper": "Mapped a pool map (beatmap 4120311)",
    }

    for rule, value in by_rule.items():
        pieces = [value] if value < 2 or rule in ("round", "staff") else [value / 2, value - value / 2]

        for piece in pieces:
            cup = rnd.choice(cups)
            events.append(
                {
                    "rule": rule, "label": LABELS.get(rule, rule), "points": round(piece, 3),
                    "detail": details.get(rule, rule), "tournament_id": cup["id"], "tournament": cup["name"],
                    "match_url": f"https://osu.ppy.sh/community/matches/{rnd.randint(100000000, 119999999)}"
                    if rule not in ("host", "staff", "mapper") else None,
                    "when": cup["date"], "provisional": rule == "qualified" and rnd.random() < 0.1,
                }
            )

    events.sort(key=lambda e: (e["when"], e["rule"]))

    return {
        "osu_id": osu_id, "name": name, "points": round(sum(by_rule.values()), 2), "tournaments": n_tourn,
        "category": category["key"], "category_label": category["label"], "locked": True,
        "place": place, "of": len(category["players"]), "by_rule": by_rule, "labels": LABELS,
        "season": RULES["season"], "events": events,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def rules_payload() -> dict:
    return {
        "season": RULES["season"], "categories": RULES["categories"], "points": RULES["points"],
        "labels": LABELS, "text": circuit.rules_text(RULES),
    }


TIERS = [(0, "Bronze"), (900, "Silver"), (1000, "Gold"), (1100, "Platinum"), (1200, "Diamond"), (1300, "Master"), (1400, "Grandmaster")]


def tier_name(rating: int) -> str:
    base = [name for floor, name in TIERS if rating >= floor][-1]
    floor = max(f for f, n in TIERS if n == base)

    return base if base == "Grandmaster" else f"{base} {4 - min(3, max(0, (rating - floor) // 25)) if base != 'Bronze' else 4 - min(3, max(0, (rating - 750) // 40))}"


def rating_of(data: dict, osu_id: int) -> int:
    name, by_rule, n_tourn, index = data["players"][osu_id]

    return 700 + round(sum(by_rule.values()) * 7.5) + random.Random(osu_id).randint(-50, 50)


def leaderboard_payload(data: dict) -> dict:
    rows = []

    for osu_id, (name, by_rule, n_tourn, index) in data["players"].items():
        rating = rating_of(data, osu_id)
        scores = n_tourn * random.Random(osu_id).randint(8, 22)
        rows.append({"osu_id": osu_id, "name": name, "rating": rating, "tier": tier_name(rating), "provisional": scores < 40,
                     "scores": scores, "maps": scores // 2, "tournaments": n_tourn})

    rows.sort(key=lambda r: -r["rating"])

    for place, row in enumerate(rows, start=1):
        row["place"] = place

    return {"players": rows, "tiers": [{"name": n, "from": f} for f, n in TIERS[1:]], "scores_used": 52000, "maps_used": 9800,
            "min_scores": 5, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def skill_player(data: dict, osu_id: int) -> dict | None:
    found = data["players"].get(osu_id)

    if not found:
        return None

    rnd = random.Random(osu_id)
    board = leaderboard_payload(data)["players"]
    mine = next(r for r in board if r["osu_id"] == osu_id)
    base = player_payload(data, osu_id)
    cups = {e["tournament_id"]: e for e in base["events"]}
    tours = []

    for tid in cups:
        t = next(x for x in data["tournaments"] if x["id"] == tid)
        placement = rnd.choice([None, None, None, 1, 2])
        tours.append({"id": t["id"], "name": t["name"], "format": t["format"], "status": t["status"], "date": t["date"],
                      "team": None, "round": rnd.choice(STAGES[1:]), "placement": placement, "played": True})

    tours.sort(key=lambda x: x["date"], reverse=True)

    return {
        "osu_id": osu_id, "name": found[0],
        "rating": {"value": mine["rating"], "tier": mine["tier"], "provisional": mine["provisional"], "scores": mine["scores"],
                   "maps": mine["maps"], "margin": rnd.randint(30, 120), "percentile": round(100 - mine["place"] * 100 / len(board), 1),
                   "next_tier": "Gold 1", "points_to_next": rnd.randint(5, 60), "place": mine["place"],
                   "mods": {"NM": {"scores": 40, "vs_expected": -3.2}, "HD": {"scores": 22, "vs_expected": 5.1}, "HR": {"scores": 15, "vs_expected": 1.4}}},
        "best_scores": [{"beatmap_id": 4000000 + i, "beatmap_url": f"https://osu.ppy.sh/beatmaps/{4000000 + i}", "mods": rnd.choice(["NM", "HD", "HR", "DT"]),
                         "score": rnd.randint(620000, 1010000), "above_expected": round(rnd.uniform(12, 40), 1), "place": rnd.randint(1, 6), "field": rnd.randint(30, 80)} for i in range(5)],
        "tournaments": tours,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def tournament_detail(data: dict, tid: int) -> dict | None:
    t = next((x for x in data["tournaments"] if x["id"] == tid), None)

    if not t:
        return None

    rnd = random.Random(tid)
    people = rnd.sample(list(data["players"].items()), 12)
    matches = []

    for stage, count in (("Qualifiers", 3), ("Round of 16", 8), ("Quarterfinals", 4), ("Semifinals", 2), ("Finals", 1)):
        for i in range(count):
            a, b = rnd.sample(people, 2)

            matches.append({"mp_id": rnd.randint(100000000, 119999999), "url": "https://osu.ppy.sh/community/matches/%d" % rnd.randint(100000000, 119999999),
                            "stage": stage, "played_at": t["date"], "name": f"{t['name']}: ({a[1][0]}) vs ({b[1][0]})",
                            "kind": "qualifier" if stage == "Qualifiers" else "match", "team_a": a[1][0], "team_b": b[1][0],
                            "points_a": None if stage == "Qualifiers" else rnd.randint(0, 6), "points_b": None if stage == "Qualifiers" else rnd.randint(0, 6)})

    return {
        **{k: t[k] for k in ("id", "name", "format", "team_size", "status", "date", "teams", "series", "division", "rank_min", "rank_max", "forum_url")},
        "description": "A made-up tournament used to preview this page. Single elimination after a qualifier stage; double picks, NoMod to TieBreaker.",
        "host": rnd.choice(NAMES), "links": [{"label": "Challonge", "url": "https://challonge.com/"}],
        "winner": t["winner"], "runner_up": rnd.choice(NAMES) if t["winner"] else None, "winner_players": [], "runner_up_players": [],
        "counts_for_circuit": tid % 7 != 0, "matches_total": len(matches), "maps_total": len(matches) * 9,
        "stages": [], "siblings": [{"name": "Delta Cup #2 (Open)", "division": "Open", "winner": "Wren"}] if tid % 3 == 0 else [],
        "participants": [{"osu_id": pid, "name": p[0], "team": None, "round": rnd.choice(STAGES[1:]), "placement": 1 if i == 0 else 2 if i == 1 else None}
                         for i, (pid, p) in enumerate(people)],
        "matches": matches, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def stats_payload(data: dict) -> dict:
    board = leaderboard_payload(data)["players"]

    return {
        "totals": {"tournaments": 431, "finished": 420, "matches": 5120, "maps": 41230, "players": 760},
        "by_year": [{"year": str(y), "tournaments": n} for y, n in zip(range(2019, 2027), (18, 41, 58, 66, 72, 80, 64, 32))],
        "by_format": [{"team_size": 1, "tournaments": 330}, {"team_size": 2, "tournaments": 62}, {"team_size": 3, "tournaments": 22}, {"team_size": 4, "tournaments": 17}],
        "most_active": [{"osu_id": r["osu_id"], "name": r["name"], "tournaments": 60 - i * 4} for i, r in enumerate(board[:10])],
        "most_titles": [{"osu_id": r["osu_id"], "name": r["name"], "titles": 14 - i} for i, r in enumerate(board[:8])],
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def make_handler(api: str | None):
    data = None if api else demo()

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(WEB), **kwargs)

        def send_json(self, payload, status=200) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            path = self.path

            if not path.startswith("/api/v1/"):
                return super().do_GET()

            if api:  # pass through to a running bot
                try:
                    with urllib.request.urlopen(api.rstrip("/") + path, timeout=30) as reply:
                        body = reply.read()
                        self.send_response(reply.status)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                except urllib.error.HTTPError as error:
                    self.send_json({"error": str(error)}, error.code)
                except OSError as error:
                    self.send_json({"error": f"bot not reachable: {error}"}, 502)

                return

            route = path.split("?")[0].rstrip("/")

            if route == "/api/v1/circuit":
                return self.send_json(data["overview"])

            if route == "/api/v1/circuit/rules":
                return self.send_json(rules_payload())

            if route == "/api/v1/tournaments":
                return self.send_json({"tournaments": data["tournaments"], "generated_at": data["overview"]["generated_at"]})

            if route == "/api/v1/leaderboard":
                return self.send_json(leaderboard_payload(data))

            if route == "/api/v1/stats":
                return self.send_json(stats_payload(data))

            if route.startswith("/api/v1/player/") or route.startswith("/api/v1/tournaments/"):
                try:
                    number = int(route.rsplit("/", 1)[1])
                except ValueError:
                    number = -1

                payload = skill_player(data, number) if "/player/" in route else tournament_detail(data, number)

                return self.send_json(payload or {"error": "not found"}, 200 if payload else 404)

            if route.startswith("/api/v1/circuit/player/"):
                try:
                    payload = player_payload(data, int(route.rsplit("/", 1)[1]))
                except ValueError:
                    payload = None

                return self.send_json(payload or {"error": "no circuit points for this player"}, 200 if payload else 404)

            self.send_json({"error": "unknown route"}, 404)

        def end_headers(self) -> None:
            if not self.path.startswith("/api/"):
                self.send_header("Cache-Control", "no-store")  # always show your latest edits

            super().end_headers()

        def log_message(self, fmt, *args) -> None:
            if "/api/" not in (args[0] if args else ""):
                sys.stderr.write("  " + fmt % args + "\n")

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Preview the osu!Romania website locally.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--api", help="URL of a running bot, e.g. http://localhost:8085 (default: demo data)")
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(args.api))
    mode = f"the bot at {args.api}" if args.api else "made-up demo data"
    print(f"\n  osu!Romania site preview, using {mode}\n  Open http://localhost:{args.port}  (Ctrl+C to stop)\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Stopped.")


if __name__ == "__main__":
    main()
