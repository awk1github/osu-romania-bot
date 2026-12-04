"""
Pictures for the Mini Cups: the banner of the sign-up message and the
bracket (any number of players) with the results.

Everything is drawn with Pillow at twice the size and scaled down, so the
edges are smooth. The functions take plain data (no database, no Discord)
and return PNG bytes.
"""

from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
FONT_FILES = {
    "bold": "Poppins-Bold.ttf",
    "medium": "Poppins-Medium.ttf",
    "regular": "Poppins-Regular.ttf",
}

# The colours of the website.
BG_TOP = (21, 22, 33)
BG_BOTTOM = (13, 13, 16)
PANEL = (27, 27, 33)
PANEL_HI = (38, 38, 48)
LINE = (53, 54, 69)
TEXT = (236, 236, 241)
MUTED = (155, 155, 168)
DIM = (96, 97, 112)
COBALT = (79, 109, 240)
GOLD = (242, 201, 76)
GOLD_DARK = (196, 151, 33)
GOLD_SOFT = (46, 40, 22)
RED = (224, 66, 79)

SS = 2  # draw at 2x, then scale down


@dataclass(slots=True)
class MatchData:
    round: int
    slot: int
    a: int | None
    b: int | None
    winner: int | None = None
    score_a: int | None = None
    score_b: int | None = None


@dataclass(slots=True)
class CupData:
    name: str
    when_text: str
    status: str            # registration | ongoing | finished | cancelled
    players: int
    rounds: int
    champion: int | None = None
    best_of: int = 0


STATUS_TEXT = {
    "registration": ("SIGN-UP OPEN", COBALT),
    "ongoing": ("LIVE", RED),
    "finished": ("FINISHED", GOLD_DARK),
    "cancelled": ("CANCELLED", DIM),
}


@lru_cache(maxsize=64)
def font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / FONT_FILES[kind]), size)


class Canvas:
    """A drawing surface in normal pixels that is rendered at SS times the size."""

    def __init__(self, width: int, height: int) -> None:
        self.width, self.height = width, height
        self.image = Image.new("RGB", (width * SS, height * SS), BG_BOTTOM)
        self.draw = ImageDraw.Draw(self.image)
        self.gradient()

    def gradient(self) -> None:
        top, bottom = BG_TOP, BG_BOTTOM
        h = self.image.height

        for y in range(h):
            t = y / max(1, h - 1)
            self.draw.line(
                [(0, y), (self.image.width, y)],
                fill=tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3)),
            )

    def s(self, value: float) -> int:
        return round(value * SS)

    def rect(self, x0, y0, x1, y1, fill=None, outline=None, width=1, radius=0, corners=None) -> None:
        box = [self.s(x0), self.s(y0), self.s(x1), self.s(y1)]

        if radius:
            self.draw.rounded_rectangle(
                box, radius=self.s(radius), fill=fill, outline=outline, width=self.s(width),
                corners=corners,
            )
        else:
            self.draw.rectangle(box, fill=fill, outline=outline, width=self.s(width))

    def line(self, points, fill, width=2) -> None:
        pts = [(self.s(x), self.s(y)) for x, y in points]
        self.draw.line(pts, fill=fill, width=self.s(width), joint="curve")

        # Round the ends so the joints do not show notches.
        r = self.s(width) / 2

        for x, y in (pts[0], pts[-1]):
            self.draw.ellipse([x - r, y - r, x + r, y + r], fill=fill)

    def text(self, x, y, value, kind, size, fill, anchor="lm") -> None:
        self.draw.text((self.s(x), self.s(y)), value, font=font(kind, self.s(size)), fill=fill, anchor=anchor)

    def width_of(self, value, kind, size) -> float:
        return self.draw.textlength(value, font=font(kind, self.s(size))) / SS

    def fit(self, value: str, kind: str, size: float, max_width: float) -> str:
        """The text, cut with an ellipsis if it is wider than `max_width`."""

        if self.width_of(value, kind, size) <= max_width:
            return value

        while value and self.width_of(value + "…", kind, size) > max_width:
            value = value[:-1]

        return value.rstrip() + "…"

    def polygon(self, points, fill) -> None:
        self.draw.polygon([(self.s(x), self.s(y)) for x, y in points], fill=fill)

    def ellipse(self, x0, y0, x1, y1, fill=None, outline=None, width=1) -> None:
        self.draw.ellipse(
            [self.s(x0), self.s(y0), self.s(x1), self.s(y1)],
            fill=fill, outline=outline, width=self.s(width),
        )

    def glow(self, cx, cy, radius, colour, strength=90) -> None:
        layer = Image.new("RGBA", self.image.size, (0, 0, 0, 0))
        ImageDraw.Draw(layer).ellipse(
            [self.s(cx - radius), self.s(cy - radius), self.s(cx + radius), self.s(cy + radius)],
            fill=(*colour, strength),
        )
        layer = layer.filter(ImageFilter.GaussianBlur(self.s(radius / 2.2)))
        self.image.paste(layer, (0, 0), layer)
        self.draw = ImageDraw.Draw(self.image)

    def png(self) -> bytes:
        small = self.image.resize((self.width, self.height), Image.LANCZOS)
        buffer = io.BytesIO()
        small.save(buffer, format="PNG", optimize=True)

        return buffer.getvalue()


