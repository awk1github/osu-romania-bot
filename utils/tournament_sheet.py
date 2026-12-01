"""
Reading a tournament's Google Sheet.

From a sheet the importer needs three things:

* the mp links, each with its stage heading and the other cells of its
  row (team names, usernames);
* the team list: which known (Romanian) player belongs to which team,
  found by looking for their username in the sheet's Teams tab;
* from those two, which players a match is *listed* for even if they
  never played in the lobby (a substitute who sat out, for example).

Nothing here imports discord.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

import aiohttp

from utils import tournaments as db
from utils.tournament_import import (
    QUALIFIERS,
    SheetImportError,
    extract_match_ids,
    is_qualifier_tab,
    normalize_stage,
)

# A cell is the list of strings it can contribute: visible text first,
# then its formula and hyperlink target.
Cell = list[str | None]
Row = list[Cell]

TEAM_TAB = re.compile(
    r"team|echip|player|roster|regist|squad|participant|lineup",
    re.IGNORECASE,
)

# How far (in rows) a team heading can be above its players, and how
# much a column of distance costs compared to a row of distance.
MAX_ROSTER_DISTANCE = 45
HEADING_MAX_CELLS = 3

# Columns under these headings name staff, not participants.
# Single cells on a team list that are titles or labels, not teams.
NOT_A_TEAM = {
    "team", "teams", "player", "players", "registrations", "roster",
    "rosters", "free agents", "captain", "substitutes", "subs",
    "participants", "standings", "seeding", "seeds",
}

STAFF_HEADERS = {
    "referee", "referees", "ref", "refs", "streamer", "streamers",
    "commentator", "commentators", "caster", "casters", "stream",
}
COLUMN_COST = 3

# A team list without a "Team name" column often puts each team on one
# row: the name first, then its players, with a row of ranks (and the
# osu! usernames) right under it. A headline this close above a row
# means that row belongs to the headline instead.
HEADER_SCAN_ROWS = 60
SHORT_STAGE = 5
MAX_SET_LOOKUPS = 80
MARGIN_COLUMNS = 6
LEGEND_MARKS = {"■", "□", "▪", "◼", "◾", "▮"}
STAGE_HEADERS = {"stage", "round", "phase", "fase", "runda"}
ROW_TEAM_MIN_NAMES = 3
SOLO_LIST_MIN = 4
HEADING_REACH = 10
ROW_TEAM_REACH = 2

# Team headings that mean "all of these players are Romanian", as in a
# national team tournament. Their players are found by name even when
# the bot does not know them yet.
ROMANIA_HEADINGS = {"romania", "românia", "romanian", "romanian team"}
MAX_EXTRA_NAME = 25

_URL = re.compile(r"https?://|osu\.ppy\.sh", re.IGNORECASE)

# Texts that sit alone on a row of a team list without being a team:
# "Avg Rank: #906", "702 registered players", "D1 Team Listing".
_NOT_A_TEAM_TEXT = re.compile(
    r"avg\.?\s*rank|average\s*rank|\brank\s*[:#]|registered|"
    r"\b(?:team|player)s?\s+(?:listing|list)\b|^\d+\s+(?:players|teams)\b|"
    r"\breservation\s+list\b|\bteams?\s*:\s*\d|"
    r"^[#=@]|^\d\s*v\s*\d$"
)

# A time zone next to a team name ("UTC-6") on a heading row.
_TIMEZONE = re.compile(
    r"^(?:utc|gmt)\s*(?:[+\-\u2212]\s*\d{1,2}(?::\d\d)?)?$", re.IGNORECASE
)

# Header cells of a match table: team 1 | score | team 2 | mp link.
TEAM_ONE = {
    "team 1", "team a", "team1", "player 1", "player a",
    "team red", "red team", "red", "red player",
}
TEAM_TWO = {
    "team 2", "team b", "team2", "player 2", "player b",
    "team blue", "blue team", "blue", "blue player",
}

# Heading of the column that holds team names on a team list, when each
# team sits on one row with its players ('Echipa | Average | Captain...').
TEAM_COLUMN = {"echipa", "echipe", "team name", "team", "teams"}
# How close (rows, plus columns at COLUMN_COST each) a name must be to a
# team heading to count as one of its players, and texts that are
# labels rather than names.
TEAMMATE_MAX_COST = 12
_NOT_A_NAME = re.compile(
    r"^(?:seed|rank|avg|average|total|discord|time\s*zone|tz|captain|"
    r"players?|subs?|substitutes?|team|echipa|staff|referee|streamer|"
    r"status|notes?|region|country|pp|utc|gmt)\b"
)
_TOTAL_TEAMS = re.compile(r"^total\s+(?:teams|echipe)$")

# "214 teams registered", "TOTAL: 27", "Teams: 40": the size of the
# field written in one cell. Leagues are counted one by one
# ("Major League Teams: 30", "Minor League Teams: 33").
_COUNT_TEXT = re.compile(
    r"^(\d{1,4})\s+teams?\s+(?:registered|signed|total|so far)\b|"
    r"^total\s*(?:teams)?\s*[:=]\s*(\d{1,4})$|"
    r"^teams\s*(?:registered)?\s*[:=]\s*(\d{1,4})$",
    re.IGNORECASE,
)
_LEAGUE_COUNT = re.compile(
    r"\bleague\s+teams?\s*:\s*(\d{1,4})\b", re.IGNORECASE
)

# 'Div 2', 'Division II', 'D3' at the start of a tab name.
_DIVISION = re.compile(
    r"^\s*(?:div(?:ision)?\.?\s*([0-9]+|[ivx]+|[a-d])|d([0-9]+))\b",
    re.IGNORECASE,
)
PLACEHOLDERS = {"tbd", "tba", "-", "?", "winner", "loser"}
_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6}


def _norm(text: str | None) -> str:
    return db.normalize_name(text or "")


def _looks_like_team(key: str) -> bool:
    """A normalised cell text that could be a team name."""

    return (
        sum(char.isalnum() for char in key) >= 2
        and not key.isdigit()
        and key not in NOT_A_TEAM
        and normalize_stage(key) is None
        and not key.startswith(("player ", "captain"))
        and not _URL.search(key)
        and not _NOT_A_TEAM_TEXT.search(key)
        and not _is_number(key)
    )


_LABEL = re.compile(r"^(?:captain|player\s*\d+|sub(?:stitute)?s?\s*\d*)\b")


def _filled(row: Row) -> int:
    """Cells of a row that hold something other than a role label."""

    return sum(
        1
        for cell in row
        if _visible(cell) and not _LABEL.match(_norm(_visible(cell)))
    )


def _is_number(text: str) -> bool:
    try:
        float(text.replace(",", "."))
    except ValueError:
        return False

    return True


def division_of_tab(tab: str) -> str | None:
    """'Division 2' for tabs like 'D2 Teams' or 'Div 2 Players'."""

    found = _DIVISION.match(tab)

    if not found:
        return None

    value = (found.group(1) or found.group(2)).lower()

    if value.isdigit():
        return f"Division {int(value)}"

    if value in _ROMAN:
        return f"Division {_ROMAN[value]}"

    return f"Division {value.upper()}"


def _is_rank_cell(rows: list[Row], r: int, c: int) -> bool:
    """
    A number in a table of names: written as a decimal, or standing
    right under a name (the rank row of a team list).
    """

    text = _visible(rows[r][c])

    if not text.replace(".", "", 1).replace(",", "").isdigit():
        return False

    if "." in text:
        return True

    value = int(text.replace(",", ""))

    # A counter column (…, 133, 134, 135…): a neighbour in the column
    # is the number before or after it.
    for rr in (r - 1, r + 1):
        if 0 <= rr < len(rows) and c < len(rows[rr]):
            other = _visible(rows[rr][c]).replace(",", "")

            if other.replace(".", "", 1).isdigit() and (
                abs(float(other) - value) == 1
            ):
                return True

    if r == 0 or c >= len(rows[r - 1]):
        return False

    above = _visible(rows[r - 1][c])

    return bool(above) and not _is_number(_norm(above))


def _starts_team(filled_counts: list[int], r: int) -> bool:
    """
    A name alone on its row whose next filled row (within a few rows)
    holds several names: the heading of a roster, not a player.
    """

    if filled_counts[r] != 1:
        return False

    for count in filled_counts[r + 1 : r + 7]:
        if count:
            return count >= 2

    return False


def _visible(cell: Cell) -> str:
    """The text a person sees in a cell ('' if there is none)."""

    for text in cell:
        # (a formula is not what a person sees)
        if text and not _URL.search(text) and not text.startswith("="):
            return text.strip()

    return ""


@dataclass(frozen=True, slots=True)
class SheetLink:
    tab: str
    stage: str
    match_id: int
    # Visible text of every cell in the link's row.
    row: tuple[str, ...]
    division: str | None = None
    # What the sheet's own match table says (team 1 | score | team 2).
    team1: str | None = None
    team2: str | None = None
    score1: int | None = None
    score2: int | None = None


POOL_ID_HEADERS = {"map id", "beatmap id", "mapid", "map_id", "bid"}
POOL_TAB = re.compile(r"map\s*-?\s*pool|\bpool\b", re.IGNORECASE)
_BEATMAP_URL = re.compile(
    r"osu\.ppy\.sh/(?:beatmapsets/\d+#(?P<mode>[a-z]+)/|beatmaps/|b/)"
    r"(?P<id>\d+)",
    re.IGNORECASE,
)
# A link to a whole beatmap set (no difficulty in it): the difficulty
# is named in the cell text, "Artist - Title [Difficulty]".
_SET_URL = re.compile(
    r"osu\.ppy\.sh/(?:beatmapsets|s)/(?P<set>\d+)(?!\d|#)", re.IGNORECASE
)
_DIFFICULTY = re.compile(r"\[([^\[\]]+)\]\s*$")
_SLOT = re.compile(
    r"^(nm|hd|hr|dt|fm|tb|ez|ht|fl|cm|rc|ln|sv|tiebreaker)\s*-?\s*(\d+)?$",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class PoolMap:
    """One map of a tournament's mappool tab."""

    stage: str  # '' when the tab does not say
    slot: str | None  # 'NM1', 'HD2', 'TB'...
    beatmap_id: int
    division: str | None = None


