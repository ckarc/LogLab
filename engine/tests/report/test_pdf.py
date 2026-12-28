# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The PDF writer: files a reader can open, and text that comes back as written (IV)."""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest

from loglab_engine.report.pdf import Box, Font, Pdf, Pen

from .reading import pages, text

MADE = datetime(2026, 12, 28, 1, 2, 3, tzinfo=UTC)


def _one_line(line: str) -> str:
    pdf = Pdf("Test", MADE)
    pdf.page().text(10, 20, line, Font(9))
    (found,) = text(pdf.data())
    return found


def test_the_table_of_objects_points_at_each_object() -> None:
    """A reader finds everything through the cross-reference table (ISO 32000-1, 7.5.4)."""
    pdf = Pdf("Größe", MADE)
    for n in range(3):
        page = pdf.page()
        page.text(10, 20, f"page {n}", Font(9))
        page.gradient(Box(0, 0, 50, 50), ("#000000", "#ffffff"), radius=4)
        page.line([(0, 0), (9, 9)], Pen("#ff0000", alpha=0.5))
    data = pdf.data()
    assert data.startswith(b"%PDF-1.7\n")
    assert data.endswith(b"%%EOF\n")
    start = re.search(rb"startxref\n(\d+)\n", data)
    assert start is not None
    table = data[int(start[1]) :]
    assert table.startswith(b"xref\n0 11\n0000000000 65535 f \n")
    entries = re.findall(rb"(\d{10}) 00000 n \n", table)
    assert len(entries) == 10
    for number, entry in enumerate(entries, 1):
        assert data[int(entry) :].startswith(f"{number} 0 obj\n".encode())
    assert b"/CreationDate (D:20261228010203Z)" in data
    assert b"/Title <feff" + "Größe".encode("utf-16-be").hex().encode() in data
    assert [p[0] for p in pages(data)] == ["page 0", "page 1", "page 2"]


@pytest.mark.parametrize(
    ("line", "shown"),
    [
        ("W1AW (portable) \\ 5\\9", "W1AW (portable) \\ 5\\9"),
        ("José Müller, Ærø \u2013 €5", "José Müller, Ærø \u2013 €5"),
        ("Dvořák", "Dvorák"),
        ("Иван", "????"),
        ("two\nlines\tand\x07 a bell", "two lines and a bell"),
    ],
)
def test_text_is_written_as_near_as_the_font_allows(line: str, shown: str) -> None:
    """Nothing in a QSO can break the file; letters the font lacks are not dropped."""
    assert _one_line(line) == shown


def test_text_is_measured_cut_and_wrapped() -> None:
    """Helvetica's own widths: a digit is 556 thousandths of the size."""
    font = Font(10)
    assert font.width("2026") == pytest.approx(22.24)
    assert font.fit("a rather long name", 40).endswith("\u2026")
    assert font.width(font.fit("a rather long name", 40)) <= 40
    lines = font.wrap("one two three four five", 45)
    assert " ".join(lines) == "one two three four five"
    assert all(font.width(line) <= 45 for line in lines)


def test_a_slashed_zero_is_still_a_zero_to_copy() -> None:
    """The slash is drawn over the digit, so searching for the call finds it."""
    pdf = Pdf("Test", MADE)
    pdf.page().text(10, 20, "W0CY", Font(9, slashed=True))
    assert text(pdf.data()) == ["W0CY"]
