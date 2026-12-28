# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The report's maps: sections or zones worked, or where the other stations were.

The shapes are the ones the web client's Map box draws (``web/maps``), which
ship with LabLog, so the maps need no internet connection (Principle V).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from typing import TYPE_CHECKING, Final, Literal, cast

from loglab_engine.report.pdf import Box, Font, Page, Pen, Point, Ring

if TYPE_CHECKING:
    from loglab_engine.contests.overlay import Overlay
    from loglab_engine.reference.locator import Place
    from loglab_engine.reference.zones import ZoneKind

MapKind = Literal["sections", "cq", "itu", "world"]

INK: Final = "#191919"
QUIET: Final = "#666666"
SEA: Final = "#f3f6fa"
LAND: Final = "#dfe3e8"
BLANK: Final = "#e6e8eb"
ACCENT: Final = "#257de0"
# More QSOs, darker: one hue from light to dark.
RAMP: Final = ("#b6d5f8", "#84b9f3", "#519ced", "#2370cd", "#0f4a96")
_DARK_FROM: Final = 3  # white labels from this step on
_FEW: Final = (1, 2, 5, 10, 25)
_MANY: Final = (1, 5, 20, 50, 100)
_MANY_FROM: Final = 60
# The latitudes the world maps show: the zones reach nearer the poles.
_WORLD: Final = (-56.0, 80.0)
_ZONES: Final = (-80.0, 84.0)
_STEPS: Final = 48  # points along each great-circle path
_ANTIPODE: Final = 1e-6


@dataclass(frozen=True, slots=True)
class Shape:
    """One area of a map: its outline, and the sections (or the zone) it stands for."""

    code: str
    names: tuple[str, ...]
    label: Point | None
    rings: tuple[Ring, ...]


@dataclass(frozen=True, slots=True)
class PathEnds:
    """Where a QSO's other station was, and the logging station if its log entry says."""

    other: Place
    station: Place | None


def map_kind(overlay: Overlay | None) -> MapKind:
    """The map an overlay calls for, from what its exchange asks for, as the Map box picks it."""
    received = overlay.exchange.received if overlay is not None and overlay.exchange else ()
    if any(p.sections for p in received):
        return "sections"
    if any(p.field == "CQZ" for p in received):
        return "cq"
    if any(p.field == "ITUZ" for p in received):
        return "itu"
    return "world"


def _rings(path: str) -> tuple[Ring, ...]:
    return tuple(
        tuple(
            (float(x), float(y)) for x, y in (p.split() for p in ring.replace("Z", "").split("L"))
        )
        for ring in path.split("M")
        if ring.strip()
    )


@cache
def _load(name: str) -> tuple[Mapping[str, object], tuple[Shape, ...]]:
    text = (files("loglab_engine") / "web" / "maps" / f"{name}.json").read_text("utf-8")
    data = cast("dict[str, object]", json.loads(text))
    shapes: list[Shape] = []
    for raw in cast("list[dict[str, object]]", data["shapes"]):
        label = cast("list[float] | None", raw.get("label"))
        code = str(raw.get("zone") or raw.get("id"))
        names = cast("list[str]", raw.get("sections") or [code])
        shapes.append(
            Shape(
                code,
                tuple(names),
                None if label is None else (label[0], label[1]),
                _rings(str(raw["d"])),
            )
        )
    return data, tuple(shapes)


def _steps(most: int) -> tuple[int, ...]:
    return _MANY if most >= _MANY_FROM else _FEW


def _step(qsos: int, steps: Sequence[int]) -> int:
    return sum(qsos >= s for s in steps) - 1


def legend(page: Page, box: Box, most: int, none: str = "not worked") -> None:
    """What the colors mean, right-aligned on the line under ``box``."""
    font = Font(7, QUIET)
    steps = _steps(most)
    items = [(none, BLANK)]
    for at, low in enumerate(steps):
        if low > most:
            break
        above = steps[at + 1] - 1 if at + 1 < len(steps) else None
        text = f"{low}+" if above is None else str(low) if above == low else f"{low}-{above}"
        items.append((text, RAMP[at]))
    items[-1] = (f"{items[-1][0]} QSOs", items[-1][1])
    x = box.x + box.w - sum(font.width(text) + 22 for text, _ in items) + 10
    y = box.y + box.h + 12
    for text, color in items:
        page.rect(Box(x, y - 6, 8, 7), color, radius=2)
        page.text(x + 11, y, text, font)
        x += font.width(text) + 22