@dataclass(frozen=True, slots=True)
class SetMap:
    """A pool map the sheet links by beatmap set and difficulty name."""

    stage: str
    slot: str | None
    set_id: int
    version: str
    division: str | None = None


def scan_pools(
    tabs: Iterable[tuple[str, list[Row]]],
    sets: list[SetMap] | None = None,
) -> list[PoolMap]:
    """
    The maps listed on the mappool tab(s): every osu! beatmap link of
    those tabs, with the slot label of its row (NM1, HD2...) and the
    stage heading above it (or the one in the tab's name).
    """

    pools: list[PoolMap] = []
    seen: set[tuple[str | None, str, int]] = set()

    for tab, rows in tabs:
        if not POOL_TAB.search(tab):
            continue

        division = division_of_tab(tab)
        named = normalize_stage(tab)
        stage = named[0] if named else ""

        id_col: int | None = None

        for row in rows:
            slot = None
            ids: list[int] = []
            row_sets: list[tuple[int, str]] = []

            # A 'map id' column holds bare numbers instead of links.
            for c, cell in enumerate(row):
                if _norm(_visible(cell)) in POOL_ID_HEADERS:
                    id_col = c

            if id_col is not None and id_col < len(row):
                number = _visible(row[id_col]).strip()

                if re.fullmatch(r"\d{4,9}(?:\.0)?", number):
                    ids.append(int(float(number)))

            for cell in row:
                text = _visible(cell)

                if text and len(text) <= 30:
                    if _SLOT.match(text.strip()):
                        if slot is None:
                            slot = re.sub(
                                r"[\s-]", "", text.strip()
                            ).upper()
                    else:
                        heading = normalize_stage(text)

                        if heading:
                            stage = heading[0]

                for part in cell:
                    for found in _BEATMAP_URL.finditer(part or ""):
                        mode = (found.group("mode") or "osu").lower()

                        if mode == "osu":
                            ids.append(int(found.group("id")))

                    for found in _SET_URL.finditer(part or ""):
                        diff = _DIFFICULTY.search(text or "")

                        if diff:
                            row_sets.append(
                                (int(found.group("set")), diff.group(1))
                            )

            if sets is not None and not ids:
                for set_id, version in row_sets:
                    found_map = SetMap(stage, slot, set_id, version, division)

                    if found_map not in sets:
                        sets.append(found_map)

            for beatmap_id in dict.fromkeys(ids):
                key = (division, stage, beatmap_id)

                if key not in seen:
                    seen.add(key)
                    pools.append(
                        PoolMap(stage, slot, beatmap_id, division)
                    )

    return pools


