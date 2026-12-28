# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The operators' competition: who won what, and ties and dupes settled fairly."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from loglab_engine.contests import overlay
from loglab_engine.reference.locator import Place
from loglab_engine.report.rivals import Award, awards, mode_group, place_of, rivals
from loglab_engine.report.subject import ReportQso

START = datetime(2027, 1, 23, 16, 0, tzinfo=UTC)


def _qso(who: str, minutes: float, **more: str) -> ReportQso:
    fields = {"CALL": "W1AW", "BAND": "40m", "MODE": "CW", "ARRL_SECT": "CT", **more}
    return ReportQso(fields, START + timedelta(minutes=minutes), who)


def _won(qsos: list[ReportQso]) -> dict[str, Award]:
    found = rivals(overlay("wfd"), qsos, {})
    return {a.title: a for a in awards(found, "sections")}


def test_the_most_qsos_wins_and_the_runner_up_is_named() -> None:
    """First by QSOs, and who came next."""
    won = _won([_qso("K9KSU", 0), _qso("K9KSU", 1), _qso("W0XYZ", 2)])
    assert won["Most QSOs"] == Award(
        "Most QSOs", ("K9KSU",), "2 QSOs", runner_up="then W0XYZ, 1 QSO"
    )


def test_a_tie_names_both_or_says_how_many() -> None:
    """Nobody wins by the alphabet."""
    pair = _won([_qso("W0XYZ", 0), _qso("K9KSU", 1)])["Most QSOs"]
    assert (pair.names, pair.runner_up) == ("K9KSU and W0XYZ", "")
    three = _won([_qso("W0XYZ", 0), _qso("K9KSU", 1), _qso("N0ABC", 2)])["Most QSOs"]
    assert three.names == "3 tied"


def test_a_new_section_goes_to_whoever_worked_it_first() -> None:
    """Working it again is worth a section to the operator, not a new one to the team."""
    first, second = rivals(
        overlay("wfd"),
        [_qso("K9KSU", 0), _qso("W0XYZ", 1), _qso("W0XYZ", 2, ARRL_SECT="KS"), _qso("K9KSU", 3)],
        {},
    )
    assert (first.operator, len(first.places), first.new) == ("K9KSU", 1, 1)
    assert (second.operator, len(second.places), second.new) == ("W0XYZ", 2, 1)


def test_a_run_ends_with_a_pause_of_over_five_minutes() -> None:
    """The longest string of QSOs, and when it began."""
    (rival,) = rivals(None, [_qso("K9KSU", m) for m in (0, 5, 11, 12, 13, 30)], {})
    assert rival.run == (3, START + timedelta(minutes=11))


def test_the_fastest_ten_qsos_are_the_tightest_ten_in_a_row() -> None:
    """Ten QSOs three minutes apart, then ten one minute apart."""
    slow = [_qso("K9KSU", 3 * n) for n in range(10)]
    fast = [_qso("K9KSU", 60 + n) for n in range(10)]
    (rival,) = rivals(None, slow + fast, {})
    assert rival.sprint == (timedelta(minutes=9), START + timedelta(minutes=60))
    (rival,) = rivals(None, slow[:9], {})
    assert rival.sprint is None


def test_ten_qsos_over_a_weekend_are_no_sprint() -> None:
    """An award that means nothing isn't given."""
    won = _won([_qso("K9KSU", 60 * n) for n in range(20)])
    assert "Fastest 10 QSOs" not in won
    assert "Longest run" not in won


def test_hours_are_the_clock_hours_with_a_qso() -> None:
    """The log can't say who sat at the radio, only when QSOs were made."""
    (rival,) = rivals(None, [_qso("K9KSU", m) for m in (1, 59, 61, 200)], {})
    assert len(rival.hours) == 3
    assert rival.best_hour == (2, START)


def test_the_farthest_contact_needs_both_places() -> None:
    """A distance is never made up (XX)."""
    near, far = Place(39.0, -95.0), Place(35.0, 139.0)
    placed = ReportQso({"CALL": "JA1ABC"}, START, "K9KSU", station=near, other=far)
    unplaced = ReportQso({"CALL": "VK2ABC"}, START, "W0XYZ", other=far)
    found = {a.title: a for a in awards(rivals(None, [placed, unplaced], {}), "world")}
    assert (found["Farthest contact"].names, found["Farthest contact"].detail) == (
        "K9KSU",
        "JA1ABC",
    )


def test_a_worked_out_zone_is_not_one_the_station_sent() -> None:
    """In a zone contest the zone counts only as received (XX)."""
    sent = _qso("K9KSU", 0, CQZ="25")
    guessed = _qso("K9KSU", 1, CQZ="25", APP_LOGLAB_FROM_CALL="CQZ ITUZ")
    assert place_of("cq", sent) == "25"
    assert place_of("cq", guessed) is None


def test_modes_are_grouped_as_the_contest_does_or_as_is_usual() -> None:
    """CW, Phone and Digital."""
    for found in (overlay("wfd"), None):
        groups = [mode_group(found, _qso("K9KSU", 0, MODE=m)) for m in ("CW", "SSB", "RTTY")]
        assert groups == ["CW", "Phone", "Digital"]
