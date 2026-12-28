# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The stats report: three pages on how it went, the operators' own competition among them.

The first page is the whole station, the second the operators against each
other, the third the objectives and the map. With one operator there is nobody
to beat, so their own bests go with the map instead.

It only shows what the log holds and what the Engine works out from it, the
same numbers the Operation stats box has (Principles I and II). A place on the
map is one the QSO's own fields give; a QSO with none is counted and said to
be missing from the map, never put somewhere likely (Principle XX). All times
are UTC (Principle VIII).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from loglab_engine.reference import SECTIONS
from loglab_engine.reference.country import title
from loglab_engine.reference.zones import ZONES
from loglab_engine.report.layout import (
    ACCENT,
    CARD,
    FAINT,
    INK,
    MARGIN,
    MODE_COLORS,
    OTHER,
    QUIET,
    ROW,
    SERIES,
    WIDTH,
    Flow,
    Tile,
    cover,
    footers,
    moment,
    plural,
    remark,
    span_text,
    tiles_row,
)
from loglab_engine.report.maps import (
    MapKind,
    PathEnds,
    draw_sections,
    draw_world,
    draw_zones,
    map_kind,
    sections_height,
    world_height,
)
from loglab_engine.report.pdf import Box, Font, Pdf, Pen
from loglab_engine.report.rivals import (
    KM_PER_MILE,
    PLACES,
    Award,
    Rival,
    awards,
    place_of,
    rivals,
)
from loglab_engine.report.timeline import (
    Row,
    Runner,
    Timeline,
    bars,
    floor,
    race,
    strips,
    tally,
    timeline,
)

if TYPE_CHECKING:
    from loglab_engine.contests.stats import BandMode, Stats
    from loglab_engine.reference.zones import ZoneKind
    from loglab_engine.report.subject import Goals, ReportQso, Subject

# The race's three leaders; none is a mode's color, and each line has its name at its end.
LEADERS: Final = ("#6a4ce2", "#ee7fac", "#008a17")
MOST_COUNTRIES: Final = 36
COLUMNS: Final = 3


def _headline(subject: Subject, qsos: Sequence[ReportQso], stats: Stats) -> list[Tile]:
    missed = [
        text
        for n, text in (
            (stats.dupes, plural(stats.dupes, "dupe")),
            (stats.outside, f"{stats.outside:,} outside the hours"),
            (stats.not_counted, f"{stats.not_counted:,} that don't count"),
        )
        if n
    ]
    calls = len({q.call for q in qsos if q.call})
    about = f"with {plural(calls, 'station')}"
    tiles = [Tile(f"{stats.qsos:,}", "QSOs", ", ".join(missed) if missed else about)]
    if subject.goals is not None:
        goals = subject.goals
        note = f"{plural(goals.points, 'point')} x {goals.multiplier}"
        tiles.append(Tile(f"{goals.score:,}", "Score, as LabLog counts it", note))
    elif stats.score is not None:
        tiles.append(Tile(f"{stats.score:,}", "QSO points", "before any multipliers"))
    hours = Counter(floor(q.qso_start, "hour") for q in qsos if q.qso_start is not None)
    if hours:
        best, most = min(hours.items(), key=lambda kv: (-kv[1], kv[0]))
        tiles.append(Tile(f"{most:,}", "Best hour", moment(best)))
    if len(stats.operators) > 1:
        tiles.append(Tile(str(len(stats.operators)), "Operators", "shared the work"))
    known = [(q.distance, q) for q in qsos if q.distance is not None]
    if known:
        km, qso = max(known, key=lambda pair: pair[0])
        tiles.append(Tile(f"{km / KM_PER_MILE:,.0f} mi", "Farthest", f", {km:,.0f} km", qso.call))
    return tiles[:5]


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


def _bands(flow: Flow, rows: Sequence[BandMode]) -> None:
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


def _goals(flow: Flow, goals: Goals) -> None:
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


