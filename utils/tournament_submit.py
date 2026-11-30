"""
Tournaments members suggest from an osu! forum post (and a sheet).

`parse_topic` reads what the osu! API returns for a forum topic and
guesses the name, rank range, team size and links. Nothing here is
trusted blindly: a reviewer sees the guesses and can change them
before the tournament is created.

No discord import: everything here reads the database or text.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Any

from utils import tournaments as db

TOPIC_URL = re.compile(
    r"osu\.ppy\.sh/community/forums/topics/(\d+)", re.IGNORECASE
)
URL = re.compile(r"https?://[^\s<>\[\]\"')]+", re.IGNORECASE)

MAX_PENDING_PER_USER = 3


def topic_id(url: str) -> int | None:
    match = TOPIC_URL.search(url or "")

    return int(match.group(1)) if match else None


@dataclass(slots=True)
class ForumInfo:
    topic_id: int
    title: str
    name: str
    rank_text: str | None = None
    team_size: int | None = None
    format_text: str | None = None
    prize_pool: str | None = None
    bracket_size: int | None = None
    links: list[str] = field(default_factory=list)
    text: str = ""


# --------------------------------------------------
# TEXT
# --------------------------------------------------

def plain_text(raw: str) -> str:
    """BBCode / HTML post text without the markup."""

    text = html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))
    text = re.sub(r"\[/?[a-z*]+(?:=[^\]]*)?\]", " ", text, flags=re.I)

    return re.sub(r"[ \t]+", " ", text)


_TAGS = re.compile(r"\[[^\]]*\]")
_RANK_BRACKET = re.compile(
    r"\([^)]*(?:#|rank|digit|\d\s*k\b)[^)]*\)", re.IGNORECASE
)


def clean_name(title: str) -> str:
    """'[osu!] [4 digit] Foo Cup 2026 (#1000-#9999)' -> 'Foo Cup 2026'."""

    name = _TAGS.sub(" ", title or "")
    name = _RANK_BRACKET.sub(" ", name)
    name = re.sub(r"\b\d\s*v\s*\d\b", " ", name, flags=re.I)
    name = re.sub(r"\b(?:\d\s*[-–]\s*)?\d\s*digits?\b", " ", name, flags=re.I)
    name = re.sub(r"\(\s*\)|\[\s*\]", " ", name)
    name = re.sub(r"\s+", " ", name).strip(" -–—|:·")

    return name or (title or "").strip()


# --------------------------------------------------
# RANK RANGE
# --------------------------------------------------

def _number(text: str) -> int | None:
    cleaned = text.lower().replace(",", "").replace(" ", "").lstrip("#")
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(k?)", cleaned)

    if not match:
        return None

    value = float(match.group(1)) * (1000 if match.group(2) else 1)

    return int(value)


def rank_text(*texts: str) -> str | None:
    """
    A range `db.parse_rank_range` understands, found in the first of
    `texts` that states one ('4 digit', '#1,000 - #9,999', 'open rank').
    """

    for text in texts:
        if not text:
            continue

        span = re.search(
            r"\b(\d)\s*[-–]\s*(\d)\s*digits?\b", text, re.IGNORECASE
        )

        if span:
            low, high = int(span.group(1)), int(span.group(2))

            if 2 <= low <= high <= 7:
                return f"{10 ** (low - 1)}-{10 ** high - 1}"

        digits = re.search(r"\b(\d)\s*digits?\b", text, re.IGNORECASE)

        if digits and 2 <= int(digits.group(1)) <= 7:
            n = int(digits.group(1))

            return f"{10 ** (n - 1)}-{10 ** n - 1}"

        ranged = re.search(
            r"(?:rank|#)[^\d#]{0,20}#?\s*([\d.,]+\s*k?)\s*"
            r"(?:[-–—]|to)\s*#?\s*([\d.,]+\s*k?)",
            text,
            re.IGNORECASE,
        ) or re.search(
            r"#\s*([\d.,]+\s*k?)\s*(?:[-–—]|to)\s*#?\s*([\d.,]+\s*k?)",
            text,
            re.IGNORECASE,
        )

        if ranged:
            low, high = _number(ranged.group(1)), _number(ranged.group(2))

            if low is not None and high is not None and 0 < low < high:
                return f"{low}-{high}"

        if re.search(
            r"\b(?:open[\s-]*rank|any\s+rank|all\s+ranks?|no\s+rank\s+"
            r"(?:limit|restriction))",
            text,
            re.IGNORECASE,
        ):
            return "any"

    return None


def match_format(*texts: str) -> tuple[int, str] | None:
    """(players per side, '2v2') from the first text that states one."""

    for text in texts:
        match = re.search(r"\b(\d)\s*v\s*(\d)\b", text or "", re.IGNORECASE)

        if match and 1 <= int(match.group(1)) <= db.MAX_TEAM_SIZE:
            size = int(match.group(1))

            return size, f"{size}v{size}"

    return None


def roster_size(*texts: str) -> int | None:
    """Players in a team, when the post says so ('team size: 8')."""

    for text in texts:
        match = re.search(
            r"(?:team\s*size|roster(?:\s*size)?|players\s+per\s+team"
            r"|teams?\s+of)\W{0,8}(\d{1,2})\b",
            text or "",
            re.IGNORECASE,
        ) or re.search(
            r"\b(\d{1,2})\s*(?:players|members)\s+(?:per|in\s+(?:a|each|every))"
            r"\s+team",
            text or "",
            re.IGNORECASE,
        )

        if match and 1 <= int(match.group(1)) <= db.MAX_TEAM_SIZE:
            return int(match.group(1))

    return None


def prize_pool(text: str) -> str | None:
    """What the post says under 'Prize pool' / 'Prizes', shortened."""

    lines = [line.strip() for line in (text or "").splitlines()]

    for index, line in enumerate(lines):
        match = re.search(
            r"^\W*(?:total\s+)?prize(?:s|\s*pool)?\b[\s:\-–—]*(.*)",
            line,
            re.IGNORECASE,
        )

        if not match:
            continue

        found = match.group(1).strip(" :-–—")

        # "Prize pool" as a heading: the prizes are on the next lines.
        if len(found) < 3:
            parts = []

            for following in lines[index + 1 : index + 8]:
                following = following.strip(" -–—*•")

                if not following:
                    if parts:
                        break

                    continue

                parts.append(following)

            found = "; ".join(parts[:5])

        # A sentence about prizes, not the prizes.
        if re.match(r"(?:will|are|is|may|can)\b", found, re.IGNORECASE):
            continue

        found = re.sub(r"\s+", " ", found).strip()

        if len(found) >= 3:
            return found[:300]

    return None


def bracket_size(*texts: str) -> int | None:
    """Number of players/teams in the bracket, from 'RO32', 'bracket size 64'."""

    for text in texts:
        if not text:
            continue

        match = (
            re.search(r"\bRO\s?(\d{1,3})\b", text, re.IGNORECASE)
            or re.search(
                r"bracket\s*size\W{0,6}(\d{1,3})\b", text, re.IGNORECASE
            )
            or re.search(
                r"\b(\d{1,3})\s*[- ]?(?:man|player|team)s?\s+"
                r"(?:double|single)?\s*(?:elimination|bracket)",
                text,
                re.IGNORECASE,
            )
        )

        if match and 4 <= int(match.group(1)) <= 256:
            return int(match.group(1))

    return None


# --------------------------------------------------
# THE FORUM TOPIC
# --------------------------------------------------

def parse_topic(data: Any, fallback_id: int = 0) -> ForumInfo | None:
    """
    `data` is the osu! API's answer for a forum topic:
    {"topic": {"id", "title"}, "posts": [{"body": {"raw", "html"}}]}.
    """

    if not isinstance(data, dict):
        return None

    topic = data.get("topic") or {}
    title = str(topic.get("title") or "").strip()

    if not title:
        return None

    posts = data.get("posts") or []
    first = posts[0] if posts and isinstance(posts[0], dict) else {}
    body = first.get("body") or {}
    raw = str(body.get("raw") or "")
    markup = str(body.get("html") or "")
    text = plain_text(raw or markup)

    # Links: the raw BBCode keeps [url=...] targets that the HTML hides
    # behind link text, so look in both.
    links = []

    for blob in (raw, html.unescape(markup)):
        for url in URL.findall(blob):
            url = url.rstrip(".,;")

            if url not in links:
                links.append(url)

    size = match_format(title, text)

    return ForumInfo(
        topic_id=int(topic.get("id") or fallback_id or 0),
        title=title,
        name=clean_name(title),
        rank_text=rank_text(title, text),
        team_size=roster_size(title, text),
        format_text=size[1] if size else None,
        prize_pool=prize_pool(text),
        bracket_size=bracket_size(title, text),
        links=links,
        text=text,
    )


def sort_links(links: list[str]) -> tuple[str | None, str | None, str | None]:
    """(sheet, discord, signup) among a post's links (first of each)."""

    sheet = discord = signup = None

    for url in links:
        lowered = url.lower()

        if "docs.google.com/spreadsheets" in lowered:
            sheet = sheet or url
        elif "discord.gg" in lowered or "discord.com/invite" in lowered:
            discord = discord or url
        elif any(
            word in lowered
            for word in ("forms.gle", "docs.google.com/forms", "signup",
                         "register")
        ):
            signup = signup or url

    return sheet, discord, signup


