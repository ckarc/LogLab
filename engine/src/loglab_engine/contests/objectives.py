# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Objective scores: a contest, like Winter Field Day, that multiplies QSO points by objectives.

Winter Field Day 2027 rules, version 3, "Objective & Multipliers": each
objective has an objective multiplier (OM); the OMs of the objectives earned
are added, 1 is added "for participating", and the total score is the QSO
points times that: ``points x (OM + 1)``.

What each objective is, and its OM, comes from the overlay (Principle III).
Objectives about bands and modes are worked out from the log, the same
counting QSOs the Operation stats count (dupes and QSOs that don't count
left out), so nobody ticks them. Every other objective is a claim the
station makes, kept on the Engine for the whole operation; a claim can earn
other claims too, like 100% alternative power earning the station equipment
objective. Everything works with no internet connection (Principle V).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from loglab_engine.contests.overlay import Objective, Overlay
    from loglab_engine.contests.stats import BandMode

# The band a satellite QSO counts on in the stats; it is no band of its own here.
SATELLITE = "SAT"

How = Literal["log", "claimed", "earned_by", "not_yet"]


@dataclass(frozen=True, slots=True)
class Progress:
    """Where one objective stands.

    ``how`` says why it is earned: from the ``log``, ``claimed`` by the
    station, or earned by another claimed objective (``by`` names it); or
    ``not_yet``. For a bands objective, ``bands`` are those with enough
    QSOs and ``short`` those with some but not enough; for a modes
    objective, ``groups`` are the mode groups worked.
    """

    objective: Objective
    earned: bool
    how: How
    claimed: bool
    by: str | None = None
    bands: tuple[str, ...] = ()
    short: tuple[tuple[str, int], ...] = ()
    groups: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ObjectiveScore:
    """An operation's objectives and score: ``points`` x (``om`` + 1) = ``total``."""

    points: int
    om: int
    total: int
    objectives: tuple[Progress, ...]

    @property
    def earned(self) -> int:
        """How many objectives are earned."""
        return sum(p.earned for p in self.objectives)


def _by_band(by_band_mode: Iterable[BandMode]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for b in by_band_mode:
        if b.band != SATELLITE:
            counts[b.band] += b.qsos
    return counts


def score(
    overlay: Overlay,
    *,
    points: int,
    by_band_mode: Iterable[BandMode],
    claimed: Collection[str],
) -> ObjectiveScore:
    """Score an operation from its QSO points, its counting QSOs and the objectives it claims.

    ``by_band_mode`` is the Operation stats' count of counting QSOs on each
    band in each mode group. A claim of an objective worked out from the log,
    or of one the overlay doesn't have, is left out.
    """
    by_band_mode = tuple(by_band_mode)
    per_band = _by_band(by_band_mode)
    groups = tuple(sorted({b.mode for b in by_band_mode if b.qsos > 0}))
    claims = {o.key for o in overlay.objectives if o.kind == "claim" and o.key in claimed}
    earned_by: dict[str, str] = {}
    for o in overlay.objectives:
        if o.key in claims:
            for other in o.earns:
                earned_by.setdefault(other, o.key)
    out: list[Progress] = []
    for o in overlay.objectives:
        if o.kind == "bands" and o.bands is not None and o.qsos is not None:
            done = tuple(sorted(b for b, n in per_band.items() if n >= o.qsos))
            short = tuple(sorted((b, n) for b, n in per_band.items() if 0 < n < o.qsos))
            got = len(done) >= o.bands
            how: How = "log" if got else "not_yet"
            out.append(Progress(o, got, how, claimed=False, bands=done, short=short))
        elif o.kind == "modes" and o.modes is not None:
            got = len(groups) >= o.modes
            how = "log" if got else "not_yet"
            out.append(Progress(o, got, how, claimed=False, groups=groups))
        elif o.key in claims:
            out.append(Progress(o, earned=True, how="claimed", claimed=True))
        elif o.key in earned_by:
            out.append(
                Progress(o, earned=True, how="earned_by", claimed=False, by=earned_by[o.key])
            )
        else:
            out.append(Progress(o, earned=False, how="not_yet", claimed=False))
    om = sum(p.objective.multiplier for p in out if p.earned)
    return ObjectiveScore(points=points, om=om, total=points * (om + 1), objectives=tuple(out))


__all__ = ["SATELLITE", "ObjectiveScore", "Progress", "score"]
