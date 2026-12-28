# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Exporting the log from the web client: ADIF with every field, and Cabrillo (Principle IV)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient

from loglab_engine.adif import parse_adi
from loglab_engine.api import create_app
from loglab_engine.store import IdentityStore, LogStore, Permission
from tests.report.reading import text

from .conftest import ADMIN_SECRET, VISITOR_SECRET, conninfo

if TYPE_CHECKING:
    import psycopg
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
    return _sign_in(client, "K9KSU", ADMIN_SECRET, "fd-1")


@pytest.fixture
def w0xyz(client: TestClient, identity: IdentityStore, shack: Actor) -> dict[str, str]:
    """W0XYZ's headers: view and log only."""
    identity.add_operator(shack, "W0XYZ", VISITOR_SECRET, [Permission.VIEW, Permission.LOG])
    return _sign_in(client, "W0XYZ", VISITOR_SECRET, "fd-2")


def _operation(client: TestClient, headers: dict[str, str], **more: Any) -> dict[str, Any]:  # noqa: ANN401
    body = {
        "overlay": "wfd",
        "name": "Winter Field Day 2027",
        "station_call": "W0CK",
        "sent": {"class": "2O", "section": "KS"},
        **more,
    }
    response = client.post("/api/v1/operations", headers=headers, json=body)
    assert response.status_code == 201, response.text
    out: dict[str, Any] = response.json()
    return out


def _log(
    client: TestClient,
    headers: dict[str, str],
    op: dict[str, Any] | None,
    call: str,
    **more: str,
) -> str:
    fields = {
        "CALL": call,
        "QSO_DATE": "20270123",
        "TIME_ON": "183015",
        "BAND": "40m",
        "MODE": "CW",
        "CLASS": "1H",
        "ARRL_SECT": "CT",
        **more,
    }
    body: dict[str, Any] = {"fields": [{"name": k, "value": v} for k, v in fields.items() if v]}
    if op is not None:
        body["operation"] = {"id": op["id"]}
    response = client.post("/api/v1/qsos", headers=headers, json=body)
    assert response.status_code == 201, response.text
    qso_id: str = response.json()["qso"]["id"]
    return qso_id


def _calls(data: bytes) -> list[str]:
    return [r.get("CALL") or "" for r in parse_adi(data).document.records]


def test_an_operations_adif_holds_every_field_of_its_qsos_only(
    client: TestClient, k9ksu: dict[str, str], conn: psycopg.Connection[TupleRow]
) -> None:
    """What comes out is what the log holds, field for field, without deleted QSOs."""
    op = _operation(client, k9ksu)
    kept = _log(client, k9ksu, op, "W1AW", COMMENT="Größe 73", APP_OTHER_THING="kept")
    gone = _log(client, k9ksu, op, "K1GONE")
    _log(client, k9ksu, None, "K1HOME")
    assert client.post(f"/api/v1/qsos/{gone}/delete", headers=k9ksu, json={}).is_success
    response = client.get("/api/v1/exports/adif", headers=k9ksu, params={"operation": op["id"]})
    assert response.status_code == 200
    assert response.headers["X-LabLog-QSOs"] == "1"
    assert 'filename="W0CK-Winter-Field-Day-2027-' in response.headers["Content-Disposition"]
    (record,) = parse_adi(response.content).document.records
    (stored,) = [v for v in LogStore(conn).find(limit=10) if str(v.qso_id) == kept]
    assert record == stored.record
    everything = client.get("/api/v1/exports/adif", headers=k9ksu)
    assert _calls(everything.content) == ["W1AW", "K1HOME"]


def test_an_operator_can_take_away_only_their_own_qsos(
    client: TestClient, k9ksu: dict[str, str], w0xyz: dict[str, str]
) -> None:
    """After a club event each operator can have the QSOs they made."""
    op = _operation(client, k9ksu)
    _log(client, k9ksu, op, "W1AW")
    _log(client, w0xyz, op, "K1ABC")
    params = {"operation": op["id"], "mine": "true"}
    mine = client.get("/api/v1/exports/adif", headers=w0xyz, params=params)
    assert _calls(mine.content) == ["K1ABC"]


def test_a_winter_field_day_file_is_named_after_the_call_and_scored(
    client: TestClient, k9ksu: dict[str, str]
) -> None:
    """The form offers what LabLog knows; the file carries it."""
    op = _operation(client, k9ksu)
    _log(client, k9ksu, op, "W1AW")
    broken = _log(client, k9ksu, op, "K1ABC", ARRL_SECT="")
    url = f"/api/v1/operations/{op['id']}/cabrillo"
    form = client.get(url, headers=k9ksu).json()
    assert (form["contest"], form["location"], form["claimed_score"]) == ("WFD", "KS", 4)
    assert [c["key"] for c in form["categories"]] == ["power"]
    body = {"categories": {"power": "LOW"}, "claimed_score": form["claimed_score"]}
    response = client.post(url, headers=k9ksu, json=body)
    assert response.status_code == 200, response.text
    out = response.json()
    assert out["file_name"] == "W0CK.log"
    assert (out["qsos"], out["left_out"]) == (1, 1)
    assert [(p["qso_id"], p["message"]) for p in out["problems"]] == [(broken, "missing: Section")]
    assert out["problems"][0]["fields"] == ["ARRL_SECT"]
    assert "CLAIMED-SCORE: 4\r\n" in out["text"]


