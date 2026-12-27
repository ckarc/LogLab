# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Cabrillo files, checked against the published examples and the version 3 specification (IV)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from loglab_engine.contests import Overlay, overlay, overlays
from loglab_engine.contests.cabrillo import (
    CabrilloError,
    CabrilloFile,
    Entered,
    Entry,
    LoggedQso,
    frequency,
    layout_of,
    mode_code,
    write_cabrillo,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


def _overlay(overlay_id: str) -> Overlay:
    found = overlay(overlay_id)
    assert found is not None
    return found


def _qso(
    when: str, call: str, band: str, mode: str, operator: str = "K9KSU", **more: str
) -> LoggedQso:
    made = datetime.strptime(when, "%Y-%m-%d %H%M").replace(tzinfo=UTC)
    fields = {"CALL": call, "BAND": band, "MODE": mode, "OPERATOR": operator, **more}
    return LoggedQso(uuid.uuid4(), fields, made, operator)


def _lines(made: CabrilloFile, tag: str) -> list[str]:
    """The lines with ``tag``, runs of spaces made one, as sponsors read them."""
    return [" ".join(x.split()) for x in made.text.split("\r\n") if x.startswith(f"{tag}:")]


WFD_SENT = {"class": "3O", "section": "AL"}


def _wfd(*qsos: LoggedQso, entry: Entry | None = None, op: Entered | None = None) -> CabrilloFile:
    return write_cabrillo(
        _overlay("wfd"),
        op or Entered(WFD_SENT),
        qsos,
        entry or Entry(call="K4SCO", categories={"power": "LOW"}),
    )


N2WFD = {"CLASS": "1H", "ARRL_SECT": "WI", "FREQ": "14.070"}


def test_winter_field_day_matches_the_example_in_its_rules() -> None:
    """The 2027 rules' own example log comes out line for line."""
    made = _wfd(
        _qso("2027-01-24 1701", "W4NRR", "10m", "CW", "W0MET", CLASS="2M", ARRL_SECT="MO"),
        _qso("2027-01-23 2131", "N2WFD", "20m", "MFSK", "KY4LV", **N2WFD),
        entry=Entry(
            call="k4sco",
            categories={"power": "LOW"},
            claimed_score=1312,
            club="Jackson County Amateur Radio",
            name="Fred Hampton",
            email="fred@example.com",
        ),
    )
    text = made.text
    assert text.startswith("START-OF-LOG: 3.0\r\n")
    assert text.endswith("\r\nEND-OF-LOG: \r\n")
    for line in (
        "LOCATION: AL",
        "CALLSIGN: K4SCO",
        "CLUB: Jackson County Amateur Radio",
        "CONTEST: WFD",
        "CATEGORY-POWER: LOW",
        "CLAIMED-SCORE: 1312",
        "OPERATORS: KY4LV, W0MET",
        "NAME: Fred Hampton",
        "X-EXCHANGE: 3O",
        "EMAIL: fred@example.com",
    ):
        assert f"\r\n{line}\r\n" in text
    assert _lines(made, "QSO") == [
        "QSO: 14070 DG 2027-01-23 2131 K4SCO 3O AL N2WFD 1H WI",
        "QSO: 28000 CW 2027-01-24 1701 K4SCO 3O AL W4NRR 2M MO",
    ]
    assert (made.qsos, made.left_out, made.problems) == (2, 0, ())


def test_sweepstakes_matches_arrls_template() -> None:
    """ARRL's tutorial: number, precedence, check and section after each call."""
    qso = _qso(
        "2009-11-07 2100",
        "K8MM",
        "20m",
        "CW",
        STX="1",
        STX_STRING="M 38 CT",
        SRX="1",
        PRECEDENCE="Q",
        CHECK="92",
        ARRL_SECT="MI",
    )
    made = write_cabrillo(
        _overlay("arrl-ss-cw"),
        Entered({"precedence": "M", "check": "38", "section": "CT"}),
        [qso],
        Entry(
            call="W1AW",
            categories={
                "operator": "MULTI-OP",
                "transmitter": "ONE",
                "assisted": "ASSISTED",
                "power": "HIGH",
                "station": "FIXED",
            },
        ),
    )
    assert _lines(made, "QSO") == ["QSO: 14000 CW 2009-11-07 2100 W1AW 1 M 38 CT K8MM 1 Q 92 MI"]
    # What the contest has only one of is filled in without asking.
    assert _lines(made, "CATEGORY-BAND") == ["CATEGORY-BAND: ALL"]
    assert _lines(made, "CATEGORY-MODE") == ["CATEGORY-MODE: CW"]


SINGLE = {"operator": "SINGLE-OP", "assisted": "NON-ASSISTED", "power": "LOW"}


@pytest.mark.parametrize(
    ("overlay_id", "sent", "extra", "mode", "fields", "expected"),
    [
        (
            "cq-ww-cw",
            {"zone": "4"},
            {"band": "ALL"},
            "CW",
            {"RST_SENT": "599", "RST_RCVD": "599", "CQZ": "5", "FREQ": "14.0255"},
            "QSO: 14025 CW 2026-11-28 0001 K9KSU 599 04 N0CALL 599 05",
        ),
        (
            "iaru-hf",
            {"zone": "7"},
            {"mode": "MIXED", "station": "FIXED"},
            "SSB",
            {"RST_SENT": "59", "RST_RCVD": "59", "ITUZ": "DARC", "MY_ITU_ZONE": "7"},
            "QSO: 14000 PH 2026-11-28 0001 K9KSU 59 07 N0CALL 59 DARC",
        ),
        (
            "arrl-rtty",
            {"side": "WVE", "state": "KS"},
            {},
            "RTTY",
            {"RST_SENT": "599", "RST_RCVD": "599", "SRX": "123"},
            "QSO: 14000 RY 2026-11-28 0001 K9KSU 599 KS N0CALL 599 123",
        ),
        (
            "arrl-rtty",
            {"side": "DX"},
            {},
            "RTTY",
            {"RST_SENT": "599", "RST_RCVD": "599", "STATE": "CT", "STX_STRING": "7"},
            "QSO: 14000 RY 2026-11-28 0001 K9KSU 599 7 N0CALL 599 CT",
        ),
    ],
)
def test_each_contest_writes_its_own_exchange(  # noqa: PLR0913, PLR0917 - one row of the table
    overlay_id: str,
    sent: Mapping[str, str],
    extra: dict[str, str],
    mode: str,
    fields: dict[str, str],
    expected: str,
) -> None:
    """Zones have two digits; a state or a serial number goes in the same column."""
    qso = _qso("2026-11-28 0001", "N0CALL", "20m", mode, **fields)
    entry = Entry(call="K9KSU", location="KS", categories={**SINGLE, **extra})
    made = write_cabrillo(_overlay(overlay_id), Entered(sent), [qso], entry)
    assert _lines(made, "QSO") == [expected]
    assert _lines(made, "LOCATION") == ["LOCATION: KS"]


def test_a_qso_that_cant_count_is_marked_and_named_never_dropped() -> None:
    """Each is an X-QSO line with its reason; what is missing is never made up (XX)."""
    op = Entered(
        WFD_SENT,
        starts_at=datetime(2027, 1, 23, 16, tzinfo=UTC),
        ends_at=datetime(2027, 1, 24, 21, 59, tzinfo=UTC),
    )
    made = _wfd(
        _qso("2027-01-23 1559", "W1EARLY", "20m", "CW", **N2WFD),
        _qso("2027-01-23 1600", "W1OK", "20m", "CW", **N2WFD),
        _qso("2027-01-23 1601", "W1NOSEC", "20m", "CW", CLASS="1H"),
        _qso("2027-01-23 1602", "W1WARC", "30m", "CW", CLASS="1H", ARRL_SECT="WI"),
        _qso("2027-01-23 1603", "W1FT8", "20m", "FT8", **N2WFD),
        _qso("2027-01-23 1604", "W1DEMO", "20m", "CW", APP_LOGLAB_PRETEND="Y", **N2WFD),
        LoggedQso(uuid.uuid4(), {"CALL": "W1NOTIME", "BAND": "20m"}, None, "K9KSU"),
        op=op,
    )
    assert [x.split()[8] for x in _lines(made, "QSO")] == ["W1OK"]
    assert len(_lines(made, "X-QSO")) == 5
    assert (made.qsos, made.left_out) == (1, 6)
    why = {p.call: p.message for p in made.problems}
    assert why["W1NOSEC"] == "missing: Section"
    assert "hours" in why["W1EARLY"]
    assert "pretend" in why["W1DEMO"]
    assert why["W1NOTIME"] == "no date or time"
    assert all(p.left_out for p in made.problems)
    assert "X-QSO: 14070 CW 2027-01-23 1601 K4SCO 3O AL W1NOSEC 1H ?".replace(
        "14070", "14000"
    ) in _lines(made, "X-QSO")


def test_a_dupe_stays_and_an_odd_exchange_is_kept_as_copied_but_named() -> None:
    """Sponsors want dupes left in, and a miscopied section is the log's, not ours to fix."""
    odd = {**N2WFD, "ARRL_SECT": "ZZ"}
    made = _wfd(
        _qso("2027-01-23 1700", "N2WFD", "20m", "CW", **N2WFD),
        _qso("2027-01-23 1800", "N2WFD", "20m", "CW", **N2WFD),
        _qso("2027-01-23 1900", "K1ZZ", "20m", "CW", **odd),
    )
    assert made.qsos == 3
    assert _lines(made, "QSO")[2].endswith("K1ZZ 1H ZZ")
    (problem,) = made.problems
    assert (problem.call, problem.left_out) == ("K1ZZ", False)


def test_sent_reports_are_filled_only_when_the_entrant_says_so() -> None:
    """A blank sent report may be filled on the entrant's word; a received one never is (XX)."""
    contest = _overlay("cq-ww-ssb")
    op = Entered({"zone": "4"})
    qsos = [
        _qso("2026-10-24 0001", "K1A", "20m", "SSB", RST_RCVD="59", CQZ="5"),
        _qso("2026-10-24 0002", "K1B", "20m", "SSB", CQZ="5"),
    ]
    entry = Entry(call="K9KSU", location="ks", categories={**SINGLE, "band": "ALL"})
    assert write_cabrillo(contest, op, qsos, entry).qsos == 0
    filled = Entry(
        call="K9KSU", location="ks", categories={**SINGLE, "band": "ALL"}, fill_reports=True
    )
    made = write_cabrillo(contest, op, qsos, filled)
    assert _lines(made, "QSO") == ["QSO: 14000 PH 2026-10-24 0001 K9KSU 59 04 K1A 59 05"]
    assert [(p.call, p.message) for p in made.problems] == [("K1B", "missing: Report")]


def test_the_gota_station_has_its_own_file() -> None:
    """Field Day's GOTA station has its own call, so its QSOs go in its own file."""
    field_day = _overlay("arrl-fd")
    op = Entered({"class": "3A", "section": "KS"})
    more = {"CLASS": "2A", "ARRL_SECT": "CT"}
    qsos = [
        _qso("2027-06-26 1800", "W1AW", "20m", "CW", STATION_CALLSIGN="W0CK", **more),
        _qso("2027-06-26 1801", "K1ABC", "2m", "FM", STATION_CALLSIGN="K0GTA", **more),
    ]
    club = write_cabrillo(field_day, op, qsos, Entry(call="W0CK"))
    gota = write_cabrillo(field_day, op, qsos, Entry(call="K0GTA"))
    assert _lines(club, "QSO") == ["QSO: 14000 CW 2027-06-26 1800 W0CK 3A KS W1AW 2A CT"]
    assert _lines(gota, "QSO") == ["QSO: 144 FM 2027-06-26 1801 K0GTA 3A KS K1ABC 2A CT"]
    assert any("another callsign" in n for n in club.notes)


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (Entry(call="K9KSU", location="KS"), "Choose the operators"),
        (Entry(call="K9KSU", categories={**SINGLE, "band": "ALL"}), "section"),
        (Entry(call="K9KSU", location="QQ", categories={**SINGLE, "band": "ALL"}), "QQ"),
        (Entry(call="K9KSU", location="KS", categories={**SINGLE, "band": "6M"}), "6M"),
        (Entry(call="K9KSU", location="KS", categories={"shoe": "9"}), "shoe"),
    ],
)
def test_a_header_that_isnt_whole_is_refused(entry: Entry, message: str) -> None:
    """Nothing is guessed for the entrant: a missing or wrong category is asked for."""
    with pytest.raises(CabrilloError, match=message):
        write_cabrillo(_overlay("cq-ww-cw"), Entered({"zone": "4"}), [], entry)


