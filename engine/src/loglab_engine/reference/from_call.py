# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Which of a QSO's fields LabLog worked out from its call, rather than being told.

A QSO's ``APP_LOGLAB_FROM_CALL`` names them, like ``COUNTRY DXCC CQZ ITUZ``, so
the log, the screen and an export never pass a worked-out value off as one the
operator logged or the station sent (Principle XX). :mod:`.country` works them
out; this keeps the note true as the QSO is edited.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Final

from loglab_engine.adif import Field, Record

# The ADIF application-defined field that names them.
FROM_CALL_FIELD: Final = "APP_LOGLAB_FROM_CALL"
# The fields LabLog may work out from a call, in the order they are added.
PLACE_FIELDS: Final = ("COUNTRY", "DXCC", "CQZ", "ITUZ")


def values(record: Record) -> Mapping[str, str]:
    """The record's values that say something, by name, the first of each name winning."""
    return {f.name.upper(): f.value for f in reversed(record.fields) if f.value.strip()}


def worked_out(record: Record) -> frozenset[str]:
    """The names of the record's fields that were worked out from its call."""
    return frozenset(values(record).get(FROM_CALL_FIELD, "").upper().split()) & set(PLACE_FIELDS)


def without_worked_out(record: Record) -> Record:
    """The record as it was entered, with nothing worked out from its call."""
    drop = worked_out(record) | {FROM_CALL_FIELD}
    return Record(tuple(f for f in record.fields if f.name.upper() not in drop))


def settle_edit(before: Record, after: Record) -> tuple[Record, frozenset[str]]:
    """An edited record with only what still holds marked as worked out from its call.

    A worked-out value the operator changed or cleared is theirs from then on.
    When the call or state changed, the values still worked out are taken off,
    and the second part of the answer names them, to be worked out again.
    """
    marked = worked_out(before)
    if not marked:
        return after, frozenset()
    was, now = values(before), values(after)
    still = frozenset(n for n in marked if now.get(n) == was.get(n))
    moved = any(
        was.get(n, "").strip().upper() != now.get(n, "").strip().upper() for n in ("CALL", "STATE")
    )
    drop = {FROM_CALL_FIELD} | (still if moved else set())
    fields = tuple(f for f in after.fields if f.name.upper() not in drop)
    names = " ".join(n for n in PLACE_FIELDS if n in still)
    if not moved and names:
        fields = tuple(
            replace(f, value=names) if f.name.upper() == FROM_CALL_FIELD else f
            for f in after.fields
        )
        if FROM_CALL_FIELD not in now:
            fields = (*fields, Field(FROM_CALL_FIELD, names))
    return Record(fields), still if moved else frozenset()
