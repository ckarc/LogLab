# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The report itself: totals, charts and a map up front, then every QSO.

It only shows what the log holds and what the Engine works out from it, the
same numbers the Operation stats box has (Principles I and II). A place on the
map is one the QSO's own fields give; a QSO with none is counted and said to
be missing from the map, never put somewhere likely (Principle XX). All times
are UTC (Principle VIII).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from loglab_engine.reference import SECTIONS, section_for
from loglab_engine.reference.locator import Place, distance_km
from loglab_engine.reference.zones import FIELDS as ZONE_FIELDS
from loglab_engine.reference.zones import ZONES, zone_for
from loglab_engine.report.maps import (
    PathEnds,
    draw_sections,
    draw_world,
    draw_zones,
    map_kind,
    sections_height,
    world_height,
)
from loglab_engine.report.pdf import Box, Font, Page, Pdf, Pen

if TYPE_CHECKING:
    from loglab_engine.contests.overlay import ExchangePart, Overlay
    from loglab_engine.contests.stats import BandMode, Standing, Stats
    from loglab_engine.reference.zones import ZoneKind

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
KM_PER_MILE: Final = 1.609344
PRETEND: Final = "APP_LOGLAB_PRETEND"

PLAIN: Final = Font(8.5, INK)

HOUR: Final = timedelta(hours=1)
# The chart counts by hour up to three days, then by day, month or year.
MOST_HOURS: Final = 72
MOST_DAYS: Final = 62
MOST_MONTHS: Final = 48

NOTES: Final[Mapping[Standing, str]] = {
    "counted": "",
    "dupe": "dupe",
    "outside": "outside the hours",
    "not_counted": "doesn't count",
}


@dataclass(frozen=True, slots=True)
class ReportQso:
    """One QSO as the report shows it. ``fields`` maps upper-case ADIF names to values."""

    fields: Mapping[str, str]
    qso_start: datetime | None
    operator: str
    station: Place | None = None
    other: Place | None = None

    def get(self, name: str) -> str:
        """A field's value, or nothing."""
        return self.fields.get(name, "").strip()

    @property
    def call(self) -> str:
        """The other station's call."""
        return self.get("CALL").upper()

    @property
    def made_by(self) -> str:
        """The operator who made it: its ``OPERATOR``, else who logged it."""
        return self.get("OPERATOR").upper() or self.operator.strip().upper()


@dataclass(frozen=True, slots=True)
class Goal:
    """One of the contest's objectives."""

    name: str
    multiplier: int
    earned: bool


@dataclass(frozen=True, slots=True)
class Goals:
    """A contest's objectives and the score with them."""

    points: int
    multiplier: int
    score: int
    all: tuple[Goal, ...]


@dataclass(frozen=True, slots=True)
class Subject:
    """What the report is about: an operation, one operator's QSOs, or the whole log.

    ``call`` is the station's call, or the operator's. ``facts`` are short
    lines for under the title, like the exchange sent.
    """

    title: str
    call: str
    facts: tuple[str, ...] = ()
    overlay: Overlay | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    practice: bool = False
    station_call: str | None = None
    goals: Goals | None = None


@dataclass(slots=True)
class _Flow:
    """Pages filled from the top down, each with a line of heading and a footer."""

    pdf: Pdf
    subject: Subject
    page: Page = field(init=False)
    y: float = field(init=False)

    def __post_init__(self) -> None:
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


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def _date(when: datetime) -> str:
    return f"{when:%B} {when.day}, {when.year}"


def _span(first: datetime, last: datetime) -> str:
    """Two UTC times as a person writes them."""
    if first.date() == last.date():
        return f"{_date(first)}, {first:%H:%M} to {last:%H:%M} UTC"
    return f"{_date(first)}, {first:%H:%M} to {_date(last)}, {last:%H:%M} UTC"


# -- The first page's top ------------------------------------------------------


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


def _cover(flow: _Flow) -> None:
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
    page.text(left, MARGIN + 76, "Amateur radio log, kept with LabLog", small)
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
class _Tile:
    """A big number, what it is, and a remark that may start with a call."""

    value: str
    label: str
    note: str
    call: str = ""


def _tiles(flow: _Flow, tiles: Sequence[_Tile]) -> None:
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


def _farthest(qsos: Sequence[ReportQso]) -> tuple[float, ReportQso] | None:
    known = [(distance_km(q.station, q.other), q) for q in qsos if q.station and q.other]
    return max(known, key=lambda pair: pair[0], default=None)