# --------------------------------------------------
# DATABASE
# --------------------------------------------------

def get_settings(guild_id: int):
    with db.connect() as connection:
        return connection.execute(
            "SELECT * FROM tournament_review_settings WHERE guild_id = ?",
            (guild_id,),
        ).fetchone()


def save_settings(
    guild_id: int,
    channel_id: int,
    role_id: int | None,
) -> None:
    with db.connect() as connection:
        connection.execute(
            """
            INSERT INTO tournament_review_settings (
                guild_id, review_channel_id, review_role_id
            ) VALUES (?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                review_channel_id = excluded.review_channel_id,
                review_role_id = excluded.review_role_id
            """,
            (guild_id, channel_id, role_id),
        )
        connection.commit()


def existing_tournament(guild_id: int, topic: int) -> str | None:
    """Name of a tournament that already has this forum topic."""

    with db.connect() as connection:
        rows = connection.execute(
            """
            SELECT name, forum_url FROM tournaments
            WHERE guild_id = ? AND forum_url IS NOT NULL
              AND status != 'cancelled'
            """,
            (guild_id,),
        ).fetchall()

    for row in rows:
        if topic_id(row["forum_url"]) == topic:
            return row["name"]

    return None


def pending_for(guild_id: int, user_id: int) -> int:
    with db.connect() as connection:
        return connection.execute(
            """
            SELECT COUNT(*) FROM tournament_submissions
            WHERE guild_id = ? AND submitted_by = ? AND state = 'pending'
            """,
            (guild_id, user_id),
        ).fetchone()[0]


