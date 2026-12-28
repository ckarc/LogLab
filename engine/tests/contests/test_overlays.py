# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Overlay files: shipped as data, parsed strictly, refused whole when wrong (III, XII)."""

from __future__ import annotations

import json
import re
from importlib.resources import files

import pytest

from loglab_engine.contests import EVERYDAY, Overlay, OverlayError, overlay, overlays, parse
from loglab_engine.rig import BANDS


def test_the_shipped_overlays_are_everyday_then_the_field_days() -> None:
    """Everyday comes first; the two Field Days are the first contests."""
    ids = [o.id for o in overlays()]
    assert ids[0] == EVERYDAY
    assert set(ids) >= {"everyday", "arrl-fd", "wfd"}


def test_everyday_is_not_a_contest() -> None:
    """Everyday logging has no contest, no exchange, and no dupe rule."""
    everyday = overlay(EVERYDAY)
    assert everyday is not None
    assert not everyday.is_contest
    assert everyday.dupes is None
    assert everyday.exchange is None


@pytest.mark.parametrize(("overlay_id", "contest_id"), [("arrl-fd", "ARRL-FD"), ("wfd", "WFD")])
def test_each_field_day_names_its_rules_and_counts_by_band_and_mode(
    overlay_id: str, contest_id: str
) -> None:
    """Both Field Days count a station once per band per mode, and cite where that is written."""
    found = overlay(overlay_id)
    assert found is not None
    assert found.contest_id == contest_id
    assert found.dupes is not None
    assert found.dupes.per == ("band", "mode")
    assert found.rules is not None
    assert found.rules.url.startswith("https://")
    assert "CALL" in found.entry.fields


@pytest.mark.parametrize(
    ("overlay_id", "contest_id", "per", "zone_field"),
    [
        ("cq-ww-ssb", "CQ-WW-SSB", ("band",), "CQZ"),
        ("cq-ww-cw", "CQ-WW-CW", ("band",), "CQZ"),
        ("iaru-hf", "IARU-HF", ("band", "mode"), "ITUZ"),
        ("arrl-ss-cw", "ARRL-SS-CW", (), None),
        ("arrl-ss-ssb", "ARRL-SS-SSB", (), None),
    ],
)
def test_the_zone_and_sweepstakes_contests_follow_their_rules(
    overlay_id: str, contest_id: str, per: tuple[str, ...], zone_field: str | None
) -> None:
    """CQ WW counts once per band, IARU once per band and mode, Sweepstakes once at all.

    The zone contests receive the zone in the ADIF field their map counts.
    """
    found = overlay(overlay_id)
    assert found is not None
    assert found.contest_id == contest_id
    assert found.dupes is not None
    assert found.dupes.per == per
    assert found.rules is not None
    assert found.rules.url.startswith("https://")
    assert found.bands is not None
    assert found.bands.allowed == ("160m", "80m", "40m", "20m", "15m", "10m")
    assert found.exchange is not None
    fields = {p.field for p in found.exchange.received}
    if zone_field is None:
        assert any(p.sections for p in found.exchange.received)
    else:
        assert zone_field in fields
        assert zone_field in found.entry.fields
    # Their points depend on continent or zone, not mode group, so no score is shown.
    assert found.stats is not None
    assert "score" not in found.stats.show
    assert ("sections" in found.stats.show) == (zone_field is None)


def test_a_single_mode_contest_does_not_count_the_other_modes() -> None:
    """CQ WW CW counts CW only; the SSB weekend counts phone only."""
    cw = overlay("cq-ww-cw")
    ssb = overlay("cq-ww-ssb")
    assert cw is not None
    assert ssb is not None
    assert cw.modes is not None
    assert ssb.modes is not None
    assert cw.modes.group("CW", None) == "CW"
    assert cw.modes.group("SSB", None) is None
    assert cw.modes.group("RTTY", None) is None
    assert ssb.modes.group("SSB", "USB") == "Phone"
    assert ssb.modes.group("CW", None) is None
    assert ssb.modes.group("FT8", None) is None


def _minimal(**changes: object) -> dict[str, object]:
    raw: dict[str, object] = {
        "format": 1,
        "id": "test",
        "name": "Test",
        "summary": "A test overlay.",
        "entry": {"fields": ["CALL"]},
    }
    raw.update(changes)
    return raw


def _bytes(raw: dict[str, object]) -> bytes:
    return json.dumps(raw).encode()


def test_a_minimal_overlay_parses() -> None:
    """An overlay needs only its id, name, summary and the fields it asks for."""
    assert parse(_bytes(_minimal()), "test.json").name == "Test"


@pytest.mark.parametrize(
    "raw",
    [
        _minimal(surprise=True),
        _minimal(entry={"fields": ["NAME"]}),
        _minimal(entry={"fields": ["CALL", "CALL"]}),
        _minimal(entry={"fields": ["CALL"], "store_after": "NAME"}),
        _minimal(contest_id="TEST"),
        _minimal(dupes={"per": ["band"], "rule": "x"}),
        _minimal(id="Bad Id"),
        _minimal(format=2),
    ],
    ids=[
        "unknown key",
        "no call",
        "field twice",
        "store after a field it lacks",
        "half a contest",
        "dupes, no contest",
        "id",
        "format",
    ],
)
def test_an_overlay_that_is_not_whole_is_refused(raw: dict[str, object]) -> None:
    """A wrong overlay is refused, never half-loaded (Principle XII)."""
    with pytest.raises(OverlayError):
        parse(_bytes(raw), "test.json")


def test_the_store_button_can_follow_any_field_new_qso_asks_for() -> None:
    """Tab can reach Store QSO straight after the exchange, before the rest."""
    raw = _minimal(entry={"fields": ["CALL", "NAME", "COMMENT"], "store_after": "NAME"})
    assert parse(_bytes(raw), "test.json").entry.store_after == "NAME"
    assert parse(_bytes(_minimal()), "test.json").entry.store_after is None