@dataclass(slots=True)
class SheetScan:
    pools: list[PoolMap] = field(default_factory=list)
    links: list[SheetLink] = field(default_factory=list)
    # osu id -> (username, team) for known players found in the
    # sheet's team list.
    roster: dict[int, tuple[str, str]] = field(default_factory=dict)
    # The same per division (None: tabs without one).
    rosters: dict[str | None, dict[int, tuple[str, str]]] = field(
        default_factory=dict
    )
    # Normalised team headings found in the team list. A player may be
    # named like a team (a user called "Romania"), so these are never
    # read as that player.
    team_names: set[str] = field(default_factory=set)
    # Players listed under a Romanian team heading whom the bot does
    # not know yet: normalised name -> name as written.
    romanian_extra: dict[str, str] = field(default_factory=dict)
    # Other players listed with a team (normalised team -> names as
    # written), so a lineup can show a Romanian player with the whole
    # team. Not known to be Romanian; they carry no flag.
    teammates: dict[str, list[str]] = field(default_factory=dict)
    # 'Total Teams: 17' on a team list, when the sheet says it.
    total_teams: int | None = None
    # Pool maps linked by set + difficulty name; read_sheet resolves them.
    set_maps: list = field(default_factory=list)
    # The raw tabs, kept for the schedule scan.
    tabs: list = field(default_factory=list, repr=False)

    def roster_for(
        self,
        division: str | None,
    ) -> dict[int, tuple[str, str]]:
        """The team list of a division (all of them when it has none)."""

        if division is None:
            return self.roster

        return self.rosters.get(division, {})

    def listed_for(
        self,
        link: SheetLink,
        known: dict[str, int],
        names: dict[int, str],
    ) -> dict[int, tuple[str, str | None]]:
        """
        Known players a match row names: their username is in the row,
        or their team is.
        """

        cells = {_norm(text) for text in link.row if text}
        found: dict[int, tuple[str, str | None]] = {}
        roster = self.roster_for(link.division)

        for cell in cells:
            if cell in self.team_names:
                continue

            osu_id = known.get(cell)

            if osu_id is not None:
                team = roster.get(osu_id, (None, None))[1]
                found[osu_id] = (names.get(osu_id, cell), team)

        for osu_id, (username, team) in roster.items():
            if _norm(team) in cells:
                found.setdefault(osu_id, (username, team))

        return found