def shade(qsos: int, most: int) -> tuple[str, str]:
    """The color for ``qsos`` when the busiest has ``most``, and that of a label on it."""
    if not qsos:
        return BLANK, QUIET
    step = _step(qsos, _steps(most))
    return RAMP[step], "#ffffff" if step >= _DARK_FROM else INK


def sections_height(width: float) -> float:
    """How tall the section map is at ``width``."""
    data, _ = _load("arrl-sections")
    return width * float(str(data["height"])) / float(str(data["width"]))


def draw_sections(page: Page, box: Box, worked: Mapping[str, int]) -> None:
    """Every ARRL and RAC section, darker the more QSOs it has."""
    data, shapes = _load("arrl-sections")
    scale = box.w / float(str(data["width"]))
    most = max(worked.values(), default=0)

    def at(point: Point) -> Point:
        return box.x + point[0] * scale, box.y + point[1] * scale

    page.clip(box)
    for inset in cast("list[dict[str, float | str]]", data["insets"]):
        x, y = at((float(inset["x"]), float(inset["y"])))
        edge = Box(x, y, float(inset["width"]) * scale - 1, float(inset["height"]) * scale - 1)
        page.outline(edge, Pen("#c9ced6"), radius=4)
        page.text(x + 4, y + edge.h - 4, str(inset["title"]), Font(6, QUIET))
    labels: list[tuple[Point, str, Font]] = []
    for shape in shapes:
        qsos = sum(worked.get(name, 0) for name in shape.names)
        color, ink = shade(qsos, most)
        rings = [[at(p) for p in ring] for ring in shape.rings]
        page.area(rings, color, Pen("#ffffff", 0.6))
        if shape.label is None or not rings:
            continue
        # A code goes on the map only where it fits; the list below has them all.
        main = max(rings, key=len)
        wide = max(p[0] for p in main) - min(p[0] for p in main)
        tall = max(p[1] for p in main) - min(p[1] for p in main)
        for size in (8.0, 6.5, 5.0):
            font = Font(size, ink, bold=True, align="center")
            if font.width(shape.code) < wide * 0.6 and size < tall * 0.7:
                x, y = at(shape.label)
                labels.append(((x, y + size * 0.35), shape.code, font))
                break
    for (x, y), text, font in labels:
        page.text(x, y, text, font)
    page.unclip()
    legend(page, box, most)


@dataclass(frozen=True, slots=True)
class _Globe:
    """A world map with latitude and longitude evenly spaced, drawn in ``box``."""

    box: Box
    north: float

    @property
    def scale(self) -> float:
        return self.box.w / 360

    def at(self, lon: float, lat: float) -> Point:
        return self.box.x + (lon + 180) * self.scale, self.box.y + (self.north - lat) * self.scale


def world_height(width: float, kind: MapKind) -> float:
    """How tall a world map is at ``width``."""
    south, north = _WORLD if kind == "world" else _ZONES
    return width / 360 * (north - south)


def _countries(page: Page, globe: _Globe, color: str) -> None:
    for shape in _load("world")[1]:
        rings = [[globe.at(x, -y) for x, y in ring] for ring in shape.rings]
        page.area(rings, color, Pen("#ffffff", 0.3))


