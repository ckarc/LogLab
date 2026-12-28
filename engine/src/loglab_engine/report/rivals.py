# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""How the operators compare: the friendly competition in a report.

Everything is worked out from QSOs that count, so a dupe wins nobody anything,
and from when they were made. LabLog doesn't know who was sitting at a radio,
only who made a QSO and when, so time on the air is counted in clock hours with
at least one QSO, and the report says so (Principle XX).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from loglab_engine.reference import section_for
from loglab_engine.reference.zones import FIELDS, zone_for
from loglab_engine.report.layout import moment, plural
from loglab_engine.report.maps import MapKind, map_kind

if TYPE_CHECKING:
    from loglab_engine.contests.overlay import Overlay
    from loglab_engine.report.subject import ReportQso

HOUR: Final = timedelta(hours=1)
# A run is a string of QSOs with no longer pause than this between them.
PAUSE: Final = timedelta(minutes=5)
SPRINT: Final = 10
# Slower than this, ten QSOs in a row were no sprint; fewer than three are no run.
SLOWEST: Final = timedelta(hours=2)
SHORTEST_RUN: Final = 3
MINUTE: Final = 60
MOST_NAMED: Final = 2
KM_PER_MILE: Final = 1.609344
PHONE: Final = frozenset({"SSB", "AM", "FM", "DIGITALVOICE", "PHONE"})
# What each map counts, one and many.
PLACES: Final[dict[MapKind, tuple[str, str]]] = {
    "sections": ("section", "sections"),
    "cq": ("CQ zone", "CQ zones"),
    "itu": ("ITU zone", "ITU zones"),
    "world": ("country", "countries"),
}


def mode_group(overlay: Overlay | None, qso: ReportQso) -> str:
    """CW, Phone or Digital: as the contest groups modes, or as is usual."""
    mode, sub = qso.get("MODE").upper(), qso.get("SUBMODE").upper()
    if overlay is not None and overlay.modes is not None:
        return overlay.modes.group(mode, sub) or "Digital"
    if mode == "CW":
        return "CW"
    return "Phone" if mode in PHONE else "Digital"


def place_of(kind: MapKind, qso: ReportQso) -> str | None:
    """The section, zone or country a QSO adds, if it names one.

    A contest's zone is what the other station sent, so one LabLog worked out
    from the call is not taken for it.
    """
    if kind == "sections":
        section = section_for(qso.get("ARRL_SECT"))
        return section.code if section is not None else None
    if kind == "world":
        return qso.get("COUNTRY").upper() or None
    name = FIELDS[kind]
    zone = None if qso.worked_out(name) else zone_for(kind, qso.get(name))
    return str(zone) if zone is not None else None


@dataclass(slots=True)
class Rival:
    """One operator's QSOs that count, and what they come to."""

    operator: str
    points: int = 0
    qsos: int = 0
    times: list[datetime] = field(default_factory=list)
    hours: Counter[datetime] = field(default_factory=Counter)
    modes: Counter[str] = field(default_factory=Counter)
    bands: Counter[str] = field(default_factory=Counter)
    places: Counter[str] = field(default_factory=Counter)
    new: int = 0
    farthest: tuple[float, str] | None = None

    @property
    def rate(self) -> float:
        """QSOs in each clock hour that had any."""
        return len(self.times) / len(self.hours) if self.hours else 0

    @property
    def best_hour(self) -> tuple[int, datetime] | None:
        """The clock hour with the most QSOs, the first of them if several tie."""
        if not self.hours:
            return None
        when, n = min(self.hours.items(), key=lambda kv: (-kv[1], kv[0]))
        return n, when

    @property
    def sprint(self) -> tuple[timedelta, datetime] | None:
        """The shortest time ten QSOs in a row took, and when it began."""
        spans = zip(self.times, self.times[SPRINT - 1 :], strict=False)
        return min(((b - a, a) for a, b in spans), default=None)

    @property
    def run(self) -> tuple[int, datetime] | None:
        """The most QSOs with no pause of over five minutes, and when they began."""
        best: tuple[int, datetime] | None = None
        start = n = 0
        for at, when in enumerate(self.times):
            if at and when - self.times[at - 1] > PAUSE:
                start = at
            n = at - start + 1
            if best is None or n > best[0]:
                best = n, self.times[start]
        return best


