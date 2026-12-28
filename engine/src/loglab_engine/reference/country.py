# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Where a call is, worked out from the call: its country and its CQ and ITU zones.

The country is the DXCC entity. It comes from the Amateur Radio Country Files
by Jim Reisert, AD1C (``countries.json``, built by
``tools/build_country_file.py``), which ship with the Engine, so this works
with no internet connection (Principles V and VI).

A US or Canadian call is placed better by the state or province than by its
number: K9KSU has a 9 but is in Kansas, CQ zone 4 and ITU zone 7. So for those
calls the state on the QSO, or else on the license (the FCC and ISED lists the
Engine keeps), gives the zones. A state that lies in two zones gives one only
when the call's number points to it too; otherwise that zone is left empty.

All of this is inference, never something the station sent (Principle XX). What
is added to a QSO is named in its ``APP_LOGLAB_FROM_CALL`` field, and a field
that is part of the contest's received exchange, like the CQ zone in CQ WW, is
never filled in here.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from functools import cache
from importlib.resources import files
from typing import Final, Literal, cast

from loglab_engine.adif import Field, Record
from loglab_engine.lotw.tables import CANADA_DXCC, US_DXCC, Place, tables
from loglab_engine.reference.from_call import FROM_CALL_FIELD, PLACE_FIELDS, values, worked_out

# What a place rests on: the call's own prefix and number, the Country Files'
# entry for this very call, the state on the QSO, or the state on the license.
Basis = Literal["prefix", "listed", "state", "license"]

GUANTANAMO: Final = 105
# Entities whose calls the FCC issues. A US licensee may keep a call from one
# while living in another, so the state says which one they are in.
_FCC_ISSUED: Final = US_DXCC | {202, 285, 103, 9, 166, 20, 123, 174, 197, 138, 297, 182, 43}
# US mailing addresses that are DXCC entities of their own.
_TERRITORIES: Final = {"PR": 202, "VI": 285, "GU": 103, "AS": 9, "MP": 166}
# Provinces the LoTW tables know by an older code.
_PROVINCES: Final = {"QC": "PQ", "NL": "NF"}

_CALL: Final = re.compile(r"[A-Z0-9]+(?:/[A-Z0-9]+)*")
_GUANTANAMO_CALL: Final = re.compile(r"KG4[A-Z]{2}")
_NUMBERED: Final = re.compile(r"([A-Z0-9]*?[A-Z][A-Z0-9]*?|[0-9][A-Z]+)([0-9]+)([A-Z]+)")
# At sea or in the air: in no country.
_NOWHERE: Final = frozenset({"MM", "AM"})
# Endings that say how a station operates, not where.
_HOW: Final = frozenset({"QRP", "QRPP", "LH", "LGT", "AE", "AG", "KT", "PM"})


@dataclass(frozen=True, slots=True)
class CallPlace:
    """Where a call is, as worked out; a zone that can't be told is ``None``."""

    dxcc: int
    country: str
    continent: str
    cq_zone: int | None
    itu_zone: int | None
    basis: Basis


@dataclass(frozen=True, slots=True)
class _Entry:
    dxcc: int
    cq: int
    itu: int
    continent: str


@dataclass(frozen=True, slots=True)
class CountryFile:
    """The Country Files as shipped: where each prefix, and each listed call, is."""

    source: str
    released: str
    prefixes: Mapping[str, _Entry]
    calls: Mapping[str, _Entry]

    def prefix(self, text: str) -> _Entry | None:
        """The entry for the longest prefix ``text`` starts with."""
        for end in range(len(text), 0, -1):
            found = self.prefixes.get(text[:end])
            if found is not None:
                return found
        return None


@cache
def country_file() -> CountryFile:
    """The table shipped in ``countries.json``."""
    text = (files("loglab_engine.reference") / "countries.json").read_text(encoding="utf-8")
    raw = cast("dict[str, object]", json.loads(text))

    def entries(key: str) -> dict[str, _Entry]:
        rows = cast("dict[str, tuple[int, int, int, str]]", raw[key])
        return {name: _Entry(*row) for name, row in rows.items()}

    return CountryFile(
        str(raw["source"]), str(raw["released"]), entries("prefixes"), entries("calls")
    )


def title(name: str) -> str:
    """A name from the DXCC list, which is all capitals, as it is read."""
    small = {"Of", "And", "The", "De", "Du", "Da"}
    words = name.title().split(" ")
    return " ".join(w.lower() if i and w in small else w for i, w in enumerate(words))


def home_call(call: str) -> str:
    """The call a portable call belongs to: ``K9KSU`` for ``VE3/K9KSU/P``."""
    return max(call.strip().upper().split("/"), key=len)


