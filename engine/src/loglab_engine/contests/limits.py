# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The bands and modes an operation takes QSOs on.

When an operation is set up, its administrator picks the bands and modes it
takes, from those its overlay's rules allow: Winter Field Day, for one, offers
no 60, 30, 17 or 12 m and no WSJT modes. From then on the Engine refuses any
QSO in the operation on another band or mode, however it arrives: typed in
New QSO, sent by a Station Agent, or imported from a file.

The band and mode names are ADIF 3.1.6's (https://adif.org/316/ADIF_316.htm,
the Band and Mode enumerations). A few submodes are offered as modes of their
own, the way operators think of them, like FT4 and JS8 (ADIF logs both as
``MODE`` MFSK with that ``SUBMODE``). A QSO is judged by its submode when that
is one offered here, and otherwise by its mode, so allowing JS8 does not let
in FT4, and allowing MFSK does not either.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Final

from loglab_engine.rig import BANDS as _BAND_RANGES
from loglab_engine.rig import band_for

if TYPE_CHECKING:
    from loglab_engine.contests.overlay import Overlay

# Every ADIF band, lowest frequency first.
BANDS: Final[tuple[str, ...]] = tuple(band for band, _, _ in _BAND_RANGES)

# Submodes offered as modes of their own: each is an ADIF 3.1.6 submode of MFSK.
SUBMODES: Final[tuple[str, ...]] = ("FT4", "JS8", "FST4", "FST4W", "Q65")

# Every ADIF 3.1.6 mode that may be exported (not the import-only ones), and
# the submodes above: first the ones New QSO offers with no operation, the
# modes most stations use, then the rest.
MODES: Final[tuple[str, ...]] = (
    "SSB",
    "CW",
    "FT8",
    "FT4",
    "FM",
    "AM",
    "RTTY",
    "PSK",
    "DIGITALVOICE",
    "JS8",
    "OLIVIA",
    "SSTV",
    "ARDOP",
    "ATV",
    "CHIP",
    "CLO",
    "CONTESTI",
    "DOMINO",
    "DYNAMIC",
    "FAX",
    "FSK441",
    "FSK",
    "HELL",
    "ISCAT",
    "JT4",
    "JT6M",
    "JT9",
    "JT44",
    "JT65",
    "MFSK",
    "MSK144",
    "MTONE",
    "MT63",
    "OPERA",
    "PAC",
    "PAX",
    "PKT",
    "PSK2K",
    "Q15",
    "QRA64",
    "ROS",
    "RTTYM",
    "T10",
    "THOR",
    "THRB",
    "TOR",
    "V4",
    "VOI",
    "WINMOR",
    "WSPR",
    "FST4",
    "FST4W",
    "Q65",
)


def offered_bands(overlay: Overlay) -> tuple[str, ...]:
    """The bands an operation under ``overlay`` may take: those its rules count."""
    if overlay.bands is None:
        return BANDS
    return tuple(b for b in BANDS if overlay.bands.key(b, None) is not None)


def offered_modes(overlay: Overlay) -> tuple[str, ...]:
    """The modes an operation under ``overlay`` may take: those its rules count."""
    if overlay.modes is None:
        return MODES
    excluded = set(overlay.modes.excluded)
    return tuple(m for m in MODES if m not in excluded)


def band_of(fields: Mapping[str, str]) -> str | None:
    """A QSO's band: its ``BAND``, or else the band its ``FREQ`` (MHz) is in."""
    band = fields.get("BAND", "").strip().lower()
    if band:
        return band
    try:
        mhz = float(fields.get("FREQ", "").strip())
    except ValueError:
        return None
    return band_for(round(mhz * 1_000_000))


def mode_of(fields: Mapping[str, str]) -> str | None:
    """The name a QSO's mode is judged by: its submode if offered as a mode, else its mode."""
    submode = fields.get("SUBMODE", "").strip().upper()
    if submode in SUBMODES:
        return submode
    return fields.get("MODE", "").strip().upper() or None


def outside(
    fields: Mapping[str, str],
    bands: tuple[str, ...] | None,
    modes: tuple[str, ...] | None,
    overlay: Overlay | None = None,
) -> str | None:
    """Why a QSO with ``fields`` is not on the operation's bands and modes, or ``None``.

    ``bands`` and ``modes`` are the operation's picks; ``None`` takes any. A
    mode or submode ``overlay``'s rules leave out is refused too, whatever was
    picked, since its rules never offer it.
    """
    if bands is not None:
        band = band_of(fields)
        if band is None:
            return "it has no band"
        if band not in bands:
            return f"{band} is not one of its bands ({', '.join(bands)})"
    if modes is not None:
        mode = mode_of(fields)
        if mode is None:
            return "it has no mode"
        rules = overlay.modes if overlay is not None else None
        if rules is not None and rules.group(fields.get("MODE"), fields.get("SUBMODE")) is None:
            return f"{mode} is not allowed by its rules"
        if mode not in modes:
            return f"{mode} is not one of its modes ({', '.join(modes)})"
    return None
