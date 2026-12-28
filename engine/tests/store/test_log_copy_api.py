# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The copy of the log each browser keeps for when the Engine is out of reach.

The page's own dupe check and Log order (``web/offline.js``) are run here with
Node.js and must answer exactly as the Engine does. There is no skip: without
``node`` these tests fail.
"""

from __future__ import annotations

import itertools
import json
import subprocess
import uuid
from datetime import UTC, datetime, timedelta
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient

from loglab_engine.api import create_app
from loglab_engine.store import IdentityStore, Permission

from .conftest import ADMIN_SECRET, VISITOR_SECRET, conninfo

if TYPE_CHECKING:
    import psycopg
    from psycopg.rows import TupleRow

    from loglab_engine.store import Actor

Json = dict[str, Any]
COPY = "/api/v1/log-copy"
NOT_HELD = "/api/v1/log-copy/not-held"


@pytest.fixture
def client(database: str) -> TestClient:
    """The Engine's API on this test's database."""
    return TestClient(create_app(conninfo(database)))


def _sign_in(client: TestClient, callsign: str, secret: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/sessions", json={"callsign": callsign, "secret": secret, "station": "fd-1"}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture
def k9ksu(client: TestClient, shack: Actor) -> dict[str, str]:
    """K9KSU's headers: an administrator."""
    del shack
    return _sign_in(client, "K9KSU", ADMIN_SECRET)


@pytest.fixture
def w0xyz(client: TestClient, identity: IdentityStore, shack: Actor) -> dict[str, str]:
    """W0XYZ's headers: view and log only."""
    identity.add_operator(shack, "W0XYZ", VISITOR_SECRET, [Permission.VIEW, Permission.LOG])
    return _sign_in(client, "W0XYZ", VISITOR_SECRET)


def _operation(client: TestClient, headers: dict[str, str], **change: object) -> Json:
    body = {
        "overlay": "arrl-fd",
        "name": "Field Day 2027",
        "station_call": "W0CK",
        "gota_call": "K0GTA",
        "sent": {"class": "3A", "section": "KS"},
        **change,
    }
    response = client.post("/api/v1/operations", headers=headers, json=body)
    assert response.status_code == 201, response.text
    out: Json = response.json()
    return out


def _fields(call: str, band: str = "20m", mode: str = "CW", **more: str) -> list[Json]:
    values = {
        "CALL": call,
        "QSO_DATE": "20270626",
        "TIME_ON": "1830",
        "BAND": band,
        "MODE": mode,
        **more,
    }
    return [{"name": name, "value": value} for name, value in values.items()]


def _everyday(number: int, **more: str) -> list[Json]:
    """A QSO with a call of its own."""
    return _fields(f"W{number % 10}A{chr(65 + number // 10)}", **more)


def _log(
    client: TestClient,
    headers: dict[str, str],
    fields: list[Json],
    operation: Json | None = None,
    *,
    gota: bool = False,
) -> Json:
    body: Json = {"fields": fields}
    if operation is not None:
        body["operation"] = {"id": operation["id"], "gota": gota}
    response = client.post("/api/v1/qsos", headers=headers, json=body)
    assert response.status_code == 201, response.text
    qso: Json = response.json()["qso"]
    return qso


def _copy(client: TestClient, headers: dict[str, str], **query: str) -> Json:
    response = client.get(COPY, headers=headers, params=query)
    assert response.status_code == 200, response.text
    out: Json = response.json()
    return out


def _held(qso: Json) -> Json:
    return {k: qso[k] for k in ("id", "version", "changed_at")}


def _missing(client: TestClient, headers: dict[str, str], *held: Json) -> list[str]:
    response = client.post(NOT_HELD, headers=headers, json={"held": list(held)})
    assert response.status_code == 200, response.text
    missing: list[str] = response.json()["missing"]
    return missing


def test_the_copy_holds_the_whole_operation_and_nothing_else(
    client: TestClient, k9ksu: dict[str, str], w0xyz: dict[str, str]
) -> None:
    """Every operator's QSOs in it, in the order entered; deleted ones left out."""
    op = _operation(client, k9ksu)
    first = _log(client, k9ksu, _fields("W1AW"), op)
    second = _log(client, w0xyz, _fields("N0OY"), op)
    gone = _log(client, w0xyz, _fields("N0XX"), op)
    client.post(f"/api/v1/qsos/{gone['id']}/delete", headers=w0xyz, json={}).raise_for_status()
    _log(client, k9ksu, _fields("K1ABC"))
    copy = _copy(client, w0xyz, operation=op["id"])
    assert [q["id"] for q in copy["qsos"]] == [first["id"], second["id"]]
    assert copy["qsos"][0]["entry"] < copy["qsos"][1]["entry"]
    assert (copy["count"], copy["full"]) == (2, True)