def _staff_columns(rows: list[Row]) -> set[int]:
    """Columns headed 'referee', 'streamer'... anywhere in a tab."""

    columns: set[int] = set()

    for row in rows:
        for c, cell in enumerate(row):
            if _norm(_visible(cell)) in STAFF_HEADERS:
                columns.add(c)

    return columns


def _match_headers(rows: list[Row]) -> list[tuple[int, int, int]]:
    """(row, team 1 column, team 2 column) of each match table header."""

    headers = []

    for r, row in enumerate(rows):
        one = two = None

        for c, cell in enumerate(row):
            key = _norm(_visible(cell))

            if key in TEAM_ONE:
                one = c
            elif key in TEAM_TWO:
                two = c

        if one is not None and two is not None:
            headers.append((r, one, two))

    return headers


def _table_row(
    row: Row,
    r: int,
    headers: list[tuple[int, int, int]],
) -> tuple[str | None, str | None, int | None, int | None]:
    """Team names and score a match row gives under its table header."""

    if not headers:
        return None, None, None, None

    above = [header for header in headers if header[0] < r]
    _, one, two = above[-1] if above else headers[0]

    def text(c: int) -> str | None:
        # A header can sit one or two columns left of the name (merged
        # cells), so look a little to the right.
        for cell in row[c : c + 3]:
            value = _visible(cell)

            if value and _looks_like_team(_norm(value)):
                return value

        return None

    left, right = sorted((one, two))
    scores = []

    for cell in row[left + 1 : right]:
        value = _visible(cell)

        if _is_number(value):
            scores.append(int(float(value)))

    score1, score2 = (
        (scores[0], scores[1]) if len(scores) >= 2 else (None, None)
    )

    if one > two:
        score1, score2 = score2, score1

    return text(one), text(two), score1, score2


