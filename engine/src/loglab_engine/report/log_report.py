# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The log as a printed list: every QSO in order, with what doesn't count marked and why.

A value LabLog worked out from the call, like the country, is slanted and gray
and said to be so (Principle XX). All times are UTC (Principle VIII).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from loglab_engine.report.layout import (
    ACCENT,
    CARD,
    INK,
    MARGIN,
    PLAIN,
    QUIET,
    ROW,
    WARN,
    WIDTH,
    Flow,
    cover,
    footers,
    plural,
    remark,
    span_text,
)
from loglab_engine.report.pdf import Box, Font, Pdf
from loglab_engine.report.subject import PRETEND, ReportQso, Subject

if TYPE_CHECKING:
    from loglab_engine.contests.overlay import ExchangePart
    from loglab_engine.contests.stats import Standing

SLANTED: Final = Font(8.5, QUIET, slanted=True)

NOTES: Final[Mapping[Standing, str]] = {
    "counted": "",
    "dupe": "dupe",
    "outside": "outside the hours",
    "not_counted": "doesn't count",
}


@dataclass(frozen=True, slots=True)
class _Column:
    """One column of the QSO list. With ``stretch`` it shares the room left over.

    ``field`` is the ADIF field it shows, where LabLog may have worked that out.
    """

    title: str
    width: float
    show: Callable[[ReportQso], str]
    stretch: bool = False
    font: Font = PLAIN
    field: str = ""


def _named(name: str) -> Callable[[ReportQso], str]:
    return lambda q: q.get(name)


def _received(part: ExchangePart) -> Callable[[ReportQso], str]:
    names = [a.field for a in part.either] or [part.field or ""]
    return lambda q: next((q.get(n) for n in names if q.get(n)), "")


def _mode(q: ReportQso) -> str:
    return q.get("SUBMODE") or q.get("MODE")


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
        columns += [
            _Column(p.label, 50, _received(p), stretch=True, field=p.field or "")
            for p in exchange.received
        ]
    else:
        columns += [
            _Column("Sent", 32, _named("RST_SENT")),
            _Column("Rcvd", 32, _named("RST_RCVD")),
            _Column("Name", 60, _named("NAME"), stretch=True),
            *([_Column("State", 32, _named("STATE"))] if any(q.get("STATE") for q in qsos) else []),
            _Column("Country", 80, _named("COUNTRY"), stretch=True, field="COUNTRY"),
        ]
    if len({q.made_by for q in qsos}) > 1:
        by = Font(8.5, QUIET, slashed=True)
        columns.append(_Column("Operator", 56, lambda q: q.made_by, font=by))
    if any(notes.values()):
        columns.append(_Column("Note", 84, lambda q: notes[id(q)], font=Font(7.5, WARN)))
    spare = WIDTH - sum(c.width for c in columns)
    share = spare / max(sum(c.stretch for c in columns), 1)
    return [replace(c, width=c.width + (share if c.stretch else 0)) for c in columns]


def _note(subject: Subject, qso: ReportQso, standing: Standing) -> str:
    parts = ["pretend"] if qso.get(PRETEND).upper() == "Y" else []
    if NOTES[standing]:
        parts.append(NOTES[standing])
    used = qso.get("STATION_CALLSIGN").upper()
    if subject.station_call is not None and used and used != subject.station_call.upper():
        parts.append(f"as {used}")
    return ", ".join(parts)


def _log(flow: Flow, qsos: Sequence[ReportQso], standings: Sequence[Standing]) -> None:
    if not qsos:
        flow.heading("No QSOs")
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
            font = SLANTED if c.field and q.worked_out(c.field) else c.font
            flow.page.text(x, flow.y - 2.5, font.fit(c.show(q), c.width - 4), font)
            x += c.width


def write_log_report(
    subject: Subject, qsos: Sequence[ReportQso], standings: Sequence[Standing], now: datetime
) -> bytes:
    """The log as a ``.pdf`` file.

    ``qsos`` are oldest first, and ``standings`` say of each whether it counts.
    """
    now = now.astimezone(UTC)
    pdf = Pdf(", ".join(filter(None, (subject.title, subject.call, "log"))), now)
    flow = Flow(pdf, subject)
    cover(flow, "Station log")
    made = [q.qso_start.astimezone(UTC) for q in qsos if q.qso_start is not None]
    count = plural(len(qsos), "QSO")
    text = f"{count}, {span_text(min(made), max(made))}" if made else count
    flow.page.text(MARGIN, flow.y, text, Font(9.5, INK))
    flow.y += 10
    if any(q.worked_out("COUNTRY") for q in qsos):
        remark(flow, "Slanted gray: LabLog worked it out from the call; nobody sent it.")
        flow.y += 8
    _log(flow, qsos, standings)
    footers(pdf, subject, now)
    return pdf.data()


__all__ = ["write_log_report"]
