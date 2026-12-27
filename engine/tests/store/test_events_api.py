# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Every signed-in client hears at once that the log changed (Principles II and XXI)."""

from __future__ import annotations

import json
import time
import uuid
from typing import TYPE_CHECKING, Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from loglab_engine.adif import Field, Record
from loglab_engine.api import create_app
from loglab_engine.store import IdentityStore, LogStore, Permission, StoreError
from loglab_engine.store.watch import CHANNEL, LogWatch

from .conftest import ADMIN_SECRET, VISITOR_SECRET, conninfo

if TYPE_CHECKING:
    from collections.abc import Iterator

    from psycopg.rows import TupleRow

    from loglab_engine.store import Actor

MARK = "LabLog-Log-Mark"


def _wait_for_change(watch: LogWatch, mark: str) -> str:
    """The first mark after ``mark``; fails if none comes within five seconds."""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if watch.mark() != mark:
            return watch.mark()
        time.sleep(0.01)
    pytest.fail("the change was never announced")


@pytest.fixture
def watch(database: str) -> Iterator[LogWatch]:
    """A watch on this test's log, already listening."""
    found = LogWatch(conninfo(database))
    before = found.mark()
    found.start()
    _wait_for_change(found, before)  # listening counts as a change
    yield found
    found.stop()


@pytest.fixture
def client(database: str, watch: LogWatch) -> TestClient:
    """The Engine's API on this test's database, hearing its changes."""
    app = create_app(conninfo(database))
    app.state.log_watch = watch
    return TestClient(app)


def _sign_in(client: TestClient, callsign: str, secret: str, station: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/sessions", json={"callsign": callsign, "secret": secret, "station": station}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture
def k9ksu(client: TestClient, shack: Actor) -> dict[str, str]:
    """K9KSU's headers, at the first Field Day position."""
    del shack
    return _sign_in(client, "K9KSU", ADMIN_SECRET, "fd-1")


@pytest.fixture
def w0xyz(client: TestClient, identity: IdentityStore, shack: Actor) -> dict[str, str]:
    """W0XYZ's headers, at the second position."""
    identity.add_operator(shack, "W0XYZ", VISITOR_SECRET, [Permission.VIEW, Permission.LOG])
    return _sign_in(client, "W0XYZ", VISITOR_SECRET, "fd-2")


def _record(call: str) -> Record:
    return Record((Field("CALL", call), Field("BAND", "20m"), Field("MODE", "CW")))


def _events(client: TestClient, headers: dict[str, str]) -> list[dict[str, Any]]:
    url = "/api/v1/events?max_seconds=1"
    with client.stream("GET", url, headers=headers) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/x-ndjson")
        return [json.loads(line) for line in response.iter_lines() if line]


def test_every_kind_of_change_is_announced(store: LogStore, shack: Actor, watch: LogWatch) -> None:
    """Entering, editing, deleting and restoring a QSO each move the mark."""
    mark = watch.mark()
    qso = store.create_qso(_record("W1AW"), actor=shack)
    mark = _wait_for_change(watch, mark)
    store.edit_qso(qso.qso_id, _record("W1AX"), actor=shack, base_version=1)
    mark = _wait_for_change(watch, mark)
    store.delete_qso(qso.qso_id, actor=shack)
    mark = _wait_for_change(watch, mark)
    store.restore_qso(qso.qso_id, actor=shack)
    _wait_for_change(watch, mark)


def test_only_a_committed_change_is_announced(
    store: LogStore, conn: psycopg.Connection[TupleRow], shack: Actor, watch: LogWatch
) -> None:
    """Nothing is heard until a QSO is logged, nor ever if it is not (Principle XV)."""
    taken = uuid.uuid4()
    mark = watch.mark()
    with conn.transaction():
        store.create_qso(_record("W1AW"), actor=shack, qso_id=taken)
        time.sleep(0.3)
        assert watch.mark() == mark
    mark = _wait_for_change(watch, mark)
    with pytest.raises(StoreError):
        store.create_qso(_record("K1ABC"), actor=shack, qso_id=taken)
    time.sleep(0.3)
    assert watch.mark() == mark


def test_erasing_pretend_qsos_is_announced(database: str) -> None:
    """An erasure makes no changeset, so it has an announcement of its own."""
    with psycopg.connect(conninfo(database), autocommit=True) as conn:
        triggers = conn.execute(
            """
            SELECT tgrelid::regclass::text FROM pg_trigger
            WHERE tgfoid = 'log.announce_change'::regproc ORDER BY 1
            """
        ).fetchall()
    assert triggers == [("log.changeset",), ("log.pretend_erasure",)]


def test_a_lost_connection_counts_as_a_change(
    conn: psycopg.Connection[TupleRow], watch: LogWatch, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What was missed while not listening is unknown, so clients read the log again."""
    monkeypatch.setattr("loglab_engine.store.watch.RETRY_SECONDS", 0.05)
    mark = watch.mark()
    ended = conn.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
        " WHERE datname = current_database() AND query = %s",
        (f"LISTEN {CHANNEL}",),
    ).fetchall()
    assert ended == [(True,)]
    _wait_for_change(watch, mark)


def test_another_stations_qso_reaches_the_stream(
    client: TestClient, k9ksu: dict[str, str], w0xyz: dict[str, str], watch: LogWatch
) -> None:
    """The mark K9KSU's Log was read at no longer matches once W0XYZ logs a QSO."""
    before = client.get("/api/v1/qsos", headers=k9ksu)
    assert before.json() == []
    lines = _events(client, k9ksu)
    assert [line["log"] for line in lines] == [before.headers[MARK]]
    assert lines[0]["rig"]["station"] == "fd-1"

    fields = [{"name": "CALL", "value": "W1AW"}, {"name": "BAND", "value": "20m"}]
    logged = client.post("/api/v1/qsos", headers=w0xyz, json={"fields": fields})
    assert logged.status_code == 201, logged.text
    now = _wait_for_change(watch, before.headers[MARK])

    assert _events(client, k9ksu)[0]["log"] == now
    after = client.get("/api/v1/qsos", headers=k9ksu)
    assert [q["call"] for q in after.json()] == ["W1AW"]
    assert after.headers[MARK] == now


def test_the_stream_needs_a_signed_in_viewer(client: TestClient) -> None:
    """Nobody hears anything without signing in (Principle XXI)."""
    assert client.get("/api/v1/events").status_code == 401
    wrong = {"Authorization": "Bearer nobody"}
    assert client.get("/api/v1/events", headers=wrong).status_code == 401
