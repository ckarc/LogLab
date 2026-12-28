# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Country and zones worked out from the call: asked for, and added to QSOs, marked."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient

from loglab_engine.api import create_app
from loglab_engine.store.agent import AgentKeyStore

from .conftest import ADMIN_SECRET, conninfo

if TYPE_CHECKING:
    import psycopg
    from psycopg.rows import TupleRow

    from loglab_engine.store import Actor

MARK = "APP_LOGLAB_FROM_CALL"


@pytest.fixture
def client(database: str) -> TestClient:
    """The Engine's API on this test's database."""
    return TestClient(create_app(conninfo(database)))


@pytest.fixture
def k9ksu(client: TestClient, shack: Actor) -> dict[str, str]:
    """K9KSU's headers, signed in at the station fd-1."""
    del shack
    response = client.post(
        "/api/v1/sessions",
        json={"callsign": "K9KSU", "secret": ADMIN_SECRET, "station": "fd-1"},
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture
def licensed(conn: psycopg.Connection[TupleRow]) -> None:
    """The FCC list has K9KSU in Kansas."""
    conn.execute(
        "INSERT INTO reference.license (source, record_id, call, state, active) "
        "VALUES ('fcc', '1', 'K9KSU', 'KS', true)"
    )


def _fields(call: str, **more: str) -> list[dict[str, str]]:
    given = {
        "CALL": call,
        "QSO_DATE": "20261128",
        "TIME_ON": "0100",
        "BAND": "20m",
        "MODE": "CW",
        **more,
    }
    return [{"name": n, "value": v} for n, v in given.items()]


def _values(body: Any) -> dict[str, str]:  # noqa: ANN401 - a JSON answer
    return {f["name"]: f["value"] for f in body["qso"]["fields"]}


def _log(
    client: TestClient, headers: dict[str, str], fields: list[dict[str, str]], **more: object
) -> Any:  # noqa: ANN401 - a JSON answer
    response = client.post("/api/v1/qsos", headers=headers, json={"fields": fields, **more})
    assert response.status_code in {200, 201}, response.text
    return response.json()


def _contest(client: TestClient, headers: dict[str, str], overlay: str, zone: str) -> str:
    response = client.post(
        "/api/v1/operations",
        headers=headers,
        json={
            "overlay": overlay,
            "name": overlay,
            "station_call": "K9KSU",
            "sent": {"zone": zone},
        },
    )
    assert response.status_code == 201, response.text
    operation: str = response.json()["id"]
    return operation


@pytest.mark.usefixtures("licensed")
def test_asking_where_a_call_is(client: TestClient, k9ksu: dict[str, str]) -> None:
    """The license list's state gives the zones, and the answer says what it rests on."""
    body = client.get("/api/v1/place?call=k9ksu/p", headers=k9ksu).json()
    assert (body["call"], body["country"]) == ("K9KSU/P", "United States of America")
    assert (body["cq_zone"], body["itu_zone"], body["basis"]) == (4, 7, "license")
    assert body["released"] >= "2026-12-24"
    nowhere = client.get("/api/v1/place?call=K9KSU/MM", headers=k9ksu).json()
    assert (nowhere["dxcc"], nowhere["cq_zone"], nowhere["basis"]) == (None, None, None)


def test_asking_needs_a_sign_in_and_a_call(client: TestClient, k9ksu: dict[str, str]) -> None:
    """Principles XXI and XII."""
    assert client.get("/api/v1/place?call=K9KSU").status_code == 401
    assert client.get("/api/v1/place?call=K9%20KSU", headers=k9ksu).status_code == 422


def test_an_everyday_qso_gets_its_country_and_zones(
    client: TestClient, k9ksu: dict[str, str]
) -> None:
    """All four fields are added, and named as worked out from the call."""
    values = _values(_log(client, k9ksu, _fields("DL1ABC")))
    assert (values["DXCC"], values["CQZ"], values["ITUZ"]) == ("230", "14", "28")
    assert values[MARK] == "COUNTRY DXCC CQZ ITUZ"


@pytest.mark.parametrize(
    ("overlay", "received", "other"), [("cq-ww-cw", "CQZ", "ITUZ"), ("iaru-hf", "ITUZ", "CQZ")]
)
def test_a_contest_zone_is_only_ever_what_was_received(
    client: TestClient, k9ksu: dict[str, str], overlay: str, received: str, other: str
) -> None:
    """Where the zone is the exchange, an unheard one is left out, never filled in."""
    ref = {"id": _contest(client, k9ksu, overlay, "7"), "gota": False}
    unheard = _values(_log(client, k9ksu, _fields("DL1ABC"), operation=ref))
    assert received not in unheard
    assert unheard[MARK].split() == ["COUNTRY", "DXCC", other]
    heard = _values(_log(client, k9ksu, _fields("DL2ABC", **{received: "15"}), operation=ref))
    assert heard[received] == "15"  # as sent, whatever the call says
    assert received not in heard[MARK].split()


def test_a_worked_out_zone_is_not_an_earlier_exchange(
    client: TestClient, k9ksu: dict[str, str]
) -> None:
    """LabLog's own guess on an old QSO is never offered as what the station sent then."""
    _log(client, k9ksu, _fields("DL1ABC"))
    ask = "/api/v1/overlays/cq-ww-cw/carried?call="
    ref = {"id": _contest(client, k9ksu, "iaru-hf", "7"), "gota": False}
    _log(client, k9ksu, _fields("DL3ABC", ITUZ="28"), operation=ref)  # its CQ zone is worked out
    assert client.get(f"{ask}DL3ABC", headers=k9ksu).json() == []
    assert client.get(f"{ask}DL1ABC", headers=k9ksu).json() == []
    _log(client, k9ksu, _fields("DL4ABC", ITUZ="28", CQZ="14"), operation=ref)
    [heard] = client.get(f"{ask}DL4ABC", headers=k9ksu).json()
    assert heard["value"] == "14"


def test_a_resent_qso_is_the_same_qso_after_the_lists_change(
    client: TestClient, k9ksu: dict[str, str], conn: psycopg.Connection[TupleRow]
) -> None:
    """A journal's re-send still matches when a license list came in between (Principle XV)."""
    qso_id = str(uuid.uuid4())
    first = _log(client, k9ksu, _fields("W9ZZZ"), id=qso_id)
    conn.execute(
        "INSERT INTO reference.license (source, record_id, call, state, active) "
        "VALUES ('fcc', '2', 'W9ZZZ', 'CA', true)"
    )
    again = _log(client, k9ksu, _fields("W9ZZZ"), id=qso_id)
    assert (first["created"], again["created"]) == (True, False)
    assert _values(again) == _values(first)
    other = client.post(
        "/api/v1/qsos", headers=k9ksu, json={"id": qso_id, "fields": _fields("W9ZZY")}
    )
    assert other.status_code == 409


def test_fixing_the_call_works_the_place_out_again(
    client: TestClient, k9ksu: dict[str, str]
) -> None:
    """A busted call corrected takes its country with it, in the same new version."""
    logged = _log(client, k9ksu, _fields("DL1ABC"))
    fields = [
        {**f, "value": "JA1ABC" if f["name"] == "CALL" else f["value"]}
        for f in logged["qso"]["fields"]
    ]
    response = client.put(
        f"/api/v1/qsos/{logged['qso']['id']}",
        headers=k9ksu,
        json={"base_version": 1, "fields": fields},
    )
    assert response.status_code == 200, response.text
    values = _values(response.json())
    assert (values["DXCC"], values["CQZ"], values["ITUZ"]) == ("339", "25", "45")
    assert values[MARK] == "COUNTRY DXCC CQZ ITUZ"
    assert response.json()["qso"]["version"] == 2


def test_a_program_s_qso_gets_them_too(
    client: TestClient, k9ksu: dict[str, str], conn: psycopg.Connection[TupleRow], shack: Actor
) -> None:
    """A QSO from WSJT-X, through the Agent, is logged as if it were typed."""
    agent = {"Authorization": f"Bearer {AgentKeyStore(conn).make(shack, 'fd-1')}"}
    adif = (
        "<call:6>DL1ABC <mode:3>FT8 <qso_date:8>20261128 <time_on:6>010000 "
        "<band:3>20m <freq:9>14.075500 <EOR>"
    )
    body = {"id": str(uuid.uuid4()), "adif": adif, "program": "WSJT-X"}
    response = client.post("/api/v1/agent/qsos", headers=agent, json=body)
    assert response.status_code == 201, response.text
    [qso] = client.get("/api/v1/qsos", headers=k9ksu).json()
    assert _values({"qso": qso})["DXCC"] == "230"
