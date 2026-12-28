# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The two reports: the log has every QSO, and the stats only what the log says (VII, XX)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from loglab_engine.contests import overlay
from loglab_engine.contests.stats import Logged, Stats, operation_stats
from loglab_engine.reference.locator import grid_place
from loglab_engine.report import (
    Goal,
    Goals,
    ReportQso,
    Subject,
    write_log_report,
    write_stats_report,
)

from .reading import pages, text

START = datetime(2027, 1, 23, 16, 0, tzinfo=UTC)
END = START + timedelta(hours=30)
NOW = END + timedelta(days=1)


def _qso(call: str, minutes: float, **more: str) -> ReportQso:
    fields = {
        "CALL": call,
        "BAND": "40m",
        "MODE": "CW",
        "CLASS": "1H",
        "ARRL_SECT": "CT",
        "STATION_CALLSIGN": "W0CK",
        **more,
    }
    return ReportQso(
        fields,
        START + timedelta(minutes=minutes),
        "K9KSU",
        station=grid_place(fields.get("MY_GRIDSQUARE")),
        other=grid_place(fields.get("GRIDSQUARE")),
    )


def _wfd(*, practice: bool = False, goals: Goals | None = None) -> Subject:
    return Subject(
        title="Winter Field Day 2027",
        call="W0CK",
        facts=("Exchange sent: 2O KS",),
        overlay=overlay("wfd"),
        starts_at=START,
        ends_at=END,
        practice=practice,
        station_call="W0CK",
        goals=goals,
    )


def _stats(subject: Subject, qsos: list[ReportQso]) -> Stats:
    return operation_stats(
        subject.overlay,
        [Logged(q.fields, q.qso_start, q.operator) for q in qsos],
        starts_at=subject.starts_at,
        ends_at=subject.ends_at,
        now=NOW,
    )


def _report(subject: Subject, qsos: list[ReportQso]) -> bytes:
    return write_stats_report(subject, qsos, _stats(subject, qsos), NOW)


def _log(subject: Subject, qsos: list[ReportQso]) -> bytes:
    return write_log_report(subject, qsos, _stats(subject, qsos).standings, NOW)


def test_every_qso_is_listed_once_across_the_pages() -> None:
    """A long log runs on over as many pages as it needs, and loses nothing."""
    calls = [f"K{n % 10}{chr(65 + n // 26 % 26)}{chr(65 + n % 26)}{n // 676}" for n in range(700)]
    data = _log(_wfd(), [_qso(c, n * 2) for n, c in enumerate(calls)])
    shown = pages(data)
    listed = [piece for page in shown for piece in page if piece in set(calls)]
    assert listed == calls
    assert shown[-1][-1] == f"Page {len(shown)} of {len(shown)}"
    # Every page of the list names its columns.
    assert all("Call" in page and "Section" in page for page in shown)


def test_a_qso_that_does_not_count_is_listed_and_says_why() -> None:
    """Dupes and the rest stay in the list, marked; the totals leave them out."""
    qsos = [
        _qso("W1EARLY", -30),
        _qso("W1AW", 1),
        _qso("W1AW", 5),
        _qso("K1WARC", 6, BAND="30m"),
        _qso("K1GOTA", 7, STATION_CALLSIGN="K0GOT"),
        _qso("PR3TND", 8, APP_LOGLAB_PRETEND="Y"),
    ]
    pieces = text(_log(_wfd(), qsos))

    def after(call: str) -> str:
        row = pieces[pieces.index(call) :]
        return row[row.index("CT") + 1]

    assert after("W1EARLY") == "outside the hours"
    assert pieces[len(pieces) - 1 - pieces[::-1].index("W1AW") :][4:6] == ["CT", "dupe"]
    assert after("K1WARC") == "doesn't count"
    assert after("K1GOTA") == "as K0GOT"
    assert after("PR3TND") == "pretend"
    assert "1 dupe, 1 outside the hours, 1 that don't count" in text(_report(_wfd(), qsos))


def test_the_score_and_objectives_are_the_engines() -> None:
    """The report shows the numbers it is given, with how they came about."""
    goals = Goals(4, 4, 16, (Goal("Away from home", 3, earned=True), Goal("QRP", 4, earned=False)))
    pieces = text(_report(_wfd(goals=goals), [_qso("W1AW", 1), _qso("K1ABC", 2)]))
    assert {"16", "4 points x 4", "Away from home", "1 of 2"} <= set(pieces)
    assert "QRP" not in pieces


def test_a_practice_operation_says_so_on_every_page() -> None:
    """Nobody can take a practice report for a record of real contacts (XX)."""
    for write in (_report, _log):
        data = write(_wfd(practice=True), [_qso("W1AW", 1)])
        assert any(piece.startswith("Practice:") for piece in pages(data)[0])
        assert all("PRACTICE" in page for page in pages(data))
    assert "PRACTICE" not in text(_report(_wfd(), [_qso("W1AW", 1)]))


