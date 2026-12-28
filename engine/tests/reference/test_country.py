# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""A call's country and zones, worked out from the call, and how they are marked."""

from __future__ import annotations

import pytest

from loglab_engine.adif import Field, Record
from loglab_engine.lotw.tables import tables
from loglab_engine.reference.country import add_place, country_file, home_call, place_of
from loglab_engine.reference.from_call import (
    FROM_CALL_FIELD,
    settle_edit,
    without_worked_out,
    worked_out,
)
from loglab_engine.reference.zones import ZONES


def _record(**fields: str) -> Record:
    return Record(tuple(Field(name, value) for name, value in fields.items()))


@pytest.mark.parametrize(
    ("call", "dxcc", "cq", "itu"),
    [
        ("DL1ABC", 230, 14, 28),
        ("JA1ABC", 339, 25, 45),
        ("VE3XYZ", 1, 4, 4),  # the call area has its own zones
        ("VK6AA", 150, 29, 58),
        ("RA9ABC", 15, 17, 30),
        ("W6XYZ", 291, 3, 6),
        ("IT9ABC", 248, 15, 28),  # Sicily counts apart in some contests, not for DXCC
        ("KH6XX", 110, 31, 61),
        ("KG4AB", 105, 8, 11),  # KG4 and two letters is Guantanamo Bay
        ("KG4ABC", 291, 5, 8),  # KG4 and three is the USA
        ("AD1C", 291, 4, 7),  # listed by the Country Files, not zone 5
        ("dl1abc", 230, 14, 28),
    ],
)
def test_a_call_says_where_it_is(call: str, dxcc: int, cq: int, itu: int) -> None:
    """By its longest known prefix, or the Country Files' entry for the very call."""
    place = place_of(call)
    assert place is not None
    assert (place.dxcc, place.cq_zone, place.itu_zone) == (dxcc, cq, itu)


@pytest.mark.parametrize(
    ("call", "dxcc", "cq"),
    [
        ("VE3/K9KSU", 1, 4),
        ("K9KSU/VE3", 1, 4),
        ("KH6/K9KSU", 110, 31),
        ("F/G3ABC/P", 227, 14),
        ("EA5ABC/8", 29, 33),  # EA8: the Canary Islands
        ("K9KSU/7", 291, 3),
        ("KH6XX/4", 291, 5),  # W4, not KH4 (Midway)
        ("K9KSU/P", 291, 4),
        ("K9KSU/QRP", 291, 4),
        ("LU1ABC/X", 100, 13),
    ],
)
def test_a_portable_call_is_where_it_says(call: str, dxcc: int, cq: int) -> None:
    """The part that names a place decides; /P, /QRP and the like name none."""
    place = place_of(call, license_state="KS" if "K9KSU" in call else None)
    assert place is not None
    assert (place.dxcc, place.cq_zone) == (dxcc, cq)


@pytest.mark.parametrize("call", ["K9KSU/MM", "DL1ABC/AM", "QQ1A", "", "W1AW/", "W1\0AW", "Ä1A"])
def test_a_call_that_does_not_say(call: str) -> None:
    """At sea, in the air, an unknown prefix, or no call at all: nothing is made up."""
    assert place_of(call) is None


def test_the_state_places_a_us_call_better_than_its_number() -> None:
    """K9KSU's 9 says ITU zone 8; Kansas is in 7. The state logged beats the license's."""
    by_number = place_of("K9KSU")
    by_license = place_of("K9KSU", license_state="KS")
    logged = place_of("K9KSU", state="CA", license_state="KS")
    assert by_number is not None
    assert by_license is not None
    assert logged is not None
    assert (by_number.cq_zone, by_number.itu_zone, by_number.basis) == (4, 8, "prefix")
    assert (by_license.cq_zone, by_license.itu_zone, by_license.basis) == (4, 7, "license")
    assert (logged.cq_zone, logged.itu_zone, logged.basis) == (3, 6, "state")


def test_a_us_call_kept_after_moving() -> None:
    """An Alaskan call licensed in Kansas is in the USA; a K1 in Puerto Rico is not."""
    moved = place_of("KL7ZZZ", license_state="KS")
    island = place_of("K1ZZZ", license_state="PR")
    assert moved is not None
    assert island is not None
    assert (moved.dxcc, moved.cq_zone) == (291, 4)
    assert (island.dxcc, island.cq_zone) == (202, 8)


