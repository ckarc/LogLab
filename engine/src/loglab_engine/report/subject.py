# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""What a report is about, and the QSOs in it, as both reports take them."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Final

from loglab_engine.reference.from_call import FROM_CALL_FIELD
from loglab_engine.reference.locator import Place, distance_km

if TYPE_CHECKING:
    from loglab_engine.contests.overlay import Overlay

PRETEND: Final = "APP_LOGLAB_PRETEND"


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

    def worked_out(self, name: str) -> bool:
        """Whether LabLog worked a field out from the call, rather than being told (XX)."""
        return name in self.get(FROM_CALL_FIELD).upper().split()

    @property
    def distance(self) -> float | None:
        """How far apart the two stations were, in kilometers, if the QSO says where both were."""
        if self.station is None or self.other is None:
            return None
        return distance_km(self.station, self.other)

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


__all__ = ["PRETEND", "Goal", "Goals", "ReportQso", "Subject"]
