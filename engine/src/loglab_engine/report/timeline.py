# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The charts with time along the bottom: QSOs per hour, the race, and who was busy when."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from loglab_engine.report.layout import ACCENT, FAINT, INK, MARGIN, QUIET, WIDTH, Flow
from loglab_engine.report.maps import legend, shade
from loglab_engine.report.pdf import Box, Font, Page, Pen, Point
from loglab_engine.report.subject import ReportQso, Subject

HOUR: Final = timedelta(hours=1)
# The chart counts by hour up to three days, then by day, month or year.
MOST_HOURS: Final = 72
MOST_DAYS: Final = 62
MOST_MONTHS: Final = 48


def floor(when: datetime, unit: str) -> datetime:
    """The start of the UTC hour, day, month or year ``when`` is in."""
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
        return floor(when + timedelta(days=32), "month")
    return when.replace(year=when.year + 1)


def _unit(first: datetime, last: datetime) -> str:
    hours = (last - first) / HOUR
    if hours < MOST_HOURS:
        return "hour"
    if hours < MOST_DAYS * 24:
        return "day"
    return "month" if hours < MOST_MONTHS * 30.5 * 24 else "year"


@dataclass(frozen=True, slots=True)
class Timeline:
    """The time a report covers, cut into hours (or days, months or years), quiet ones included."""

    unit: str
    starts: tuple[datetime, ...]

    def place(self, when: datetime) -> datetime:
        """The start of the part ``when`` is in."""
        return floor(when, self.unit)


def timeline(subject: Subject, qsos: Sequence[ReportQso], now: datetime) -> Timeline | None:
    """The time from the start (or the first QSO) to the end, or ``None`` if no QSO has a time."""
    made = [q.qso_start.astimezone(UTC) for q in qsos if q.qso_start is not None]
    if not made:
        return None
    first = min([*made, *([subject.starts_at] if subject.starts_at else [])])
    ended = [min(subject.ends_at, now)] if subject.ends_at and subject.starts_at else []
    last = max([*made, *(e - timedelta(seconds=1) for e in ended)])
    unit = _unit(first, last)
    out: list[datetime] = []
    at, end = floor(first, unit), floor(last, unit)
    while at <= end:
        out.append(at)
        at = _next(at, unit)
    return Timeline(unit, tuple(out))


def tally(line: Timeline, qsos: Iterable[ReportQso]) -> Counter[datetime]:
    """How many of ``qsos`` were made in each part."""
    return Counter(line.place(q.qso_start) for q in qsos if q.qso_start is not None)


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


def _axis(page: Page, plot: Box, line: Timeline) -> None:
    """The times along the bottom of a chart, with the date under the first of each day."""
    unit, base = line.unit, plot.y + plot.h
    step = plot.w / len(line.starts)
    small, day = Font(7, QUIET, align="center"), Font(7, INK, bold=True)
    least = 14 if unit == "hour" else 30
    every = next(n for n in (1, 2, 3, 6, 12, 24, 48, 96) if n * step >= least)
    free = plot.x
    # A new day (or year) is named under its first hour (or month).
    fresh = [
        at
        for at, when in enumerate(line.starts)
        if (unit == "hour" and when.hour == 0) or (unit == "month" and when.month == 1)
    ]
    for at, when in enumerate(line.starts):
        if (when.hour if unit == "hour" else at) % every == 0:
            page.text(plot.x + (at + 0.5) * step, base + 9, _axis_label(when, unit), small)
        if unit not in ("hour", "month") or (at and at not in fresh):
            continue
        text = f"{when:%a %b} {when.day}" if unit == "hour" else str(when.year)
        left, wide = plot.x + at * step, day.width(text) + 6
        crowded = at == 0 and at not in fresh and fresh and fresh[0] * step < wide
        if left >= free and left + wide - 6 <= plot.x + plot.w and not crowded:
            page.text(left, base + 19, text, day)
            free = left + wide


def _grid(page: Page, plot: Box, most: int) -> int:
    """The lines across a chart with their numbers; the number at the top."""
    ticks = _ticks(most)
    for tick in ticks:
        y = plot.y + plot.h - plot.h * tick / ticks[-1]
        page.line([(plot.x, y), (plot.x + plot.w, y)], Pen(FAINT if tick else "#b8bec7", 0.5))
        page.text(plot.x - 5, y + 2.5, f"{tick:,}", Font(7, QUIET, align="right"))
    return ticks[-1]


