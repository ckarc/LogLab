# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""A small PDF writer: text, shapes and gradients on pages, and nothing else.

It writes PDF 1.7 (ISO 32000-1; Adobe publishes the same text free of charge)
with the parts a printed report needs. It exists because the usual Python PDF
libraries bring in a package whose license is not on the project's list, and
a report needs only this much.

Text is set in Helvetica, one of the standard fonts every PDF reader has
(ISO 32000-1, 9.6.2.2), so nothing is embedded or fetched (Principle V). Those
fonts hold the Western European letters of ``WinAnsiEncoding``. A letter
outside them is written as its plain letter where it has one, else as ``?``.

Places on a page are in points (1/72 inch) from its top left corner, with y
growing downward; :class:`Page` turns them into PDF's own from the bottom left.
"""

from __future__ import annotations

import unicodedata
import zlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final, Literal

Point = tuple[float, float]
Ring = Sequence[Point]

LETTER: Final = (612.0, 792.0)

# How far each character moves the pen, in thousandths of the text size, for
# the codes 32 to 255 of WinAnsiEncoding. 0 is a code with no character.
_REGULAR: Final = (
    278,
    278,
    355,
    556,
    556,
    889,
    667,
    191,
    333,
    333,
    389,
    584,
    278,
    333,
    278,
    278,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    278,
    278,
    584,
    584,
    584,
    556,
    1015,
    667,
    667,
    722,
    722,
    667,
    611,
    778,
    722,
    278,
    500,
    667,
    556,
    833,
    722,
    778,
    667,
    778,
    722,
    667,
    611,
    722,
    667,
    944,
    667,
    667,
    611,
    278,
    278,
    278,
    469,
    556,
    333,
    556,
    556,
    500,
    556,
    556,
    278,
    556,
    556,
    222,
    222,
    500,
    222,
    833,
    556,
    556,
    556,
    556,
    333,
    500,
    278,
    556,
    500,
    722,
    500,
    500,
    500,
    334,
    260,
    334,
    584,
    750,
    556,
    0,
    222,
    556,
    333,
    1000,
    556,
    556,
    333,
    1000,
    667,
    333,
    1000,
    0,
    611,
    0,
    0,
    222,
    222,
    333,
    333,
    350,
    556,
    1000,
    333,
    1000,
    500,
    333,
    944,
    0,
    500,
    667,
    278,
    333,
    556,
    556,
    556,
    556,
    260,
    556,
    333,
    737,
    370,
    556,
    584,
    333,
    737,
    552,
    400,
    549,
    333,
    333,
    333,
    576,
    537,
    333,
    333,
    333,
    365,
    556,
    834,
    834,
    834,
    611,
    667,
    667,
    667,
    667,
    667,
    667,
    1000,
    722,
    667,
    667,
    667,
    667,
    278,
    278,
    278,
    278,
    722,
    722,
    778,
    778,
    778,
    778,
    778,
    584,
    778,
    722,
    722,
    722,
    722,
    667,
    667,
    611,
    556,
    556,
    556,
    556,
    556,
    556,
    889,
    500,
    556,
    556,
    556,
    556,
    278,
    278,
    278,
    278,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    549,
    611,
    556,
    556,
    556,
    556,
    500,
    556,
    500,
)
_BOLD: Final = (
    278,
    333,
    474,
    556,
    556,
    889,
    722,
    238,
    333,
    333,
    389,
    584,
    278,
    333,
    278,
    278,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    333,
    333,
    584,
    584,
    584,
    611,
    975,
    722,
    722,
    722,
    722,
    667,
    611,
    778,
    722,
    278,
    556,
    722,
    611,
    833,
    722,
    778,
    667,
    778,
    722,
    667,
    611,
    722,
    667,
    944,
    667,
    667,
    611,
    333,
    278,
    333,
    584,
    556,
    333,
    556,
    611,
    556,
    611,
    556,
    333,
    611,
    611,
    278,
    278,
    556,
    278,
    889,
    611,
    611,
    611,
    611,
    389,
    556,
    333,
    611,
    556,
    778,
    556,
    556,
    500,
    389,
    280,
    389,
    584,
    750,
    556,
    0,
    278,
    556,
    500,
    1000,
    556,
    556,
    333,
    1000,
    667,
    333,
    1000,
    0,
    611,
    0,
    0,
    278,
    278,
    500,
    500,
    350,
    556,
    1000,
    333,
    1000,
    556,
    333,
    944,
    0,
    500,
    667,
    278,
    333,
    556,
    556,
    556,
    556,
    280,
    556,
    333,
    737,
    370,
    556,
    584,
    333,
    737,
    552,
    400,
    549,
    333,
    333,
    333,
    576,
    556,
    333,
    333,
    333,
    365,
    556,
    834,
    834,
    834,
    611,
    722,
    722,
    722,
    722,
    722,
    722,
    1000,
    722,
    667,
    667,
    667,
    667,
    278,
    278,
    278,
    278,
    722,
    722,
    778,
    778,
    778,
    778,
    778,
    584,
    778,
    722,
    722,
    722,
    722,
    667,
    667,
    611,
    556,
    556,
    556,
    556,
    556,
    556,
    889,
    556,
    556,
    556,
    556,
    556,
    278,
    278,
    278,
    278,
    611,
    611,
    611,
    611,
    611,
    611,
    611,
    549,
    611,
    611,
    611,
    611,
    611,
    556,
    611,
    556,
)
_FIRST: Final = 32
# A quarter circle drawn as one Bezier curve: how far its handles reach.
_ARC: Final = 0.5523
_ASCII: Final = 127


@dataclass(frozen=True, slots=True)
class Box:
    """A rectangle: its top left corner, width and height."""

    x: float
    y: float
    w: float
    h: float


@dataclass(frozen=True, slots=True)
class Font:
    """How text looks. ``slashed`` strikes each zero, as callsigns are written.

    ``slanted`` marks what LabLog worked out rather than was told; bold wins over it.
    """

    size: float
    color: str = "#191919"
    bold: bool = False
    align: Literal["left", "right", "center"] = "left"
    slashed: bool = False
    slanted: bool = False

    def width(self, text: str) -> float:
        """How wide ``text`` is, in points."""
        widths = _BOLD if self.bold else _REGULAR
        return sum(widths[b - _FIRST] for b in _encode(text)) * self.size / 1000

    def fit(self, text: str, width: float) -> str:
        """``text``, cut short with an ellipsis if it is wider than ``width``."""
        if self.width(text) <= width:
            return text
        while text and self.width(text + "\u2026") > width:
            text = text[:-1]
        return text.rstrip() + "\u2026"

    def wrap(self, text: str, width: float) -> list[str]:
        """``text`` broken between words into lines no wider than ``width``."""
        lines: list[str] = []
        for word in text.split():
            longer = f"{lines[-1]} {word}" if lines else word
            if lines and self.width(longer) <= width:
                lines[-1] = longer
            else:
                lines.append(self.fit(word, width))
        return lines


@dataclass(frozen=True, slots=True)
class Pen:
    """How a line looks. ``alpha`` below 1 lets what is under it show."""

    color: str
    width: float = 0.5
    alpha: float = 1


def _plain(char: str) -> bytes:
    """One character in WinAnsiEncoding, or the nearest thing it has."""
    if char.isspace():
        return b" "
    for text in (char, unicodedata.normalize("NFKD", char)[:1]):
        try:
            code = text.encode("cp1252")
        except UnicodeEncodeError:
            continue
        if code and code[0] >= _FIRST and code[0] != _ASCII:
            return code
    return b"" if unicodedata.category(char).startswith(("C", "M")) else b"?"


def _encode(text: str) -> bytes:
    if text.isascii() and text.isprintable():
        return text.encode("ascii")
    return b"".join(_plain(c) for c in unicodedata.normalize("NFC", text))


def _string(data: bytes) -> bytes:
    escaped = data.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
    return b"(" + escaped + b")"


def _n(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _rgb(color: str) -> str:
    return " ".join(_n3(int(color[at : at + 2], 16) / 255) for at in (1, 3, 5))


def _n3(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".") or "0"


@dataclass(slots=True)
class Page:
    """One page to draw on, back to front. Made by :meth:`Pdf.page`."""

    pdf: Pdf
    width: float
    height: float
    _ops: list[str] = field(default_factory=list)

    def _at(self, x: float, y: float) -> str:
        return f"{_n(x)} {_n(self.height - y)}"

    def _alpha(self, alpha: float) -> None:
        self._ops.append(f"/{self.pdf.alpha_name(alpha)} gs")

    def _rounded(self, box: Box, radius: float) -> str:
        r = min(radius, box.w / 2, box.h / 2)
        if r <= 0:
            return f"{self._at(box.x, box.y + box.h)} {_n(box.w)} {_n(box.h)} re"
        left, top, right, bottom = box.x, box.y, box.x + box.w, box.y + box.h
        k = r * (1 - _ARC)
        at = self._at
        return " ".join(
            (
                f"{at(left + r, top)} m {at(right - r, top)} l",
                f"{at(right - k, top)} {at(right, top + k)} {at(right, top + r)} c",
                f"{at(right, bottom - r)} l",
                f"{at(right, bottom - k)} {at(right - k, bottom)} {at(right - r, bottom)} c",
                f"{at(left + r, bottom)} l",
                f"{at(left + k, bottom)} {at(left, bottom - k)} {at(left, bottom - r)} c",
                f"{at(left, top + r)} l",
                f"{at(left, top + k)} {at(left + k, top)} {at(left + r, top)} c h",
            )
        )

    def rect(self, box: Box, color: str, *, radius: float = 0, alpha: float = 1) -> None:
        """Fill a rectangle, with rounded corners if ``radius`` is given."""
        self._ops.append("q")
        self._alpha(alpha)
        self._ops.append(f"{_rgb(color)} rg {self._rounded(box, radius)} f Q")

    def outline(self, box: Box, pen: Pen, *, radius: float = 0) -> None:
        """Draw a rectangle's edge."""
        self._ops.append("q")
        self._alpha(pen.alpha)
        self._ops.append(f"{_rgb(pen.color)} RG {_n(pen.width)} w {self._rounded(box, radius)} S Q")

    def gradient(self, box: Box, colors: tuple[str, str], *, radius: float = 0) -> None:
        """Fill a rectangle with one color turning into another, corner to corner."""
        name = self.pdf.shading_name(
            f"{self._at(box.x, box.y)} {self._at(box.x + box.w, box.y + box.h)}", colors
        )
        self._ops.append(f"q {self._rounded(box, radius)} W n /{name} sh Q")

    def circle(self, center: Point, radius: float, color: str, *, alpha: float = 1) -> None:
        """Fill a circle."""
        x, y = center
        self.rect(
            Box(x - radius, y - radius, 2 * radius, 2 * radius), color, radius=radius, alpha=alpha
        )

    def _path(self, points: Ring) -> str:
        """A path through ``points``, without those too close together to see."""
        parts: list[str] = []
        last: Point | None = None
        for x, y in points:
            here = (round(x, 1), round(y, 1))
            if here == last:
                continue
            parts.append(f"{self._at(*here)} {'l' if parts else 'm'}")
            last = here
        return " ".join(parts)

    def line(self, points: Ring, pen: Pen) -> None:
        """Draw a line through ``points``, with round ends and joins."""
        self._ops.append("q")
        self._alpha(pen.alpha)
        self._ops.append(f"1 J 1 j {_rgb(pen.color)} RG {_n(pen.width)} w {self._path(points)} S Q")

    def area(self, rings: Iterable[Ring], color: str, pen: Pen | None = None) -> None:
        """Fill the shape inside ``rings``, a ring within another being a hole."""
        path = " ".join(f"{self._path(ring)} h" for ring in rings if ring)
        if not path:
            return
        stroke = f"1 j {_rgb(pen.color)} RG {_n(pen.width)} w " if pen is not None else ""
        self._ops.append(f"q {_rgb(color)} rg {stroke}{path} {'B*' if pen is not None else 'f*'} Q")

    def clip(self, box: Box, *, radius: float = 0) -> None:
        """Draw only inside ``box`` until :meth:`unclip`."""
        self._ops.append(f"q {self._rounded(box, radius)} W n")

    def unclip(self) -> None:
        """Undo the last :meth:`clip`."""
        self._ops.append("Q")

    def text(self, x: float, y: float, text: str, font: Font) -> None:
        """Write one line of text with its baseline at ``y``."""
        data = _encode(text)
        if not data:
            return
        if font.align != "left":
            x -= font.width(text) / (1 if font.align == "right" else 2)
        name = "F2" if font.bold else "F3" if font.slanted else "F1"
        shown = _string(data).decode("latin-1")
        self._ops.append(
            f"BT {_rgb(font.color)} rg /{name} {_n(font.size)} Tf {self._at(x, y)} Td {shown} Tj ET"
        )
        if font.slashed:
            self._slash(x, y, data, font)

    def _slash(self, x: float, y: float, data: bytes, font: Font) -> None:
        """Strike the zeros, leaving the text itself a plain 0 to copy or search."""
        widths = _BOLD if font.bold else _REGULAR
        pen = Pen(font.color, font.size * (0.075 if font.bold else 0.055))
        for byte in data:
            step = widths[byte - _FIRST] * font.size / 1000
            if byte == ord("0"):
                low, high = (
                    (x + step * 0.24, y - font.size * 0.05),
                    (
                        x + step * 0.76,
                        y - font.size * 0.66,
                    ),
                )
                self.line((low, high), pen)
            x += step

    def content(self) -> bytes:
        """The page's drawing instructions, as the file holds them."""
        return "\n".join(self._ops).encode("latin-1")


