# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The Map box's Grids and Parks tabs: grid squares and POTA parks with QSOs."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from loglab_engine.api import create_app
from loglab_engine.store import Permission
from loglab_engine.store.parks import ParkStore

from ..reference.test_parks import parks_csv
from .conftest import ADMIN_SECRET, VISITOR_SECRET, conninfo

if TYPE_CHECKING:
    from pathlib import Path

    import psycopg
    from psycopg.rows import TupleRow

    from loglab_engine.store import Actor, IdentityStore


@pytest.fixture
def client(database: str) -> TestClient:
    """The Engine's API on this test's database."""
    return TestClient(create_app(conninfo(database)))


def _sign_in(client: TestClient, callsign: str, secret: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/sessions",
        json={"callsign": callsign, "secret": secret, "station": "shack"},
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture
def k9ksu(client: TestClient, shack: Actor) -> dict[str, str]:
    """K9KSU's headers: the first administrator."""
    del shack
    return _sign_in(client, "K9KSU", ADMIN_SECRET)


def _log(client: TestClient, headers: dict[str, str], call: str, **more: str) -> str:
    fields = [
        {"name": "CALL", "value": call},
        {"name": "QSO_DATE", "value": "20261018"},
        {"name": "TIME_ON", "value": "0100"},
        {"name": "BAND", "value": "2m"},
        {"name": "MODE", "value": "FM"},
        *({"name": name, "value": value} for name, value in more.items()),
    ]
    response = client.post("/api/v1/qsos", headers=headers, json={"fields": fields})
    assert response.status_code == 201, response.text
    qso_id: str = response.json()["qso"]["id"]
    return qso_id


def test_grids_worked(client: TestClient, k9ksu: dict[str, str]) -> None:
    """GRIDSQUARE and VUCC_GRIDS, a QSO once per square; deleted QSOs left out."""
    _log(client, k9ksu, "W0ABC", GRIDSQUARE="EM18jw")
    _log(client, k9ksu, "K0ROV", GRIDSQUARE="EM28", VUCC_GRIDS="EM28,EM29")
    _log(client, k9ksu, "N0NE")
    gone = _log(client, k9ksu, "W1AW", GRIDSQUARE="FN31")
    assert client.post(f"/api/v1/qsos/{gone}/delete", headers=k9ksu, json={}).status_code == 200
    response = client.get("/api/v1/grids", headers=k9ksu)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "grids": [
            {"grid": "EM18", "qsos": 1},
            {"grid": "EM28", "qsos": 1},
            {"grid": "EM29", "qsos": 1},
        ],
        "worked": 3,
        "unrecognized": [],
        "without_grid": 1,
    }


def test_parks_worked_with_their_places_from_the_park_list(
    client: TestClient,
    k9ksu: dict[str, str],
    conn: psycopg.Connection[TupleRow],
    tmp_path: Path,
) -> None:
    """Hunted from POTA_REF, activated from MY_POTA_REF; places from the local list (V)."""
    ParkStore(conn).import_file(
        parks_csv(
            tmp_path / "all_parks_ext.csv",
            '"US-0001","Acadia National Park","1","291","US-ME","44.31","-68.2034","FN54vh"',
            '"US-1562","Devil\'s Lake State Park","1","291","US-WI","43.42","-89.73","EN43ok"',
        ),
        published=datetime(2026, 10, 19, 12, 0, tzinfo=UTC),
    )
    _log(client, k9ksu, "W1PARK", POTA_REF="US-0001", MY_POTA_REF="US-1562")
    _log(client, k9ksu, "K0NEW", POTA_REF="US-9999@US-KS")
    _log(client, k9ksu, "N9OLD", SIG="POTA", SIG_INFO="us-1562")
    response = client.get("/api/v1/worked-parks", headers=k9ksu)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["park_list"] == 2
    assert body["hunted"] == [
        {
            "reference": "US-0001",
            "name": "Acadia National Park",
            "latitude": 44.31,
            "longitude": -68.2034,
            "qsos": 1,
        },
        {
            "reference": "US-1562",
            "name": "Devil's Lake State Park",
            "latitude": 43.42,
            "longitude": -89.73,
            "qsos": 1,
        },
        {"reference": "US-9999", "name": None, "latitude": None, "longitude": None, "qsos": 1},
    ]
    assert [(p["reference"], p["qsos"]) for p in body["activated"]] == [("US-1562", 1)]
    assert body["unrecognized"] == []


@pytest.mark.parametrize("path", ["/api/v1/grids", "/api/v1/worked-parks"])
def test_reading_them_needs_view(
    client: TestClient, identity: IdentityStore, shack: Actor, path: str
) -> None:
    """Signed in, and allowed to read the log (Principle XXI)."""
    assert client.get(path).status_code == 401
    identity.add_operator(shack, "W0XYZ", VISITOR_SECRET, [Permission.LOG])
    headers = _sign_in(client, "W0XYZ", VISITOR_SECRET)
    assert client.get(path, headers=headers).status_code == 403
