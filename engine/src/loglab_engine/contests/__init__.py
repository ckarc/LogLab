# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Operation overlays (contest templates) and the contest checks they drive (Principle III)."""

from loglab_engine.contests.carried import Carried, carried_exchange
from loglab_engine.contests.dupes import (
    Check,
    Earlier,
    Problem,
    Status,
    Worked,
    check,
    classify,
    exchange_problems,
    sent_problems,
)
from loglab_engine.contests.overlay import (
    EVERYDAY,
    Overlay,
    OverlayError,
    overlay,
    overlays,
    parse,
)

__all__ = [
    "EVERYDAY",
    "Carried",
    "Check",
    "Earlier",
    "Overlay",
    "OverlayError",
    "Problem",
    "Status",
    "Worked",
    "carried_exchange",
    "check",
    "classify",
    "exchange_problems",
    "overlay",
    "overlays",
    "parse",
    "sent_problems",
]