def pending_count(guild_id: int) -> int:
    with db.connect() as connection:
        return connection.execute(
            "SELECT COUNT(*) FROM tournament_submissions "
            "WHERE guild_id = ? AND state = 'pending'",
            (guild_id,),
        ).fetchone()[0]


def pending_topic(guild_id: int, topic: int) -> bool:
    with db.connect() as connection:
        return (
            connection.execute(
                """
                SELECT 1 FROM tournament_submissions
                WHERE guild_id = ? AND topic_id = ? AND state = 'pending'
                """,
                (guild_id, topic),
            ).fetchone()
            is not None
        )


def create_submission(
    guild_id: int,
    user_id: int,
    *,
    topic: int,
    forum_url: str,
    sheet_url: str | None,
    signup_url: str | None,
    name: str,
    format_text: str | None,
    rank_min: int | None,
    rank_max: int | None,
    deadline: str | None,
    status: str,
    discord_url: str | None = None,
    prize_pool: str | None = None,
    bracket_size: str | None = None,
    team_size: int | None = None,
) -> int:
    with db.connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO tournament_submissions (
                guild_id, submitted_by, topic_id, forum_url, sheet_url,
                signup_url, name, format, rank_min, rank_max, deadline,
                status, discord_url, prize_pool, bracket_size, team_size
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                guild_id, user_id, topic, forum_url, sheet_url,
                signup_url, name, format_text, rank_min, rank_max,
                deadline, status, discord_url, prize_pool, bracket_size,
                team_size,
            ),
        )
        connection.commit()

        return cursor.lastrowid


def get_submission(submission_id: int):
    with db.connect() as connection:
        return connection.execute(
            "SELECT * FROM tournament_submissions WHERE id = ?",
            (submission_id,),
        ).fetchone()


def set_review_message(
    submission_id: int, channel_id: int, message_id: int
) -> None:
    with db.connect() as connection:
        connection.execute(
            """
            UPDATE tournament_submissions
            SET review_channel_id = ?, review_message_id = ?
            WHERE id = ?
            """,
            (channel_id, message_id, submission_id),
        )
        connection.commit()


def decide(
    submission_id: int,
    state: str,
    by: int,
    tournament_id: int | None = None,
    reason: str | None = None,
) -> bool:
    """Close a pending submission. False if it was already decided."""

    with db.connect() as connection:
        cursor = connection.execute(
            """
            UPDATE tournament_submissions
            SET state = ?, decided_by = ?, tournament_id = ?, reason = ?
            WHERE id = ? AND state = 'pending'
            """,
            (state, by, tournament_id, reason, submission_id),
        )
        connection.commit()

        return cursor.rowcount == 1


def delete_submission(submission_id: int) -> None:
    with db.connect() as connection:
        connection.execute(
            "DELETE FROM tournament_submissions WHERE id = ?",
            (submission_id,),
        )
        connection.commit()


# --------------------------------------------------
# THE QUEUE
# --------------------------------------------------

def toggle_vote(submission_id: int, user_id: int) -> bool:
    """Add the user's vote, or take it back. True if it is now a vote."""

    with db.connect() as connection:
        removed = connection.execute(
            "DELETE FROM tournament_submission_votes "
            "WHERE submission_id = ? AND user_id = ?",
            (submission_id, user_id),
        ).rowcount

        if not removed:
            connection.execute(
                "INSERT INTO tournament_submission_votes "
                "(submission_id, user_id) VALUES (?, ?)",
                (submission_id, user_id),
            )

        connection.commit()

        return not removed


def vote_count(submission_id: int) -> int:
    with db.connect() as connection:
        return connection.execute(
            "SELECT COUNT(*) FROM tournament_submission_votes "
            "WHERE submission_id = ?",
            (submission_id,),
        ).fetchone()[0]


def queue(guild_id: int) -> list:
    """Pending suggestions, oldest first."""

    with db.connect() as connection:
        return connection.execute(
            """
            SELECT * FROM tournament_submissions
            WHERE guild_id = ? AND state = 'pending'
            ORDER BY id
            """,
            (guild_id,),
        ).fetchall()


def queue_position(guild_id: int, submission_id: int) -> int | None:
    for place, row in enumerate(queue(guild_id), start=1):
        if row["id"] == submission_id:
            return place

    return None