def _sections(flow: Flow, qsos: Sequence[ReportQso]) -> None:
    worked: Counter[str] = Counter()
    for q in qsos:
        code = place_of("sections", q)
        if code is not None:
            worked[code] += 1
    if not worked:
        return
    tall = sections_height(WIDTH)
    flow.need(tall + 70)
    flow.heading("Sections worked", f"{len(worked)} of {len(SECTIONS)}")
    draw_sections(flow.page, Box(MARGIN, flow.y, WIDTH, tall), worked)
    flow.y += tall + 18
    left = [s.code for s in SECTIONS if s.code not in worked]
    if left:
        remark(flow, f"Not worked: {', '.join(left)}.")
    flow.y += 6


def _zones(flow: Flow, qsos: Sequence[ReportQso], kind: ZoneKind) -> None:
    worked: Counter[int] = Counter()
    for q in qsos:
        zone = place_of(kind, q)
        if zone is not None:
            worked[int(zone)] += 1
    if not worked:
        return
    tall = world_height(WIDTH, kind)
    flow.need(tall + 60)
    flow.heading(f"{kind.upper()} zones worked", f"{len(worked)} of {ZONES[kind]}")
    draw_zones(flow.page, Box(MARGIN, flow.y, WIDTH, tall), kind, worked)
    flow.y += tall + 18
    left = [str(z) for z in range(1, ZONES[kind] + 1) if z not in worked]
    if left:
        remark(flow, f"Not worked: {', '.join(left)}.")
    flow.y += 6


def _world(flow: Flow, qsos: Sequence[ReportQso]) -> None:
    ends = [PathEnds(q.other, q.station) for q in qsos if q.other is not None]
    if not ends:
        return
    tall = world_height(WIDTH, "world")
    flow.need(tall + 38)
    flow.heading("Where the stations were", plural(len(ends), "QSO"))
    draw_world(flow.page, Box(MARGIN, flow.y, WIDTH, tall), ends)
    flow.y += tall
    note = "Placed by the grid square or coordinates in each QSO, heard on the air or looked up."
    if len(ends) < len(qsos):
        note += f" {plural(len(qsos) - len(ends), 'QSO has', 'QSOs have')} neither."
    remark(flow, note)
    flow.y += 6


