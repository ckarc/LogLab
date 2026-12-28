# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""A contest log as a Cabrillo file, the form contest sponsors take entries in (Principle IV).

Written from the World Wide Radio Operators Foundation's Cabrillo version 3
specification: https://wwrof.org/cabrillo/cabrillo-v3-header/ and
https://wwrof.org/cabrillo/cabrillo-qso-data/. What the exchange columns are,
and which categories a contest has, is the overlay's data (Principle III).

The file never says more than the log does. A QSO whose exchange is
incomplete, or that doesn't count (made outside the operation's hours, or on
a band or mode the contest doesn't take), is written as an ``X-QSO`` line: a
sponsor leaves it out of the entry, but still sees that the contact was made,
so the other station isn't penalized. Nothing is guessed to fill a gap
(Principle XX), and each such QSO is named, so it can be put right in the log
and the file made again. Dupes stay in as ordinary QSOs, as sponsors ask.
"""

from __future__ import annotations

import re
import textwrap
import unicodedata
from dataclasses import dataclass
from datetime import UTC
from typing import TYPE_CHECKING, Final

from loglab_engine import __version__
from loglab_engine.contests.dupes import classify, exchange_problems
from loglab_engine.contests.limits import outside
from loglab_engine.contests.overlay import Cabrillo, CabrilloColumn
from loglab_engine.contests.stamp import Station, stamp_fields
from loglab_engine.reference.sections import section_for
from loglab_engine.rig import BANDS, band_for

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterable, Mapping, Sequence
    from datetime import datetime

    from loglab_engine.contests.overlay import Overlay

VERSION: Final = "3.0"
MAX_LINE: Final = 75
CALL_WIDTH: Final = 13
MISSING: Final = "?"
PRETEND: Final = "APP_LOGLAB_PRETEND"
# LOCATION for a station outside the US and Canada; Winter Field Day adds Mexico.
ELSEWHERE: Final = ("DX", "MX")
GENERIC_NOTE: Final = (
    "This overlay doesn't say how its Cabrillo file is written, so the exchange is in the order"
    " the overlay lists it. Check it against the contest's own rules before you send it."
)

_CALL: Final = re.compile(r"[A-Z0-9/]+")
# Letters that don't come apart into a plain letter and an accent.
_SPELLED: Final = {"Ø": "O", "ø": "o", "ß": "ss", "Æ": "AE", "æ": "ae"}
_KHZ: Final = 1000
_HF: Final = 30_000_000
# Above 30 MHz a QSO line names the band, not the frequency.
_BAND_CODES: Final = {
    "6m": "50",
    "4m": "70",
    "2m": "144",
    "1.25m": "222",
    "70cm": "432",
    "33cm": "902",
    "23cm": "1.2G",
    "13cm": "2.3G",
    "9cm": "3.4G",
    "6cm": "5.7G",
    "3cm": "10G",
    "1.25cm": "24G",
    "6mm": "47G",
    "4mm": "75G",
    "2.5mm": "122G",
    "2mm": "134G",
    "1mm": "241G",
    "submm": "LIGHT",
}


class CabrilloError(ValueError):
    """The file can't be written from what the entrant gave."""


@dataclass(frozen=True, slots=True)
class LoggedQso:
    """What the file needs to know about a QSO in the log."""

    qso_id: uuid.UUID
    fields: Mapping[str, str]
    qso_start: datetime | None
    operator: str


@dataclass(frozen=True, slots=True)
class Entered:
    """The operation a file is written for: its hours, limits and sent exchange."""

    sent: Mapping[str, str]
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    bands: tuple[str, ...] | None = None
    modes: tuple[str, ...] | None = None
    practice: bool = False


@dataclass(frozen=True, slots=True)
class Entry:
    """What the entrant says about the entry: the header the log can't fill in.

    ``fill_reports`` puts the customary 59 or 599 where a QSO has no *sent*
    signal report: the entrant's own word for what they sent. A missing
    received report is never filled in.
    """

    call: str
    location: str | None = None
    categories: Mapping[str, str] | None = None
    claimed_score: int | None = None
    club: str = ""
    name: str = ""
    email: str = ""
    address: tuple[str, ...] = ()
    comments: str = ""
    fill_reports: bool = False


@dataclass(frozen=True, slots=True)
class QsoProblem:
    """A QSO to look at before sending the file; ``left_out`` when it is an ``X-QSO`` line.

    ``fields`` are the ADIF fields it lacks, any one of which may be the one to fill in.
    """

    qso_id: uuid.UUID
    call: str
    qso_start: datetime | None
    message: str
    left_out: bool
    fields: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CabrilloFile:
    """A finished file, how many QSOs it enters, and what the entrant should know."""

    text: str
    qsos: int
    left_out: int
    problems: tuple[QsoProblem, ...]
    notes: tuple[str, ...]


