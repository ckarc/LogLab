# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""What the About page says: which build of LabLog runs here, and its credits.

The build is the commit of main the Engine runs. ``$LABLOG_BUILD`` names it
when the Engine is started from something other than a checkout (``<commit>``
or ``<commit> <date>``); otherwise it is read from the git checkout the Engine
runs from, if it runs from one and git is there. When neither says, the build
is not recorded, and the page says so rather than guess (Principle XVII).

The credits are the data LabLog ships or loads, as THIRD_PARTY_LICENSES.md
and the call and park list dialogs record them, so every source is shown with
its license (Principle VI). Canada's line keeps the attribution its licence
asks for (reference/licenses.py, ISED_CREDIT).
"""

from __future__ import annotations

import datetime as dt
import functools
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from loglab_engine.environment import setting

GIT_WAIT_S: Final = 5.0
_COMMIT: Final = re.compile(r"^[0-9a-f]{7,40}$")


@dataclass(frozen=True, slots=True)
class Build:
    """One commit of LabLog, and when it was made (UTC), if known."""

    commit: str
    made: dt.datetime | None


@dataclass(frozen=True, slots=True)
class Credit:
    """One source of data in LabLog: what it is for, who made it, its license."""

    used_for: str
    source: str
    license: str | None  # None: the source names no license


CREDITS: Final[tuple[Credit, ...]] = (
    Credit("US calls", "FCC Universal Licensing System", "Public domain"),
    Credit(
        "Canadian calls",
        "Innovation, Science and Economic Development Canada. Contains information"
        " licensed under the Open Government Licence - Canada.",
        "Open Government Licence - Canada",
    ),
    Credit("POTA parks", "Parks on the Air (pota.app)", None),
    Credit(
        "Country and zones of each call",
        "Amateur Radio Country Files (country-files.com), by Jim Reisert, AD1C",
        "MIT",
    ),
    Credit(
        "LoTW modes, bands, states and counties",
        "TrustedQSL configuration, (C) American Radio Relay League and the TrustedQSL"
        " Developers. LabLog is not endorsed by ARRL.",
        "BSD-style (TrustedQSL license)",
    ),
    Credit(
        "ARRL and RAC sections",
        "@ham2k/lib-arrl-data, (C) 2023 Sebastian Delmont",
        "MIT",
    ),
    Credit("Map shapes", "Natural Earth (naturalearthdata.com)", "Public domain"),
    Credit("CQ and ITU zone shapes", "HB9HIL/hamradio-zones-geojson", "MIT"),
)


@functools.cache
def build() -> Build | None:
    """The build running here; looked for once, as the Engine starts serving it."""
    named = setting("BUILD")
    if named:
        return _parse(named)
    return _from_git(Path(__file__).resolve().parent)


def _parse(text: str) -> Build | None:
    """``<commit>`` or ``<commit> <ISO date>``, as $LABLOG_BUILD gives it."""
    commit, _, made = text.strip().partition(" ")
    commit = commit.lower()
    if not _COMMIT.match(commit):
        return None
    return Build(commit=commit, made=_when(made.strip()))


def _when(text: str) -> dt.datetime | None:
    if not text:
        return None
    try:
        when = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if when.tzinfo is None:
        return None  # a time with no zone can't be put in UTC (Principle VIII)
    return when.astimezone(dt.UTC)


def _from_git(here: Path) -> Build | None:
    """The commit checked out where the Engine's code is, if it is a git checkout."""
    git = shutil.which("git")
    if git is None or not any((p / ".git").exists() for p in (here, *here.parents)):
        return None
    try:
        done = subprocess.run(  # noqa: S603 -- fixed arguments, git found on PATH
            [git, "-C", str(here), "log", "-1", "--format=%H %cI"],
            capture_output=True,
            text=True,
            timeout=GIT_WAIT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    return _parse(done.stdout)
