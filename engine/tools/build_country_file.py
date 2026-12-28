# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Build the table LabLog works out a call's country and zones from.

This is a developer tool, not part of the Engine: its output,
``src/loglab_engine/reference/countries.json``, is committed, so LabLog
places a call with no internet connection (Principle V). Run it to take in a
newer release of the Country Files::

    python tools/build_country_file.py cty_wt.dat

Source (THIRD_PARTY_LICENSES.md): ``cty_wt.dat`` from the Contest Country
Files, https://www.country-files.com, by Jim Reisert, AD1C, under the MIT
license kept in ``tools/country-files/``. That file is the one of the set that
names each entity's DXCC number and gives the zones of each US and Canadian
call area.

The format: an entity is one line of colon-separated facts (name, CQ zone, ITU
zone, continent, and more), after a comment with its DXCC number, then its
prefixes and, marked ``=``, whole calls, ending with ``;``. ``(n)`` and
``[n]`` after one give the CQ and ITU zone where they differ from the entity's.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "src/loglab_engine/reference/countries.json"
ITEM = re.compile(r"(=?)([A-Z0-9/]+)(?:\((\d+)\))?(?:\[(\d+)\])?")


def entities(text: str) -> Iterator[tuple[int, list[str], list[str]]]:
    """Each entity's DXCC number, its facts, and its prefixes and calls."""
    number = 0
    entry = ""
    for raw in text.splitlines():
        line = raw.strip()
        if adif := re.fullmatch(r"# ADIF (\d+)", line):
            number = int(adif[1])
        if line.startswith("#"):
            continue
        entry += line
        if entry.endswith(";"):
            *facts, items = entry.rstrip(";").split(":")
            if not number:
                raise SystemExit(f"no DXCC number before {facts[0]}")
            yield number, [fact.strip() for fact in facts], items.split(",")
            number, entry = 0, ""


def build(data: bytes) -> dict[str, object]:
    """The table, from the bytes of ``cty_wt.dat``."""
    text = data.decode("ascii")
    found = re.search(r"^# RELEASE (\d{4})\.(\d\d)\.(\d\d)", text, re.MULTILINE)
    based = re.search(r"^# based on (CTY-\d+)", text, re.MULTILINE)
    if found is None or based is None:
        raise SystemExit("this is not a cty_wt.dat with its release at the top")
    places: dict[str, dict[str, list[int | str]]] = {"prefixes": {}, "calls": {}}
    unsure: set[str] = set()
    for dxcc, (_, cq, itu, continent, *_), items in entities(text):
        for item in items:
            match = ITEM.fullmatch(item.strip())
            if match is None:
                raise SystemExit(f"can't read {item!r}")
            if match[2].startswith("VER2"):
                continue  # the release date, written as a call
            kind = places["calls" if match[1] else "prefixes"]
            place: list[int | str] = [dxcc, int(match[3] or cq), int(match[4] or itu), continent]
            if kind.setdefault(match[2], place) != place:
                unsure.add(match[2])
    # A whole call listed in two different places says nothing, so it is left out.
    for call in unsure:
        del places["calls"][call]
    return {
        "source": f"Amateur Radio Country Files {based[1]} (country-files.com, Jim Reisert AD1C)",
        "released": f"{found[1]}-{found[2]}-{found[3]}",
        "sha256": hashlib.sha256(data).hexdigest(),
        **{kind: dict(sorted(entries.items())) for kind, entries in places.items()},
    }


def dump(table: dict[str, object]) -> str:
    """The table as JSON, one prefix or call to a line, so a new release reads as a diff."""
    lines = []
    for key, value in table.items():
        if isinstance(value, dict):
            rows = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in value.items())
            lines.append(f" {json.dumps(key)}: {{\n{rows}\n }}")
        else:
            lines.append(f" {json.dumps(key)}: {json.dumps(value)}")
    return "{\n" + ",\n".join(lines) + "\n}\n"


if __name__ == "__main__":
    OUT.write_text(dump(build(Path(sys.argv[1]).read_bytes())), encoding="utf-8")