def layout_of(overlay: Overlay) -> Cabrillo | None:
    """How ``overlay``'s file is written: as it says, or else worked out from its exchange.

    ``None`` for an overlay that is not a contest.
    """
    if overlay.contest_id is None or overlay.exchange is None:
        return None
    if overlay.cabrillo is not None:
        return overlay.cabrillo
    exchange = overlay.exchange
    received = [
        CabrilloColumn(
            fields=tuple(a.field for a in p.either) if p.either else (p.field or "SRX_STRING",),
            label=p.label,
        )
        for p in exchange.received
    ]
    sent: list[CabrilloColumn] = []
    if any("RST_RCVD" in c.fields for c in received):
        sent.append(CabrilloColumn(fields=("RST_SENT",), label="Report sent", width=3))
    if "STX_STRING" in exchange.sent_fields:
        if exchange.serial is not None and "{serial}" not in exchange.sent_fields["STX_STRING"]:
            sent.append(CabrilloColumn(fields=("STX",), label="Serial number sent"))
        sent.append(CabrilloColumn(fields=("STX_STRING",), label="Exchange sent"))
    else:
        if exchange.serial is not None:
            sent.append(CabrilloColumn(fields=("STX",), label="Serial number sent"))
        sent += [CabrilloColumn(fields=(f,), label=f"{f} sent") for f in exchange.sent_fields]
    if not sent or not received:
        return None
    location = next((p.key for p in exchange.sent if p.sections), None)
    return Cabrillo(
        sent=tuple(sent[:8]), received=tuple(received), location=location, notes=(GENERIC_NOTE,)
    )


def plain(text: str) -> str:
    """``text`` on one line in the plain letters a Cabrillo file can hold."""
    swapped = "".join(_SPELLED.get(c, c) for c in text)
    ascii_only = unicodedata.normalize("NFKD", swapped).encode("ascii", "ignore").decode("ascii")
    return " ".join("".join(c if c.isprintable() else " " for c in ascii_only).split())