def tricolor(canvas: Canvas, x: float, y: float, w: float, h: float) -> None:
    """The blue, yellow and red of the flag as a vertical bar."""

    third = h / 3
    canvas.rect(x, y, x + w, y + third + 0.5, fill=COBALT)
    canvas.rect(x, y + third, x + w, y + 2 * third + 0.5, fill=GOLD)
    canvas.rect(x, y + 2 * third, x + w, y + h, fill=RED)


def trophy(canvas: Canvas, cx: float, top: float, height: float, colour=GOLD, dark=GOLD_DARK) -> None:
    """A simple golden cup, `height` tall, centred on `cx`."""

    k = height / 100

    def p(x, y):
        return (cx + (x - 50) * k, top + y * k)

    # handles first, the cup covers their inner ends
    for x0, x1 in ((6, 36), (64, 94)):
        canvas.ellipse(*p(x0, 12), *p(x1, 42), outline=dark, width=max(2, 6 * k))

    canvas.polygon([p(26, 8), p(74, 8), p(70, 40), p(60, 58), p(40, 58), p(30, 40)], fill=colour)
    canvas.polygon([p(26, 8), p(40, 8), p(38, 50), p(30, 40)], fill=(255, 226, 130))
    canvas.rect(*p(22, 3), *p(78, 12), fill=colour, radius=3 * k)
    canvas.rect(*p(44, 58), *p(56, 74), fill=dark)
    canvas.rect(*p(32, 74), *p(68, 84), fill=colour, radius=2 * k)
    canvas.rect(*p(26, 84), *p(74, 94), fill=dark, radius=2 * k)

    star = []

    for i in range(10):
        angle = -math.pi / 2 + i * math.pi / 5
        r = 9 if i % 2 == 0 else 3.8
        star.append(p(50 + r * math.cos(angle), 28 + r * math.sin(angle)))

    canvas.polygon(star, fill=dark)


def pill(canvas: Canvas, x: float, y: float, label: str, colour, size=13, pad=12, height=26) -> float:
    """A rounded label. Returns its right edge."""

    w = canvas.width_of(label, "bold", size) + 2 * pad
    canvas.rect(x, y, x + w, y + height, fill=colour, radius=height / 2)
    canvas.text(x + w / 2, y + height / 2 + 0.5, label, "bold", size, (255, 255, 255) if colour != GOLD else BG_BOTTOM, anchor="mm")

    return x + w


# --------------------------------------------------
# BANNER
# --------------------------------------------------

TITLE_MAX, TITLE_MIN, TWO_LINES = 104, 40, 66


