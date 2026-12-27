# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Objective scores: QSO points x (objective multipliers + 1), from the overlay's data (III).

The rules are Winter Field Day 2027, version 3, "Objective & Multipliers"
(https://winterfieldday.org/downloads/2027-rules-v3.pdf). Three posted 2026
results (winterfieldday.org/results.php) check the arithmetic: multipliers
add, then 1 is added, then the sum multiplies the QSO points.
"""

from __future__ import annotations

import json

import pytest

from loglab_engine.contests import OverlayError, overlay, parse
from loglab_engine.contests.objectives import score
from loglab_engine.contests.overlay import Overlay
from loglab_engine.contests.stats import BandMode


def _wfd() -> Overlay:
    found = overlay("wfd")
    assert found is not None
    return found


def _bands(*counts: tuple[str, str, int]) -> tuple[BandMode, ...]:
    return tuple(BandMode(band, mode, n, 0) for band, mode, n in counts)


def _six_bands(mode: str = "Phone", qsos: int = 3) -> tuple[BandMode, ...]:
    return _bands(*((b, mode, qsos) for b in ("80m", "40m", "20m", "15m", "10m", "2m")))


def test_wfd_lists_every_2027_objective_with_its_multiplier() -> None:
    """The 2027 rules' summary sheet: thirteen objectives, and what each one's OM is."""
    found = {o.key: o.multiplier for o in _wfd().objectives}
    assert found == {
        "equipment_power": 1,
        "all_power": 2,
        "away": 3,
        "antennas": 1,
        "sstv": 2,
        "crossband": 3,
        "winlink": 1,
        "bulletin": 1,
        "six_bands": 6,
        "twelve_bands": 6,
        "modes": 2,
        "qrp": 4,
        "six_hours": 2,
    }
    kinds = {o.key: o.kind for o in _wfd().objectives}
    assert {k for k, v in kinds.items() if v != "claim"} == {"six_bands", "twelve_bands", "modes"}


def test_no_objectives_is_still_the_qso_points() -> None:
    """The +1 is for taking part: with nothing earned, the score is the QSO points."""
    got = score(_wfd(), points=40, by_band_mode=(), claimed=())
    assert (got.om, got.total, got.earned) == (0, 40, 0)


@pytest.mark.parametrize(
    ("claimed", "by_band_mode", "points", "total"),
    [
        # 2026 results, 52 QSO points: alternative power 1 + away 3, x5 = 260.
        ({"equipment_power", "away"}, (), 52, 260),
        # Away 3 + antennas 1 + Winlink 1 + bulletin 1 + modes 2 + six hours 2, x11.
        (
            {"away", "antennas", "winlink", "bulletin", "six_hours"},
            _bands(("20m", "Phone", 1), ("20m", "CW", 1)),
            30,
            330,
        ),
        # Alternative power 1 + away 3 + antennas 1 + six bands 6 + six hours 2, x14.
        ({"equipment_power", "away", "antennas", "six_hours"}, _six_bands(), 18, 252),
    ],
)
def test_multipliers_add_then_one_is_added(
    claimed: set[str], by_band_mode: tuple[BandMode, ...], points: int, total: int
) -> None:
    """Three 2026 results' arithmetic: total = QSO points x (OM + 1)."""
    assert score(_wfd(), points=points, by_band_mode=by_band_mode, claimed=claimed).total == total


def test_six_bands_needs_three_qsos_on_each() -> None:
    """Two QSOs on a band leave it short; three on six bands earn OM 6."""
    short = _six_bands(qsos=2)
    got = score(_wfd(), points=12, by_band_mode=short, claimed=())
    six = next(p for p in got.objectives if p.objective.key == "six_bands")
    assert not six.earned
    assert six.bands == ()
    assert dict(six.short) == {b.band: 2 for b in short}
    got = score(_wfd(), points=18, by_band_mode=_six_bands(), claimed=())
    six = next(p for p in got.objectives if p.objective.key == "six_bands")
    assert (six.earned, six.how, len(six.bands)) == (True, "log", 6)
    assert got.om == 6


def test_qsos_on_one_band_in_several_modes_add_up() -> None:
    """Three QSOs on 20m in three mode groups are three QSOs on 20m."""
    one = _bands(("20m", "Phone", 1), ("20m", "CW", 1), ("20m", "Digital", 1))
    got = score(_wfd(), points=5, by_band_mode=one, claimed=())
    six = next(p for p in got.objectives if p.objective.key == "six_bands")
    assert six.bands == ("20m",)


def test_satellite_qsos_count_on_no_band() -> None:
    """A satellite QSO is counted on the stats' SAT, which is not a band."""
    got = score(_wfd(), points=0, by_band_mode=_bands(("SAT", "Phone", 9)), claimed=())
    six = next(p for p in got.objectives if p.objective.key == "six_bands")
    assert six.bands == ()
    assert six.short == ()


def test_twelve_bands_also_earns_six_bands() -> None:
    """The six bands count toward twelve: both are earned, 6 + 6."""
    twelve = _bands(
        *(
            (b, "CW", 3)
            for b in (
                "160m",
                "80m",
                "40m",
                "20m",
                "15m",
                "10m",
                "6m",
                "2m",
                "1.25m",
                "70cm",
                "33cm",
                "23cm",
            )
        )
    )
    got = score(_wfd(), points=72, by_band_mode=twelve, claimed=())
    assert got.om == 12
    assert got.total == 72 * 13


def test_modes_needs_two_groups_and_three_earn_no_more() -> None:
    """One mode group earns nothing; two earn OM 2; all three still 2."""
    one = score(_wfd(), points=1, by_band_mode=_bands(("20m", "Phone", 5)), claimed=())
    assert one.om == 0
    two = _bands(("20m", "Phone", 1), ("40m", "CW", 1))
    assert score(_wfd(), points=3, by_band_mode=two, claimed=()).om == 2
    three = (*two, *_bands(("20m", "Digital", 1)))
    got = score(_wfd(), points=5, by_band_mode=three, claimed=())
    assert got.om == 2
    modes = next(p for p in got.objectives if p.objective.key == "modes")
    assert modes.groups == ("CW", "Digital", "Phone")


def test_all_alternative_power_also_earns_station_equipment() -> None:
    """100% alternative power (2) earns the station equipment objective (1) too."""
    got = score(_wfd(), points=10, by_band_mode=(), claimed={"all_power"})
    assert got.om == 3
    equipment = next(p for p in got.objectives if p.objective.key == "equipment_power")
    assert (equipment.earned, equipment.how, equipment.by) == (True, "earned_by", "all_power")
    both = score(_wfd(), points=10, by_band_mode=(), claimed={"all_power", "equipment_power"})
    assert both.om == 3  # counted once


def test_a_claim_of_a_log_objective_or_an_unknown_one_is_left_out() -> None:
    """Nobody ticks the band or mode objectives: the log says whether they are earned."""
    got = score(_wfd(), points=10, by_band_mode=(), claimed={"six_bands", "modes", "made_up"})
    assert got.om == 0


def _with(objectives: list[dict[str, object]], **more: object) -> bytes:
    raw = json.loads(json.dumps(_wfd().model_dump(mode="json", exclude_none=True)))
    raw["objectives"] = objectives
    raw.update(more)
    return json.dumps(raw).encode()


@pytest.mark.parametrize(
    ("objectives", "more", "why"),
    [
        (
            [{"key": "a", "name": "A", "rule": "R", "multiplier": 1}] * 2,
            {},
            "its own key",
        ),
        (
            [{"key": "a", "name": "A", "rule": "R", "multiplier": 1, "earns": ["b"]}],
            {},
            "earns names only",
        ),
        (
            [{"key": "a", "name": "A", "rule": "R", "multiplier": 1, "kind": "bands"}],
            {},
            "bands and QSOs",
        ),
        (
            [{"key": "a", "name": "A", "rule": "R", "multiplier": 1, "modes": 2}],
            {},
            "mode groups",
        ),
        (
            [{"key": "a", "name": "A", "rule": "R", "multiplier": 0}],
            {},
            "greater than or equal to 1",
        ),
        (
            [{"key": "a", "name": "A", "rule": "R", "multiplier": 1}],
            {"stats": {"show": ["rate"]}},
            "QSO points",
        ),
    ],
)
def test_a_bad_objective_is_refused(
    objectives: list[dict[str, object]], more: dict[str, object], why: str
) -> None:
    """An overlay's objectives are checked like the rest of it (Principle XII)."""
    with pytest.raises(OverlayError, match=why):
        parse(_with(objectives, **more), "wfd.json")