def test_a_number_of_transmitters_is_asked_only_of_multi_operators() -> None:
    """A leftover answer to a question that no longer applies is left out."""
    single = {**SINGLE, "band": "ALL", "transmitter": "TWO"}
    entry = Entry(call="K9KSU", location="KS", categories=single)
    made = write_cabrillo(_overlay("cq-ww-cw"), Entered({"zone": "4"}), [], entry)
    assert _lines(made, "CATEGORY-TRANSMITTER") == []
    multi = Entry(call="K9KSU", location="KS", categories={**single, "operator": "MULTI-OP"})
    made = write_cabrillo(_overlay("cq-ww-cw"), Entered({"zone": "4"}), [], multi)
    assert _lines(made, "CATEGORY-TRANSMITTER") == ["CATEGORY-TRANSMITTER: TWO"]
    assert any("two transmitters" in n for n in made.notes)


def test_header_text_can_never_add_a_line() -> None:
    """A line break in a header value doesn't start a line of its own, and accents are dropped."""
    made = _wfd(
        entry=Entry(
            call="K4SCO",
            categories={"power": "LOW"},
            club="Club\r\nQSO: 14000 CW",
            name="Søren Müller",
            comments="word " * 60,
        )
    )
    assert _lines(made, "QSO") == []
    assert _lines(made, "NAME") == ["NAME: Soren Muller"]
    assert made.text.isascii()
    assert len(_lines(made, "SOAPBOX")) > 1
    assert all(len(x) <= 75 for x in _lines(made, "SOAPBOX"))


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"FREQ": "7.0305"}, "7030"),
        ({"BAND": "80m"}, "3500"),
        ({"BAND": "20m", "FREQ": "7.030"}, "14000"),
        ({"BAND": "23cm", "FREQ": "1296.1"}, "1.2G"),
        ({"BAND": "2M"}, "144"),
        ({"BAND": "20m", "FREQ": "nan"}, "14000"),
        ({"BAND": "20m", "FREQ": "inf"}, "14000"),
        ({}, None),
    ],
)
def test_frequencies_are_khz_on_hf_and_band_codes_above(
    fields: dict[str, str], expected: str | None
) -> None:
    """As the specification lists them; a frequency outside its band is not believed."""
    assert frequency(fields) == expected


