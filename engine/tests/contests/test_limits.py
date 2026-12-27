# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The bands and modes an operation takes (WFD 2027 rules v3; ADIF 3.1.6 enumerations)."""

from __future__ import annotations

from loglab_engine.contests.limits import (
    BANDS,
    MODES,
    band_of,
    mode_of,
    offered_bands,
    offered_modes,
    outside,
)
from loglab_engine.contests.overlay import Overlay, overlay


def _wfd() -> Overlay:
    found = overlay("wfd")
    assert found is not None
    return found


def test_winter_field_day_offers_no_warc_bands_or_60m() -> None:
    """WFD 2027 rules: all bands except 12, 17, 30 and 60 meters."""
    bands = offered_bands(_wfd())
    assert not {"60m", "30m", "17m", "12m"} & set(bands)
    assert {"160m", "80m", "40m", "20m", "15m", "10m", "6m", "2m", "1.25m", "70cm"} <= set(bands)


def test_winter_field_day_offers_no_wsjt_modes() -> None:
    """WFD 2027 rules: every mode but the WSJT ones (FT2, FT4, FT8, Q65...)."""
    modes = offered_modes(_wfd())
    assert not {"FT8", "FT4", "FT2", "Q65", "FST4", "JT65", "MSK144", "WSPR"} & set(modes)
    assert {"CW", "SSB", "FM", "AM", "RTTY", "PSK", "OLIVIA", "SSTV", "JS8", "PKT"} <= set(modes)


def test_everyday_offers_every_band_and_mode() -> None:
    """Everyday logging has no rules, so every ADIF band and mode is offered."""
    everyday = overlay("everyday")
    assert everyday is not None
    assert offered_bands(everyday) == BANDS
    assert offered_modes(everyday) == MODES


def test_a_submode_offered_as_a_mode_is_judged_by_itself() -> None:
    """FT4 and JS8 are both MFSK in ADIF; allowing JS8 does not let FT4 in."""
    assert mode_of({"MODE": "MFSK", "SUBMODE": "JS8"}) == "JS8"
    assert mode_of({"MODE": "MFSK", "SUBMODE": "FT4"}) == "FT4"
    assert mode_of({"MODE": "SSB", "SUBMODE": "USB"}) == "SSB"
    assert mode_of({"MODE": "PSK", "SUBMODE": "PSK31"}) == "PSK"
    js8 = ("JS8",)
    assert outside({"BAND": "40m", "MODE": "MFSK", "SUBMODE": "JS8"}, None, js8) is None
    assert outside({"BAND": "40m", "MODE": "MFSK", "SUBMODE": "FT4"}, None, js8) is not None
    assert outside({"MODE": "MFSK", "SUBMODE": "FT4"}, None, ("MFSK",)) is not None


def test_the_band_comes_from_the_frequency_when_missing() -> None:
    """A program that logs only FREQ (MHz) still has its band checked."""
    assert band_of({"FREQ": "7.074"}) == "40m"
    assert band_of({"BAND": "20M"}) == "20m"
    assert band_of({}) is None
    assert outside({"FREQ": "10.136", "MODE": "CW"}, ("40m", "20m"), None) is not None
    assert outside({"MODE": "CW"}, ("40m",), None) == "it has no band"


def test_a_mode_the_rules_leave_out_is_refused_whatever_was_picked() -> None:
    """MFSK is offered for WFD, but MFSK logged as Q65 is still a WSJT mode."""
    wfd = _wfd()
    modes = offered_modes(wfd)
    assert "MFSK" in modes
    why = outside({"BAND": "20m", "MODE": "MFSK", "SUBMODE": "Q65"}, None, modes, wfd)
    assert why is not None
    assert "rules" in why
    assert outside({"BAND": "20m", "MODE": "CW"}, offered_bands(wfd), modes, wfd) is None


def test_no_picks_take_anything() -> None:
    """An operation set up before bands and modes could be picked takes any."""
    assert outside({"BAND": "30m", "MODE": "FT8"}, None, None) is None
