# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The serial number engine through the API: brian's six rules (2026-12-27).

1. Unique within the scope; 2. the QSO records the number reserved for it;
3. numbers rise; 4. gaps are fine; 5. no renumbering; 6. a number that may
have been sent is never handed out again.
"""

from __future__ import annotations

import threading
import uuid
from typing import TYPE_CHECKING, Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from loglab_engine.api import create_app
from loglab_engine.serials import SerialConflictError, SerialEngine
from loglab_engine.store import IdentityStore, Permission, connect

from .conftest import ADMIN_SECRET, VISITOR_SECRET, conninfo

if TYPE_CHECKING:
    from psycopg.rows import TupleRow

    from loglab_engine.store import Actor

API = "/api/v1"


@pytest.fixture
def client(database: str) -> TestClient:
    """The Engine's API on this test's database."""
    return TestClient(create_app(conninfo(database)))


def _sign_in(client: TestClient, callsign: str, secret: str, station: str) -> dict[str, str]:
    response = client.post(
        f"{API}/sessions", json={"callsign": callsign, "secret": secret, "station": station}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture
def k9ksu(client: TestClient, shack: Actor) -> dict[str, str]:
    """K9KSU at position one: an administrator."""
    del shack
    return _sign_in(client, "K9KSU", ADMIN_SECRET, "fl-1")


@pytest.fixture
def w0xyz(client: TestClient, identity: IdentityStore, shack: Actor) -> dict[str, str]:
    """W0XYZ at position two: view and log only."""
    identity.add_operator(shack, "W0XYZ", VISITOR_SECRET, [Permission.VIEW, Permission.LOG])
    return _sign_in(client, "W0XYZ", VISITOR_SECRET, "fl-2")


def _operation(client: TestClient, headers: dict[str, str], body: dict[str, Any]) -> str:
    response = client.post(f"{API}/operations", headers=headers, json=body)
    assert response.status_code == 201, response.text
    op_id: str = response.json()["id"]
    return op_id


SS = {
    "overlay": "arrl-ss-cw",
    "name": "Sweepstakes CW",
    "station_call": "W0CY",
    "sent": {"precedence": "M", "check": "98", "section": "KS"},
}


@pytest.fixture
def ss(client: TestClient, k9ksu: dict[str, str]) -> str:
    """A Sweepstakes operation: one sequence for the whole operation."""
    return _operation(client, k9ksu, SS)


def _reserve(
    client: TestClient,
    headers: dict[str, str],
    op: str,
    attempts: list[uuid.UUID] | None = None,
    **on: str,
) -> list[dict[str, Any]]:
    body: dict[str, Any] = {"attempts": [str(a) for a in attempts or [uuid.uuid4()]], **on}
    response = client.post(f"{API}/operations/{op}/serials", headers=headers, json=body)
    assert response.status_code == 200, response.text
    out: list[dict[str, Any]] = response.json()
    return out


def _qso(call: str, band: str = "20m", mode: str = "CW") -> list[dict[str, str]]:
    return [
        {"name": "CALL", "value": call},
        {"name": "QSO_DATE", "value": "20271106"},
        {"name": "TIME_ON", "value": "2130"},
        {"name": "BAND", "value": band},
        {"name": "MODE", "value": mode},
        {"name": "SRX", "value": "12"},
        {"name": "PRECEDENCE", "value": "A"},
        {"name": "CHECK", "value": "71"},
        {"name": "ARRL_SECT", "value": "CT"},
    ]


def _store(  # noqa: PLR0913 - a QSO's whole request, as each test varies it
    client: TestClient,
    headers: dict[str, str],
    op: str,
    attempt: str | None,
    fields: list[dict[str, str]],
    *,
    qso_id: uuid.UUID | None = None,
) -> Response:
    body: dict[str, Any] = {"fields": fields, "operation": {"id": op}}
    if attempt is not None:
        body["serial"] = attempt
    if qso_id is not None:
        body["id"] = str(qso_id)
    return client.post(f"{API}/qsos", headers=headers, json=body)


def _values(qso: dict[str, Any]) -> dict[str, str]:
    return {f["name"]: f["value"] for f in qso["fields"]}


def test_two_positions_get_different_numbers_in_rising_order(
    client: TestClient, k9ksu: dict[str, str], w0xyz: dict[str, str], ss: str
) -> None:
    """Rules 1 and 3: one sequence, each number once, handed out going up."""
    first = _reserve(client, k9ksu, ss)[0]
    second = _reserve(client, w0xyz, ss)[0]
    third = _reserve(client, k9ksu, ss)[0]
    assert [first["number"], second["number"], third["number"]] == [1, 2, 3]
    assert {first["scope"], second["scope"]} == {"all"}
    assert (first["position"], second["position"]) == ("fl-1", "fl-2")
    assert first["state"] == "reserved"


def test_asking_again_for_the_same_attempt_returns_the_same_number(
    client: TestClient, k9ksu: dict[str, str], ss: str
) -> None:
    """A retried request, or a browser that restarted, keeps its number and spends none."""
    attempt = uuid.uuid4()
    once = _reserve(client, k9ksu, ss, [attempt])[0]
    again = _reserve(client, k9ksu, ss, [attempt])[0]
    assert once["number"] == again["number"] == 1
    got = client.get(f"{API}/operations/{ss}/serials/{attempt}", headers=k9ksu).json()
    assert got["number"] == 1
    assert _reserve(client, k9ksu, ss)[0]["number"] == 2


def test_the_qso_is_logged_with_the_number_reserved_for_it(
    client: TestClient, k9ksu: dict[str, str], w0xyz: dict[str, str], ss: str
) -> None:
    """Rule 2: STX is the committed number, and QSOs may finish in any order (rule 4)."""
    a = _reserve(client, k9ksu, ss)[0]
    b = _reserve(client, w0xyz, ss)[0]
    second = _store(client, w0xyz, ss, b["attempt"], _qso("W1AW"))
    assert second.status_code == 201, second.text
    first = _store(client, k9ksu, ss, a["attempt"], _qso("K5ZD"))
    assert first.status_code == 201, first.text
    assert _values(first.json()["qso"])["STX"] == "1"
    assert _values(second.json()["qso"])["STX"] == "2"
    held = client.get(f"{API}/operations/{ss}/serials/{a['attempt']}", headers=k9ksu).json()
    assert held["state"] == "committed"
    assert held["qso_id"] == first.json()["qso"]["id"]


def test_a_number_goes_with_only_one_qso(
    client: TestClient, k9ksu: dict[str, str], ss: str
) -> None:
    """Rule 1: a second QSO can't take a number already used."""
    a = _reserve(client, k9ksu, ss)[0]
    assert _store(client, k9ksu, ss, a["attempt"], _qso("K5ZD")).status_code == 201
    again = _store(client, k9ksu, ss, a["attempt"], _qso("W1AW"))
    assert again.status_code == 409
    assert "another QSO" in again.json()["detail"]