def _headline(subject: Subject, qsos: Sequence[ReportQso], stats: Stats) -> list[_Tile]:
    missed = [
        text
        for n, text in (
            (stats.dupes, _plural(stats.dupes, "dupe")),
            (stats.outside, f"{stats.outside:,} outside the hours"),
            (stats.not_counted, f"{stats.not_counted:,} that don't count"),
        )
        if n
    ]
    calls = len({q.call for q in qsos if q.call})
    about = f"with {_plural(calls, 'station')}"
    tiles = [_Tile(f"{stats.qsos:,}", "QSOs", ", ".join(missed) if missed else about)]
    if subject.goals is not None:
        goals = subject.goals
        note = f"{_plural(goals.points, 'point')} x {goals.multiplier}"
        tiles.append(_Tile(f"{goals.score:,}", "Score, as LabLog counts it", note))
    elif stats.score is not None:
        tiles.append(_Tile(f"{stats.score:,}", "QSO points", "before any multipliers"))
    hours = Counter(_floor(q.qso_start, "hour") for q in qsos if q.qso_start is not None)
    if hours:
        best, most = min(hours.items(), key=lambda kv: (-kv[1], kv[0]))
        tiles.append(_Tile(f"{most:,}", "Best hour", f"{best:%b} {best.day}, {best:%H:%M} UTC"))
    if len(stats.operators) > 1:
        tiles.append(_Tile(str(len(stats.operators)), "Operators", "made QSOs"))
    far = _farthest(qsos)
    if far is not None:
        km, qso = far
        tiles.append(_Tile(f"{km / KM_PER_MILE:,.0f} mi", "Farthest", f", {km:,.0f} km", qso.call))
    return tiles[:5]


# -- When the QSOs were made ---------------------------------------------------


def _floor(when: datetime, unit: str) -> datetime:
    when = when.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    if unit == "hour":
        return when
    when = when.replace(hour=0)
    if unit == "day":
        return when
    return when.replace(day=1) if unit == "month" else when.replace(day=1, month=1)


def _next(when: datetime, unit: str) -> datetime:
    if unit == "hour":
        return when + HOUR
    if unit == "day":
        return when + 24 * HOUR
    if unit == "month":
        return _floor(when + timedelta(days=32), "month")
    return when.replace(year=when.year + 1)


def _unit(first: datetime, last: datetime) -> str:
    hours = (last - first) / HOUR
    if hours < MOST_HOURS:
        return "hour"
    if hours < MOST_DAYS * 24:
        return "day"
    return "month" if hours < MOST_MONTHS * 30.5 * 24 else "year"


def _buckets(
    subject: Subject, made: Sequence[datetime], now: datetime
) -> tuple[str, list[tuple[datetime, int]]]:
    """QSOs in each hour (or day, month or year), quiet ones included."""
    first = min([*made, *([subject.starts_at] if subject.starts_at else [])])
    ended = [min(subject.ends_at, now)] if subject.ends_at and subject.starts_at else []
    last = max([*made, *(e - timedelta(seconds=1) for e in ended)])
    unit = _unit(first, last)
    counts = Counter(_floor(m, unit) for m in made)
    out: list[tuple[datetime, int]] = []
    at, end = _floor(first, unit), _floor(last, unit)
    while at <= end:
        out.append((at, counts.get(at, 0)))
        at = _next(at, unit)
    return unit, out