def apply_sheet_result(summary: Any, link: SheetLink) -> None:
    """
    Use the sheet's own match table for team names and the score.

    The lobby title can be missing or spelled differently, and a
    sheet row is what the organisers recorded. Which team is red is
    taken from the title or, failing that, from the games: the
    computed score must agree with the sheet's.
    """

    summary.division = link.division

    if summary.kind != "match" or not (link.team1 and link.team2):
        return

    if {_norm(link.team1), _norm(link.team2)} & PLACEHOLDERS:
        return

    same = lambda a, b: bool(a and b) and _norm(a) == _norm(b)  # noqa: E731

    orient = None

    if same(summary.team_a, link.team1) or same(summary.team_b, link.team2):
        orient = 0
    elif same(summary.team_a, link.team2) or same(summary.team_b, link.team1):
        orient = 1
    elif (
        link.score1 is not None
        and link.score1 != link.score2
        and summary.points_a is not None
    ):
        if (summary.points_a, summary.points_b) == (link.score1, link.score2):
            orient = 0
        elif (summary.points_a, summary.points_b) == (
            link.score2,
            link.score1,
        ):
            orient = 1

    if orient is None:
        return

    one, two = (
        (link.team1, link.team2) if orient == 0 else (link.team2, link.team1)
    )
    summary.team_a, summary.team_b = one, two

    if link.score1 is not None and link.score2 is not None:
        a, b = (
            (link.score1, link.score2)
            if orient == 0
            else (link.score2, link.score1)
        )
        summary.points_a, summary.points_b = a, b

    for player in summary.players:
        if player.played and player.side in ("a", "b"):
            player.team = one if player.side == "a" else two