def test_a_journaled_qso_sent_twice_keeps_its_one_number(
    client: TestClient, k9ksu: dict[str, str], ss: str
) -> None:
    """Principle XV: the browser re-sends its journal; nothing is logged or numbered twice."""
    a = _reserve(client, k9ksu, ss)[0]
    qso_id = uuid.uuid4()
    first = _store(client, k9ksu, ss, a["attempt"], _qso("K5ZD"), qso_id=qso_id)
    again = _store(client, k9ksu, ss, a["attempt"], _qso("K5ZD"), qso_id=qso_id)
    assert (first.status_code, again.status_code) == (201, 200)
    assert _values(again.json()["qso"])["STX"] == "1"


def test_an_abandoned_number_is_never_handed_out_again(
    client: TestClient, k9ksu: dict[str, str], ss: str
) -> None:
    """Rule 6: it may have been sent, so it stays a gap (rule 4), with its reason kept."""
    a = _reserve(client, k9ksu, ss)[0]
    path = f"{API}/operations/{ss}/serials/{a['attempt']}"
    assert client.post(f"{path}/transmitted", headers=k9ksu).json()["state"] == "transmitted"
    gone = client.post(f"{path}/abandon", headers=k9ksu, json={"reason": "no contact"})
    assert gone.json()["state"] == "abandoned"
    assert gone.json()["reason"] == "no contact"
    assert _reserve(client, k9ksu, ss)[0]["number"] == 2
    late = _store(client, k9ksu, ss, a["attempt"], _qso("K5ZD"))
    assert late.status_code == 409
    assert "abandoned" in late.json()["detail"]


def test_a_used_number_cant_be_abandoned(
    client: TestClient, k9ksu: dict[str, str], ss: str
) -> None:
    """A committed number stays with its QSO (rule 5)."""
    a = _reserve(client, k9ksu, ss)[0]
    assert _store(client, k9ksu, ss, a["attempt"], _qso("K5ZD")).status_code == 201
    path = f"{API}/operations/{ss}/serials/{a['attempt']}/abandon"
    assert client.post(path, headers=k9ksu, json={}).status_code == 409