class Pdf:
    """A PDF document: ask it for pages, draw on them, then take :meth:`data`."""

    def __init__(self, title: str, made: datetime, size: tuple[float, float] = LETTER) -> None:
        """Start a document called ``title``, made at ``made``."""
        self.title = title
        self.made = made.astimezone(UTC)
        self.size = size
        self.pages: list[Page] = []
        self._alphas: dict[str, str] = {}
        self._shadings: list[str] = []

    def page(self) -> Page:
        """Add an empty page at the end."""
        page = Page(self, *self.size)
        self.pages.append(page)
        return page

    def alpha_name(self, alpha: float) -> str:
        """The name pages use for drawing at ``alpha``, from 0 (clear) to 1 (solid)."""
        return self._alphas.setdefault(_n(alpha), f"A{len(self._alphas)}")

    def shading_name(self, coords: str, colors: tuple[str, str]) -> str:
        """The name pages use for a gradient between two points."""
        self._shadings.append(
            f"<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [{coords}] /Extend [true true]"
            f" /Function << /FunctionType 2 /Domain [0 1] /N 1"
            f" /C0 [{_rgb(colors[0])}] /C1 [{_rgb(colors[1])}] >> >>"
        )
        return f"S{len(self._shadings) - 1}"

    def _resources(self) -> bytes:
        fonts = " ".join(
            f"/{name} << /Type /Font /Subtype /Type1 /BaseFont /{base}"
            " /Encoding /WinAnsiEncoding >>"
            for name, base in (
                ("F1", "Helvetica"),
                ("F2", "Helvetica-Bold"),
                ("F3", "Helvetica-Oblique"),
            )
        )
        alphas = " ".join(
            f"/{name} << /Type /ExtGState /ca {a} /CA {a} >>" for a, name in self._alphas.items()
        )
        shadings = " ".join(f"/S{at} {s}" for at, s in enumerate(self._shadings))
        return (
            f"<< /Font << {fonts} >> /ExtGState << {alphas} >> /Shading << {shadings} >> >>"
        ).encode("latin-1")

    def data(self) -> bytes:
        """The whole document, as the bytes of a ``.pdf`` file."""
        # Objects 1 to 4 are the catalog, the page tree, what the pages
        # share, and the title; then each page and its drawing.
        kids = " ".join(f"{5 + 2 * at} 0 R" for at in range(len(self.pages)))
        # A text string that is not plain ASCII is UTF-16 with a byte order mark.
        title = (b"\xfe\xff" + self.title.encode("utf-16-be")).hex()
        contents = [zlib.compress(page.content(), 9) for page in self.pages]
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R /Lang (en-US)"
            b" /ViewerPreferences << /DisplayDocTitle true >> >>",
            f"<< /Type /Pages /Kids [{kids}] /Count {len(self.pages)} >>".encode(),
            self._resources(),
            f"<< /Title <{title}> /Producer (LabLog)"
            f" /CreationDate (D:{self.made:%Y%m%d%H%M%S}Z) >>".encode(),
        ]
        for at, (page, content) in enumerate(zip(self.pages, contents, strict=True)):
            objects.append(
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_n(page.width)} {_n(page.height)}]"
                f" /Resources 3 0 R /Contents {6 + 2 * at} 0 R >>".encode()
            )
            objects.append(
                f"<< /Length {len(content)} /Filter /FlateDecode >>\nstream\n".encode()
                + content
                + b"\nendstream"
            )
        # The second line's high bytes tell file transfers this is not text.
        out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        starts: list[int] = []
        for number, body in enumerate(objects, 1):
            starts.append(len(out))
            out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
        table = len(out)
        out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
        out += b"".join(f"{start:010d} 00000 n \n".encode() for start in starts)
        out += (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 4 0 R >>\n"
            f"startxref\n{table}\n%%EOF\n"
        ).encode()
        return bytes(out)


__all__ = ["LETTER", "Box", "Font", "Page", "Pdf", "Pen", "Point", "Ring"]
