# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""What a station sent before, offered when it is worked again, against the real log."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient

from loglab_engine.api import create_app

from .conftest import ADMIN_SECRET, conninfo

if TYPE_CHECKING:
    from loglab_engine.store import Actor

API = "/api/v1"
Headers = dict[str, str]


@pytest.fixture
def client(database: str) -> TestClient:
    """The Engine's API on this test's database."""
    return TestClient(create_app(conninfo(database)))


@pytest.fixture
def k9ksu(client: TestClient, shack: Actor) -> Headers:
    """K9KSU's headers: an administrator."""
    del shack
    body = {"callsign": "K9KSU", "secret": ADMIN_SECRET, "station": "fd-1"}
    response = client.post(f"{API}/sessions", json=body)
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def _operation(
    client: TestClient, headers: Headers, overlay: str, *, practice: bool = False
) -> str:
    sent = {
        "arrl-fd": {"class": "3A", "section": "KS"},
        "arrl-ss-cw": {"precedence": "A", "check": "99", "section": "KS"},
        "arrl-10": {"side": "WVE", "state": "KS"},
    }[overlay]
    body = {
        "overlay": overlay,
        "name": f"{overlay} {practice}",
        "station_call": "W0CK",
        "sent": sent,
        "practice": practice,
    }
    response = client.post(f"{API}/operations", headers=headers, json=body)
    assert response.status_code == 201, response.text
    out: str = response.json()["id"]
    return out


def _log(client: TestClient, headers: Headers, operation: str | None = None, **more: str) -> str:
    fields = {"CALL": "W1AW", "QSO_DATE": "20270626", "TIME_ON": "1830", "BAND": "20m"}
    fields |= {"MODE": "CW"} | more
    body: dict[str, Any] = {"fields": [{"name": k, "value": v} for k, v in fields.items()]}
    if operation is not None:
        body["operation"] = {"id": operation, "gota": False}
    response = client.post(f"{API}/qsos", headers=headers, json=body)
    assert response.status_code == 201, response.text
    out: str = response.json()["qso"]["id"]
    return out


def _carried(
    client: TestClient, headers: Headers, overlay: str, operation: str | None, call: str = "w1aw"
) -> dict[str, tuple[str, str]]:
    params = {"call": call} | ({"operation": operation} if operation else {})
    response = client.get(f"{API}/overlays/{overlay}/carried", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return {c["box"]: (c["value"], c["source"]) for c in response.json()}


def test_this_operation_wins_over_an_earlier_year(client: TestClient, k9ksu: Headers) -> None:
    """The class and section come from this event's own QSO, and name it."""
    op = _operation(client, k9ksu, "arrl-fd")
    old = {"CONTEST_ID": "ARRL-FD", "CLASS": "9F", "ARRL_SECT": "NH", "QSO_DATE": "20260627"}
    _log(client, k9ksu, **old)
    assert _carried(client, k9ksu, "arrl-fd", op) == {
        "CLASS": ("9F", "contest"),
        "ARRL_SECT": ("NH", "contest"),
    }
    first = _log(client, k9ksu, op, CLASS="2A", ARRL_SECT="CT")
    assert _carried(client, k9ksu, "arrl-fd", op) == {
        "CLASS": ("2A", "operation"),
        "ARRL_SECT": ("CT", "operation"),
    }
    [found, _] = client.get(
        f"{API}/overlays/arrl-fd/carried", headers=k9ksu, params={"call": "W1AW", "operation": op}
    ).json()
    assert (found["qso_id"], found["band"], found["label"]) == (first, "20m", "Class")
    client.post(f"{API}/qsos/{first}/delete", headers=k9ksu, json={"note": None})
    assert _carried(client, k9ksu, "arrl-fd", op)["CLASS"] == ("9F", "contest")


def test_only_what_stays_with_a_station_crosses_contests(
    client: TestClient, k9ksu: Headers
) -> None:
    """A section holds in any contest; Winter Field Day's class means nothing in another."""
    _log(client, k9ksu, CONTEST_ID="WFD", CLASS="2O", ARRL_SECT="CT", CHECK="75", PRECEDENCE="A")
    assert _carried(client, k9ksu, "arrl-fd", None) == {"ARRL_SECT": ("CT", "other_contest")}
    assert _carried(client, k9ksu, "arrl-ss-cw", None) == {
        "CHECK": ("75", "other_contest"),
        "ARRL_SECT": ("CT", "other_contest"),
    }


def test_serials_and_reports_are_never_carried(client: TestClient, k9ksu: Headers) -> None:
    """They are new in every QSO; a state in the same either-kind box is not."""
    op = _operation(client, k9ksu, "arrl-10")
    _log(client, k9ksu, op, BAND="10m", RST_RCVD="599", SRX="123")
    assert _carried(client, k9ksu, "arrl-10", op) == {}
    _log(client, k9ksu, op, BAND="10m", RST_RCVD="599", STATE="CT", TIME_ON="1831")
    assert _carried(client, k9ksu, "arrl-10", op) == {"EXCH": ("CT", "operation")}


def test_practice_stays_in_its_own_operation(client: TestClient, k9ksu: Headers) -> None:
    """A made-up exchange is offered in the practice it was made in and nowhere else."""
    practice = _operation(client, k9ksu, "arrl-fd", practice=True)
    real = _operation(client, k9ksu, "arrl-fd")
    _log(client, k9ksu, practice, CLASS="1D", ARRL_SECT="MO")
    assert _carried(client, k9ksu, "arrl-fd", practice)["CLASS"] == ("1D", "operation")
    assert _carried(client, k9ksu, "arrl-fd", real) == {}


def test_everyday_and_everyday_qsos_carry_nothing(client: TestClient, k9ksu: Headers) -> None:
    """Everyday logging has no exchange, and its QSOs are no source of one."""
    _log(client, k9ksu, STATE="CT", ARRL_SECT="CT")
    assert _carried(client, k9ksu, "everyday", None) == {}
    assert _carried(client, k9ksu, "arrl-fd", None) == {}
    assert client.get(f"{API}/overlays/arrl-fd/carried?call=W1AW").status_code == 401
