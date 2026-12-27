# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Grid squares and parks worked, for the Map box's Grids and Parks tabs."""

from __future__ import annotations

import pytest

from loglab_engine.reference.worked import square, tally_grids, tally_parks


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("EM18", "EM18"),
        ("em18jw", "EM18"),
        (" FN31pr44 ", "FN31"),
        ("EM1", None),
        ("SS00", None),
        ("EM18YY", None),
        ("", None),
    ],
)
def test_a_locator_gives_its_square(text: str, expected: str | None) -> None:
    """Four, six or eight characters; the square is the first four."""
    assert square(text) == expected


def test_grids_count_gridsquare_and_each_vucc_grid_once_per_qso() -> None:
    """A rover on a corner counts in all four squares, and once in the one it also gave."""
    tally = tally_grids(
        {
            ("EM18JW", ""): 3,
            ("EM28", "EM28,EM29,EN28,EN29"): 2,
            ("", ""): 4,
            ("NOWHERE", ""): 1,
        }
    )
    assert tally.worked == {"EM18": 3, "EM28": 2, "EM29": 2, "EN28": 2, "EN29": 2}
    assert tally.unrecognized == {"NOWHERE": 1}
    assert tally.without == 4


def test_parks_come_from_pota_ref_or_sig_info() -> None:
    """A list, with or without @location, any case; SIG_INFO when SIG is POTA."""
    tally = tally_parks(
        {
            ("US-0001", "", ""): 2,
            ("k-0817,K-4566@US-WY", "", ""): 1,
            ("", "POTA", "US-1562"): 1,
            ("", "SOTA", "W0C/FR-001"): 1,
            ("PARK", "", ""): 1,
            ("", "", ""): 5,
        }
    )
    assert tally.worked == {"US-0001": 2, "K-0817": 1, "K-4566": 1, "US-1562": 1}
    assert tally.unrecognized == {"PARK": 1}
    assert tally.without == 6