def _designator(parts: list[str], home: str) -> str:
    """What to look the prefix up by: the part that says where the station is."""
    others = list(parts)
    others.remove(home)
    for part in others:
        if part.isdigit():
            if len(part) > 1:
                continue
            # K9KSU/7 is in call area 7, EA5ABC/8 in EA8. No US number leaves the USA.
            where = country_file().prefix(home)
            if where is not None and where.dxcc in _FCC_ISSUED | {GUANTANAMO}:
                return f"W{part}"
            split = _NUMBERED.fullmatch(home)
            return home if split is None else f"{split[1]}{part}{split[3]}"
        first = parts[0] == part
        if part in _HOW or (len(part) == 1 and not first):
            continue
        if country_file().prefix(part) is not None:
            return part
    return home


def _zone(zones: set[int], guess: int) -> int | None:
    """The one zone of ``zones``, or the call's own guess when it is among several."""
    if len(zones) == 1:
        return next(iter(zones))
    return guess if guess in zones else None


def _by_state(entry: _Entry, state: str | None, basis: Basis) -> CallPlace | None:
    """``entry`` placed by a US state or Canadian province, if that is what ``state`` is."""
    code = (state or "").strip().upper()
    known: Place | None = None
    if entry.dxcc in _FCC_ISSUED:
        if code in _TERRITORIES:
            there = next(
                e for e in country_file().prefixes.values() if e.dxcc == _TERRITORIES[code]
            )
            return _place(there, basis)
        known = tables().us_states.get(code)
    elif entry.dxcc == CANADA_DXCC:
        known = tables().ca_provinces.get(_PROVINCES.get(code, code))
    if known is None:
        return None
    guess = entry
    if known.dxcc != entry.dxcc:
        guess = next(e for e in country_file().prefixes.values() if e.dxcc == known.dxcc)
    return replace(
        _place(guess, basis),
        cq_zone=_zone({cq for _, cq in known.zones}, entry.cq),
        itu_zone=_zone({itu for itu, _ in known.zones}, entry.itu),
    )


def _place(entry: _Entry, basis: Basis) -> CallPlace:
    name = title(tables().dxcc[entry.dxcc])
    return CallPlace(entry.dxcc, name, entry.continent, entry.cq, entry.itu, basis)


def place_of(
    call: str, *, state: str | None = None, license_state: str | None = None
) -> CallPlace | None:
    """Where ``call`` is, or ``None`` when the call doesn't say.

    ``state`` is the state or province on the QSO; ``license_state`` the one
    on the license of :func:`home_call`. A state counts only for a US or
    Canadian call signing with no other place.
    """
    call = call.strip().upper()
    if _CALL.fullmatch(call) is None:
        return None
    parts = call.split("/")
    if len(parts) > 1 and _NOWHERE & set(parts[1:]):
        return None
    table = country_file()
    logged = (state or "").strip().upper()
    licensed = (license_state or "").strip().upper()
    home = home_call(call)
    where = _designator(parts, home)
    at_home = where == home
    listed = table.calls.get(call) or (table.calls.get(home) if at_home else None)
    if listed is not None and (not logged or logged == licensed):
        return _place(listed, "listed")
    entry = table.prefix(where)
    if at_home and home.startswith("KG4") and _GUANTANAMO_CALL.fullmatch(home) is None:
        entry = table.prefix("W4")  # only KG4 and two letters is Guantanamo Bay
    if entry is None:
        return None
    return (
        _by_state(entry, logged, "state")
        or (_by_state(entry, licensed, "license") if at_home else None)
        or _place(listed or entry, "listed" if listed else "prefix")
    )


def add_place(record: Record, place: CallPlace | None, *, received: Collection[str] = ()) -> Record:
    """``record`` with its country and zones, as far as it doesn't have them already.

    ``received`` names the fields the contest's exchange receives; they are
    left alone. A record that names a country itself is taken at its word:
    nothing is added unless that is the very same country.
    """
    if place is None:
        return record
    have = values(record)
    dxcc = have.get("DXCC", "").strip()
    if (dxcc and dxcc != str(place.dxcc)) or (not dxcc and "COUNTRY" in have):
        return record
    found = {
        "COUNTRY": tables().dxcc[place.dxcc],
        "DXCC": str(place.dxcc),
        "CQZ": None if place.cq_zone is None else str(place.cq_zone),
        "ITUZ": None if place.itu_zone is None else str(place.itu_zone),
    }
    added = {n: v for n, v in found.items() if v and n not in have and n not in received}
    if not added:
        return record
    names = " ".join(n for n in PLACE_FIELDS if n in added or n in worked_out(record))
    kept = tuple(f for f in record.fields if f.name.upper() not in {*added, FROM_CALL_FIELD})
    extra = tuple(Field(n, v) for n, v in added.items())
    return Record((*kept, *extra, Field(FROM_CALL_FIELD, names)))