def test_only_what_changed_is_sent_again(client: TestClient, k9ksu: dict[str, str]) -> None:
    """New, edited and deleted QSOs come after the last copy; the count covers all of it."""
    op = _operation(client, k9ksu)
    qsos = [_log(client, k9ksu, _fields(call), op) for call in ("W1AW", "N0OY", "N0XX")]
    before = _copy(client, k9ksu, operation=op["id"])
    later = "2099-01-01T00:00:00Z"
    nothing = _copy(client, k9ksu, operation=op["id"], changed_since=later)
    assert (nothing["qsos"], nothing["count"], nothing["full"]) == ([], 3, False)
    client.post(f"/api/v1/qsos/{qsos[2]['id']}/delete", headers=k9ksu, json={}).raise_for_status()
    changed = _copy(client, k9ksu, operation=op["id"], changed_since=before["as_of"])
    assert changed["count"] == 2
    assert {q["id"]: q["deleted"] for q in changed["qsos"]}[qsos[2]["id"]] is True


def test_with_no_operation_the_copy_is_the_latest_hundred(
    client: TestClient, k9ksu: dict[str, str]
) -> None:
    """What the Log shows when logging everyday, once older QSOs are uploaded."""
    qsos = [_log(client, k9ksu, _everyday(n, LOTW_QSL_SENT="Y")) for n in range(102)]
    copy = _copy(client, k9ksu)
    assert (copy["count"], copy["full"]) == (100, True)
    assert {q["id"] for q in copy["qsos"]} == {q["id"] for q in qsos[2:]}


def test_with_no_operation_a_qso_stays_until_it_is_uploaded(
    client: TestClient, conn: psycopg.Connection[TupleRow], k9ksu: dict[str, str]
) -> None:
    """Brian: it keeps anything that is not uploaded to QRZ or LoTW."""
    op = _operation(client, k9ksu)
    practice = _operation(client, k9ksu, name="Practice", practice=True)
    waiting = _log(client, k9ksu, _everyday(0))
    contest = _log(client, k9ksu, _everyday(1), op)
    to_qrz, refused, edited = (_log(client, k9ksu, _everyday(n)) for n in (2, 3, 4))
    _log(client, k9ksu, _everyday(5, LOTW_QSL_SENT="Y"))
    _log(client, k9ksu, _everyday(6, LOTW_QSL_RCVD="Y"))
    _log(client, k9ksu, _everyday(7, QRZCOM_QSO_UPLOAD_STATUS="Y"))
    _log(client, k9ksu, _everyday(8), practice)
    asked = _log(client, k9ksu, _everyday(9, LOTW_QSL_SENT="R"))
    recent = {_log(client, k9ksu, _everyday(n, LOTW_QSL_SENT="Y"))["id"] for n in range(10, 110)}
    before = _copy(client, k9ksu)
    old = {q["id"] for q in (waiting, contest, to_qrz, refused, edited, asked)}
    assert {q["id"] for q in before["qsos"]} == recent | old
    assert before["count"] == 106

    for qso, outcome in ((to_qrz, "sent"), (refused, "refused"), (edited, "sent")):
        conn.execute(
            "INSERT INTO workspace.qrz_upload (qso_id, book_call, version, outcome)"
            " VALUES (%s, 'K9KSU', 1, %s)",
            (qso["id"], outcome),
        )
    # Edited after it was sent: QRZ.com does not have it as it now stands.
    client.put(
        f"/api/v1/qsos/{edited['id']}",
        headers=k9ksu,
        json={"base_version": 1, "fields": _everyday(4, COMMENT="loud"), "note": None},
    ).raise_for_status()
    after = _copy(client, k9ksu)
    assert {q["id"] for q in after["qsos"]} == recent | (old - {to_qrz["id"]})
    # A browser that asks only for what changed ends up with the same copy.
    changed = _copy(client, k9ksu, changed_since=before["as_of"])
    assert changed["count"] == after["count"] == 105
    assert {q["id"]: q["settled"] for q in changed["qsos"]}[to_qrz["id"]] is True
    [kept] = _in_page([{"rows": before["qsos"], "merge": changed["qsos"]}])
    assert set(kept) == {q["id"] for q in after["qsos"]}


