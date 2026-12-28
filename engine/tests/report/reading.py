# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Reading back what a PDF of LabLog's own says, page by page."""

from __future__ import annotations

import re
import zlib


def pages(data: bytes) -> list[list[str]]:
    """Each page's pieces of text, in the order they were drawn."""
    out: list[list[str]] = []
    for length in re.finditer(rb"<< /Length (\d+) /Filter /FlateDecode >>\nstream\n", data):
        drawn = zlib.decompress(data[length.end() : length.end() + int(length[1])])
        out.append(
            [
                re.sub(rb"\\(.)", rb"\1", shown).decode("cp1252")
                for shown in re.findall(rb"\(((?:\\.|[^\\)])*)\) Tj", drawn)
            ]
        )
    return out


def text(data: bytes) -> list[str]:
    """Every piece of text in the document."""
    return [piece for page in pages(data) for piece in page]