def _countries(flow: Flow, qsos: Sequence[ReportQso]) -> None:
    """The countries worked, the most QSOs first."""
    worked = Counter(q.get("COUNTRY").upper() for q in qsos if q.get("COUNTRY"))
    if not worked:
        return
    shown = sorted(worked.items(), key=lambda kv: (-kv[1], kv[0]))[:MOST_COUNTRIES]
    deep = -(-len(shown) // COLUMNS)
    flow.need(60 + ROW * deep)
    flow.heading("Countries worked", plural(len(worked), "country", "countries"))
    gap = 18.0
    wide = (WIDTH - gap * (COLUMNS - 1)) / COLUMNS
    for at, (name, n) in enumerate(shown):
        x, y = MARGIN + (at // deep) * (wide + gap), flow.y + ROW * (at % deep + 1)
        flow.page.text(x, y, Font(8.5, INK).fit(title(name), wide - 40), Font(8.5, INK))
        flow.page.text(x + wide, y, f"{n:,}", Font(8.5, INK, bold=True, align="right"))
        flow.page.line([(x, y + 3.5), (x + wide, y + 3.5)], Pen(FAINT, 0.4))
    flow.y += ROW * deep + 6
    notes = []
    if len(worked) > len(shown):
        notes.append(f"And {plural(len(worked) - len(shown), 'more', 'more')}.")
    guessed = sum(q.worked_out("COUNTRY") for q in qsos)
    if guessed:
        notes.append(f"LabLog worked out the country from the call for {plural(guessed, 'QSO')}.")
    if notes:
        remark(flow, " ".join(notes))
    flow.y += 6


# -- The operators -------------------------------------------------------------


def _board(flow: Flow, field_of: Sequence[Rival], kind: MapKind) -> None:
    """The leaderboard: a row for each operator, the most QSOs first."""
    flow.heading("Leaderboard", "QSOs that count")
    scored = any(r.points for r in field_of)
    columns = [
        ("QSOs", [f"{r.qsos:,}" for r in field_of]),
        *([("Points", [f"{r.points:,}" for r in field_of])] if scored else []),
        ("Hours", [str(len(r.hours)) for r in field_of]),
        ("Per hour", [f"{r.rate:.1f}" for r in field_of]),
        ("Best hour", [str(r.best_hour[0]) if r.best_hour else "-" for r in field_of]),
        (PLACES[kind][1].split()[-1].capitalize(), [str(len(r.places)) for r in field_of]),
        ("New", [str(r.new) for r in field_of]),
        ("Bands", [str(len(r.bands)) for r in field_of]),
    ]
    step, first = 43.0, MARGIN + 116
    bar_x = first + step * (len(columns) - 1) + 14
    room = MARGIN + WIDTH - bar_x
    groups = [m for m in MODE_COLORS if any(r.modes[m] for r in field_of)]

    def head() -> None:
        flow.y += 8
        quiet = Font(7.5, QUIET)
        flow.page.text(MARGIN + 16, flow.y, "Operator", quiet)
        for at, (name, _) in enumerate(columns):
            flow.page.text(first + at * step, flow.y, name, Font(7.5, QUIET, align="right"))
        x = bar_x
        for mode in groups:
            flow.page.circle((x + 2.6, flow.y - 2.6), 2.4, MODE_COLORS[mode])
            flow.page.text(x + 7, flow.y, mode, quiet)
            x += quiet.width(mode) + 13
        flow.y += 5
        flow.page.line([(MARGIN, flow.y), (MARGIN + WIDTH, flow.y)], Pen(FAINT, 0.75))
        flow.y += 2

    head()
    for at, r in enumerate(field_of):
        if flow.need(18):
            head()
        flow.y += 14
        page, y = flow.page, flow.y
        # Operators with the same number of QSOs share a place.
        rank = 1 + sum(other.qsos > r.qsos for other in field_of)
        page.text(MARGIN, y, str(rank), Font(9, QUIET))
        page.text(MARGIN + 16, y, r.operator, Font(9.5, INK, bold=True, slashed=True))
        for column, (_, values) in enumerate(columns):
            page.text(
                first + column * step, y, values[at], Font(9, INK, bold=not column, align="right")
            )
        x = bar_x
        for mode in groups:
            wide = room * r.modes[mode] / r.qsos
            if wide:
                bar = Box(x, y - 7, max(wide - 1, 0.6), 7.5)
                page.rect(bar, MODE_COLORS[mode], radius=1.5)
            x += wide
    flow.y += 2
    new = PLACES[kind][1]
    remark(
        flow,
        "Hours: clock hours with at least one QSO. Per hour: QSOs in each of those."
        f" New: {new} nobody on the team had worked yet.",
    )
    flow.y += 8


def _cards(flow: Flow, won: Sequence[Award], *, alone: bool) -> None:
    """What each award went for; the winner's call in bold, or with one operator the value."""
    gap, tall = 8.0, 41.0 if alone else 51.0
    wide = (WIDTH - gap * (COLUMNS - 1)) / COLUMNS
    flow.need(23 + tall + gap)
    flow.heading("Personal bests" if alone else "Top of the pile", "QSOs that count")
    for at, award in enumerate(won):
        column = at % COLUMNS
        if column == 0:
            if at:
                flow.y += tall + gap
            flow.need(tall)
        x = MARGIN + column * (wide + gap)
        flow.page.rect(Box(x, flow.y, wide, tall), CARD, radius=7)
        flow.page.rect(Box(x + 8, flow.y + 9, 2.5, tall - 18), ACCENT, radius=1.2)
        flow.page.text(x + 17, flow.y + 12, award.title, Font(7.5, QUIET))
        big = Font(11.5, INK, bold=True, slashed=not alone)
        lead = award.value if alone else award.names
        flow.page.text(x + 17, flow.y + 25, big.fit(lead, wide - 24), big)
        parts = [award.detail] if alone else [award.value, award.detail]
        small = Font(7.5, QUIET)
        text = small.fit(", ".join(filter(None, parts)), wide - 24)
        flow.page.text(x + 17, flow.y + 35, text, small)
        runner_up = Font(7.5, QUIET, slashed=True).fit(award.runner_up, wide - 24)
        flow.page.text(x + 17, flow.y + 45, runner_up, small)
    flow.y += tall + 6


def _competition(
    flow: Flow,
    line: Timeline | None,
    field_of: Sequence[Rival],
    counted: Sequence[ReportQso],
) -> None:
    """The operators' page."""
    kind = map_kind(flow.subject.overlay)
    flow.turn()
    _board(flow, field_of, kind)
    if line is not None:
        by = {
            r.operator: tally(line, (q for q in counted if q.made_by == r.operator))
            for r in field_of
        }
        colors = [*LEADERS, *[OTHER] * len(field_of)]
        race(
            flow,
            line,
            [Runner(r.operator, by[r.operator], colors[at]) for at, r in enumerate(field_of)][:12],
        )
        strips(
            flow,
            line,
            "Who was on when",
            [Row(r.operator, by[r.operator], slashed=True) for r in field_of],
        )
    _cards(flow, awards(field_of, kind), alone=False)


# -- The report ----------------------------------------------------------------


def _overview(
    flow: Flow,
    line: Timeline | None,
    qsos: Sequence[ReportQso],
    stats: Stats,
) -> None:
    """The whole station's page."""
    cover(flow, "Operation report" if flow.subject.station_call else "Station report")
    made = [q.qso_start.astimezone(UTC) for q in qsos if q.qso_start is not None]
    if made:
        text = f"First QSO to last: {span_text(min(made), max(made))}"
        flow.page.text(MARGIN, flow.y, text, Font(9.5, INK))
        flow.y += 12
    tiles_row(flow, _headline(flow.subject, qsos, stats))
    if line is not None:
        bars(flow, line, tally(line, qsos))
    _bands(flow, stats.by_band_mode)
    if line is not None:
        by: dict[str, list[ReportQso]] = {}
        for q, standing in zip(qsos, stats.standings, strict=True):
            if standing == "counted" and q.get("BAND"):
                by.setdefault(q.get("BAND").lower(), []).append(q)
        rows = [Row(band, tally(line, by[band])) for band in sorted(by, key=_band_key)]
        strips(flow, line, "When each band was busy", rows)


def write_stats_report(
    subject: Subject, qsos: Sequence[ReportQso], stats: Stats, now: datetime
) -> bytes:
    """The stats as a ``.pdf`` file.

    ``qsos`` are oldest first, and ``stats`` are worked out from the same
    QSOs in the same order.
    """
    now = now.astimezone(UTC)
    pdf = Pdf(", ".join(filter(None, (subject.title, subject.call, "stats"))), now)
    flow = Flow(pdf, subject)
    counted = [q for q, s in zip(qsos, stats.standings, strict=True) if s == "counted"]
    line = timeline(subject, qsos, now)
    kind = map_kind(subject.overlay)
    field_of = rivals(subject.overlay, counted, {o.operator: o.points for o in stats.operators})
    _overview(flow, line, qsos, stats)
    if len(field_of) > 1:
        _competition(flow, line, field_of, counted)
        flow.turn()
    elif field_of:
        flow.turn()
        _cards(flow, awards(field_of, kind), alone=True)
    if subject.goals is not None:
        _goals(flow, subject.goals)
    if kind == "sections":
        _sections(flow, counted)
    elif kind == "world":
        _world(flow, qsos)
    else:
        _zones(flow, counted, kind)
    if kind != "sections":
        _countries(flow, counted)
    footers(pdf, subject, now)
    return pdf.data()


__all__ = ["write_stats_report"]