def test_a_state_in_two_zones_is_not_guessed_between() -> None:
    """Missouri is in ITU zones 7 and 8: a 0 call points to 7, a W7 says neither."""
    zero = place_of("W0ZZZ", license_state="MO")
    seven = place_of("W7ZZZ", license_state="MO")
    assert zero is not None
    assert seven is not None
    assert (zero.cq_zone, zero.itu_zone) == (4, 7)
    assert (seven.cq_zone, seven.itu_zone) == (4, None)


def test_a_state_means_nothing_elsewhere() -> None:
    """A German call with CA in its State box is still in Germany."""
    place = place_of("DL1ABC", state="CA")
    assert place is not None
    assert (place.dxcc, place.basis) == (230, "prefix")


def test_the_shipped_table_is_whole() -> None:
    """Every entry names a DXCC entity on the list, still current, and real zones."""
    table = country_file()
    entries = [*table.prefixes.values(), *table.calls.values()]
    assert len({e.dxcc for e in entries}) == 340  # every current entity
    for e in entries:
        assert "(DELETED)" not in tables().dxcc[e.dxcc]
        assert 1 <= e.cq <= ZONES["cq"]
        assert 1 <= e.itu <= ZONES["itu"]
    assert "country-files.com" in table.source


def test_the_home_call() -> None:
    """The license is looked up for the call itself."""
    assert [home_call(c) for c in ("K9KSU", "VE3/K9KSU/P", "k9ksu/7")] == ["K9KSU"] * 3


def test_added_values_are_marked() -> None:
    """The QSO says which of its fields LabLog worked out (Principle XX)."""
    record = add_place(_record(CALL="DL1ABC", CQZ="14"), place_of("DL1ABC"))
    assert record.get("DXCC") == "230"
    assert record.get("COUNTRY") == "FEDERAL REPUBLIC OF GERMANY"
    assert record.get(FROM_CALL_FIELD) == "COUNTRY DXCC ITUZ"
    assert worked_out(record) == {"COUNTRY", "DXCC", "ITUZ"}  # the CQ zone was entered
    assert without_worked_out(record) == _record(CALL="DL1ABC", CQZ="14")


def test_a_received_field_is_never_filled_in() -> None:
    """In CQ WW an empty CQ zone means none was heard, and stays empty."""
    record = add_place(_record(CALL="DL1ABC"), place_of("DL1ABC"), received={"CQZ"})
    assert record.get("CQZ") is None
    assert record.get("ITUZ") == "28"
    assert "CQZ" not in worked_out(record)


@pytest.mark.parametrize("given", [{"DXCC": "291"}, {"COUNTRY": "GERMANY"}])
def test_a_country_already_given_is_taken_at_its_word(given: dict[str, str]) -> None:
    """Zones for one country are never put beside another, nor a name second-guessed."""
    record = _record(CALL="DL1ABC", **given)
    assert add_place(record, place_of("DL1ABC")) == record


def test_an_edit_keeps_the_mark_true() -> None:
    """A changed value is the operator's; a changed call has the rest worked out again."""
    before = add_place(_record(CALL="DL1ABC"), place_of("DL1ABC"))

    def edited(**changes: str) -> Record:
        return Record(
            tuple(Field(f.name, changes.get(f.name, f.value)) for f in before.fields if f.name)
        )

    zone, again = settle_edit(before, edited(CQZ="15"))
    assert not again
    assert zone.get("CQZ") == "15"
    assert worked_out(zone) == {"COUNTRY", "DXCC", "ITUZ"}

    moved, again = settle_edit(before, edited(CALL="JA1ABC", CQZ="26"))
    assert again == {"COUNTRY", "DXCC", "ITUZ"}
    assert moved == _record(CALL="JA1ABC", CQZ="26")

    same, again = settle_edit(before, edited(COMMENT="x"))
    assert (same, again) == (before, frozenset())


def test_an_edit_that_drops_the_mark_gets_it_back() -> None:
    """A client that sends only the fields it knows can't pass an inference off as logged."""
    before = add_place(_record(CALL="DL1ABC"), place_of("DL1ABC"))
    after = Record(tuple(f for f in before.fields if f.name != FROM_CALL_FIELD))
    assert settle_edit(before, after) == (before, frozenset())
