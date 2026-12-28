# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""What both reports share: the colors, the banner, page headings and footers."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Final

from loglab_engine.report.pdf import Box, Font, Page, Pdf, Pen

if TYPE_CHECKING:
    from loglab_engine.report.subject import Subject

INK: Final = "#191919"
QUIET: Final = "#666666"
FAINT: Final = "#dfe2e7"
CARD: Final = "#f5f7fa"
ACCENT: Final = "#257de0"
LOGO: Final = ("#3b6cff", "#8a4dff")
WARN: Final = "#9a4a00"
OTHER: Final = "#9aa1ab"
# Each mode keeps its color; these stay apart for color-blind readers too.
MODE_COLORS: Final = {"CW": "#257de0", "Phone": "#f47230", "Digital": "#00b894"}
SERIES: Final = ("#257de0", "#f47230", "#00b894", "#f2a600")

MARGIN: Final = 36.0
WIDTH: Final = 540.0
BOTTOM: Final = 744.0
ROW: Final = 12.5
PLAIN: Final = Font(8.5, INK)


@dataclass(slots=True)
class Flow:
    """Pages filled from the top down, each with a line of heading and a footer."""

    pdf: Pdf
    subject: Subject
    page: Page = field(init=False)
    y: float = field(init=False)

    def __post_init__(self) -> None:
        """Start the first page."""
        self.page = self.pdf.page()
        self.y = MARGIN

    def turn(self) -> None:
        """Start the next page."""
        self.page = self.pdf.page()
        call = Font(9, INK, bold=True, align="right", slashed=True)
        title = Font(9, QUIET)
        room = WIDTH - call.width(self.subject.call) - 20
        self.page.text(MARGIN, 40, title.fit(self.subject.title, room), title)
        self.page.text(MARGIN + WIDTH, 40, self.subject.call, call)
        self.page.line([(MARGIN, 47), (MARGIN + WIDTH, 47)], Pen(FAINT, 0.75))
        self.y = 60

    def need(self, height: float) -> bool:
        """Turn the page if ``height`` doesn't fit on this one; whether it turned."""
        if self.y + height <= BOTTOM:
            return False
        self.turn()
        return True

    def heading(self, text: str, note: str = "") -> None:
        """A section's name, with a quiet remark at the right."""
        self.y += 14
        self.page.text(MARGIN, self.y, text, Font(12, INK, bold=True))
        if note:
            self.page.text(MARGIN + WIDTH, self.y, note, Font(8, QUIET, align="right"))
        self.y += 9


def plural(n: int, one: str, many: str | None = None) -> str:
    """A number and what it counts."""
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def date_text(when: datetime) -> str:
    """A date with its month in words."""
    return f"{when:%B} {when.day}, {when.year}"


def span_text(first: datetime, last: datetime) -> str:
    """Two UTC times as a person writes them."""
    if first.date() == last.date():
        return f"{date_text(first)}, {first:%H:%M} to {last:%H:%M} UTC"
    return f"{date_text(first)}, {first:%H:%M} to {date_text(last)}, {last:%H:%M} UTC"


def moment(when: datetime) -> str:
    """A UTC time to the minute, short enough for a remark."""
    return f"{when:%b} {when.day}, {when:%H:%M} UTC"