def test_an_ended_and_archived_operation_can_still_be_exported(
    client: TestClient, k9ksu: dict[str, str]
) -> None:
    """Exporting reads the log; it never needs to change it."""
    op = _operation(client, k9ksu)
    _log(client, k9ksu, op, "W1AW")
    assert client.post(f"/api/v1/operations/{op['id']}/archive", headers=k9ksu).is_success
    url = f"/api/v1/operations/{op['id']}/cabrillo"
    body = {"categories": {"power": "QRP"}}
    assert client.post(url, headers=k9ksu, json=body).json()["qsos"] == 1
    adif = client.get("/api/v1/exports/adif", headers=k9ksu, params={"operation": op["id"]})
    assert _calls(adif.content) == ["W1AW"]


def test_what_cannot_be_written_is_refused_with_why(
    client: TestClient, k9ksu: dict[str, str]
) -> None:
    """No category, no GOTA station, not a contest, or a header that would break the file."""
    op = _operation(client, k9ksu)
    url = f"/api/v1/operations/{op['id']}/cabrillo"
    unpicked = client.post(url, headers=k9ksu, json={})
    assert (unpicked.status_code, unpicked.json()["detail"]) == (422, "Choose the power.")
    picked = {"categories": {"power": "LOW"}}
    assert client.post(url, headers=k9ksu, json={**picked, "gota": True}).status_code == 422
    assert client.post(url, headers=k9ksu, json={**picked, "club": "a\nb"}).status_code == 422
    everyday = _operation(client, k9ksu, overlay="everyday", name="Club night", sent={})
    not_contest = client.get(f"/api/v1/operations/{everyday['id']}/cabrillo", headers=k9ksu)
    assert not_contest.status_code == 409


def test_an_operation_can_be_saved_as_pdfs_of_the_stats_and_the_log(
    client: TestClient, k9ksu: dict[str, str]
) -> None:
    """One has the score and the exchange, the other every QSO, without deleted ones."""
    op = _operation(client, k9ksu)
    _log(client, k9ksu, op, "W1AW")
    _log(client, k9ksu, op, "K1ABC")
    gone = _log(client, k9ksu, op, "K1GONE")
    assert client.post(f"/api/v1/qsos/{gone}/delete", headers=k9ksu, json={}).is_success
    response = client.get("/api/v1/exports/pdf", headers=k9ksu, params={"operation": op["id"]})
    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/pdf"
    assert response.headers["X-LabLog-QSOs"] == "2"
    assert 'filename="W0CK-Winter-Field-Day-2027-' in response.headers["Content-Disposition"]
    assert response.headers["Content-Disposition"].endswith('-stats.pdf"')
    assert {"W0CK", "Exchange sent: 2O KS", "4 points x 1"} <= set(text(response.content))
    params = {"operation": op["id"], "report": "log"}
    log = client.get("/api/v1/exports/pdf", headers=k9ksu, params=params)
    assert log.headers["Content-Disposition"].endswith('-log.pdf"')
    pieces = text(log.content)
    assert {"W0CK", "W1AW", "K1ABC"} <= set(pieces)
    assert "K1GONE" not in pieces
    params = {"report": "poster"}
    assert client.get("/api/v1/exports/pdf", headers=k9ksu, params=params).status_code == 422


def test_a_pdf_of_my_own_qsos_has_only_those(
    client: TestClient, k9ksu: dict[str, str], w0xyz: dict[str, str]
) -> None:
    """In an operation or from the whole log; a teammate's earlier contact makes mine a dupe."""
    op = _operation(client, k9ksu)
    _log(client, k9ksu, op, "W1AW")
    _log(client, w0xyz, op, "W1AW", TIME_ON="184500")
    _log(client, w0xyz, op, "K1ABC", TIME_ON="185000")
    params = {"operation": op["id"], "mine": "true", "report": "log"}
    mine = client.get("/api/v1/exports/pdf", headers=w0xyz, params=params)
    assert mine.headers["X-LabLog-QSOs"] == "2"
    assert {"Only the QSOs W0XYZ made", "dupe"} <= set(text(mine.content))
    all_mine = client.get("/api/v1/exports/pdf", headers=w0xyz, params={"mine": "true"})
    assert "W0XYZ's QSOs" in text(all_mine.content)
    assert all_mine.headers["X-LabLog-QSOs"] == "2"
    everything = client.get("/api/v1/exports/pdf", headers=w0xyz)
    assert everything.headers["X-LabLog-QSOs"] == "3"
    assert "The whole log" in text(everything.content)


def test_exports_need_a_sign_in(client: TestClient, k9ksu: dict[str, str]) -> None:
    """Nobody takes the log without signing in (Principle XXI)."""
    op = _operation(client, k9ksu)
    assert client.get("/api/v1/exports/adif").status_code == 401
    assert client.get("/api/v1/exports/pdf").status_code == 401
    assert client.get(f"/api/v1/operations/{op['id']}/cabrillo").status_code == 401
    assert client.post(f"/api/v1/operations/{op['id']}/cabrillo", json={}).status_code == 401