def test_a_deleted_qso_keeps_its_number(client: TestClient, k9ksu: dict[str, str], ss: str) -> None:
    """Deleting the QSO leaves a gap: its number is not reused or renumbered (rules 4-6)."""
    a = _reserve(client, k9ksu, ss)[0]
    qso = _store(client, k9ksu, ss, a["attempt"], _qso("K5ZD")).json()["qso"]
    deleted = client.post(f"{API}/qsos/{qso['id']}/delete", headers=k9ksu, json={})
    assert deleted.status_code == 200, deleted.text
    assert _reserve(client, k9ksu, ss)[0]["number"] == 2


def test_a_qso_must_say_the_number_it_was_reserved(
    client: TestClient, k9ksu: dict[str, str], ss: str
) -> None:
    """Rule 2: a typed STX that differs from the reservation is refused, not overwritten."""
    a = _reserve(client, k9ksu, ss)[0]
    fields = [*_qso("K5ZD"), {"name": "STX", "value": "7"}]
    refused = _store(client, k9ksu, ss, a["attempt"], fields)
    assert refused.status_code == 409
    same = [*_qso("K5ZD"), {"name": "STX", "value": "001"}]
    assert _store(client, k9ksu, ss, a["attempt"], same).status_code == 201


def test_status_peek_and_audit(client: TestClient, k9ksu: dict[str, str], ss: str) -> None:
    """The counters, the next number (nothing reserved), and every step of every number."""
    peek = client.get(f"{API}/operations/{ss}/serials/next", headers=k9ksu).json()
    assert peek == {"scope": "all", "number": 1}
    a = _reserve(client, k9ksu, ss)[0]
    assert client.get(f"{API}/operations/{ss}/serials/next", headers=k9ksu).json()["number"] == 2
    assert _store(client, k9ksu, ss, a["attempt"], _qso("K5ZD")).status_code == 201
    status = client.get(f"{API}/operations/{ss}/serials", headers=k9ksu).json()
    assert status["numbered"] is True
    assert status["scope"] == "global"
    assert status["counters"] == [{"scope": "all", "next_number": 2}]
    assert [n["state"] for n in status["numbers"]] == ["committed"]
    audit = client.get(f"{API}/operations/{ss}/serials/audit", headers=k9ksu).json()
    assert [(e["kind"], e["operator"], e["number"]) for e in audit] == [
        ("reserved", "K9KSU", 1),
        ("committed", "K9KSU", 1),
    ]


def test_one_number_at_a_time_unless_the_template_allows_blocks(
    client: TestClient, k9ksu: dict[str, str], ss: str
) -> None:
    """Blocks leave gaps and send numbers out of order: off unless the rules allow them."""
    body = {"attempts": [str(uuid.uuid4()), str(uuid.uuid4())]}
    response = client.post(f"{API}/operations/{ss}/serials", headers=k9ksu, json=body)
    assert response.status_code == 422


def test_an_operation_without_serials_hands_out_none(
    client: TestClient, k9ksu: dict[str, str]
) -> None:
    """Winter Field Day sends no serial number, so it has none to give."""
    wfd = _operation(
        client,
        k9ksu,
        {
            "overlay": "wfd",
            "name": "WFD 2027",
            "station_call": "W0CY",
            "sent": {"class": "2O", "section": "KS"},
        },
    )
    body = {"attempts": [str(uuid.uuid4())]}
    assert client.post(f"{API}/operations/{wfd}/serials", headers=k9ksu, json=body).status_code == (
        409
    )
    status = client.get(f"{API}/operations/{wfd}/serials", headers=k9ksu).json()
    assert status["numbered"] is False
    qso = [
        {"name": "CALL", "value": "W1AW"},
        {"name": "QSO_DATE", "value": "20270123"},
        {"name": "TIME_ON", "value": "1700"},
        {"name": "BAND", "value": "40m"},
        {"name": "MODE", "value": "SSB"},
        {"name": "CLASS", "value": "1H"},
        {"name": "ARRL_SECT", "value": "CT"},
    ]
    stored = _store(client, k9ksu, wfd, None, qso)
    assert stored.status_code == 201, stored.text
    assert "STX" not in _values(stored.json()["qso"])
    refused = _store(client, k9ksu, wfd, str(uuid.uuid4()), qso)
    assert refused.status_code == 422


def test_logging_needs_the_log_permission(
    client: TestClient, identity: IdentityStore, shack: Actor, ss: str
) -> None:
    """Principle XXI: a view-only operator gets no numbers."""
    identity.add_operator(shack, "N0VEW", VISITOR_SECRET, [Permission.VIEW])
    viewer = _sign_in(client, "N0VEW", VISITOR_SECRET, "fl-3")
    body = {"attempts": [str(uuid.uuid4())]}
    assert client.post(f"{API}/operations/{ss}/serials", headers=viewer, json=body).status_code == (
        403
    )