def frequency(fields: Mapping[str, str]) -> str | None:
    """A QSO line's frequency: kHz below 30 MHz, a band code above, ``None`` if unknown.

    A QSO with a band and no frequency is given the bottom of its band, as the
    specification says (14000 for 20 m), and so is one whose frequency is not
    in its band.
    """
    band = _get(fields, "BAND").lower()
    try:
        hertz = round(float(_get(fields, "FREQ")) * 1_000_000)
    except (ValueError, OverflowError):
        hertz = 0
    found = band_for(hertz)
    if found is not None and (not band or band == found):
        return str(hertz // _KHZ) if hertz < _HF else _BAND_CODES.get(found)
    if band in _BAND_CODES:
        return _BAND_CODES[band]
    low = next((low for name, low, _ in BANDS if name == band), None)
    return str(low // _KHZ) if low is not None and low < _HF else None


def mode_code(mode: str) -> str:
    """A QSO line's mode: ``CW``, ``PH``, ``FM``, ``RY`` (RTTY) or ``DG`` (other digital)."""
    mode = mode.strip().upper()
    if mode in {"CW", "FM"}:
        return mode
    if mode in {"SSB", "AM", "DIGITALVOICE", "USB", "LSB"}:
        return "PH"
    return "RY" if mode == "RTTY" else "DG"


def _get(fields: Mapping[str, str], name: str) -> str:
    return (fields.get(name) or "").strip().upper()


def _values(
    columns: Sequence[CabrilloColumn], fields: Mapping[str, str]
) -> tuple[list[str], list[CabrilloColumn]]:
    """Each column's text, and the columns with no value."""
    out: list[str] = []
    missing: list[CabrilloColumn] = []
    for column in columns:
        value = next((v for v in (plain(_get(fields, f)) for f in column.fields) if v), "")
        if not value:
            missing.append(column)
            value = MISSING
        elif value.isdigit():
            value = value.zfill(column.pad)
        out.append(value.rjust(column.width) if value.isdigit() else value.ljust(column.width))
    return out, missing


def _why_not_counted(overlay: Overlay, op: Entered, qso: LoggedQso, made: datetime) -> str | None:
    if _get(qso.fields, PRETEND) == "Y":
        return "a pretend QSO, never sent to a contest"
    if (op.starts_at is not None and made < op.starts_at) or (
        op.ends_at is not None and made > op.ends_at
    ):
        return "made outside the operation's hours"
    why = outside(qso.fields, op.bands, op.modes, overlay)
    if why is not None:
        return why
    band, group = classify(overlay, qso.fields)
    if band is None or group is None:
        return "on a band or mode the contest doesn't count"
    return None


def _categories(layout: Cabrillo, entry: Entry) -> tuple[list[str], list[str]]:
    """The ``CATEGORY-`` lines, and the notes of the values picked."""
    given = {k: v.strip().upper() for k, v in (entry.categories or {}).items() if v.strip()}
    unknown = sorted(set(given) - {c.key for c in layout.categories})
    if unknown:
        raise CabrilloError(f"This contest has no category called {', '.join(unknown)}.")
    lines: list[str] = []
    notes: list[str] = []
    picked: dict[str, str] = {}
    missing: list[str] = []
    for category in layout.categories:
        if not category.applies(picked):
            continue
        only = category.choices[0].value if len(category.choices) == 1 else ""
        value = given.get(category.key) or ("" if category.optional else only)
        if not value:
            if not category.optional:
                missing.append(category.label.lower())
            continue
        choice = next((c for c in category.choices if c.value == value), None)
        if choice is None:
            raise CabrilloError(f"{value} is not one of this contest's choices: {category.label}.")
        picked[category.key] = value
        lines.append(f"{category.tag}: {value}")
        if choice.note:
            notes.append(choice.note)
    if missing:
        raise CabrilloError(f"Choose the {', '.join(missing)}.")
    return lines, notes


def _location(layout: Cabrillo, op: Entered, entry: Entry) -> str:
    given = (entry.location or "").strip().upper()
    if not given and layout.location is not None:
        given = op.sent.get(layout.location, "").strip().upper()
    if not given:
        raise CabrilloError("Give your ARRL or RAC section, or DX outside the US and Canada.")
    if given in ELSEWHERE:
        return given
    section = section_for(given)
    if section is None:
        raise CabrilloError(f"{given} is not an ARRL or RAC section, or DX.")
    return section.code


def _wrapped(tag: str, text: str) -> list[str]:
    lines = textwrap.wrap(text, MAX_LINE - len(tag) - 2, break_on_hyphens=False)
    return [f"{tag}: {line}" for line in lines]


def _qso_line(
    overlay: Overlay, layout: Cabrillo, op: Entered, qso: LoggedQso, fields: Mapping[str, str]
) -> tuple[str, str | None, tuple[str, ...]]:
    """A QSO's line, why it is left out, if it is, and the ADIF fields it lacks.

    ``fields`` are the QSO's, with what the station sends filled in. The line
    has ``{call}`` where the station's own callsign goes.
    """
    made = qso.qso_start
    assert made is not None  # noqa: S101 - the caller sets aside QSOs with no time
    theirs = _get(fields, "CALL")
    sent, no_sent = _values(layout.sent, fields)
    received, no_received = _values(layout.received, fields)
    khz = frequency(fields)
    missing = [c.label for c in (*no_sent, *no_received)]
    lacks = [f for c in (*no_sent, *no_received) for f in c.fields]
    if khz is None:
        missing.append("Band")
        lacks.append("BAND")
    if not _get(fields, "MODE"):
        missing.append("Mode")
        lacks.append("MODE")
    why = _why_not_counted(overlay, op, qso, made)
    if why is None and missing:
        why = f"missing: {', '.join(missing)}"
    if why is None and _CALL.fullmatch(theirs) is None:
        why = "the callsign has characters a Cabrillo file can't hold"
    parts = [
        "QSO:" if why is None else "X-QSO:",
        (khz or MISSING).rjust(5),
        mode_code(fields.get("MODE", "")),
        made.astimezone(UTC).strftime("%Y-%m-%d %H%M"),
        "{call}",
        *sent,
        (plain(theirs).replace(" ", "") or MISSING).ljust(CALL_WIDTH),
        *received,
    ]
    return " ".join(parts).rstrip(), why, tuple(lacks)


def _header(  # noqa: PLR0913 - the parts of one header
    contest_id: str,
    layout: Cabrillo,
    op: Entered,
    entry: Entry,
    *,
    location: str,
    categories: list[str],
    operators: Iterable[str],
) -> list[str]:
    """Every line before the QSOs."""
    lines = [
        f"START-OF-LOG: {VERSION}",
        f"CONTEST: {contest_id}",
        f"CALLSIGN: {entry.call.strip().upper()}",
        f"LOCATION: {location}",
        *categories,
    ]
    if entry.claimed_score is not None:
        lines.append(f"CLAIMED-SCORE: {entry.claimed_score}")
    for tag, text in (("CLUB", entry.club), ("NAME", entry.name), ("EMAIL", entry.email)):
        if plain(text):
            lines.append(f"{tag}: {plain(text)}")
    lines += [f"ADDRESS: {plain(line)}" for line in entry.address if plain(line)]
    lines += _wrapped("OPERATORS", ", ".join(sorted(operators)))
    lines += [
        f"{tag}: {plain(op.sent.get(part, '')).upper()}" for tag, part in layout.extra.items()
    ]
    lines.append(f"CREATED-BY: LabLog {__version__}")
    for paragraph in entry.comments.splitlines():
        lines += _wrapped("SOAPBOX", plain(paragraph))
    return lines


def write_cabrillo(
    overlay: Overlay, op: Entered, qsos: Iterable[LoggedQso], entry: Entry
) -> CabrilloFile:
    """Write ``entry.call``'s QSOs in an operation as a Cabrillo file.

    QSOs made as another callsign (the GOTA station's, for one) are left to
    that callsign's own file.

    Raises:
        CabrilloError: The overlay is not a contest, or the header is not whole.
    """
    layout = layout_of(overlay)
    if layout is None or overlay.contest_id is None:
        raise CabrilloError(f"{overlay.name} is not a contest, so it has no Cabrillo file.")
    categories, picked_notes = _categories(layout, entry)
    location = _location(layout, op, entry)
    call = entry.call.strip().upper()

    lines: list[str] = []
    problems: list[QsoProblem] = []
    operators: set[str] = set()
    # What the station sends, for a QSO that doesn't record it itself.
    usual = dict(stamp_fields(overlay, Station(call, "", op.sent)))
    qsos = tuple(qsos)
    mine = [q for q in qsos if (_get(q.fields, "STATION_CALLSIGN") or call) == call]
    others = len(qsos) - len(mine)
    timed = sorted(
        ((q.qso_start, q) for q in mine if q.qso_start is not None), key=lambda pair: pair[0]
    )
    problems += [
        QsoProblem(q.qso_id, _get(q.fields, "CALL"), None, "no date or time", left_out=True)
        for q in mine
        if q.qso_start is None
    ]
    for made, qso in timed:
        fields = {**usual, **{k: v for k, v in qso.fields.items() if v.strip()}}
        if entry.fill_reports and not _get(fields, "RST_SENT"):
            _, group = classify(overlay, fields)
            fields["RST_SENT"] = "59" if group == "Phone" else "599"
        odd = ""
        line, why, lacks = _qso_line(overlay, layout, op, qso, fields)
        lines.append(line.replace("{call}", plain(call).ljust(CALL_WIDTH), 1))
        if why is None:
            operators.add(_get(fields, "OPERATOR") or qso.operator.strip().upper())
            odd = " ".join(p.message for p in exchange_problems(overlay, fields))
        if why is not None or odd:
            text = why or odd
            problems.append(
                QsoProblem(
                    qso.qso_id,
                    _get(fields, "CALL"),
                    made,
                    text,
                    left_out=why is not None,
                    fields=lacks,
                )
            )

    notes = [*layout.notes, *picked_notes]
    if op.practice:
        notes.append("This is a practice operation: don't send its file to a contest.")
    if others:
        are = "QSO in this operation was" if others == 1 else "QSOs in this operation were"
        notes.append(f"{others} {are} made as another callsign, so not in {call}'s file.")
    if (entry.categories or {}).get("operator", "") == "SINGLE-OP" and len(operators) > 1:
        notes.append(
            f"You picked single operator, but the log has {len(operators)}:"
            f" {', '.join(sorted(operators))}."
        )
    header = _header(
        overlay.contest_id,
        layout,
        op,
        entry,
        location=location,
        categories=categories,
        operators=operators,
    )
    # Winter Field Day asks for the space after END-OF-LOG's colon.
    text = "\r\n".join([*header, *lines, "END-OF-LOG: "]) + "\r\n"
    left_out = sum(p.left_out for p in problems)
    return CabrilloFile(text, len(mine) - left_out, left_out, tuple(problems), tuple(notes))


__all__ = [
    "CabrilloError",
    "CabrilloFile",
    "Entered",
    "Entry",
    "LoggedQso",
    "QsoProblem",
    "frequency",
    "layout_of",
    "mode_code",
    "write_cabrillo",
]