def scan_sheet(
    tabs: Iterable[tuple[str, list[Row]]],
    known: dict[str, int] | None = None,
    names: dict[int, str] | None = None,
) -> SheetScan:
    """
    Scan a sheet.

    `tabs` is (tab name, rows) with rows of cells in sheet order.
    `known` maps normalised usernames to osu ids (the players to look
    for in the team list) and `names` maps osu ids back to usernames.
    """

    known = known or {}
    names = names or {}
    tabs = [(tab, rows) for tab, rows in tabs]

    scan = SheetScan()
    scan.pools = scan_pools(tabs, scan.set_maps)
    seen: set[int] = set()

    # ---- 1. links, stages and rows ----------------------------------

    for tab, rows in tabs:
        stage = QUALIFIERS if is_qualifier_tab(tab) else None
        division = division_of_tab(tab)
        staff_columns = _staff_columns(rows)
        headers = _match_headers(rows)

        stage_columns = {
            c
            for row in rows[:HEADER_SCAN_ROWS]
            for c, cell in enumerate(row)
            if _norm(_visible(cell)) in STAGE_HEADERS
        }

        for r, row in enumerate(rows):
            pending: list[tuple[str, int]] = []
            data_row = _filled(row) > HEADING_MAX_CELLS
            # A colour key ("■ Grand Finals") names stages without
            # starting one.
            legend = any(_visible(cell) in LEGEND_MARKS for cell in row)

            for c, cell in enumerate(row):
                for text in cell:
                    heading = normalize_stage(text)

                    # "RO16", "GF" in the margin of a match row are the
                    # bracket's own labels, not a heading, unless the
                    # sheet has a stage column.
                    if heading and legend:
                        continue

                    # Beyond the right edge of the match table above:
                    # the bracket drawing's labels ("SF", "GF").
                    above = [h for h in headers if h[0] < r]

                    if (
                        heading
                        and above
                        and len(text.strip()) <= SHORT_STAGE
                        and c > max(above[-1][1], above[-1][2]) + MARGIN_COLUMNS
                    ):
                        continue

                    if (
                        heading
                        and data_row
                        and c not in stage_columns
                        and len(text.strip()) <= SHORT_STAGE
                    ):
                        continue

                    if heading:
                        stage = heading[0]

                    for match_id in extract_match_ids(text):
                        if match_id not in seen:
                            seen.add(match_id)
                            pending.append((stage or tab, match_id))

            if not pending:
                continue

            texts = tuple(
                text
                for c, cell in enumerate(row)
                if c not in staff_columns
                for text in (_visible(cell),)
                if text
            )
            table = _table_row(row, r, headers)

            for link_stage, match_id in pending:
                scan.links.append(
                    SheetLink(
                        tab,
                        link_stage,
                        match_id,
                        texts,
                        division,
                        *table,
                    )
                )

    # ---- 2. team list -----------------------------------------------

    if known:
        # Team names are the texts that appear in match rows.
        candidates: dict[str, str] = {}

        for link in scan.links:
            for text in link.row:
                key = _norm(text)

                if (
                    len(key) >= 2
                    and not key.isdigit()
                    and normalize_stage(text) is None
                    and key not in known
                ):
                    candidates.setdefault(key, text)

        for tab, rows in tabs:
            if not TEAM_TAB.search(tab):
                continue

            teams: list[tuple[int, int, str]] = []
            players: list[tuple[int, int, int]] = []
            others: list[tuple[int, int, str]] = []

            filled_counts = [_filled(row) for row in rows]
            team_col: int | None = None
            column_heads: set[tuple[int, int]] = set()

            leagues = 0

            for r, row in enumerate(rows):
                texts = [_norm(_visible(cell)) for cell in row]

                for cell in row:
                    shown = _visible(cell)
                    counted = _COUNT_TEXT.match(shown)
                    league = _LEAGUE_COUNT.search(shown)

                    if counted and scan.total_teams is None:
                        scan.total_teams = int(
                            next(g for g in counted.groups() if g)
                        )
                    elif league:
                        leagues += int(league.group(1))

                for c, key in enumerate(texts):
                    if _TOTAL_TEAMS.match(key):
                        for value in texts[c + 1 : c + 4]:
                            if value.isdigit():
                                scan.total_teams = int(value)
                                break

                if (
                    team_col is None
                    and sum(1 for key in texts if key) >= 3
                    and any(key in TEAM_COLUMN for key in texts)
                ):
                    team_col = next(
                        c for c, key in enumerate(texts)
                        if key in TEAM_COLUMN
                    )
                    header_row = r

                    for rr in range(header_row + 1, len(rows)):
                        if team_col >= len(rows[rr]):
                            continue

                        value = _visible(rows[rr][team_col])
                        name = _norm(value)

                        if (
                            value
                            and name not in known
                            and _looks_like_team(name)
                            and not name.startswith("@")
                        ):
                            teams.append((rr, team_col, value))
                            column_heads.add((rr, team_col))

            if leagues and scan.total_teams is None:
                scan.total_teams = leagues

            for r, row in enumerate(rows):
                # A team heading sits (almost) alone on its row. A row
                # full of names is a list of players, e.g. a 1v1
                # tournament's players tab, where the neighbouring
                # player must not be taken for a team.
                filled = filled_counts[r]
                with_zone = any(
                    _TIMEZONE.match(_visible(cell)) for cell in row
                )

                for c, cell in enumerate(row):
                    key = _norm(_visible(cell))

                    if not key or _LABEL.match(key):
                        continue

                    # Ranks and averages sit in the cells under the
                    # names; a player whose username is a number must
                    # not be found in them.
                    if key in known and _is_rank_cell(rows, r, c):
                        continue

                    if key in known and _starts_team(filled_counts, r):
                        # A player named like a team ("Romania"): the
                        # heading of a roster, not the player.
                        teams.append((r, c, _visible(cell)))
                        scan.team_names.add(key)
                    elif key in known:
                        players.append((r, c, known[key]))
                    elif key in candidates and filled <= HEADING_MAX_CELLS:
                        teams.append((r, c, candidates[key]))
                    elif (
                        (filled == 1 or (filled == 2 and with_zone))
                        and not _TIMEZONE.match(_visible(cell))
                        and _looks_like_team(key)
                    ):
                        # A name alone on its row is a team heading,
                        # even for a team that never appears in a
                        # match row (it may have been knocked out
                        # before the bracket).
                        teams.append((r, c, _visible(cell)))
                    elif (
                        len(key) <= MAX_EXTRA_NAME
                        and "," not in key
                        and key not in candidates
                        and _looks_like_team(key)
                    ):
                        others.append((r, c, _visible(cell)))

            # ---- one row per team: "Team | player | player ..." ----
            row_teams: set[tuple[int, int]] = set()

            if not column_heads:
                headings = [team_row for team_row, _, _ in teams]

                for r, row in enumerate(rows):
                    if any(0 <= r - h <= HEADING_REACH for h in headings):
                        continue

                    lead = None
                    names_in_row = 0

                    for c, cell in enumerate(row):
                        text = _visible(cell)

                        if not text or _is_number(_norm(text)):
                            continue

                        if lead is None:
                            # A row opened by '#123' or '@handle' holds
                            # ranks and handles, not a team.
                            if text.startswith(("#", "@")):
                                break

                            lead = (c, text)

                        if not text.startswith(("#", "@")):
                            names_in_row += 1

                    if lead is None or names_in_row < ROW_TEAM_MIN_NAMES:
                        continue

                    c, text = lead
                    key = _norm(text)

                    if (
                        key in known
                        or _LABEL.match(key)
                        or not _looks_like_team(key)
                    ):
                        continue

                    # Right below another name: the same person's
                    # username, not the start of a team.
                    if r > 0 and c < len(rows[r - 1]):
                        above = _visible(rows[r - 1][c])

                        if above and not _is_number(_norm(above)):
                            continue

                    teams.append((r, c, text))
                    column_heads.add((r, c))
                    row_teams.add((r, c))

            def nearest_cost(r: int, c: int) -> tuple[int, str] | None:
                best = None

                for tr, tc, team in teams:
                    if tr > r or r - tr > MAX_ROSTER_DISTANCE:
                        continue

                    # A team named on its players' row only owns that
                    # row and the ranks / usernames right under it.
                    if (tr, tc) in row_teams and r - tr > ROW_TEAM_REACH:
                        continue

                    # Team and players on one row: that team.
                    if tr == r and (tr, tc) in column_heads:
                        return 0, team

                    cost = (r - tr) + COLUMN_COST * abs(c - tc)

                    if best is None or cost < best[0]:
                        best = (cost, team)

                return best

            def nearest(r: int, c: int) -> str | None:
                found = nearest_cost(r, c)

                return found[1] if found else None

            heads = {_norm(team) for _, _, team in teams}
            known_cells = {(r, c) for r, c, _ in players}
            name_cells = {(r, c) for r, c, _ in others} | known_cells

            for r, c, text in others:
                team = nearest(r, c)

                if team and _norm(team) in ROMANIA_HEADINGS:
                    scan.romanian_extra.setdefault(_norm(text), text)

                key = _norm(text)
                found = nearest_cost(r, c)

                # Two names stacked in one column are the same person
                # (display name above, osu! username below): keep the
                # lower one, and none when the upper one is a known
                # player.
                if (r + 1, c) in name_cells or (r - 1, c) in known_cells:
                    continue

                if (
                    found
                    and found[0] <= TEAMMATE_MAX_COST
                    and key not in heads
                    and key not in scan.team_names
                    and not _NOT_A_NAME.match(key)
                ):
                    names_of = scan.teammates.setdefault(_norm(found[1]), [])

                    if text not in names_of:
                        names_of.append(text)

            division = division_of_tab(tab)
            divided = scan.rosters.setdefault(division, {})

            placed = [(osu_id, nearest(r, c)) for r, c, osu_id in players]
            teams_used = {_norm(team) for _, team in placed if team}

            # Every player under one label that is no national team
            # ("Banned", "Players"): a list of single players, not a
            # team. Each one stands for themselves.
            alone = (
                len(placed) >= SOLO_LIST_MIN
                and len(teams_used) == 1
                and not teams_used & ROMANIA_HEADINGS
            )

            for osu_id, team in placed:
                if alone:
                    team = names.get(osu_id, str(osu_id))

                if team and osu_id not in divided:
                    entry = (names.get(osu_id, str(osu_id)), team)
                    divided[osu_id] = entry
                    scan.roster.setdefault(osu_id, entry)

    return scan