def _monogram(page: Page, box: Box) -> None:
    """The LabLog logo's two Ls and signal, in white (web/icons/logo.svg)."""
    s = box.w / 64

    def at(points: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
        return [(box.x + x * s, box.y + y * s) for x, y in points]

    def quarter(radius: float) -> list[tuple[float, float]]:
        """The quarter circle about (38, 27) from straight up to straight right."""
        turns = [n / 12 * math.pi / 2 for n in range(13)]
        return at([(38 + radius * math.sin(t), 27 - radius * math.cos(t)) for t in turns])

    page.line(at([(15, 13), (15, 49), (31, 49)]), Pen("#ffffff", 7 * s))
    page.line(at([(29, 27), (29, 39), (49, 39)]), Pen("#ffffff", 7 * s))
    page.line(quarter(6), Pen("#ffffff", 4.5 * s))
    page.line(quarter(14), Pen("#ffffff", 4.5 * s, 0.6))


def cover(flow: Flow, kind: str) -> None:
    """The banner a report starts with, what it is about, and the facts under it."""
    page, subject = flow.page, flow.subject
    card = Box(MARGIN, MARGIN, WIDTH, 92)
    page.gradient(card, LOGO, radius=14)
    tile = Box(MARGIN + 14, MARGIN + 14, 64, 64)
    page.rect(tile, "#ffffff", radius=15, alpha=0.16)
    _monogram(page, tile)
    left = MARGIN + 94
    call = Font(26, "#ffffff", bold=True, align="right", slashed=True)
    right = MARGIN + WIDTH - 18
    page.text(right, MARGIN + 54, subject.call, call)
    room = right - call.width(subject.call) - 20 - left
    title = Font(20, "#ffffff", bold=True)
    if title.width(subject.title) > room:
        title = Font(15, "#ffffff", bold=True)
    lines = title.wrap(subject.title, room)
    if len(lines) > 2:  # noqa: PLR2004 - two lines fit
        lines = [lines[0], title.fit(" ".join(lines[1:]), room)]
    y = MARGIN + (46 if len(lines) == 1 else 34)
    for line in lines:
        page.text(left, y, line, title)
        y += title.size * 1.15
    small = Font(9, "#ffffff")
    page.text(left, MARGIN + 76, kind, small)
    flow.y = MARGIN + 92 + 16
    if subject.practice:
        bar = Box(MARGIN, flow.y - 6, WIDTH, 20)
        page.rect(bar, "#fdf0e3", radius=6)
        page.text(
            MARGIN + 10,
            flow.y + 7.5,
            "Practice: this operation was for trying things out, not a record of real contacts.",
            Font(8.5, WARN, bold=True),
        )
        flow.y += 26
    fact = Font(9.5, INK)
    for text in subject.facts:
        for line in fact.wrap(text, WIDTH):
            page.text(MARGIN, flow.y + 4, line, fact)
            flow.y += 13.5
    flow.y += 4


@dataclass(frozen=True, slots=True)
class Tile:
    """A big number, what it is, and a remark that may start with a call."""

    value: str
    label: str
    note: str
    call: str = ""


def tiles_row(flow: Flow, tiles: Sequence[Tile]) -> None:
    """Big numbers, each with what it is and a remark."""
    gap = 10.0
    wide = (WIDTH - gap * (len(tiles) - 1)) / len(tiles)
    flow.need(62)
    for at, tile in enumerate(tiles):
        x = MARGIN + at * (wide + gap)
        flow.page.rect(Box(x, flow.y, wide, 58), CARD, radius=9)
        flow.page.text(x + 11, flow.y + 15, tile.label, Font(8, QUIET))
        big = Font(21, INK, bold=True)
        while big.width(tile.value) > wide - 22:
            big = Font(big.size - 1, INK, bold=True)
        flow.page.text(x + 11, flow.y + 37, tile.value, big)
        quiet, call = Font(7.5, QUIET), Font(7.5, QUIET, slashed=True)
        flow.page.text(x + 11, flow.y + 50, tile.call, call)
        taken = call.width(tile.call)
        flow.page.text(x + 11 + taken, flow.y + 50, quiet.fit(tile.note, wide - 18 - taken), quiet)
    flow.y += 66


def remark(flow: Flow, text: str) -> None:
    """A quiet line or more under something."""
    font = Font(8, QUIET)
    for line in font.wrap(text, WIDTH):
        flow.need(12)
        flow.y += 11
        flow.page.text(MARGIN, flow.y, line, font)


def footers(pdf: Pdf, subject: Subject, now: datetime) -> None:
    """The foot of every page, once it is known how many there are."""
    quiet = Font(7.5, QUIET)
    for at, page in enumerate(pdf.pages, 1):
        made = f"Made with LabLog, {date_text(now)}, {now:%H:%M} UTC"
        page.text(MARGIN, 764, made, quiet)
        page.text(
            MARGIN + WIDTH, 764, f"Page {at} of {len(pdf.pages)}", Font(7.5, QUIET, align="right")
        )
        if subject.practice:
            mark = Font(7.5, WARN, bold=True, align="center")
            page.text(MARGIN + WIDTH / 2, 764, "PRACTICE", mark)
