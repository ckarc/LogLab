# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""What a station probably sends, going by earlier QSOs with it.

A station worked on another band sends the same class and section again, and
its section is usually the same from one contest to the next. This finds those
values so New QSO can offer them. They are what was logged before, not what was
received now: each one names the QSO it came from, and the page shows it as not
yet heard until the operator confirms it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from loglab_engine.contests.stamp import OPERATION_FIELD
from loglab_engine.reference.from_call import FROM_CALL_FIELD

if TYPE_CHECKING:
    import uuid
    from collections.abc import Mapping, Sequence

    from loglab_engine.contests.dupes import Earlier
    from loglab_engine.contests.overlay import ExchangePart, Overlay

Source = Literal["operation", "contest", "other_contest"]

# Different for every QSO, or for every activation, so never carried over.
_CHANGES: Final = frozenset({"RST_RCVD", "SRX", "SRX_STRING", "SIG_INFO"})
# What stays with a station from one contest to another. The rest, like Field
# Day's class, means something only in its own contest.
_STAYS: Final = frozenset({"ARRL_SECT", "STATE", "CQZ", "ITUZ", "CHECK"})


@dataclass(frozen=True, slots=True)
class Carried:
    """A received exchange value taken from an earlier QSO, and which QSO that was."""

    box: str
    field: str
    label: str
    value: str
    source: Source
    earlier: Earlier


def _value(fields: Mapping[str, str], name: str) -> str:
    # A zone LabLog worked out from the call was never sent (Principle XX).
    if name in fields.get(FROM_CALL_FIELD, "").upper().split():
        return ""
    return fields.get(name, "").strip().upper()


def _from(part: ExchangePart, fields: Mapping[str, str]) -> tuple[str, str] | None:
    """The field and value an earlier QSO has for ``part``, if it would be accepted now."""
    if part.either:
        for kind in part.either:
            value = _value(fields, kind.field)
            if value and kind.field not in _CHANGES and kind.accepts(value):
                return kind.field, value
        return None
    if part.field is None or part.field in _CHANGES:
        return None
    value = _value(fields, part.field)
    return (part.field, value) if value and part.accepts(value) else None


def carried_exchange(
    overlay: Overlay, earlier: Sequence[Earlier], operation: uuid.UUID | None
) -> tuple[Carried, ...]:
    """The received exchange values to offer for a station, from ``earlier`` QSOs with it.

    ``earlier`` is newest first. For each part of the exchange the newest QSO
    in this operation wins, then the newest in the same contest, then, for what
    stays with a station, the newest in any other contest.
    """
    if overlay.exchange is None or overlay.contest_id is None:
        return ()
    ranked: list[tuple[Source, Earlier]] = []
    contest = overlay.contest_id.upper()
    for e in earlier:
        if operation is not None and _value(e.fields, OPERATION_FIELD) == str(operation).upper():
            ranked.append(("operation", e))
        elif _value(e.fields, "CONTEST_ID") == contest:
            ranked.append(("contest", e))
        else:
            ranked.append(("other_contest", e))
    order: tuple[Source, ...] = ("operation", "contest", "other_contest")
    ranked.sort(key=lambda pair: order.index(pair[0]))  # stable: newest first within each
    out: list[Carried] = []
    for part in overlay.exchange.received:
        for source, e in ranked:
            found = _from(part, e.fields)
            if found is None or (source == "other_contest" and found[0] not in _STAYS):
                continue
            out.append(Carried(part.box or found[0], found[0], part.label, found[1], source, e))
            break
    return tuple(out)