def bars(flow: Flow, line: Timeline, counts: Mapping[datetime, int]) -> None:
    """QSOs in each hour, the busiest one numbered."""
    flow.need(160)
    flow.heading(f"QSOs per {line.unit}", "UTC" if line.unit == "hour" else "")
    page = flow.page
    plot = Box(MARGIN + 24, flow.y + 8, WIDTH - 24, 100)
    base = plot.y + plot.h
    top = _grid(page, plot, max(counts.values()))
    step = plot.w / len(line.starts)
    wide = min(step - min(2.0, step * 0.25), 24.0)
    best = max(line.starts, key=lambda when: counts.get(when, 0))
    for at, when in enumerate(line.starts):
        n = counts.get(when, 0)
        if not n:
            continue
        middle, tall = plot.x + (at + 0.5) * step, plot.h * n / top
        page.clip(Box(middle - wide / 2, plot.y - 1, wide, plot.h + 1))
        bar = Box(middle - wide / 2, base - tall, wide, tall + 4)
        page.rect(bar, ACCENT, radius=min(2.5, tall))
        page.unclip()
        if when == best:
            bold = Font(7, INK, bold=True, align="center")
            page.text(middle, base - tall - 3, f"{n:,}", bold)
    _axis(page, plot, line)
    flow.y = base + 26


@dataclass(frozen=True, slots=True)
class Row:
    """One row of a strip chart: a band or an operator, and its QSOs in each hour."""

    name: str
    counts: Mapping[datetime, int]
    slashed: bool = False


def strips(flow: Flow, line: Timeline, title: str, rows: Sequence[Row]) -> None:
    """A row for each of ``rows``, darker in the hours it was busier."""
    if not rows:
        return
    tall = 13.0
    flow.need(66 + tall * min(len(rows), 16))
    flow.heading(title, f"QSOs per {line.unit}" + (", UTC" if line.unit == "hour" else ""))
    left = 58.0
    step = (WIDTH - left) / len(line.starts)
    most = max((n for row in rows for n in row.counts.values()), default=0)
    flow.y += 2
    top = flow.y
    for row in rows:
        if flow.need(tall + 34):
            top = flow.y
        page, y = flow.page, flow.y
        page.text(MARGIN, y + 9.5, row.name, Font(8.5, INK, bold=True, slashed=row.slashed))
        for at, when in enumerate(line.starts):
            n = row.counts.get(when, 0)
            color, ink = shade(n, most)
            cell = Box(MARGIN + left + at * step, y + 0.5, step - min(1.0, step * 0.15), tall - 1)
            page.rect(cell, color, radius=1.5)
            number = Font(6, ink, align="center")
            if n and number.width(f"{n}") < step - 3:
                page.text(cell.x + cell.w / 2, y + 9, f"{n}", number)
        flow.y += tall
    plot = Box(MARGIN + left, top, WIDTH - left, flow.y - top)
    _axis(flow.page, plot, line)
    legend(flow.page, Box(plot.x, plot.y, plot.w, plot.h + 10), most, "none")
    flow.y += 27


@dataclass(frozen=True, slots=True)
class Runner:
    """One line of the race: an operator, their QSOs in each hour, and the line's color."""

    name: str
    counts: Mapping[datetime, int]
    color: str


def race(flow: Flow, line: Timeline, runners: Sequence[Runner]) -> None:
    """Each operator's QSOs added up as the hours went by."""
    flow.need(170)
    flow.heading("The race", "QSOs that count, added up")
    page = flow.page
    plot = Box(MARGIN + 24, flow.y + 6, WIDTH - 24 - 62, 118)
    base = plot.y + plot.h
    top = _grid(page, plot, max(sum(r.counts.values()) for r in runners))
    step = plot.w / len(line.starts)
    ends: list[tuple[float, Runner]] = []
    # The leaders are drawn last, on top.
    for runner in reversed(runners):
        total = 0
        points: list[Point] = [(plot.x, base)]
        for at, when in enumerate(line.starts, 1):
            total += runner.counts.get(when, 0)
            points.append((plot.x + at * step, base - plot.h * total / top))
        page.line(points, Pen("#ffffff", 3.2))
        page.line(points, Pen(runner.color, 1.8))
        page.circle(points[-1], 2.6, runner.color)
        ends.append((points[-1][1], runner))
    _axis(page, plot, line)
    # Names that would overlap move apart, from the bottom up.
    floor_y = base + 3
    for y, runner in sorted(ends, key=lambda e: (-e[0], e[1].name)):
        at_y = min(y + 2.5, floor_y)
        name = Font(8, INK, bold=True, slashed=True)
        page.circle((plot.x + plot.w + 9, at_y - 2.8), 2, runner.color)
        page.text(plot.x + plot.w + 14, at_y, runner.name, name)
        floor_y = at_y - 9
    flow.y = base + 26


__all__ = [
    "Row",
    "Runner",
    "Timeline",
    "bars",
    "floor",
    "race",
    "strips",
    "tally",
    "timeline",
]