def _ticks(most: int) -> list[int]:
    """Three or four round numbers from zero to at least ``most``."""
    size = 1
    while True:
        for step in (size, 2 * size, 5 * size):
            if most <= 4 * step:
                top = -(-most // step)
                return [n * step for n in range(top + 1)]
        size *= 10


def _axis_label(when: datetime, unit: str) -> str:
    if unit == "hour":
        return f"{when:%H}"
    if unit == "day":
        return f"{when:%b} {when.day}"
    return f"{when:%b}" if unit == "month" else str(when.year)


def _chart(flow: _Flow, qsos: Sequence[ReportQso], now: datetime) -> None:
    made = [q.qso_start.astimezone(UTC) for q in qsos if q.qso_start is not None]
    if not made:
        return
    unit, bars = _buckets(flow.subject, made, now)
    flow.need(170)
    flow.heading(f"QSOs per {unit}", "UTC" if unit == "hour" else "")
    page, small = flow.page, Font(7, QUIET, align="center")
    ticks = _ticks(max(n for _, n in bars))
    plot = Box(MARGIN + 24, flow.y + 8, WIDTH - 24, 100)
    base = plot.y + plot.h
    for tick in ticks:
        y = base - plot.h * tick / ticks[-1]
        page.line([(plot.x, y), (plot.x + plot.w, y)], Pen(FAINT if tick else "#b8bec7", 0.5))
        page.text(plot.x - 5, y + 2.5, f"{tick:,}", Font(7, QUIET, align="right"))
    step = plot.w / len(bars)
    wide = min(step - min(2.0, step * 0.25), 24.0)
    best = max(range(len(bars)), key=lambda i: bars[i][1])
    every = next(n for n in (1, 2, 3, 6, 12, 24) if n * step >= (14 if unit == "hour" else 30))
    day = Font(7, INK, bold=True)
    for at, (when, n) in enumerate(bars):
        middle = plot.x + (at + 0.5) * step
        if n:
            tall = plot.h * n / ticks[-1]
            page.clip(Box(middle - wide / 2, plot.y - 1, wide, plot.h + 1))
            bar = Box(middle - wide / 2, base - tall, wide, tall + 4)
            page.rect(bar, ACCENT, radius=min(2.5, tall))
            page.unclip()
        if at == best:
            page.text(
                middle,
                base - plot.h * n / ticks[-1] - 3,
                f"{n:,}",
                Font(7, INK, bold=True, align="center"),
            )
        lead = when.hour if unit == "hour" else at
        if lead % every == 0:
            page.text(middle, base + 9, _axis_label(when, unit), small)
        new = (unit == "hour" and when.hour == 0) or (unit == "month" and when.month == 1)
        if (at == 0 and unit in ("hour", "month")) or new:
            text = f"{when:%a %b} {when.day}" if unit == "hour" else str(when.year)
            left = middle - step / 2
            if left + day.width(text) <= plot.x + plot.w and not (
                at == 0 and _crowds(bars, unit, step, day.width(text))
            ):
                page.text(left, base + 19, text, day)
    flow.y = base + 26


def _crowds(bars: Sequence[tuple[datetime, int]], unit: str, step: float, width: float) -> bool:
    """Whether the first date label would run into the next one."""
    for at, (when, _) in enumerate(bars[1:], 1):
        if (when.hour if unit == "hour" else when.month - 1) == 0:
            return at * step < width + 6
    return False


# -- Tables --------------------------------------------------------------------


def _band_key(band: str) -> tuple[int, float, str]:
    """Longest wavelength first, then what is not a wavelength, like ``SAT``."""
    text = band.lower()
    for unit, size in (("mm", 0.001), ("cm", 0.01), ("m", 1.0)):
        if text.endswith(unit):
            try:
                return 0, -float(text.removesuffix(unit)) * size, text
            except ValueError:
                break
    return 1, 0, text


def _modes(rows: Sequence[BandMode]) -> list[tuple[str, str]]:
    """The mode columns with their colors: the contest's three groups, or the most used."""
    totals: Counter[str] = Counter()
    for row in rows:
        totals[row.mode] += row.qsos
    if set(totals) <= set(MODE_COLORS):
        return [(m, c) for m, c in MODE_COLORS.items() if m in totals]
    names = sorted(totals, key=lambda m: (-totals[m], m))
    if len(names) > len(SERIES):
        names = names[: len(SERIES) - 1]
    out = list(zip(names, SERIES, strict=False))
    return out if len(out) == len(totals) else [*out, ("Other", OTHER)]


def _by_band(rows: Sequence[BandMode], named: set[str]) -> dict[str, Counter[str]]:
    """Each band's QSOs in each mode column."""
    table: dict[str, Counter[str]] = {}
    for row in rows:
        cell = row.mode if row.mode in named else "Other"
        table.setdefault(row.band, Counter())[cell] += row.qsos
    return table


def _bands(flow: _Flow, rows: Sequence[BandMode]) -> None:
    if not rows:
        return
    modes = _modes(rows)
    table = _by_band(rows, {m for m, _ in modes})
    bands = sorted(table, key=_band_key)
    flow.need(50 + ROW * min(len(bands), 14))
    flow.heading("Bands and modes", "QSOs that count")
    column = 50.0
    bar_x = MARGIN + 50 + column * (len(modes) + 1) + 18
    room = MARGIN + WIDTH - bar_x
    most = max(sum(cells.values()) for cells in table.values())

    def head() -> None:
        flow.y += 8
        flow.page.text(MARGIN, flow.y, "Band", Font(8, QUIET))
        for at, (mode, color) in enumerate(modes):
            x = MARGIN + 50 + column * (at + 1)
            label = Font(8, QUIET, align="right")
            text = label.fit(mode, column - 12)
            flow.page.circle((x - label.width(text) - 6, flow.y - 2.8), 2.6, color)
            flow.page.text(x, flow.y, text, label)
        total_x = MARGIN + 50 + column * (len(modes) + 1)
        flow.page.text(total_x, flow.y, "Total", Font(8, QUIET, align="right"))
        flow.y += 5
        flow.page.line([(MARGIN, flow.y), (MARGIN + WIDTH, flow.y)], Pen(FAINT, 0.75))

    def line(name: str, cells: Counter[str], *, bold: bool) -> None:
        flow.y += ROW
        page, number = flow.page, Font(9, INK, bold=bold, align="right")
        page.text(MARGIN, flow.y, name, Font(9, INK, bold=True))
        for at, (mode, _) in enumerate(modes):
            n = cells.get(mode, 0)
            shown = number if n else Font(9, OTHER, align="right")
            page.text(MARGIN + 50 + column * (at + 1), flow.y, f"{n:,}" if n else "-", shown)
        x = MARGIN + 50 + column * (len(modes) + 1)
        page.text(x, flow.y, f"{sum(cells.values()):,}", Font(9, INK, bold=True, align="right"))

    head()
    total: Counter[str] = Counter()
    for band in bands:
        if flow.need(ROW + 4):
            head()
        line(band, table[band], bold=False)
        total += table[band]
        x = bar_x
        for mode, color in modes:
            wide = room * table[band][mode] / most
            if wide:
                flow.page.rect(Box(x, flow.y - 7, max(wide - 1, 0.6), 7.5), color, radius=1.5)
            x += wide
    if len(bands) > 1:
        flow.need(ROW + 8)
        flow.y += 4
        flow.page.line([(MARGIN, flow.y), (MARGIN + WIDTH, flow.y)], Pen(FAINT, 0.75))
        line("All", total, bold=True)
    flow.y += 8


def _operators(flow: _Flow, stats: Stats) -> None:
    if len(stats.operators) < 2:  # noqa: PLR2004 - one operator is already named
        return
    most = max(o.qsos for o in stats.operators)
    flow.need(40 + ROW * min(len(stats.operators), 6))
    flow.heading("Operators", "every QSO each one made")
    for o in stats.operators:
        flow.need(ROW + 4)
        flow.y += ROW
        page = flow.page
        page.text(MARGIN, flow.y, o.operator, Font(9, INK, bold=True, slashed=True))
        page.text(MARGIN + 130, flow.y, f"{o.qsos:,}", Font(9, INK, align="right"))
        wide = (WIDTH - 148) * o.qsos / most
        page.rect(Box(MARGIN + 148, flow.y - 7, max(wide, 1), 7.5), ACCENT, radius=1.5)
    flow.y += 8


def _goals(flow: _Flow, goals: Goals) -> None:
    earned = [g for g in goals.all if g.earned]
    if not earned:
        return
    flow.need(40 + ROW * min(len(earned), 8))
    flow.heading("Objectives met", f"{len(earned)} of {len(goals.all)}")
    font = Font(9, INK)
    for goal in earned:
        flow.need(ROW + 4)
        flow.y += ROW
        flow.page.text(MARGIN, flow.y, font.fit(goal.name, WIDTH - 70), font)
        amount = Font(9, INK, bold=True, align="right")
        flow.page.text(MARGIN + WIDTH, flow.y, f"x{goal.multiplier}", amount)
    flow.y += 8


# -- Where the stations were ---------------------------------------------------


def _remark(flow: _Flow, text: str) -> None:
    font = Font(8, QUIET)
    for line in font.wrap(text, WIDTH):
        flow.need(12)
        flow.y += 11
        flow.page.text(MARGIN, flow.y, line, font)


def _sections(flow: _Flow, qsos: Sequence[ReportQso]) -> None:
    worked: Counter[str] = Counter()
    for q in qsos:
        section = section_for(q.get("ARRL_SECT"))
        if section is not None:
            worked[section.code] += 1
    if not worked:
        return
    tall = sections_height(WIDTH)
    flow.need(tall + 70)
    flow.heading("Sections worked", f"{len(worked)} of {len(SECTIONS)}")
    draw_sections(flow.page, Box(MARGIN, flow.y, WIDTH, tall), worked)
    flow.y += tall + 18
    left = [s.code for s in SECTIONS if s.code not in worked]
    if left:
        _remark(flow, f"Not worked: {', '.join(left)}.")
    flow.y += 6


def _zones(flow: _Flow, qsos: Sequence[ReportQso], kind: ZoneKind) -> None:
    worked: Counter[int] = Counter()
    for q in qsos:
        zone = zone_for(kind, q.get(ZONE_FIELDS[kind]))
        if zone is not None:
            worked[zone] += 1
    if not worked:
        return
    tall = world_height(WIDTH, kind)
    flow.need(tall + 60)
    flow.heading(f"{kind.upper()} zones worked", f"{len(worked)} of {ZONES[kind]}")
    draw_zones(flow.page, Box(MARGIN, flow.y, WIDTH, tall), kind, worked)
    flow.y += tall + 18
    left = [str(z) for z in range(1, ZONES[kind] + 1) if z not in worked]
    if left:
        _remark(flow, f"Not worked: {', '.join(left)}.")
    flow.y += 6


def _world(flow: _Flow, qsos: Sequence[ReportQso]) -> None:
    ends = [PathEnds(q.other, q.station) for q in qsos if q.other is not None]
    if not ends:
        return
    tall = world_height(WIDTH, "world")
    flow.need(tall + 38)
    flow.heading("Where the stations were", _plural(len(ends), "QSO"))
    draw_world(flow.page, Box(MARGIN, flow.y, WIDTH, tall), ends)
    flow.y += tall
    note = "Placed by the grid square or coordinates in each QSO, heard on the air or looked up."
    if len(ends) < len(qsos):
        note += f" {_plural(len(qsos) - len(ends), 'QSO has', 'QSOs have')} neither."
    _remark(flow, note)
    flow.y += 6


# -- The QSOs ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Column:
    """One column of the QSO list. With ``stretch`` it shares the room left over."""

    title: str
    width: float
    show: Callable[[ReportQso], str]
    stretch: bool = False
    font: Font = PLAIN


def _named(name: str) -> Callable[[ReportQso], str]:
    return lambda q: q.get(name)


def _received(part: ExchangePart) -> Callable[[ReportQso], str]:
    names = [a.field for a in part.either] or [part.field or ""]
    return lambda q: next((q.get(n) for n in names if q.get(n)), "")


def _mode(q: ReportQso) -> str:
    return q.get("SUBMODE") or q.get("MODE")


def _where(q: ReportQso) -> str:
    return ", ".join(filter(None, (q.get("STATE"), q.get("COUNTRY"))))


def _columns(
    subject: Subject, qsos: Sequence[ReportQso], notes: Mapping[int, str]
) -> list[_Column]:
    call = Font(8.5, INK, bold=True, slashed=True)
    columns = [
        _Column("UTC", 36, lambda q: f"{q.qso_start:%H:%M}" if q.qso_start else ""),
        _Column("Call", 78, lambda q: q.call, font=call),
        _Column("Band", 38, _named("BAND")),
        _Column("MHz", 52, _named("FREQ")),
        _Column("Mode", 46, _mode),
    ]
    exchange = subject.overlay.exchange if subject.overlay is not None else None
    if exchange is not None and exchange.received:
        if any(q.get("STX") for q in qsos):
            columns.append(_Column("Sent no.", 44, _named("STX")))
        columns += [_Column(p.label, 50, _received(p), stretch=True) for p in exchange.received]
    else:
        columns += [
            _Column("Sent", 32, _named("RST_SENT")),
            _Column("Rcvd", 32, _named("RST_RCVD")),
            _Column("Name", 60, _named("NAME"), stretch=True),
            _Column("Where", 80, _where, stretch=True),
        ]
    if len({q.made_by for q in qsos}) > 1:
        by = Font(8.5, QUIET, slashed=True)
        columns.append(_Column("Operator", 56, lambda q: q.made_by, font=by))
    if any(notes.values()):
        columns.append(_Column("Note", 84, lambda q: notes[id(q)], font=Font(7.5, WARN)))
    spare = WIDTH - sum(c.width for c in columns)
    share = spare / max(sum(c.stretch for c in columns), 1)
    return [
        _Column(c.title, c.width + (share if c.stretch else 0), c.show, font=c.font)
        for c in columns
    ]


def _note(subject: Subject, qso: ReportQso, standing: Standing) -> str:
    parts = ["pretend"] if qso.get(PRETEND).upper() == "Y" else []
    if NOTES[standing]:
        parts.append(NOTES[standing])
    used = qso.get("STATION_CALLSIGN").upper()
    if subject.station_call is not None and used and used != subject.station_call.upper():
        parts.append(f"as {used}")
    return ", ".join(parts)


def _log(flow: _Flow, qsos: Sequence[ReportQso], standings: Sequence[Standing]) -> None:
    if not qsos:
        return
    notes = {id(q): _note(flow.subject, q, s) for q, s in zip(qsos, standings, strict=True)}
    columns = _columns(flow.subject, qsos, notes)

    def head() -> None:
        flow.page.rect(Box(MARGIN, flow.y, WIDTH, 15), CARD, radius=4)
        x = MARGIN + 5
        for c in columns:
            label = Font(7.5, QUIET, bold=True)
            flow.page.text(x, flow.y + 10.5, label.fit(c.title, c.width - 4), label)
            x += c.width
        flow.y += 17

    flow.turn()
    flow.heading("The log", _plural(len(qsos), "QSO"))
    head()
    day: object = ()
    for at, q in enumerate(qsos):
        when = q.qso_start.astimezone(UTC).date() if q.qso_start is not None else None
        if when != day:
            if flow.need(2 * ROW + 10):
                head()
            day = when
            flow.y += 15
            text = f"{when:%A}, {when:%B} {when.day}, {when.year}" if when else "No time logged"
            flow.page.text(MARGIN + 5, flow.y, text, Font(9, ACCENT, bold=True))
            flow.y += 3
        elif flow.need(ROW):
            head()
        if at % 2:
            flow.page.rect(Box(MARGIN, flow.y + 1, WIDTH, ROW), "#f8f9fb")
        flow.y += ROW
        x = MARGIN + 5
        for c in columns:
            flow.page.text(x, flow.y - 2.5, c.font.fit(c.show(q), c.width - 4), c.font)
            x += c.width


def _footers(pdf: Pdf, subject: Subject, now: datetime) -> None:
    quiet = Font(7.5, QUIET)
    for at, page in enumerate(pdf.pages, 1):
        made = f"Made with LabLog, {_date(now)}, {now:%H:%M} UTC"
        page.text(MARGIN, 764, made, quiet)
        page.text(
            MARGIN + WIDTH, 764, f"Page {at} of {len(pdf.pages)}", Font(7.5, QUIET, align="right")
        )
        if subject.practice:
            mark = Font(7.5, WARN, bold=True, align="center")
            page.text(MARGIN + WIDTH / 2, 764, "PRACTICE", mark)


def write_report(subject: Subject, qsos: Sequence[ReportQso], stats: Stats, now: datetime) -> bytes:
    """The report as a ``.pdf`` file.

    ``qsos`` are oldest first, and ``stats`` are worked out from the same
    QSOs in the same order.
    """
    now = now.astimezone(UTC)
    pdf = Pdf(", ".join(filter(None, (subject.title, subject.call))), now)
    flow = _Flow(pdf, subject)
    _cover(flow)
    made = [q.qso_start.astimezone(UTC) for q in qsos if q.qso_start is not None]
    if made:
        text = f"First QSO to last: {_span(min(made), max(made))}"
        flow.page.text(MARGIN, flow.y, text, Font(9.5, INK))
        flow.y += 12
    _tiles(flow, _headline(subject, qsos, stats))
    _chart(flow, qsos, now)
    _bands(flow, stats.by_band_mode)
    _operators(flow, stats)
    if subject.goals is not None:
        _goals(flow, subject.goals)
    counted = [q for q, s in zip(qsos, stats.standings, strict=True) if s == "counted"]
    kind = map_kind(subject.overlay)
    if kind == "sections":
        _sections(flow, counted)
    elif kind == "world":
        _world(flow, qsos)
    else:
        _zones(flow, counted, kind)
    _log(flow, qsos, stats.standings)
    _footers(pdf, subject, now)
    return pdf.data()


__all__ = ["Goal", "Goals", "ReportQso", "Subject", "write_report"]
