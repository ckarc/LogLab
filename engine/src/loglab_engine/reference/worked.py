# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Grid squares and parks worked: what the Map box's Grids and Parks tabs show.

Grids: a QSO's grid squares are the 2 by 1 degree squares (four characters,
like ``EM18``) of its ADIF ``GRIDSQUARE`` and of each locator in its
``VUCC_GRIDS``, which ADIF 3.1.7 defines as "two or four adjacent Maidenhead
grid locators, each four or six characters long" for a station on a grid
line. A QSO counts once in each of its squares.

Parks: a QSO's parks are those in its ADIF ``POTA_REF`` (the other station's
parks) or ``MY_POTA_REF`` (the logging station's), each a ``POTARefList``:
"a comma-delimited list of one or more POTARef items", a ``POTARef`` being
``xxxx-nnnnn[@yyyyyy]`` (ADIF 3.1.7). The ``@`` part names a location within
a park that spans several and is not part of the park. A log written before
ADIF had those fields may carry the park in ``SIG_INFO`` (or
``MY_SIG_INFO``) with ``SIG`` (``MY_SIG``) set to ``POTA``; that counts too.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Final

from loglab_engine.reference.parks import park_reference

_SQUARE: Final = re.compile(r"^[A-R]{2}[0-9]{2}(?:[A-X]{2})?$")
# Reads one group of field values: what it names, and what it holds that names nothing.
_Reader = Callable[[tuple[str, ...]], tuple[set[str], set[str]]]


@dataclass(frozen=True)
class Tally:
    """How many QSOs are in each grid square or park, and how many name none."""

    worked: dict[str, int] = field(default_factory=dict)
    unrecognized: dict[str, int] = field(default_factory=dict)
    without: int = 0


def square(value: str) -> str | None:
    """The four-character grid square of a 4, 6 or 8 character locator, or ``None``."""
    text = value.strip().upper()
    if len(text) == 8 and text[6:].isascii() and text[6:].isdigit():  # noqa: PLR2004 - extended square
        text = text[:6]
    return text[:4] if _SQUARE.match(text) else None


def _tally(rows: Mapping[tuple[str, ...], int], read: _Reader) -> Tally:
    worked: dict[str, int] = {}
    unrecognized: dict[str, int] = {}
    without = 0
    for values, count in rows.items():
        found, bad = read(values)
        for key in bad:
            unrecognized[key] = unrecognized.get(key, 0) + count
        for key in found:
            worked[key] = worked.get(key, 0) + count
        if not found and not bad:
            without += count
    return Tally(worked, unrecognized, without)


def _grids(values: tuple[str, ...]) -> tuple[set[str], set[str]]:
    gridsquare, vucc = values
    found: set[str] = set()
    bad: set[str] = set()
    for text in [gridsquare, *vucc.split(",")]:
        if not text.strip():
            continue
        got = square(text)
        if got is None:
            bad.add(text.strip().upper())
        else:
            found.add(got)
    return found, bad


def tally_grids(rows: Mapping[tuple[str, ...], int]) -> Tally:
    """Grid squares from ``(GRIDSQUARE, VUCC_GRIDS)`` values and how many QSOs carry each pair."""
    return _tally(rows, _grids)


def _parks(values: tuple[str, ...]) -> tuple[set[str], set[str]]:
    refs, sig, sig_info = values
    if not refs.strip() and sig.strip().upper() == "POTA":
        refs = sig_info
    found: set[str] = set()
    bad: set[str] = set()
    for text in refs.split(","):
        if not text.strip():
            continue
        got = park_reference(text.split("@", 1)[0])
        if got is None:
            bad.add(text.strip().upper())
        else:
            found.add(got)
    return found, bad


def tally_parks(rows: Mapping[tuple[str, ...], int]) -> Tally:
    """Parks from ``(POTA_REF, SIG, SIG_INFO)`` values and how many QSOs carry each triple."""
    return _tally(rows, _parks)
