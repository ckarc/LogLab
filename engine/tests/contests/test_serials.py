# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Serial numbering in contest templates: scopes, conditions and either-kind boxes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from loglab_engine.adif import Field, Record
from loglab_engine.contests import exchange_problems, overlays, sent_problems
from loglab_engine.contests.overlay import Overlay, Serial, holds, overlay
from loglab_engine.contests.stamp import Station, stamp
from loglab_engine.serials.scope import ScopeError, scope_of

NOON = datetime(2027, 11, 6, 12, 0, tzinfo=UTC)


def _with_serial(serial: dict[str, Any]) -> Overlay:
    """Sweepstakes CW, numbered as ``serial`` says."""
    base = overlay("arrl-ss-cw")
    assert base is not None
    raw = base.model_dump(mode="json")
    raw["exchange"]["serial"] = serial
    return Overlay.model_validate(raw, strict=False)


@pytest.mark.parametrize(
    ("serial", "scope"),
    [
        ({"scope": "global"}, "all"),
        ({"scope": "band"}, "band 20m"),
        ({"scope": "mode"}, "mode CW"),
        ({"scope": "band_mode"}, "band 20m CW"),
        ({"scope": "transmitter"}, "position fl-2"),
        ({"scope": "session", "sessions": ["00:00", "12:00"]}, "session 2027-11-06 12:00"),
    ],
)
def test_each_scope_names_its_own_sequence(serial: dict[str, Any], scope: str) -> None:
    """The template says how numbers are grouped; the scope names the group."""
    found = _with_serial(serial)
    fields = {"BAND": "20m", "MODE": "CW"}
    assert scope_of(found, fields, position="fl-2", when=NOON) == scope


def test_a_session_before_the_days_first_start_is_still_yesterdays() -> None:
    """A period runs on past midnight until the next start time."""
    found = _with_serial({"scope": "session", "sessions": ["06:00", "18:00"]})
    early = datetime(2027, 11, 7, 2, 0, tzinfo=UTC)
    assert scope_of(found, {}, position="fl-1", when=early) == "session 2027-11-06 18:00"


def test_a_band_scope_needs_a_band_that_counts() -> None:
    """Without a counting band there is no sequence to number in."""
    found = _with_serial({"scope": "band"})
    with pytest.raises(ScopeError):
        scope_of(found, {"BAND": "60m", "MODE": "CW"}, position="fl-1", when=NOON)
    with pytest.raises(ScopeError):
        scope_of(found, {"MODE": "CW"}, position="fl-1", when=NOON)


def test_no_serial_means_no_scope() -> None:
    """Winter Field Day numbers nothing."""
    wfd = overlay("wfd")
    assert wfd is not None
    with pytest.raises(ScopeError):
        scope_of(wfd, {}, position="fl-1", when=NOON)


@pytest.mark.parametrize(
    "serial",
    [
        {"scope": "session"},
        {"scope": "global", "sessions": ["00:00"]},
        {"scope": "session", "sessions": ["12:00", "00:00"]},
        {"scope": "global", "blocks": 21},
        {"scope": "per year"},
    ],
)
def test_bad_serial_settings_are_refused(serial: dict[str, Any]) -> None:
    """Principle XII: a template that doesn't make sense isn't loaded."""
    with pytest.raises(ValueError, match="validation error"):
        _with_serial(serial)


def test_only_some_shipped_contests_number_their_qsos() -> None:
    """Sweepstakes always; 10 m and RTTY Roundup only from DX; Field Days never."""
    numbered = {o.id for o in overlays() if o.exchange is not None and o.exchange.serial}
    assert numbered == {"arrl-ss-cw", "arrl-ss-ssb", "arrl-10", "arrl-rtty"}
    for ident in ("arrl-10", "arrl-rtty"):
        found = overlay(ident)
        assert found is not None
        assert found.exchange is not None
        assert found.exchange.numbered({"side": "DX"})
        assert not found.exchange.numbered({"side": "WVE", "state": "KS"})
        assert found.exchange.serial is not None
        assert found.exchange.serial.blocks == 0


def test_holds() -> None:
    """No condition always holds; otherwise every named part must match."""
    assert holds(None, {})
    assert holds({"side": ("DX",)}, {"side": "dx"})
    assert not holds({"side": ("DX",)}, {"side": "WVE"})
    assert not holds({"side": ("DX",)}, {})


def test_an_either_box_logs_what_its_value_is() -> None:
    """10 m rules 4.2-4.3: a state from W/VE, a serial number from DX, in one box."""
    ten = overlay("arrl-10")
    assert ten is not None
    assert ten.exchange is not None
    part = ten.exchange.received[-1]
    state, serial = part.kind_of("KS"), part.kind_of("123")
    assert state is not None
    assert serial is not None
    assert (state.field, serial.field) == ("STATE", "SRX")
    assert part.kind_of("K5") is None
    assert exchange_problems(ten, {"RST_RCVD": "599", "STATE": "KS"}) == ()
    assert exchange_problems(ten, {"RST_RCVD": "599", "SRX": "42"}) == ()
    missing = exchange_problems(ten, {"RST_RCVD": "599"})
    assert [p.message for p in missing] == ["State or serial is missing."]
    bad = exchange_problems(ten, {"RST_RCVD": "599", "SRX": "0"})
    assert [p.field for p in bad] == ["SRX"]


def test_a_sent_part_applies_only_when_its_condition_holds() -> None:
    """A DX station sends no state, so none is asked for; a W/VE station must give one."""
    ten = overlay("arrl-10")
    assert ten is not None
    assert sent_problems(ten, {"side": "DX"}) == ()
    assert [p.field for p in sent_problems(ten, {"side": "WVE"})] == ["state"]


def test_stamp_logs_the_serial_number_in_stx() -> None:
    """The number the serial number engine handed out goes in STX (Sweepstakes 4.1)."""
    ss = overlay("arrl-ss-cw")
    assert ss is not None
    station = Station(
        station_call="W0CY",
        operator="K9KSU",
        sent={"precedence": "M", "check": "98", "section": "KS"},
        serial=42,
    )
    record = stamp(Record((Field("CALL", "W1AW"),)), ss, station)
    fields = {f.name: f.value for f in record.fields}
    assert fields["STX"] == "42"
    assert fields["STX_STRING"] == "M 98 KS"
    unnumbered = stamp(Record((Field("CALL", "W1AW"),)), ss, Station("W0CY", "K9KSU", {}, None))
    assert "STX" not in {f.name for f in unnumbered.fields}


def test_wfd_is_not_numbered() -> None:
    """Winter Field Day's exchange (class and section) has no serial number."""
    wfd = overlay("wfd")
    assert wfd is not None
    assert wfd.exchange is not None
    assert wfd.exchange.serial is None
    assert not wfd.exchange.numbered({"class": "2O", "section": "KS"})


def test_serial_defaults() -> None:
    """One sequence for the whole operation, no blocks, for every station."""
    serial = Serial()
    assert (serial.scope, serial.blocks, serial.when) == ("global", 0, None)