def test_modes_are_cabrillos_five() -> None:
    """CW, PH, FM, RY and DG are the only modes."""
    modes = ("CW", "SSB", "AM", "FM", "RTTY", "FT8", "MFSK")
    assert [mode_code(m) for m in modes] == ["CW", "PH", "PH", "FM", "RY", "DG", "DG"]


def test_every_shipped_contest_says_how_its_file_is_written() -> None:
    """Every contest overlay has a layout of its own; nothing else has one."""
    for found in overlays():
        assert (found.cabrillo is not None) == found.is_contest, found.id
        assert (layout_of(found) is not None) == found.is_contest, found.id


def test_an_overlay_made_in_the_editor_still_gets_a_file() -> None:
    """Without a layout the exchange is written in the overlay's order, and the entrant is told."""
    own = _overlay("wfd").model_copy(update={"cabrillo": None})
    made = write_cabrillo(
        own,
        Entered(WFD_SENT),
        [_qso("2027-01-23 2131", "N2WFD", "20m", "CW", **N2WFD)],
        Entry(call="K4SCO"),
    )
    assert _lines(made, "QSO") == ["QSO: 14070 CW 2027-01-23 2131 K4SCO 3O AL N2WFD 1H WI"]
    assert any("Check it against" in n for n in made.notes)


def test_everyday_logging_has_no_cabrillo_file() -> None:
    """Only a contest has one."""
    with pytest.raises(CabrilloError, match="not a contest"):
        write_cabrillo(_overlay("everyday"), Entered({}), [], Entry(call="K9KSU"))