TEN = {
    "overlay": "arrl-10",
    "name": "10 Meter 2027",
    "station_call": "W0CY",
}


def test_ten_meters_numbers_only_dx_stations(client: TestClient, k9ksu: dict[str, str]) -> None:
    """ARRL 10 m rules 4.2-4.3: W/VE send their state, DX a serial number."""
    home = _operation(client, k9ksu, {**TEN, "sent": {"side": "WVE", "state": "KS"}})
    away = _operation(client, k9ksu, {**TEN, "name": "DX", "sent": {"side": "DX"}})
    body = {"attempts": [str(uuid.uuid4())], "band": "10m", "mode": "CW"}
    refused = client.post(f"{API}/operations/{home}/serials", headers=k9ksu, json=body)
    assert refused.status_code == 409
    qso = [
        {"name": "CALL", "value": "W1AW"},
        {"name": "QSO_DATE", "value": "20271211"},
        {"name": "TIME_ON", "value": "1500"},
        {"name": "BAND", "value": "10m"},
        {"name": "MODE", "value": "CW"},
        {"name": "RST_RCVD", "value": "599"},
        {"name": "STATE", "value": "CT"},
    ]
    stored = _values(_store(client, k9ksu, home, None, qso).json()["qso"])
    assert stored["MY_STATE"] == "KS"
    assert stored["STX_STRING"] == "KS"
    assert "STX" not in stored
    a = _reserve(client, k9ksu, away, band="10m", mode="CW")[0]
    dx = _values(_store(client, k9ksu, away, a["attempt"], qso).json()["qso"])
    assert dx["STX"] == "1"
    assert dx["STX_STRING"] == "1"
    assert "MY_STATE" not in dx


def test_a_state_is_not_needed_from_a_dx_station(client: TestClient, k9ksu: dict[str, str]) -> None:
    """A sent part whose when doesn't hold is neither asked for nor checked."""
    response = client.post(
        f"{API}/operations", headers=k9ksu, json={**TEN, "sent": {"side": "WVE"}}
    )
    assert response.status_code == 422
    assert "state" in response.text.lower()


def test_simultaneous_requests_never_share_a_number(database: str, shack: Actor) -> None:
    """Rule 1 under load: many positions asking at once each get their own number."""
    setup = connect(conninfo(database))
    op_id = uuid.uuid4()
    setup.execute(
        """
        INSERT INTO workspace.operation (id, overlay, name, station_call, session_id)
        VALUES (%s, 'arrl-ss-cw', 'Load', 'W0CY', %s)
        """,
        (op_id, shack.session_id),
    )
    got: list[int] = []
    errors: list[BaseException] = []

    def ask() -> None:
        try:
            with connect(conninfo(database)) as conn:
                engine = SerialEngine(conn)
                for _ in range(10):
                    got.append(engine.reserve(op_id, uuid.uuid4(), "all", actor=shack).number)
        except BaseException as error:  # noqa: BLE001 - reported below
            errors.append(error)

    threads = [threading.Thread(target=ask) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert sorted(got) == list(range(1, 61))
    with pytest.raises(psycopg.errors.UniqueViolation):
        setup.execute(
            """
            INSERT INTO serial.reservation
                (operation_id, attempt, scope, number, position, session_id)
            VALUES (%s, %s, 'all', 1, 'fl-1', %s)
            """,
            (op_id, uuid.uuid4(), shack.session_id),
        )
    with pytest.raises(psycopg.errors.RestrictViolation):
        setup.execute("UPDATE serial.counter SET next_number = 1 WHERE operation_id = %s", (op_id,))
    with pytest.raises(psycopg.errors.RestrictViolation):
        setup.execute("DELETE FROM serial.reservation WHERE operation_id = %s", (op_id,))
    setup.close()


def test_per_band_scopes_number_each_band_apart(
    conn: psycopg.Connection[TupleRow], shack: Actor
) -> None:
    """Each scope is its own sequence; an attempt can't move to another scope."""
    op_id = uuid.uuid4()
    conn.execute(
        """
        INSERT INTO workspace.operation (id, overlay, name, station_call, session_id)
        VALUES (%s, 'arrl-ss-cw', 'Bands', 'W0CY', %s)
        """,
        (op_id, shack.session_id),
    )
    engine = SerialEngine(conn)
    twenty = [engine.reserve(op_id, uuid.uuid4(), "band 20m", actor=shack).number for _ in "ab"]
    forty = engine.reserve(op_id, uuid.uuid4(), "band 40m", actor=shack)
    assert (twenty, forty.number) == ([1, 2], 1)
    with pytest.raises(SerialConflictError):
        engine.reserve(op_id, forty.attempt, "band 20m", actor=shack)
