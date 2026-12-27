# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The serial number engine: hands out contest serial numbers, apart from the log.

It manages numbers and nothing else. It never reads the log or counts QSOs,
and does not know whether a contact is valid, a dupe or a multiplier: the QSO
logging code asks it for a number and tells it which QSO used one. Its data is
the ``serial`` schema (migration ``0025_serial``).

A number's life: :meth:`SerialEngine.reserve` hands the next number in a
scope to one QSO attempt; :meth:`SerialEngine.mark_transmitted` records that
it may have gone out on the air; it ends :meth:`SerialEngine.commit`-ted to a
QSO or :meth:`SerialEngine.abandon`-ed. brian's rules (2026-12-27) hold:

1. Unique within its scope: one counter per scope, and the database refuses a
   second reservation of the same number.
2. The QSO records the number that was reserved for it.
3. Numbers are handed out in rising order.
4. Gaps and out-of-order completion are fine.
5. Nothing here ever renumbers a QSO.
6. A number is handed out once, ever, so an abandoned number, which may have
   been sent, is never given to another QSO.

Asking again for the same attempt returns the same reservation rather than
spending another number, so a retried request or a restarted browser keeps
its number.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal, cast

from psycopg import errors

from loglab_engine.store.log import NotAuthorizedError, StoreError

if TYPE_CHECKING:
    from datetime import datetime

    import psycopg
    from psycopg.rows import TupleRow

    from loglab_engine.store.log import Actor

State = Literal["reserved", "transmitted", "committed", "abandoned"]
EventKind = State

MAX_REASON: Final = 200
MAX_SCOPE: Final = 64


class SerialError(StoreError):
    """A serial number request that cannot be done."""


class ReservationNotFoundError(SerialError):
    """No reservation is held for that attempt."""


class SerialConflictError(SerialError):
    """The request conflicts with what already happened to the number."""


@dataclass(frozen=True, slots=True)
class Reservation:
    """One serial number, handed out to one QSO attempt, and where it stands now."""

    operation_id: uuid.UUID
    attempt: uuid.UUID
    scope: str
    number: int
    position: str
    reserved_at: datetime
    state: State
    qso_id: uuid.UUID | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class Event:
    """One step in a number's life, for the audit trail."""

    attempt: uuid.UUID
    scope: str
    number: int
    position: str
    kind: EventKind
    at: datetime
    operator: str
    qso_id: uuid.UUID | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class Counter:
    """A scope's counter: the next number it will hand out."""

    scope: str
    next_number: int


_RESERVATION = """
    SELECT r.operation_id, r.attempt, r.scope, r.number, r.position, r.reserved_at,
           coalesce(f.kind, t.kind, 'reserved'), f.qso_id, f.reason
    FROM serial.reservation r
    LEFT JOIN serial.event f ON f.operation_id = r.operation_id AND f.attempt = r.attempt
         AND f.kind IN ('committed', 'abandoned')
    LEFT JOIN serial.event t ON t.operation_id = r.operation_id AND t.attempt = r.attempt
         AND t.kind = 'transmitted'
"""


def _reservation(row: TupleRow) -> Reservation:
    return Reservation(
        operation_id=row[0],
        attempt=row[1],
        scope=row[2],
        number=row[3],
        position=row[4],
        reserved_at=row[5],
        state=cast("State", row[6]),
        qso_id=row[7],
        reason=row[8],
    )


def _check_reason(reason: str | None) -> None:
    if reason is not None and (len(reason) > MAX_REASON or "\x00" in reason):
        msg = f"a reason is at most {MAX_REASON} characters, without NUL"
        raise SerialError(msg)