# --------------------------------------------------
# GOOGLE SHEETS API
# --------------------------------------------------

def rows_from_grid(payload: dict[str, Any]) -> list[tuple[str, list[Row]]]:
    """Turn a Sheets API response (includeGridData) into tabs."""

    tabs = []

    for sheet in payload.get("sheets") or []:
        title = (sheet.get("properties") or {}).get("title", "?")
        rows: list[Row] = []

        for data in sheet.get("data") or []:
            for row in data.get("rowData") or []:
                cells: Row = []

                for cell in row.get("values") or []:
                    entered = cell.get("userEnteredValue") or {}
                    cells.append(
                        [
                            cell.get("formattedValue"),
                            entered.get("stringValue"),
                            entered.get("formulaValue"),
                            cell.get("hyperlink"),
                        ]
                    )

                rows.append(cells)

        tabs.append((title, rows))

    return tabs


Resolver = Callable[[list[str]], Awaitable[dict[str, tuple[int, str]]]]

# beatmap set ids -> {set id: [(beatmap id, difficulty name, mode)]}
SetResolver = Callable[
    [list[int]], Awaitable[dict[int, list[tuple[int, str, str]]]]
]


async def add_set_maps(scan: SheetScan, resolve_sets: SetResolver) -> None:
    """Turn the set + difficulty links of the pool into beatmap ids."""

    try:
        found = await resolve_sets(
            sorted({item.set_id for item in scan.set_maps})
        )
    except Exception:  # noqa: BLE001 - the pool is a bonus, never fatal
        return

    have = {(p.division, p.stage, p.beatmap_id) for p in scan.pools}

    for item in scan.set_maps:
        beatmaps = [b for b in found.get(item.set_id, []) if b[2] == "osu"]
        wanted = _norm(item.version)
        match = next((b for b in beatmaps if _norm(b[1]) == wanted), None)

        if match is None:
            continue

        key = (item.division, item.stage, match[0])

        if key not in have:
            have.add(key)
            scan.pools.append(
                PoolMap(item.stage, item.slot, match[0], item.division)
            )