def rivals(
    overlay: Overlay | None, qsos: Iterable[ReportQso], points: dict[str, int]
) -> list[Rival]:
    """Each operator who made a QSO that counts, the most QSOs first.

    ``qsos`` are the ones that count, oldest first; ``points`` are what each
    operator's came to, if the contest gives any.
    """
    kind = map_kind(overlay)
    found: dict[str, Rival] = {}
    seen: set[str] = set()
    for q in qsos:
        who = found.setdefault(q.made_by, Rival(q.made_by, points.get(q.made_by, 0)))
        who.qsos += 1
        who.modes[mode_group(overlay, q)] += 1
        band = q.get("BAND").lower()
        if band:
            who.bands[band] += 1
        if q.qso_start is not None:
            when = q.qso_start.astimezone(UTC)
            who.times.append(when)
            who.hours[when.replace(minute=0, second=0, microsecond=0)] += 1
        place = place_of(kind, q)
        if place is not None:
            who.places[place] += 1
            who.new += place not in seen
            seen.add(place)
        km = q.distance
        if km is not None and (who.farthest is None or km > who.farthest[0]):
            who.farthest = km, q.call
    return sorted(found.values(), key=lambda r: (-r.qsos, r.operator))


@dataclass(frozen=True, slots=True)
class Award:
    """Something to win: who did, with what, and when or with whom; and who came next."""

    title: str
    winners: tuple[str, ...]
    value: str
    detail: str = ""
    runner_up: str = ""

    @property
    def names(self) -> str:
        """The winners in a line, or how many shared it."""
        if len(self.winners) > MOST_NAMED:
            return f"{len(self.winners)} tied"
        return " and ".join(self.winners)


def _lasting(span: timedelta) -> str:
    seconds = round(span.total_seconds())
    if seconds < MINUTE:
        return f"{seconds} s"
    minutes = round(seconds / MINUTE)
    if minutes < 2 * MINUTE:
        return f"{minutes} min"
    return f"{minutes // MINUTE} h {minutes % MINUTE} min"


@dataclass(frozen=True, slots=True)
class _Try:
    """One operator's go at an award: the higher ``score``, the better."""

    operator: str
    score: float
    value: str
    detail: str = ""


def _award(title: str, tries: Iterable[_Try | None]) -> Award | None:
    """The award for the best of ``tries``, or ``None`` if nobody came near it."""
    ranked = sorted((t for t in tries if t is not None), key=lambda t: (-t.score, t.operator))
    if not ranked:
        return None
    best = ranked[0]
    won = [t for t in ranked if t.score == best.score]
    after = [t for t in ranked if t.score != best.score]
    return Award(
        title,
        tuple(t.operator for t in won),
        best.value,
        best.detail if len(won) == 1 else "",
        # Two who tied for first leave no second place.
        f"then {after[0].operator}, {after[0].value}" if after and len(won) == 1 else "",
    )


def _count(r: Rival, n: int, one: str, many: str | None = None) -> _Try | None:
    return _Try(r.operator, n, plural(n, one, many)) if n else None


def _best_hour(r: Rival) -> _Try | None:
    if r.best_hour is None:
        return None
    n, when = r.best_hour
    return _Try(r.operator, n, plural(n, "QSO"), moment(when))


def _sprint(r: Rival) -> _Try | None:
    if r.sprint is None or r.sprint[0] > SLOWEST:
        return None
    span, when = r.sprint
    return _Try(r.operator, -span.total_seconds(), _lasting(span), moment(when))


def _run(r: Rival) -> _Try | None:
    if r.run is None or r.run[0] < SHORTEST_RUN:
        return None
    n, when = r.run
    return _Try(r.operator, n, plural(n, "QSO"), moment(when))


def _far(r: Rival) -> _Try | None:
    if r.farthest is None:
        return None
    km, call = r.farthest
    return _Try(r.operator, km, f"{km / KM_PER_MILE:,.0f} mi", call)


def awards(field_of: Sequence[Rival], kind: MapKind) -> list[Award]:
    """What there is to win, each with its winner; with one operator, their own bests."""
    one, many = PLACES[kind]
    team = len(field_of) > 1
    found = [
        _award("Best hour", map(_best_hour, field_of)),
        _award(f"Fastest {SPRINT} QSOs", map(_sprint, field_of)),
        _award("Longest run", map(_run, field_of)),
        _award("Hours with a QSO", (_count(r, len(r.hours), "hour") for r in field_of)),
        _award(
            f"Most {many}" if team else f"{many[0].upper()}{many[1:]} worked",
            (_count(r, len(r.places), one, many) for r in field_of),
        ),
        _award(
            "Most bands" if team else "Bands used",
            (_count(r, len(r.bands), "band") for r in field_of),
        ),
        _award("Farthest contact", map(_far, field_of)),
    ]
    if team:
        found = [
            _award("Most QSOs", (_count(r, r.qsos, "QSO") for r in field_of)),
            _award("Most points", (_count(r, r.points, "point") for r in field_of)),
            *found[:5],
            _award(f"New {many} for the team", (_count(r, r.new, one, many) for r in field_of)),
            *(
                _award(f"Most {name}", (_count(r, r.modes[mode], "QSO") for r in field_of))
                for name, mode in (("CW", "CW"), ("phone", "Phone"), ("digital", "Digital"))
            ),
            *found[5:],
        ]
    return [a for a in found if a is not None]


__all__ = ["PLACES", "Award", "Rival", "awards", "mode_group", "place_of", "rivals"]
