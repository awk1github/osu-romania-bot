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
    r"team|player|roster|regist|squad|participant|lineup",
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

# Team headings that mean "all of these players are Romanian", as in a
# national team tournament. Their players are found by name even when
# the bot does not know them yet.
ROMANIA_HEADINGS = {"romania", "românia", "romanian", "romanian team"}
MAX_EXTRA_NAME = 25

_URL = re.compile(r"https?://|osu\.ppy\.sh", re.IGNORECASE)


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
    )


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
        if text and not _URL.search(text):
            return text.strip()

    return ""


@dataclass(frozen=True, slots=True)
class SheetLink:
    tab: str
    stage: str
    match_id: int
    # Visible text of every cell in the link's row.
    row: tuple[str, ...]


@dataclass(slots=True)
class SheetScan:
    links: list[SheetLink] = field(default_factory=list)
    # osu id -> (username, team) for known players found in the
    # sheet's team list.
    roster: dict[int, tuple[str, str]] = field(default_factory=dict)
    # Normalised team headings found in the team list. A player may be
    # named like a team (a user called "Romania"), so these are never
    # read as that player.
    team_names: set[str] = field(default_factory=set)
    # Players listed under a Romanian team heading whom the bot does
    # not know yet: normalised name -> name as written.
    romanian_extra: dict[str, str] = field(default_factory=dict)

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

        for cell in cells:
            if cell in self.team_names:
                continue

            osu_id = known.get(cell)

            if osu_id is not None:
                team = self.roster.get(osu_id, (None, None))[1]
                found[osu_id] = (names.get(osu_id, cell), team)

        for osu_id, (username, team) in self.roster.items():
            if _norm(team) in cells:
                found.setdefault(osu_id, (username, team))

        return found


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
    seen: set[int] = set()

    # ---- 1. links, stages and rows ----------------------------------

    for tab, rows in tabs:
        stage = QUALIFIERS if is_qualifier_tab(tab) else None
        staff_columns: set[int] = set()

        for row in rows:
            pending: list[tuple[str, int]] = []

            for c, cell in enumerate(row):
                if _norm(_visible(cell)) in STAFF_HEADERS:
                    staff_columns.add(c)

            for cell in row:
                for text in cell:
                    heading = normalize_stage(text)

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

            for link_stage, match_id in pending:
                scan.links.append(
                    SheetLink(tab, link_stage, match_id, texts)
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

            filled_counts = [
                sum(1 for cell in row if _visible(cell)) for row in rows
            ]

            for r, row in enumerate(rows):
                # A team heading sits (almost) alone on its row. A row
                # full of names is a list of players, e.g. a 1v1
                # tournament's players tab, where the neighbouring
                # player must not be taken for a team.
                filled = sum(1 for cell in row if _visible(cell))

                for c, cell in enumerate(row):
                    key = _norm(_visible(cell))

                    if not key:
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
                    elif filled == 1 and _looks_like_team(key):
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

            def nearest(r: int, c: int) -> str | None:
                best = None

                for tr, tc, team in teams:
                    if tr > r or r - tr > MAX_ROSTER_DISTANCE:
                        continue

                    cost = (r - tr) + COLUMN_COST * abs(c - tc)

                    if best is None or cost < best[0]:
                        best = (cost, team)

                return best[1] if best else None

            for r, c, text in others:
                team = nearest(r, c)

                if team and _norm(team) in ROMANIA_HEADINGS:
                    scan.romanian_extra.setdefault(_norm(text), text)

            for r, c, osu_id in players:
                team = nearest(r, c)

                if team and osu_id not in scan.roster:
                    scan.roster[osu_id] = (
                        names.get(osu_id, str(osu_id)),
                        team,
                    )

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


async def read_sheet(
    sheet_id: str,
    api_key: str,
    known: dict[str, int] | None = None,
    names: dict[int, str] | None = None,
    resolve: Resolver | None = None,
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

    return title, scan