def test_a_huge_pile_never_uploaded_is_cut_at_thirty_days(
    client: TestClient, k9ksu: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Brian: past a point, QSOs nobody uploaded are only kept for 30 days."""
    today = datetime.now(UTC)
    old, lately = (
        _log(client, k9ksu, _everyday(n, QSO_DATE=f"{today - timedelta(days=days):%Y%m%d}"))
        for n, days in ((0, 40), (1, 20))
    )
    latest = {_log(client, k9ksu, _everyday(n, QSO_DATE="20200101"))["id"] for n in range(2, 102)}
    before = _copy(client, k9ksu)
    assert (before["count"], before["made_since"]) == (102, None)
    assert {q["id"] for q in before["qsos"]} == latest | {old["id"], lately["id"]}

    monkeypatch.setattr("loglab_engine.api.app.COPY_MANY", 101)
    full = _copy(client, k9ksu)
    assert {q["id"] for q in full["qsos"]} == latest | {lately["id"]}
    changed = _copy(client, k9ksu, changed_since=before["as_of"])
    assert changed["count"] == full["count"] == 101
    [kept] = _in_page(
        [{"rows": before["qsos"], "merge": changed["qsos"], "madeSince": changed["made_since"]}]
    )
    assert set(kept) == latest | {lately["id"]}


def test_the_database_vouches_for_each_exact_version(
    client: TestClient, k9ksu: dict[str, str]
) -> None:
    """Brian: a browser's copy is discarded only once the database confirms it has it."""
    op = _operation(client, k9ksu)
    old = _log(client, k9ksu, _fields("W1AW"), op)
    edited = client.put(
        f"/api/v1/qsos/{old['id']}",
        headers=k9ksu,
        json={"base_version": 1, "fields": _fields("W1AW", COMMENT="loud"), "note": None},
    ).json()["qso"]
    deleted = _log(client, k9ksu, _fields("N0OY"), op)
    client.post(f"/api/v1/qsos/{deleted['id']}/delete", headers=k9ksu, json={}).raise_for_status()
    # Superseded and deleted QSOs are still in the database, in their history.
    assert _missing(client, k9ksu, _held(old), _held(edited), _held(deleted)) == []
    # A QSO it never had, a later version, and another change under the same number are not.
    unknown = {**_held(old), "id": str(uuid.uuid4())}
    assert _missing(client, k9ksu, unknown) == [unknown["id"]]
    assert _missing(client, k9ksu, {**_held(edited), "version": 3}) == [old["id"]]
    assert _missing(client, k9ksu, {**_held(old), "changed_at": edited["changed_at"]}) == [
        old["id"]
    ]


def test_the_copy_needs_a_sign_in(client: TestClient, shack: Actor) -> None:
    """Nobody reads the log, or asks what is in it, without signing in (Principle XXI)."""
    del shack
    held = {"id": str(uuid.uuid4()), "version": 1, "changed_at": "2027-06-26T18:30:00Z"}
    assert client.get(COPY).status_code == 401
    assert client.post(NOT_HELD, json={"held": [held]}).status_code == 401


@pytest.mark.parametrize(
    "body",
    [
        {"held": []},
        {"held": [{"id": "x", "version": 1, "changed_at": "2027-06-26T18:30:00Z"}]},
        {"held": [{"id": str(uuid.uuid4()), "version": 0, "changed_at": "2027-06-26T18:30:00Z"}]},
        {"held": [{"id": str(uuid.uuid4()), "version": 1, "changed_at": "2027-06-26T18:30:00"}]},
    ],
)
def test_a_malformed_question_is_refused(
    client: TestClient, k9ksu: dict[str, str], body: Json
) -> None:
    """Principle XII."""
    assert client.post(NOT_HELD, headers=k9ksu, json=body).status_code == 422


def test_the_page_can_open_with_no_engine(client: TestClient) -> None:
    """The service worker is served from the top, so it covers the page itself."""
    response = client.get("/sw.js")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")
    assert client.get("/static/offline.js").status_code == 200


# -- The page's rules against the Engine's --------------------------------------


def _in_page(questions: list[Json]) -> list[Any]:
    """What ``web/offline.js`` answers to each question."""
    script = Path(__file__).with_name("copy_rules.cjs")
    page = files("loglab_engine") / "web" / "offline.js"
    done = subprocess.run(  # noqa: S603 - our own script and file
        ["node", str(script), str(page)],  # noqa: S607 - whichever node is installed
        input=json.dumps(questions),
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    out: list[Any] = json.loads(done.stdout)
    return out


OPERATIONS: list[Json] = [
    {},
    {"overlay": "wfd", "gota_call": None, "sent": {"class": "3O", "section": "KS"}},
    {"overlay": "cq-ww-cw", "gota_call": None},
    {"overlay": "arrl-ss-cw", "gota_call": None},
    {"overlay": "arrl-rtty", "gota_call": None},
    {"overlay": "iaru-hf", "gota_call": None},
    {"overlay": "arrl-10", "gota_call": None},
    {"overlay": "pota-activator", "gota_call": None, "sent": {"park": "US-1234"}},
]


def _sent(overlay: Json, given: Json) -> Json:
    """``given``, or for each part the overlay sends, a value its pattern takes."""
    values = {
        "zone": "4",
        "cqz": "4",
        "ituz": "7",
        "itu_zone": "7",
        "cq_zone": "4",
        "precedence": "A",
        "prec": "A",
        "check": "99",
        "section": "KS",
        "state": "KS",
        "country": "US",
        "entity": "US",
        "side": "WVE",
    }
    return {
        p["key"]: given.get(p["key"], values.get(p["key"], ""))
        for p in overlay["exchange"]["sent"]
        if p["key"] in given or not p.get("optional")
    }


@pytest.mark.parametrize("change", OPERATIONS, ids=lambda c: str(c.get("overlay", "arrl-fd")))
def test_the_page_calls_the_same_qsos_dupes_as_the_engine(
    client: TestClient, k9ksu: dict[str, str], w0xyz: dict[str, str], change: Json
) -> None:
    """Every band, mode, park, day, and call made as, under each contest's own rule."""
    overlay_id = change.get("overlay", "arrl-fd")
    overlay = client.get(f"/api/v1/overlays/{overlay_id}", headers=k9ksu).json()
    sent = _sent(overlay, change.get("sent", {"class": "3A", "section": "KS"}))
    op = _operation(client, k9ksu, **{**change, "sent": sent})
    gota = [False, True] if op["gota_call"] else [False]
    digital = {"SUBMODE": "FT4"}
    logged = [
        _fields("W1AW"),
        _fields("W1AW", "40m", "SSB"),
        _fields("W1AW", "10m", "RTTY"),
        _fields("W1AW", "10m", "SSB"),
        _fields("W1AW", "20m", "MFSK", **digital),
        _fields("W1AW", "20m", "SSB", SIG_INFO="US-5678"),
        _fields("N0OY", "15m", "FM", QSO_DATE="20260626"),
        _fields("N0OY", "2m", "FM", PROP_MODE="SAT"),
        _fields("K1ABC", QSO_DATE="20270625", TIME_ON="2359"),
    ]
    for fields, as_gota in itertools.product(logged, gota):
        _log(client, w0xyz, fields, op, gota=as_gota)
    gone = _log(client, k9ksu, _fields("N0XX"), op)
    client.post(f"/api/v1/qsos/{gone['id']}/delete", headers=k9ksu, json={}).raise_for_status()

    asked = [
        *(
            _fields(call, band, mode)
            for call in ("w1aw ", "N0OY", "N0XX")
            for band in ("20m", "40m", "10m", "2m", "30m")
            for mode in ("CW", "SSB", "FT8")
        ),
        *(_fields(call, "10m", mode) for call in ("W1AW", "N0OY") for mode in ("RTTY", "SSB")),
        _fields("W1AW", "20m", "MFSK", **digital),
        _fields("W1AW", "20m", "SSB", SIG_INFO="US-5678"),
        _fields("W1AW", "20m", "SSB", SIG_INFO="US-9999"),
        _fields("N0OY", "15m", "FM", QSO_DATE="20260701"),
        _fields("N0OY", "70cm", "SSB", PROP_MODE="SAT"),
        _fields("K1ABC", QSO_DATE="20270625"),
        [{"name": "CALL", "value": "W1AW"}, {"name": "BAND", "value": "20m"}],
    ]
    rows = _copy(client, k9ksu, operation=op["id"])["qsos"]
    cases = list(itertools.product(asked, gota))
    page = _in_page(
        [
            {
                "check": {
                    "overlay": overlay,
                    "operation": op,
                    "gota": as_gota,
                    "operator": "K9KSU",
                    "fields": fields,
                    "rows": rows,
                }
            }
            for fields, as_gota in cases
        ]
    )
    statuses = set()
    for (fields, as_gota), ours in zip(cases, page, strict=True):
        response = client.post(
            f"/api/v1/overlays/{overlay_id}/check",
            headers=k9ksu,
            json={"fields": fields, "operation": {"id": op["id"], "gota": as_gota}},
        )
        assert response.status_code == 200, response.text
        engine = response.json()
        statuses.add(engine["status"])
        for part in ("status", "band", "mode_group"):
            assert ours[part] == engine[part], (part, fields, as_gota)
        for part in ("dupes", "worked"):
            assert [(w["id"], w["band"], w["mode_group"], w["operator"]) for w in ours[part]] == [
                (w["id"], w["band"], w["mode_group"], w["operator"]) for w in engine[part]
            ], (part, fields, as_gota)
    assert {"new", "dupe", "incomplete"} <= statuses


def test_the_page_checks_qsos_still_waiting_in_its_journal(
    client: TestClient, k9ksu: dict[str, str]
) -> None:
    """Two QSOs with one station while cut off: the second is a dupe of the first."""
    overlay = client.get("/api/v1/overlays/arrl-fd", headers=k9ksu).json()
    op = _operation(client, k9ksu)
    entry = {
        "id": "waiting",
        "operator": "K9KSU",
        "fields": _fields("W1AW"),
        "operation": {"id": op["id"], "gota": False},
        "problem": None,
    }
    question = {
        "overlay": overlay,
        "operation": op,
        "operator": "W0XYZ",
        "fields": _fields("W1AW"),
        "rows": [],
    }
    waiting, refused, elsewhere, late = _in_page(
        [
            {"check": {**question, "waiting": [entry]}},
            {"check": {**question, "waiting": [{**entry, "problem": "refused"}]}},
            {"check": {**question, "waiting": [{**entry, "operation": None}]}},
            {"check": {**question, "operation": {**op, "ends_at": "2027-06-26T18:00:00Z"}}},
        ]
    )
    assert (waiting["status"], [d["id"] for d in waiting["dupes"]]) == ("dupe", ["waiting"])
    assert refused["status"] == elsewhere["status"] == "new"
    assert late["status"] == "not_counted"


def test_the_page_lists_its_copy_as_the_engine_lists_the_log(
    client: TestClient, k9ksu: dict[str, str], w0xyz: dict[str, str]
) -> None:
    """Every sort, both ways, narrowed to a call or to one operator."""
    op = _operation(client, k9ksu)
    for headers, fields in (
        (k9ksu, _fields("W1AW", "20m", "CW", FREQ="14.05")),
        (w0xyz, _fields("N0OY", "2m", "FM", FREQ="146.52", COMMENT="loud")),
        (k9ksu, _fields("K1ABC", "160m", "SSB", TIME_ON="1700", COMMENT="Alpha")),
        (w0xyz, _fields("W1AW", "70cm", "FM", FREQ="446", TIME_ON="1900")),
        (k9ksu, _fields("AA1A", "20m", "SSB", FREQ="14.2", COMMENT="12")),
    ):
        _log(client, headers, fields, op)
    rows = _copy(client, k9ksu, operation=op["id"])["qsos"]
    sorts = ["entered", "qso_start", "call", "band", "mode", "operator", "version", "changed_at"]
    sorts += ["field:FREQ", "field:COMMENT"]
    hows = [
        {"sort": sort, "descending": descending, "call": call, "mine": mine}
        for sort in sorts
        for descending in (True, False)
        for call, mine in (("", None), ("w1aw", None), ("", "K9KSU"))
    ]
    page = _in_page([{"rows": rows, "choose": how} for how in hows])
    for how, ours in zip(hows, page, strict=True):
        params = {
            "sort": how["sort"],
            "newest_first": str(how["descending"]).lower(),
            "operation": op["id"],
            "mine": str(how["mine"] is not None).lower(),
            **({"call": how["call"]} if how["call"] else {}),
        }
        engine = client.get("/api/v1/qsos", headers=k9ksu, params=params)
        assert engine.status_code == 200, engine.text
        assert ours == [q["id"] for q in engine.json()], how
