# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The Objectives box's answers: one score for the whole team, claims only by those allowed.

Who may change an operation's claims is brian's decision of 2026-12-27:
administrators, and the operator whose own call the operation is under, the
same people who may set the operation up (Principle XXI). The database
refuses anyone else, whatever the API does.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from loglab_engine.api import create_app
from loglab_engine.store import IdentityStore, NotAuthorizedError, Permission
from loglab_engine.store.objective import ObjectiveStore

from .conftest import ADMIN_SECRET, VISITOR_SECRET, conninfo

if TYPE_CHECKING:
    from psycopg.rows import TupleRow

    from loglab_engine.store import Actor


@pytest.fixture
def client(database: str) -> TestClient:
    """The Engine's API on this test's database."""
    return TestClient(create_app(conninfo(database)))


def _sign_in(client: TestClient, callsign: str, secret: str, station: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/sessions", json={"callsign": callsign, "secret": secret, "station": station}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture
def k9ksu(client: TestClient, shack: Actor) -> dict[str, str]:
    """K9KSU's headers: an administrator."""
    del shack
    return _sign_in(client, "K9KSU", ADMIN_SECRET, "wfd-1")


@pytest.fixture
def w0xyz(client: TestClient, identity: IdentityStore, shack: Actor) -> dict[str, str]:
    """W0XYZ's headers: view and log only."""
    identity.add_operator(shack, "W0XYZ", VISITOR_SECRET, [Permission.VIEW, Permission.LOG])
    return _sign_in(client, "W0XYZ", VISITOR_SECRET, "wfd-2")


def _operation(client: TestClient, headers: dict[str, str], call: str) -> dict[str, Any]:
    body = {
        "overlay": "wfd",
        "name": f"WFD 2027 as {call}",
        "station_call": call,
        "sent": {"class": "2O", "section": "KS"},
    }
    response = client.post("/api/v1/operations", headers=headers, json=body)
    assert response.status_code == 201, response.text
    out: dict[str, Any] = response.json()
    return out


@pytest.fixture
def club(client: TestClient, k9ksu: dict[str, str]) -> dict[str, Any]:
    """The club's Winter Field Day under W0CK, a club call."""
    return _operation(client, k9ksu, "W0CK")


def _log(
    client: TestClient, headers: dict[str, str], op: dict[str, Any], band: str, mode: str
) -> None:
    now = datetime.now(UTC)
    fields = [
        {"name": "CALL", "value": "W1AW" if mode == "CW" else "K1ABC"},
        {"name": "QSO_DATE", "value": now.strftime("%Y%m%d")},
        {"name": "TIME_ON", "value": now.strftime("%H%M%S")},
        {"name": "BAND", "value": band},
        {"name": "MODE", "value": mode},
        {"name": "CLASS", "value": "1H"},
        {"name": "ARRL_SECT", "value": "CT"},
    ]
    body = {"fields": fields, "operation": {"id": op["id"]}}
    response = client.post("/api/v1/qsos", headers=headers, json=body)
    assert response.status_code == 201, response.text


def _url(op: dict[str, Any], key: str = "") -> str:
    return f"/api/v1/operations/{op['id']}/objectives" + (f"/{key}" if key else "")


def test_the_team_sees_one_score(
    client: TestClient, k9ksu: dict[str, str], w0xyz: dict[str, str], club: dict[str, Any]
) -> None:
    """QSO points x (OM + 1), the same at every position; the log earns use multiple modes."""
    _log(client, k9ksu, club, "20m", "CW")
    _log(client, w0xyz, club, "20m", "SSB")
    mine = client.get(_url(club), headers=k9ksu).json()
    theirs = client.get(_url(club), headers=w0xyz).json()
    assert len(mine["objectives"]) == 13
    for key in ("points", "om", "score", "objectives"):
        assert mine[key] == theirs[key]
    assert (mine["points"], mine["om"], mine["score"]) == (3, 2, 9)
    modes = next(o for o in mine["objectives"] if o["key"] == "modes")
    assert (modes["earned"], modes["how"], modes["groups"]) == (True, "log", ["CW", "Phone"])
    assert (mine["may_change"], theirs["may_change"]) == (True, False)


def test_an_admin_claims_and_undoes_with_a_record(
    client: TestClient, k9ksu: dict[str, str], w0xyz: dict[str, str], club: dict[str, Any]
) -> None:
    """Each change is kept, with who made it; undoing is another change."""
    _log(client, k9ksu, club, "20m", "SSB")
    out = client.put(_url(club, "away"), headers=k9ksu, json={"claimed": True})
    assert out.status_code == 200, out.text
    body = out.json()
    assert (body["om"], body["score"]) == (3, 4)
    away = next(o for o in body["objectives"] if o["key"] == "away")
    assert (away["claimed"], away["how"], away["changed_by"]) == (True, "claimed", "K9KSU")
    seen = client.get(_url(club), headers=w0xyz).json()
    assert seen["om"] == 3  # the whole team shares the claim
    body = client.put(_url(club, "away"), headers=k9ksu, json={"claimed": False}).json()
    assert body["om"] == 0
    assert [(h["objective"], h["claimed"], h["operator"]) for h in body["history"]] == [
        ("away", False, "K9KSU"),
        ("away", True, "K9KSU"),
    ]


def test_all_power_earns_station_equipment_too(
    client: TestClient, k9ksu: dict[str, str], club: dict[str, Any]
) -> None:
    """100% alternative power is 2, and earns the station equipment objective's 1."""
    body = client.put(_url(club, "all_power"), headers=k9ksu, json={"claimed": True}).json()
    assert body["om"] == 3
    equipment = next(o for o in body["objectives"] if o["key"] == "equipment_power")
    assert (equipment["earned"], equipment["how"], equipment["by"]) == (
        True,
        "earned_by",
        "all_power",
    )


def test_only_admins_change_a_club_calls_objectives(
    client: TestClient, w0xyz: dict[str, str], club: dict[str, Any]
) -> None:
    """An operator who may only log can't change a club call's claims."""
    response = client.put(_url(club, "away"), headers=w0xyz, json={"claimed": True})
    assert response.status_code == 403


def test_the_calls_owner_changes_their_own_operations_objectives(
    client: TestClient, k9ksu: dict[str, str], w0xyz: dict[str, str]
) -> None:
    """Under W0XYZ's own call, W0XYZ may change the claims, and so may an admin."""
    own = _operation(client, w0xyz, "W0XYZ")
    assert client.get(_url(own), headers=w0xyz).json()["may_change"] is True
    assert client.put(_url(own, "qrp"), headers=w0xyz, json={"claimed": True}).status_code == 200
    body = client.put(_url(own, "away"), headers=k9ksu, json={"claimed": True}).json()
    assert body["om"] == 7


def test_the_database_refuses_anyone_else(
    conn: psycopg.Connection[TupleRow], visitor: Actor, club: dict[str, Any]
) -> None:
    """Even past the API, only those allowed can claim (Principle XXI)."""
    with pytest.raises(NotAuthorizedError):
        ObjectiveStore(conn).change(visitor, uuid.UUID(club["id"]), "away", claimed=True)


def test_a_claim_is_never_changed_or_erased(
    conn: psycopg.Connection[TupleRow], shack: Actor, club: dict[str, Any]
) -> None:
    """Claims are append-only: the history stays (Principle VII)."""
    ObjectiveStore(conn).change(shack, uuid.UUID(club["id"]), "away", claimed=True)
    with pytest.raises(psycopg.Error):
        conn.execute("UPDATE workspace.objective_claim SET claimed = false")
    with pytest.raises(psycopg.Error):
        conn.execute("DELETE FROM workspace.objective_claim")


def test_log_objectives_and_unknown_ones_cant_be_ticked(
    client: TestClient, k9ksu: dict[str, str], club: dict[str, Any]
) -> None:
    """Band and mode objectives come from the log; nobody ticks them."""
    response = client.put(_url(club, "six_bands"), headers=k9ksu, json={"claimed": True})
    assert response.status_code == 422
    response = client.put(_url(club, "made_up"), headers=k9ksu, json={"claimed": True})
    assert response.status_code == 404


def test_an_archived_operations_objectives_never_change(
    client: TestClient, k9ksu: dict[str, str], club: dict[str, Any]
) -> None:
    """Once its log is submitted and archived, the claims stay as sent."""
    assert client.post(f"/api/v1/operations/{club['id']}/archive", headers=k9ksu).status_code == 200
    assert client.get(_url(club), headers=k9ksu).json()["may_change"] is False
    response = client.put(_url(club, "away"), headers=k9ksu, json={"claimed": True})
    assert response.status_code == 409


def test_a_contest_with_no_objectives_scores_its_qso_points(
    client: TestClient, k9ksu: dict[str, str]
) -> None:
    """ARRL Field Day has no objectives here: the list is empty."""
    body = {
        "overlay": "arrl-fd",
        "name": "Field Day 2027",
        "station_call": "W0CK",
        "sent": {"class": "3A", "section": "KS"},
    }
    op = client.post("/api/v1/operations", headers=k9ksu, json=body).json()
    out = client.get(_url(op), headers=k9ksu).json()
    assert (out["objectives"], out["om"], out["score"]) == ([], 0, 0)


def test_objectives_need_a_sign_in(client: TestClient, club: dict[str, Any]) -> None:
    """Nobody reads the operation without signing in (Principle XXI)."""
    assert client.get(_url(club)).status_code == 401