def banner_title(name: str) -> tuple[str, list[list[tuple[str, tuple]]]]:
    """
    What the banner says: a small line above and the title as lines of
    (text, colour) pieces. 'Mini Cup #12' keeps the number in gold; any other
    name becomes the title itself.
    """

    name = " ".join(name.split()) or "Mini Cup"
    found = re.fullmatch(r"mini\s*cup\s*#?\s*(\d*)", name, flags=re.IGNORECASE)

    if found:
        number = found.group(1)
        parts = [("MINI CUP", TEXT)] + ([(f"#{number}", GOLD)] if number else [])

        return "osu!Romania", [parts]

    return "osu!Romania  ·  Mini Cup", [[(name.upper(), TEXT)]]


def draw_title(c: "Canvas", lines: list[list[tuple[str, tuple]]], x: float, max_width: float) -> None:
    """
    Draw the title as large as it fits: one line shrinks first, then the words
    are split over two lines, and only then is the end cut off with '…'.
    """

    gap = 0.28  # space between pieces, in font sizes

    def width(parts, size):
        return sum(c.width_of(t, "bold", size) for t, _ in parts) + gap * size * (len(parts) - 1)

    single = lines[0]

    for size in range(TITLE_MAX, TITLE_MIN - 1, -2):
        if width(single, size) <= max_width:
            drawn, size_used, ys = [single], size, [166]
            break
    else:
        drawn = None

    if drawn is None or (size_used < TWO_LINES and len(single) == 1 and " " in single[0][0]):
        words = single[0][0].split() if len(single) == 1 else None

        if words and len(words) > 1:
            # the split that makes the longest line as short as possible
            best = None

            for i in range(1, len(words)):
                left, right = " ".join(words[:i]), " ".join(words[i:])
                longest = max(c.width_of(left, "bold", 60), c.width_of(right, "bold", 60))

                if best is None or longest < best[0]:
                    best = (longest, left, right)

            two = [[(best[1], single[0][1])], [(best[2], single[0][1])]]

            for size in range(TWO_LINES, TITLE_MIN - 1, -2):
                if all(width(line, size) <= max_width for line in two):
                    drawn, size_used, ys = two, size, [134, 200]
                    break
            else:
                size_used = 44
                drawn = [[(c.fit(line[0][0], "bold", size_used, max_width), line[0][1])] for line in two]
                ys = [134, 200]

    if drawn is None:
        size_used = TITLE_MIN
        text = "".join(t for t, _ in single) if len(single) == 1 else " ".join(t for t, _ in single)
        drawn, ys = [[(c.fit(text, "bold", size_used, max_width), single[0][1])]], [166]

    for parts, y in zip(drawn, ys):
        cursor = x

        for text, colour in parts:
            c.text(cursor, y, text, "bold", size_used, colour)
            cursor += c.width_of(text, "bold", size_used) + gap * size_used


def render_banner(cup: CupData) -> bytes:
    """The wide picture at the top of the sign-up message."""

    w, h = 1200, 380
    c = Canvas(w, h)
    c.glow(980, 190, 190, GOLD, 70)
    c.glow(120, 40, 160, COBALT, 55)
    tricolor(c, 0, 0, 14, h)

    eyebrow, parts = banner_title(cup.name)
    c.text(70, 90, eyebrow, "medium", 24, MUTED)
    draw_title(c, parts, 66, 800)
    c.text(70, 266, cup.when_text, "medium", 30, TEXT)

    label, colour = STATUS_TEXT.get(cup.status, STATUS_TEXT["registration"])
    x = pill(c, 70, 306, label, colour, size=16, pad=16, height=34)

    chips = ["1v1", "Single elimination"]

    if cup.best_of:
        chips.append(f"Best of {cup.best_of}")

    chips.append("Random seeds")

    for chip in chips:
        x = pill(c, x + 12, 306, chip, PANEL_HI, size=15, pad=14, height=34)

    trophy(c, 985, 70, 240)

    if cup.players:
        c.text(985, 345, f"{cup.players} player{'s' if cup.players != 1 else ''}", "bold", 24, TEXT, anchor="mm")

    return c.png()


# --------------------------------------------------
# BRACKET
# --------------------------------------------------

@dataclass(slots=True)
class Layout:
    box_w: int
    row_h: int
    gap: int
    col_gap: int
    name_size: float
    small_size: float