def test_the_map_shows_only_places_the_log_gives() -> None:
    """A QSO with no grid is said to be off the map, not put somewhere likely (XX)."""
    mine = Subject(title="K9KSU's QSOs", call="K9KSU")
    placed = _qso("DL1ABC", 1, GRIDSQUARE="JO31", MY_GRIDSQUARE="EM18", COUNTRY="Germany")
    unplaced = _qso("JA1ABC", 2, COUNTRY="Japan")
    pieces = text(_report(mine, [placed, unplaced]))
    assert "Where the stations were" in pieces
    assert any("1 QSO has neither." in p for p in pieces)
    assert "Farthest" in pieces
    pieces = text(_report(mine, [unplaced]))
    assert "Where the stations were" not in pieces
    assert "Farthest" not in pieces


@pytest.mark.parametrize(
    ("overlay_id", "field", "value", "heading", "tally"),
    [
        ("wfd", "ARRL_SECT", "KS", "Sections worked", "1 of 85"),
        ("cq-ww-cw", "CQZ", "14", "CQ zones worked", "1 of 40"),
        ("iaru-hf", "ITUZ", "28", "ITU zones worked", "1 of 90"),
    ],
)
def test_the_map_is_the_one_the_contest_calls_for(
    overlay_id: str, field: str, value: str, heading: str, tally: str
) -> None:
    """Sections for Winter Field Day, zones for the zone contests (III)."""
    subject = Subject(title="A contest", call="K9KSU", overlay=overlay(overlay_id))
    pieces = text(_report(subject, [_qso("DL1ABC", 1, **{field: value})]))
    assert {heading, tally} <= set(pieces)


@pytest.mark.parametrize(
    ("days", "heading"),
    [
        (1, "QSOs per hour"),
        (20, "QSOs per day"),
        (400, "QSOs per month"),
        (4000, "QSOs per year"),
    ],
)
def test_the_chart_counts_by_what_suits_the_time_covered(days: int, heading: str) -> None:
    """A weekend by the hour, a life's log by the year."""
    mine = Subject(title="K9KSU's QSOs", call="K9KSU")
    qsos = [_qso("W1AW", n * days * 1440 / 9) for n in range(10)]
    assert heading in text(_report(mine, qsos))


def test_a_log_with_nothing_or_no_times_still_makes_a_report() -> None:
    """There is always a first page."""
    mine = Subject(title="K9KSU's QSOs", call="K9KSU")
    assert "0" in pages(_report(mine, []))[0]
    assert "No QSOs" in text(_log(mine, []))
    timeless = ReportQso({"CALL": "W1AW"}, None, "K9KSU")
    assert {"W1AW", "No time logged"} <= set(text(_log(mine, [timeless])))
    assert "1" in text(_report(mine, [timeless]))


def test_with_two_operators_there_are_three_pages_and_a_competition() -> None:
    """The station, the operators against each other, then the map."""
    qsos = [
        _qso("W1AW", 1, OPERATOR="K9KSU"),
        _qso("K1ABC", 2, OPERATOR="K9KSU", MODE="SSB"),
        _qso("N0XYZ", 3, OPERATOR="W0XYZ", ARRL_SECT="KS"),
    ]
    station, operators, places = pages(_report(_wfd(), qsos))
    assert "QSOs per hour" in station
    assert "When each band was busy" in station
    assert {"Leaderboard", "The race", "Who was on when", "Top of the pile"} <= set(operators)
    assert "then W0XYZ, 1 QSO" in operators
    assert "Sections worked" in places


def test_on_your_own_there_are_personal_bests_and_nobody_to_beat() -> None:
    """One operator gets their own bests with the map."""
    station, rest = pages(_report(_wfd(), [_qso("W1AW", 1), _qso("K1ABC", 2)]))
    assert "Operators" not in station
    assert {"Personal bests", "Sections worked"} <= set(rest)
    assert "Leaderboard" not in rest


def test_a_country_worked_out_from_the_call_is_said_to_be() -> None:
    """The reports never pass an inference off as something received (XX)."""
    mine = Subject(title="K9KSU's QSOs", call="K9KSU")
    told = _qso("JA1ABC", 1, COUNTRY="JAPAN")
    guessed = _qso("DL1ABC", 2, COUNTRY="GERMANY", APP_LOGLAB_FROM_CALL="COUNTRY DXCC")
    said = "Slanted gray: LabLog worked it out from the call; nobody sent it."
    assert said in text(_log(mine, [told, guessed]))
    assert said not in text(_log(mine, [told]))
    assert "LabLog worked out the country from the call for 1 QSO." in text(
        _report(mine, [told, guessed])
    )