def test_an_overlay_must_be_named_after_its_id() -> None:
    """The file name and the id agree, so two files can't claim one id."""
    with pytest.raises(OverlayError, match="named after its id"):
        parse(_bytes(_minimal()), "other.json")


@pytest.mark.parametrize("data", [b"\xff\xfe", b"{", b"[]", b" " * (64 * 1024 + 1)])
def test_an_overlay_file_that_is_not_json_or_too_large_is_refused(data: bytes) -> None:
    """Bad bytes, bad JSON, the wrong shape, or too much of it are all refused."""
    with pytest.raises(OverlayError):
        parse(data, "test.json")


def test_an_exchange_pattern_must_compile() -> None:
    """A pattern that isn't a regular expression is refused when the file loads."""
    fd = overlay("arrl-fd")
    assert fd is not None
    raw = json.loads(fd.model_dump_json())
    raw["id"] = "test"
    raw["exchange"]["received"][0]["pattern"] = "["
    with pytest.raises(OverlayError, match="pattern"):
        parse(_bytes(raw), "test.json")


@pytest.mark.parametrize("found", [o for o in overlays() if o.is_contest], ids=lambda o: o.id)
def test_each_contest_stores_on_tab_out_of_the_last_exchange_box(found: Overlay) -> None:
    """Tab out of the last received exchange box stores the QSO (store_after)."""
    assert found.exchange is not None
    last = found.exchange.received[-1]
    assert found.entry.store_after == (last.field or last.box)


def test_wfd_stores_on_tab_out_of_section() -> None:
    """Winter Field Day stores when Tab leaves Section."""
    found = overlay("wfd")
    assert found is not None
    assert found.entry.store_after == "ARRL_SECT"


def test_no_shipped_overlay_leans_on_live() -> None:
    """Every QSO is stamped when stored now, so no shipped overlay sets ``live``."""
    assert not any(o.entry.live for o in overlays())


def test_winter_field_day_setup_offers_only_what_its_rules_allow() -> None:
    """The class is a count then H, I, O or M; the section list adds MX and DX.

    From the Winter Field Day 2026 rules, V3: Category, Class and Location
    Identifier.
    """
    wfd = overlay("wfd")
    assert wfd is not None
    assert wfd.exchange is not None
    by_key = {p.key: p for p in wfd.exchange.sent}
    klass = by_key["class"]
    assert klass.counted
    assert [c.code for c in klass.choices] == ["H", "I", "O", "M"]
    assert klass.accepts("2O")
    assert klass.accepts("12m")
    assert not klass.accepts("2A")
    assert not klass.accepts("0H")
    section = by_key["section"]
    assert {c.code: c.name for c in section.choices} == {
        "MX": "Mexico",
        "DX": "Outside the US, Canada and Mexico",
    }
    assert section.accepts("KS")
    assert section.accepts("mx")
    assert not section.accepts("ZZ")
    # New QSO offers the same pick lists for what the other station sends.
    received = {p.key: p for p in wfd.exchange.received}
    assert received["class"].counted
    assert received["class"].choices == klass.choices
    assert received["section"].choices == section.choices


def _wfd_with_class(**changes: object) -> dict[str, object]:
    wfd = overlay("wfd")
    assert wfd is not None
    raw = json.loads(wfd.model_dump_json())
    raw["id"] = "test"
    raw["exchange"]["sent"][0].update(changes)
    result: dict[str, object] = raw
    return result


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"choices": []}, "counted part needs choices"),
        ({"choices": [{"code": "A", "name": "Not a class"}]}, "does not pass"),
        (
            {"choices": [{"code": "H", "name": "Home"}, {"code": "H", "name": "Home"}]},
            "only once",
        ),
        ({"counted": False}, "does not pass"),
    ],
)
def test_a_pick_list_must_agree_with_its_part(changes: dict[str, object], message: str) -> None:
    """A pick list can't offer a value the Engine would refuse."""
    with pytest.raises(OverlayError, match=message):
        parse(_bytes(_wfd_with_class(**changes)), "test.json")


def test_the_pick_list_script_is_served() -> None:
    """The set-up form's pick lists load from the Engine, with no internet."""
    web = files("loglab_engine") / "web"
    page = (web / "index.html").read_text(encoding="utf-8")
    assert "/static/picklist.js" in page
    assert "/static/picklist.css" in page
    assert (web / "picklist.js").is_file()
    assert (web / "picklist.css").is_file()


def test_the_qso_navigator_is_served() -> None:
    """Stepping back to fix a QSO, and Space's reports, load from the Engine, with no internet."""
    web = files("loglab_engine") / "web"
    page = (web / "index.html").read_text(encoding="utf-8")
    for name in (
        "navigator.js",
        "navigator.css",
        "reports.js",
        "keyed.js",
        "carried.js",
        "carried.css",
    ):
        assert f"/static/{name}" in page
        assert (web / name).is_file()


def test_typed_frequencies_use_the_engines_band_edges() -> None:
    """A frequency typed in the Call box is put on the band the Engine would say."""
    script = (files("loglab_engine") / "web" / "keyed.js").read_text(encoding="utf-8")
    table = script.partition("const EDGES = {")[2].partition("};")[0]
    edges = {
        band: (round(float(low) * 1000), round(float(high) * 1000))
        for band, low, high in re.findall(r'"([\d.]+c?m)": \[([\d.]+), ([\d.]+)\]', table)
    }
    assert edges == {b: (low, high) for b, low, high in BANDS if b in edges}
    assert {"160m", "40m", "20m", "2m", "70cm"} <= edges.keys()