def layout_for(first_round_matches: int) -> Layout:
    if first_round_matches >= 64:
        return Layout(210, 19, 7, 40, 11, 9)

    if first_round_matches >= 32:
        return Layout(224, 23, 9, 46, 12.5, 10)

    if first_round_matches >= 12:
        return Layout(240, 28, 13, 52, 14, 11)

    return Layout(262, 32, 20, 60, 15.5, 12)


def stage_name(rounds: int, round_number: int) -> str:
    players = 2 ** (rounds - round_number + 1)

    return {2: "Finals", 4: "Semifinals", 8: "Quarterfinals"}.get(players, f"Round of {players}")


def render_bracket(
    cup: CupData,
    matches: list[MatchData],
    names: dict[int, str],
    seeds: dict[int, int],
) -> bytes:
    """The whole bracket with scores, winners highlighted, the champion at the end."""

    rounds = cup.rounds
    by_round: dict[int, list[MatchData]] = {}

    for m in matches:
        by_round.setdefault(m.round, []).append(m)

    for items in by_round.values():
        items.sort(key=lambda m: m.slot)

    first = len(by_round.get(1, []))
    L = layout_for(first)
    margin = 44
    header = 150
    title_h = 50
    foot = 54
    match_h = 2 * L.row_h
    body_h = first * match_h + (first - 1) * L.gap
    champ_w = 250
    width = margin * 2 + rounds * L.box_w + (rounds - 1) * L.col_gap + L.col_gap + champ_w
    width = max(width, 900)
    height = header + title_h + body_h + foot + margin // 2
    c = Canvas(width, height)
    tricolor(c, 0, 0, 12, height)

    # ---- header ----
    label, colour = STATUS_TEXT.get(cup.status, STATUS_TEXT["ongoing"])
    room = width - 2 * margin - 230
    size = 44

    while size > 26 and c.width_of(cup.name.upper(), "bold", size) > room:
        size -= 2

    c.text(margin, 58, c.fit(cup.name.upper(), "bold", size, room), "bold", size, TEXT)
    length = f"   ·   best of {cup.best_of}" if cup.best_of else ""
    c.text(margin, 104, c.fit(f"{cup.when_text}   ·   {cup.players} players   ·   single elimination{length}", "medium", 19, room + 150), "medium", 19, MUTED)
    w_pill = c.width_of(label, "bold", 15) + 32
    pill(c, width - margin - w_pill, 40, label, colour, size=15, pad=16, height=32)
    c.text(width - margin, 100, "osu!Romania", "medium", 18, DIM, anchor="rm")
    c.line([(margin, header - 14), (width - margin, header - 14)], LINE, 1.5)

    # ---- geometry ----
    top = header + title_h
    x_of = lambda r: margin + (r - 1) * (L.box_w + L.col_gap)
    centre: dict[tuple[int, int], float] = {}

    for slot, m in enumerate(by_round.get(1, [])):
        centre[(1, m.slot)] = top + slot * (match_h + L.gap) + match_h / 2

    for r in range(2, rounds + 1):
        for m in by_round.get(r, []):
            a = centre.get((r - 1, 2 * m.slot - 1))
            b = centre.get((r - 1, 2 * m.slot))
            centre[(r, m.slot)] = (a + b) / 2 if a is not None and b is not None else (a or b or top)

    # ---- round titles ----
    for r in range(1, rounds + 1):
        c.text(x_of(r), header + 22, stage_name(rounds, r).upper(), "bold", 14, MUTED)

    c.text(x_of(rounds) + L.box_w + L.col_gap, header + 22, "CHAMPION", "bold", 14, GOLD)

    # ---- connectors (under the boxes) ----
    for r in range(1, rounds):
        for m in by_round.get(r, []):
            parent = centre.get((r + 1, (m.slot + 1) // 2))
            y = centre[(r, m.slot)]
            x1 = x_of(r) + L.box_w
            xm = x1 + L.col_gap / 2
            x2 = x_of(r + 1)
            colour = GOLD if m.winner is not None else LINE
            c.line([(x1, y), (xm, y), (xm, parent), (x2, parent)], colour, 2)

    # ---- matches ----
    def row(x, y, player, seed, won, lost, score, bye=False, top_row=True):
        pad = 10
        corners = (True, True, False, False) if top_row else (False, False, True, True)

        if won:
            c.rect(x + 1, y + (1 if top_row else 0), x + L.box_w - 1, y + L.row_h - (0 if top_row else 1),
                   fill=GOLD_SOFT, radius=7, corners=corners)
            c.rect(x + 1, y + (1 if top_row else 0), x + 5, y + L.row_h - (0 if top_row else 1),
                   fill=GOLD, radius=3, corners=(corners[0], False, False, corners[3]))

        cy = y + L.row_h / 2
        seed_w = 24 if L.row_h >= 22 else 18

        if bye:
            c.text(x + pad + seed_w, cy, "BYE", "medium", L.small_size + 1, DIM)
            return

        if player is None:
            c.text(x + pad + seed_w, cy, "TBD", "medium", L.name_size, DIM)
            return

        if seed:
            c.text(x + pad + seed_w - 6, cy, str(seed), "regular", L.small_size, DIM, anchor="rm")

        room = L.box_w - 2 * pad - seed_w - (30 if score is not None else 6)
        label = c.fit(names.get(player, f"#{player}"), "bold" if won else "medium", L.name_size, room)
        c.text(x + pad + seed_w, cy, label, "bold" if won else "medium", L.name_size,
               TEXT if won else (MUTED if lost else TEXT))

        if score is not None:
            c.text(x + L.box_w - pad, cy, str(score), "bold", L.name_size, GOLD if won else MUTED, anchor="rm")

    for r in range(1, rounds + 1):
        x = x_of(r)

        for m in by_round.get(r, []):
            y = centre[(r, m.slot)] - match_h / 2
            c.rect(x, y, x + L.box_w, y + match_h, fill=PANEL, outline=LINE, width=1.5, radius=8)
            decided = m.winner is not None
            bye = r == 1 and (m.a is None) != (m.b is None)

            # clip the highlight to the rounded box by drawing rows inside it
            row(x, y, m.a, seeds.get(m.a), decided and m.winner == m.a, decided and m.winner != m.a,
                m.score_a if decided else None, bye=bye and m.a is None)
            c.line([(x + 8, y + L.row_h), (x + L.box_w - 8, y + L.row_h)], LINE, 1)
            row(x, y + L.row_h, m.b, seeds.get(m.b), decided and m.winner == m.b, decided and m.winner != m.b,
                m.score_b if decided else None, bye=bye and m.b is None, top_row=False)

    # ---- champion ----
    final_y = centre.get((rounds, 1), top + body_h / 2)
    cx0 = x_of(rounds) + L.box_w + L.col_gap
    box_h = 190
    y0 = final_y - box_h / 2
    colour = GOLD if cup.champion is not None else LINE
    c.line([(x_of(rounds) + L.box_w, final_y), (cx0, final_y)], colour, 2)
    c.glow(cx0 + champ_w / 2 - 20, final_y - 20, 70, GOLD, 55 if cup.champion is not None else 15)
    c.rect(cx0, y0, cx0 + champ_w - 30, y0 + box_h, fill=PANEL, outline=GOLD if cup.champion is not None else LINE,
           width=2, radius=12)
    trophy(c, cx0 + (champ_w - 30) / 2, y0 + 18, 84,
           GOLD if cup.champion is not None else DIM, GOLD_DARK if cup.champion is not None else (70, 70, 84))

    if cup.champion is not None:
        label = c.fit(names.get(cup.champion, "?"), "bold", 22, champ_w - 30 - 28)
        c.text(cx0 + (champ_w - 30) / 2, y0 + 130, label, "bold", 22, TEXT, anchor="mm")
        c.text(cx0 + (champ_w - 30) / 2, y0 + 160, "Mini Cup winner", "medium", 14, GOLD, anchor="mm")
    else:
        c.text(cx0 + (champ_w - 30) / 2, y0 + 138, "To be decided", "medium", 16, DIM, anchor="mm")

    c.text(margin, height - 24, "Winners in gold  ·  Seed numbers are random  ·  Circuit: the winner gets +3 points",
           "regular", 13, DIM)

    return c.png()