def draw_zones(page: Page, box: Box, kind: ZoneKind, worked: Mapping[int, int]) -> None:
    """Every CQ or ITU zone, darker the more QSOs it has."""
    globe = _Globe(box, _ZONES[1])
    most = max(worked.values(), default=0)
    shapes = _load(f"{kind}-zones")[1]
    page.clip(box, radius=6)
    page.rect(box, SEA)
    # A zone across the date line runs past one edge; its other part is a turn away.
    for shape in shapes:
        color, _ = shade(worked.get(int(shape.code), 0), most)
        for turn in (-360, 0, 360):
            rings = [[globe.at(x + turn, -y) for x, y in ring] for ring in shape.rings]
            if max(p[0] for r in rings for p in r) < box.x or (
                min(p[0] for r in rings for p in r) > box.x + box.w
            ):
                continue
            page.area(rings, color, Pen("#ffffff", 0.8))
    for country in _load("world")[1]:
        for ring in country.rings:
            page.line([globe.at(x, -y) for x, y in ring], Pen("#5c6673", 0.25, 0.55))
    font = Font(6.5 if kind == "cq" else 5.5, INK, bold=True, align="center")
    for shape in shapes:
        if shape.label is None:
            continue
        lon = (shape.label[0] + 180) % 360 - 180
        x, y = globe.at(lon, -shape.label[1])
        y = min(max(y, box.y + 6), box.y + box.h - 6)
        page.circle((x, y), font.size * 0.85, "#ffffff", alpha=0.85)
        page.text(x, y + font.size * 0.36, shape.code, font)
    page.unclip()
    legend(page, box, most)


def _great_circle(a: Place, b: Place) -> list[Point]:
    """Longitudes and latitudes along the shortest way from ``a`` to ``b``.

    Each longitude is within half a turn of the one before, so a path runs on
    past the edge of the map instead of jumping back across it.
    """

    def vector(p: Place) -> tuple[float, float, float]:
        lat, lon = math.radians(p.lat), math.radians(p.lon)
        return math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)

    p, q = vector(a), vector(b)
    angle = math.acos(min(1.0, max(-1.0, sum(i * j for i, j in zip(p, q, strict=True)))))
    if angle < _ANTIPODE or math.pi - angle < _ANTIPODE:
        return [(a.lon, a.lat), (b.lon, b.lat)]
    points: list[Point] = []
    last = a.lon
    for at in range(_STEPS + 1):
        near = math.sin((1 - at / _STEPS) * angle)
        far = math.sin(at / _STEPS * angle)
        x, y, z = (near * i + far * j for i, j in zip(p, q, strict=True))
        lon = math.degrees(math.atan2(y, x))
        lon += 360 * round((last - lon) / 360)
        points.append((lon, math.degrees(math.atan2(z, math.hypot(x, y)))))
        last = lon
    return points


def draw_world(page: Page, box: Box, ends: Sequence[PathEnds]) -> None:
    """Where the other stations were, with paths from the station where the log says."""
    globe = _Globe(box, _WORLD[1])
    page.clip(box, radius=6)
    page.rect(box, SEA)
    _countries(page, globe, LAND)
    # Many paths are drawn fainter, so they don't become one blot.
    pen = Pen(ACCENT, 0.6, max(0.12, min(0.6, 30 / max(len(ends), 1))))
    # The same path is drawn once, however many QSOs followed it.
    for station, other in sorted(
        {(e.station, e.other) for e in ends if e.station is not None},
        key=lambda pair: (pair[0].lat, pair[0].lon, pair[1].lat, pair[1].lon),
    ):
        points = _great_circle(station, other)
        for turn in (-360, 0, 360):
            line = [globe.at(lon + turn, lat) for lon, lat in points]
            if any(box.x <= x <= box.x + box.w for x, _ in line):
                page.line(line, pen)
    for lat, lon in sorted({(e.other.lat, e.other.lon) for e in ends}):
        page.circle(globe.at(lon, lat), 1.6, "#ffffff")
        page.circle(globe.at(lon, lat), 1.2, "#2370cd")
    for lat, lon in sorted({(e.station.lat, e.station.lon) for e in ends if e.station}):
        page.circle(globe.at(lon, lat), 3.4, "#ffffff")
        page.circle(globe.at(lon, lat), 2.6, "#f47230")
    page.unclip()


__all__ = [
    "MapKind",
    "PathEnds",
    "draw_sections",
    "draw_world",
    "draw_zones",
    "legend",
    "map_kind",
    "sections_height",
    "shade",
    "world_height",
]
