# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Objectives an operation claims, like Winter Field Day's "Operate away from home".

The API checks the objective is one of the overlay's claimed objectives
before it arrives here (Principle XII); the database checks who may change
it and that the operation is not archived (Principle XXI). Every change is
kept: the latest for each objective stands, and the rest are its history
(Principle VII).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from psycopg import errors

from loglab_engine.store.log import ArchivedError, NotAuthorizedError

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

    import psycopg
    from psycopg.rows import TupleRow

    from loglab_engine.store.log import Actor

# How many of an operation's latest changes its history shows.
HISTORY: int = 50


@dataclass(frozen=True, slots=True)
class ClaimChange:
    """One change to a claimed objective: claimed or not, by whom, and when."""

    id: int
    objective: str
    claimed: bool
    operator: str
    at: datetime


_SELECT = """
    SELECT c.id, c.objective, c.claimed, o.callsign, c.at
    FROM workspace.objective_claim c
    JOIN log.session s ON s.id = c.session_id
    JOIN log.operator o ON o.id = s.operator_id
"""


def _change(row: TupleRow) -> ClaimChange:
    return ClaimChange(id=row[0], objective=row[1], claimed=row[2], operator=row[3], at=row[4])


class ObjectiveStore:
    """Reads and saves an operation's claimed objectives."""

    def __init__(self, conn: psycopg.Connection[TupleRow]) -> None:
        """Use ``conn``, an autocommit connection from :func:`connect`."""
        self._conn = conn

    def current(self, operation_id: uuid.UUID) -> dict[str, ClaimChange]:
        """Where each objective the operation ever changed stands: its latest change."""
        rows = self._conn.execute(
            "SELECT DISTINCT ON (c.objective) c.id, c.objective, c.claimed, o.callsign, c.at"
            " FROM workspace.objective_claim c"
            " JOIN log.session s ON s.id = c.session_id"
            " JOIN log.operator o ON o.id = s.operator_id"
            " WHERE c.operation_id = %s ORDER BY c.objective, c.id DESC",
            (operation_id,),
        ).fetchall()
        return {r[1]: _change(r) for r in rows}

    def history(self, operation_id: uuid.UUID, *, limit: int = HISTORY) -> tuple[ClaimChange, ...]:
        """The operation's latest changes to its claims, the newest first."""
        rows = self._conn.execute(
            _SELECT + " WHERE c.operation_id = %s ORDER BY c.id DESC LIMIT %s",
            (operation_id, limit),
        ).fetchall()
        return tuple(_change(r) for r in rows)

    def change(
        self, actor: Actor, operation_id: uuid.UUID, objective: str, *, claimed: bool
    ) -> ClaimChange:
        """Claim an objective, or take the claim back.

        Raises:
            ArchivedError: The operation is archived.
            NotAuthorizedError: The actor may not change this operation.
        """
        try:
            with self._conn.transaction():
                row = self._conn.execute(
                    "INSERT INTO workspace.objective_claim"
                    " (operation_id, objective, claimed, session_id)"
                    " VALUES (%s, %s, %s, %s) RETURNING id",
                    (operation_id, objective, claimed, actor.session_id),
                ).fetchone()
        except errors.InsufficientPrivilege as error:
            raise NotAuthorizedError(str(error).splitlines()[0]) from error
        except errors.ObjectNotInPrerequisiteState as error:
            raise ArchivedError(str(error).splitlines()[0]) from error
        if row is None:  # pragma: no cover - INSERT ... RETURNING always gives a row
            raise NotAuthorizedError("the claim was not saved")
        found = self._conn.execute(_SELECT + " WHERE c.id = %s", (row[0],)).fetchone()
        if found is None:  # pragma: no cover - the row was just made
            raise NotAuthorizedError("the claim was not saved")
        return _change(found)


__all__ = ["HISTORY", "ClaimChange", "ObjectiveStore"]