class SerialEngine:
    """Serial numbers for operations, kept in the ``serial`` schema."""

    def __init__(self, conn: psycopg.Connection[TupleRow]) -> None:
        """Use ``conn``, an autocommit connection (see :func:`loglab_engine.store.connect`)."""
        self._conn = conn

    def _event(
        self,
        actor: Actor,
        where: tuple[uuid.UUID, uuid.UUID],
        kind: EventKind,
        *,
        qso_id: uuid.UUID | None = None,
        reason: str | None = None,
    ) -> None:
        """Record one step of the number ``where`` (operation, attempt) names."""
        try:
            self._conn.execute(
                """
                INSERT INTO serial.event (operation_id, attempt, kind, qso_id, reason, session_id)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (*where, kind, qso_id, reason, actor.session_id),
            )
        except errors.InsufficientPrivilege as error:
            raise NotAuthorizedError(error.diag.message_primary or str(error)) from error

    def reserve(
        self, operation_id: uuid.UUID, attempt: uuid.UUID, scope: str, *, actor: Actor
    ) -> Reservation:
        """Hand the next number in ``scope`` to ``attempt``, or return the one it already holds.

        Raises:
            SerialConflictError: ``attempt`` already holds a number in another scope.
            NotAuthorizedError: The actor is not signed in to log (Principle XXI).
        """
        if not 1 <= len(scope) <= MAX_SCOPE:
            raise SerialError(f"a serial number scope is 1 to {MAX_SCOPE} characters")
        held = self.get(operation_id, attempt)
        if held is None:
            try:
                with self._conn.transaction():
                    self._conn.execute(
                        """
                        INSERT INTO serial.counter (operation_id, scope, next_number)
                        VALUES (%s, %s, 1)
                        ON CONFLICT DO NOTHING
                        """,
                        (operation_id, scope),
                    )
                    # The row lock taken here makes every reservation in the
                    # scope wait its turn: no two get the same number.
                    row = self._conn.execute(
                        """
                        UPDATE serial.counter SET next_number = next_number + 1
                        WHERE operation_id = %s AND scope = %s
                        RETURNING next_number - 1
                        """,
                        (operation_id, scope),
                    ).fetchone()
                    if row is None:  # pragma: no cover - the row was made just above
                        raise SerialError("the serial number counter is missing")
                    self._conn.execute(
                        """
                        INSERT INTO serial.reservation
                            (operation_id, attempt, scope, number, position, session_id)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        (operation_id, attempt, scope, row[0], actor.station, actor.session_id),
                    )
                    self._event(actor, (operation_id, attempt), "reserved")
            except errors.InsufficientPrivilege as error:
                raise NotAuthorizedError(error.diag.message_primary or str(error)) from error
            except errors.UniqueViolation:
                # The same attempt, asked for twice at once: the other request
                # won, and its number stands. This one spent nothing, because
                # its whole transaction, counter step included, rolled back.
                pass
            except errors.ForeignKeyViolation as error:
                raise SerialError("no operation has that ID") from error
            held = self.get(operation_id, attempt)
            if held is None:  # pragma: no cover - reserved just above
                raise SerialError("the reservation could not be made")
        if held.scope != scope:
            msg = (
                f"this QSO attempt already holds number {held.number} in {held.scope}, "
                f"not {scope}; start a new attempt"
            )
            raise SerialConflictError(msg)
        return held

    def get(self, operation_id: uuid.UUID, attempt: uuid.UUID) -> Reservation | None:
        """The number ``attempt`` holds, or ``None``."""
        row = self._conn.execute(
            _RESERVATION + " WHERE r.operation_id = %s AND r.attempt = %s",
            (operation_id, attempt),
        ).fetchone()
        return None if row is None else _reservation(row)

    def _held(self, operation_id: uuid.UUID, attempt: uuid.UUID) -> Reservation:
        """The reservation of ``attempt``, locked until the transaction ends."""
        locked = self._conn.execute(
            "SELECT 1 FROM serial.reservation WHERE operation_id = %s AND attempt = %s FOR SHARE",
            (operation_id, attempt),
        ).fetchone()
        found = None if locked is None else self.get(operation_id, attempt)
        if found is None:
            raise ReservationNotFoundError(f"no serial number is held for attempt {attempt}")
        return found

    def mark_transmitted(
        self, operation_id: uuid.UUID, attempt: uuid.UUID, *, actor: Actor
    ) -> Reservation:
        """Record that the number may have gone out on the air. Doing it twice changes nothing.

        Raises:
            ReservationNotFoundError: ``attempt`` holds no number.
            SerialConflictError: The number was already abandoned.
        """
        with self._conn.transaction():
            held = self._held(operation_id, attempt)
            if held.state == "abandoned":
                raise SerialConflictError(f"number {held.number} was abandoned")
            if held.state == "reserved":
                try:
                    with self._conn.transaction():
                        self._event(actor, (operation_id, attempt), "transmitted")
                except errors.UniqueViolation:
                    pass  # marked at the same moment by a retried request
        return self._found(operation_id, attempt)

    def commit(
        self, operation_id: uuid.UUID, attempt: uuid.UUID, qso_id: uuid.UUID, *, actor: Actor
    ) -> Reservation:
        """Tie the number to the QSO it was sent in. Committing it again to the same QSO is fine.

        Call it in the same database transaction that stores the QSO, so the
        two are kept together or not at all (Principle XIV).

        Raises:
            ReservationNotFoundError: ``attempt`` holds no number.
            SerialConflictError: The number was abandoned, or went with another QSO.
        """
        with self._conn.transaction():
            held = self._held(operation_id, attempt)
            if held.state == "committed":
                if held.qso_id != qso_id:
                    msg = f"number {held.number} already went with another QSO"
                    raise SerialConflictError(msg)
                return held
            if held.state == "abandoned":
                msg = f"number {held.number} was abandoned, so it can't go with a QSO now"
                raise SerialConflictError(msg)
            try:
                with self._conn.transaction():
                    self._event(actor, (operation_id, attempt), "committed", qso_id=qso_id)
            except errors.UniqueViolation as error:
                msg = "that QSO already has a serial number, or this one was just used"
                raise SerialConflictError(msg) from error
        return self._found(operation_id, attempt)

    def abandon(
        self,
        operation_id: uuid.UUID,
        attempt: uuid.UUID,
        *,
        actor: Actor,
        reason: str | None = None,
    ) -> Reservation:
        """Retire the number for good; it is never handed out again. Doing it twice changes nothing.

        Raises:
            ReservationNotFoundError: ``attempt`` holds no number.
            SerialConflictError: The number already went with a QSO.
        """
        _check_reason(reason)
        with self._conn.transaction():
            held = self._held(operation_id, attempt)
            if held.state == "committed":
                raise SerialConflictError(f"number {held.number} already went with a QSO")
            if held.state != "abandoned":
                try:
                    with self._conn.transaction():
                        self._event(actor, (operation_id, attempt), "abandoned", reason=reason)
                except errors.UniqueViolation:
                    pass  # ended at the same moment by a retried request
        return self._found(operation_id, attempt)

    def _found(self, operation_id: uuid.UUID, attempt: uuid.UUID) -> Reservation:
        found = self.get(operation_id, attempt)
        if found is None:  # pragma: no cover - held above
            raise ReservationNotFoundError(f"no serial number is held for attempt {attempt}")
        return found

    def peek(self, operation_id: uuid.UUID, scope: str) -> int:
        """The number ``scope`` would hand out next, without reserving it."""
        row = self._conn.execute(
            "SELECT next_number FROM serial.counter WHERE operation_id = %s AND scope = %s",
            (operation_id, scope),
        ).fetchone()
        return 1 if row is None else int(row[0])

    def counters(self, operation_id: uuid.UUID) -> tuple[Counter, ...]:
        """Every scope of the operation that has handed out a number, by scope."""
        rows = self._conn.execute(
            "SELECT scope, next_number FROM serial.counter WHERE operation_id = %s ORDER BY scope",
            (operation_id,),
        ).fetchall()
        return tuple(Counter(scope=r[0], next_number=r[1]) for r in rows)

    def reservations(self, operation_id: uuid.UUID) -> tuple[Reservation, ...]:
        """Every number the operation handed out, by scope and number."""
        rows = self._conn.execute(
            _RESERVATION + " WHERE r.operation_id = %s ORDER BY r.scope, r.number",
            (operation_id,),
        ).fetchall()
        return tuple(_reservation(r) for r in rows)

    def audit(self, operation_id: uuid.UUID) -> tuple[Event, ...]:
        """Every step of every number of the operation, in the order they happened."""
        rows = self._conn.execute(
            """
            SELECT e.attempt, r.scope, r.number, r.position, e.kind, e.at, o.callsign,
                   e.qso_id, e.reason
            FROM serial.event e
            JOIN serial.reservation r ON r.operation_id = e.operation_id AND r.attempt = e.attempt
            JOIN log.session s ON s.id = e.session_id
            JOIN log.operator o ON o.id = s.operator_id
            WHERE e.operation_id = %s
            ORDER BY e.id
            """,
            (operation_id,),
        ).fetchall()
        return tuple(
            Event(
                attempt=r[0],
                scope=r[1],
                number=r[2],
                position=r[3],
                kind=cast("EventKind", r[4]),
                at=r[5],
                operator=r[6],
                qso_id=r[7],
                reason=r[8],
            )
            for r in rows
        )


__all__ = [
    "Counter",
    "Event",
    "Reservation",
    "ReservationNotFoundError",
    "SerialConflictError",
    "SerialEngine",
    "SerialError",
    "State",
]
