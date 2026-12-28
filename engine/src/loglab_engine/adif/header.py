# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The header LabLog puts on an ADIF file it writes."""

from __future__ import annotations

from datetime import UTC
from typing import TYPE_CHECKING, Final

from loglab_engine import __version__
from loglab_engine.adif.model import Field, Header

if TYPE_CHECKING:
    from datetime import datetime

# The ADIF version whose fields LabLog writes.
ADIF_VERSION: Final = "3.1.7"


def export_header(what: str, now: datetime) -> Header:
    """A header saying the file is LabLog's export of ``what``, written at ``now``."""
    now = now.astimezone(UTC)
    return Header(
        f"LabLog export of {what.replace('<', '(')}, {now:%Y-%m-%d %H:%M:%S} UTC.\n",
        (
            Field("ADIF_VER", ADIF_VERSION),
            Field("CREATED_TIMESTAMP", now.strftime("%Y%m%d %H%M%S")),
            Field("PROGRAMID", "LabLog"),
            Field("PROGRAMVERSION", __version__),
        ),
    )
