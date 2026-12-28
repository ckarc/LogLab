# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Hearing that the log changed, from the database itself (Principle II).

The database announces every committed change to the log (migration 0027),
whichever program made it. One :class:`LogWatch` listens for the whole Engine
and turns the announcements into a *mark*: a short text that is different
after every change. The event stream sends the mark to every client, and a
client whose copy of the log was read at another mark reads it again.
"""

from __future__ import annotations

import logging
import threading
import uuid
from typing import Final

import psycopg

from loglab_engine.store.db import connect

CHANNEL: Final = "loglab_log_changed"
RETRY_SECONDS: Final = 2.0
# How often the listener looks up from waiting to see whether to stop.
_WAIT_SECONDS: Final = 1.0
_log = logging.getLogger(__name__)


class LogWatch:
    """Counts the log's changes as the database announces them; thread-safe."""

    def __init__(self, database: str) -> None:
        """Watch the log in ``database`` once :meth:`start` is called."""
        self._database = database
        # A restarted Engine counts from zero again, so its marks name it.
        self._run = uuid.uuid4().hex[:12]
        self._lock = threading.Lock()
        self._count = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def mark(self) -> str:
        """Where the log stands: a text that is different after every change.

        Read it *before* reading the log: the log then holds at least
        everything the mark stands for.
        """
        with self._lock:
            return f"{self._run}-{self._count}"

    def start(self) -> None:
        """Listen in the background, until :meth:`stop` or the process ends."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="log-watch", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        """Stop listening, and wait until the connection is closed."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join()

    def _changed(self) -> None:
        with self._lock:
            self._count += 1

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._listen()
            except psycopg.Error as error:
                _log.warning("lost the log's change announcements, trying again: %s", error)
                self._stop.wait(RETRY_SECONDS)

    def _listen(self) -> None:
        with connect(self._database) as conn:
            conn.execute(f"LISTEN {CHANNEL}")
            # Whatever happened before this connection was listening went unheard.
            self._changed()
            while not self._stop.is_set():
                for _ in conn.notifies(timeout=_WAIT_SECONDS, stop_after=1):
                    self._changed()


__all__ = ["CHANNEL", "RETRY_SECONDS", "LogWatch"]
