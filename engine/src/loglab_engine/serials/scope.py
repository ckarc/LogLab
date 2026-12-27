# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Which sequence a QSO's serial number comes from, as its contest's template says.

The serial number engine keeps one counter per scope; this names the scope.
It is worked out from what the QSO attempt is on (band, mode), where it is
made (the operating position) and when, never from the log.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from loglab_engine.contests.dupes import classify

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime

    from loglab_engine.contests.overlay import Overlay, Serial


class ScopeError(ValueError):
    """The scope can't be worked out: the QSO attempt lacks what it depends on."""


def _session(serial: Serial, when: datetime) -> str:
    """The period ``when`` falls in: the UTC day and the session started last."""
    clock = when.strftime("%H:%M")
    started = [s for s in serial.sessions if s <= clock]
    if started:
        return f"{when:%Y-%m-%d} {started[-1]}"
    # Before the day's first start: still the previous day's last session.
    day = when - timedelta(days=1)
    return f"{day:%Y-%m-%d} {serial.sessions[-1]}"


def scope_of(overlay: Overlay, fields: Mapping[str, str], *, position: str, when: datetime) -> str:
    """The scope a QSO attempt with ``fields`` (upper-case ADIF names) numbers in.

    Raises:
        ScopeError: The overlay has no serial numbers, or the attempt lacks a
            band or mode that counts in the contest while its scope needs one.
    """
    if overlay.exchange is None or overlay.exchange.serial is None:
        raise ScopeError(f"{overlay.name} has no serial numbers")
    serial = overlay.exchange.serial
    scope = serial.scope
    if scope == "global":
        return "all"
    if scope == "transmitter":
        return f"position {position}"
    if scope == "session":
        return f"session {_session(serial, when)}"
    band, group = classify(overlay, fields)
    if scope in ("band", "band_mode") and band is None:
        raise ScopeError(f"pick a band that counts in {overlay.name} to get a serial number")
    if scope in ("mode", "band_mode") and group is None:
        raise ScopeError(f"pick a mode that counts in {overlay.name} to get a serial number")
    if scope == "band":
        return f"band {band}"
    if scope == "mode":
        return f"mode {group}"
    return f"band {band} {group}"


__all__ = ["ScopeError", "scope_of"]