async def resolve_beatmapsets(
    ids: list[int],
) -> dict[int, list[tuple[int, str, str]]]:
    """Ask osu! for the difficulties of each beatmap set."""

    from utils.osu_api import OsuAPI

    result: dict[int, list[tuple[int, str, str]]] = {}

    for set_id in ids[:MAX_SET_LOOKUPS]:
        data = await OsuAPI.get_beatmapset(set_id)

        if not data:
            continue

        result[set_id] = [
            (b["id"], b.get("version", ""), b.get("mode", "osu"))
            for b in data.get("beatmaps") or []
        ]

    return result


async def read_sheet(
    sheet_id: str,
    api_key: str,
    known: dict[str, int] | None = None,
    names: dict[int, str] | None = None,
    resolve: Resolver | None = None,
    resolve_sets: SetResolver | None = None,
) -> tuple[str, SheetScan]:
    """
    Download a public sheet and scan it.

    Players listed under a Romanian team heading that the bot does not
    know are handed to `resolve` (names -> {normalised name: (osu id,
    username)} for those that are Romanian), then the sheet is scanned
    again with them known.
    """

    url = f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}"
    params = {
        "includeGridData": "true",
        "fields": (
            "properties.title,"
            "sheets(properties.title,data(rowData(values("
            "formattedValue,hyperlink,userEnteredValue))))"
        ),
        "key": api_key,
    }

    timeout = aiohttp.ClientTimeout(total=90)

    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, params=params) as response:
                if response.status in (403, 404):
                    raise SheetImportError(
                        "I could not read that sheet. Make sure it is "
                        "shared as **Anyone with the link can view** "
                        "and that the Google API key is valid."
                    )

                if response.status != 200:
                    raise SheetImportError(
                        f"Google answered with HTTP {response.status}."
                    )

                payload = await response.json()

    except (aiohttp.ClientError, asyncio.TimeoutError) as error:
        raise SheetImportError(
            f"Could not reach Google Sheets ({type(error).__name__})."
        ) from error

    title = (payload.get("properties") or {}).get("title", "Imported")
    tabs = rows_from_grid(payload)
    known = dict(known or {})
    names = dict(names or {})
    scan = scan_sheet(tabs, known, names)

    if resolve and scan.romanian_extra:
        found = await resolve(list(scan.romanian_extra.values()))

        for key, (osu_id, username) in found.items():
            known[key] = osu_id
            names[osu_id] = username

        if found:
            scan = scan_sheet(tabs, known, names)

    scan.tabs = tabs

    if scan.set_maps and resolve_sets:
        await add_set_maps(scan, resolve_sets)

    return title, scan
