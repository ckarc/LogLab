# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""``lablog-engine``: run the Engine's API and web client.

``lablog-engine serve`` listens on this machine only by default. To reach it
from other computers on the local network, give ``--host 0.0.0.0``; it needs
no internet connection (Principle V). While it runs, it keeps the US and
Canadian license lists and the POTA park list current whenever there is
internet (unless given ``--no-license-refresh``).

``--https-dir FOLDER`` (or ``$LABLOG_HTTPS_DIR``) makes it answer at
``https://`` too, at the same address and port, with certificates it makes
itself and keeps in that folder. Where a proxy in front of it already has an
``https://`` address, ``--https-url`` (or ``$LABLOG_HTTPS_URL``) says which.

``lablog-engine uplink`` says which internet link FieldLab's gateway is
using, from the kiosk's word on its MQTT bus, and exits 0 only on the shop
link, so a script on the kiosk can leave Starlink and the phone tether alone.

``lablog-engine licenses status`` says how current those lists are;
``lablog-engine licenses import`` loads files downloaded elsewhere, for a
station that is never online; ``lablog-engine licenses refresh`` downloads
whatever is newer now. ``lablog-engine parks status`` and ``lablog-engine
parks import FILE`` do the same for the Parks on the Air park list
(``all_parks_ext.csv`` from pota.app).

Exit codes: 0 stopped normally, 2 refused or failed to start; for ``uplink``,
0 the shop link, 1 any other link or no word from the gateway.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
import time
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, TextIO

import psycopg
import uvicorn

from loglab_engine import __version__
from loglab_engine.api import create_app
from loglab_engine.callbook.profiles import Network, gateway_or_address, gateway_uplink
from loglab_engine.cli.operator import RefusedError, check_schema
from loglab_engine.environment import setting
from loglab_engine.fieldlab import FACTS_TOPIC, FieldLabBus
from loglab_engine.mqtt import MqttError, read_retained
from loglab_engine.one_port import http_and_https
from loglab_engine.reference.licenses import LicenseFileError
from loglab_engine.reference.refresh import HttpDownloads, Refresher
from loglab_engine.secure_address import SecureAddress, SecureAddressError
from loglab_engine.store import connect, default_database
from loglab_engine.store.licenses import COUNTRY, ImportResult, Kind, LicenseStore
from loglab_engine.store.parks import ParkImport, ParkStore

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    ReadFacts = Callable[[], bytes | None]

EXIT_OK: Final = 0
EXIT_NOT_SHOP: Final = 1
EXIT_REFUSED: Final = 2
DEFAULT_PORT: Final = 8073


def _broker(text: str) -> tuple[str, int]:
    """``HOST`` or ``HOST:PORT`` (default port 1883)."""
    host, _, port = text.strip().partition(":")
    try:
        number = int(port) if port else 1883
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a port: {port}") from None
    if not host or not 0 < number < 65536:  # noqa: PLR2004 - TCP's port range
        raise argparse.ArgumentTypeError(f"not HOST or HOST:PORT: {text}")
    return host, number


def _https_url(text: str) -> str:
    """``https://NAME`` or ``https://NAME:PORT``, with nothing after it."""
    url = text.strip().rstrip("/")
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:[0-9]{1,5})?", url):
        raise argparse.ArgumentTypeError(f"not https://NAME or https://NAME:PORT: {text}")
    return url.lower()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lablog-engine",
        description="Run the LabLog Engine: its API and the web client.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--database",
        default=None,
        help="libpq connection string or URL (default: $LABLOG_DATABASE, else dbname=loglab)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="serve the API and web client")
    serve.add_argument(
        "--host",
        default="127.0.0.1",
        help="address to listen on (default 127.0.0.1, this machine only)",
    )
    serve.add_argument("--port", type=int, default=DEFAULT_PORT, help="default 8073")
    serve.add_argument(
        "--mqtt",
        type=_broker,
        default=setting("MQTT"),  # argparse checks it with _broker
        metavar="HOST[:PORT]",
        help="FieldLab's MQTT broker, to read the trailer's GPS fix and which internet"
        " link the gateway uses (default: $LABLOG_MQTT, else none)",
    )
    serve.add_argument(
        "--no-license-refresh",
        action="store_true",
        help="never download the FCC and ISED license lists or the POTA park list"
        " (load them with 'licenses import' and 'parks import')",
    )
    serve.add_argument(
        "--https-dir",
        type=Path,
        default=setting("HTTPS_DIR"),
        metavar="FOLDER",
        help="answer at https:// too, on the same port, keeping the certificate computers"
        " trust in FOLDER (default: $LABLOG_HTTPS_DIR, else http:// only)",
    )
    serve.add_argument(
        "--https-url",
        type=_https_url,
        default=setting("HTTPS_URL"),  # argparse checks it with _https_url
        metavar="URL",
        help="the https:// address a proxy in front of the Engine answers at, which the page"
        " then points to (default: $LABLOG_HTTPS_URL, else none)",
    )
    uplink = commands.add_parser(
        "uplink", help="which internet link FieldLab's gateway uses; exit 0 only on the shop link"
    )
    uplink.add_argument(
        "--mqtt",
        type=_broker,
        default=setting("MQTT"),
        metavar="HOST[:PORT]",
        help="FieldLab's MQTT broker (default: $LABLOG_MQTT)",
    )
    licenses = commands.add_parser("licenses", help="the US and Canadian license lists")
    actions = licenses.add_subparsers(dest="action", required=True)
    actions.add_parser("status", help="how current the lists are")
    actions.add_parser("refresh", help="download and load whatever is newer, now")
    load = actions.add_parser("import", help="load files downloaded elsewhere")
    load.add_argument("--fcc", type=Path, help="the FCC's weekly l_amat.zip")
    load.add_argument(
        "--fcc-daily",
        type=Path,
        action="append",
        default=[],
        help="an FCC daily change file, l_am_<day>.zip (repeat, oldest first)",
    )
    load.add_argument("--canada", type=Path, help="ISED's amateur_delim.zip")
    parks = commands.add_parser("parks", help="the Parks on the Air park list")
    park_actions = parks.add_subparsers(dest="action", required=True)
    park_actions.add_parser("status", help="how current the park list is")
    park_actions.add_parser("refresh", help="download and load whatever is newer, now")
    park_load = park_actions.add_parser("import", help="load a park list downloaded elsewhere")
    park_load.add_argument("file", type=Path, help="pota.app's all_parks_ext.csv")
    return parser


def _parks_said(result: ParkImport) -> str:
    line = f"loaded {result.records} parks"
    if result.skipped:
        line += f" ({result.skipped} unreadable parks skipped"
        line += "".join(f"; {e}" for e in result.examples) + ")"
    return line


def _said(result: ImportResult) -> str:
    what = "changes to" if result.kind is Kind.DAILY else "licenses in"
    line = f"loaded {result.records} {what} the {COUNTRY[result.source]} list"
    if result.skipped:
        line += f" ({result.skipped} unreadable records skipped"
        line += "".join(f"; {e}" for e in result.examples) + ")"
    return line


def _refresh(database: str, out: TextIO) -> None:
    report = Refresher(database, HttpDownloads(f"LabLog/{__version__}")).run_once()
    for result in report.imported:
        out.write(_said(result) + "\n")
    for parks in report.parks:
        out.write(_parks_said(parks) + "\n")
    for problem in dict.fromkeys(report.problems + report.park_problems):
        out.write(f"not loaded: {problem}\n")
    if not (report.imported or report.parks or report.problems or report.park_problems):
        out.write("the lists are already current\n")


def _import(args: argparse.Namespace, store: LicenseStore, out: TextIO) -> None:
    if args.fcc is None and not args.fcc_daily and args.canada is None:
        msg = "give --fcc, --fcc-daily or --canada"
        raise RefusedError(msg)
    today = datetime.now(UTC).date()
    if args.fcc is not None:
        out.write(_said(store.import_fcc(args.fcc, Kind.FULL, today=today)) + "\n")
    for daily in args.fcc_daily:
        out.write(_said(store.import_fcc(daily, Kind.DAILY, today=today)) + "\n")
    if args.canada is not None:
        out.write(_said(store.import_ised(args.canada)) + "\n")


def _status(store: LicenseStore, out: TextIO) -> None:
    for state in store.states():
        line = f"{COUNTRY[state.source]}: {state.calls} calls"
        if state.full_imported is None:
            line += ", never loaded"
        else:
            line += f", loaded {state.full_imported:%Y-%m-%d %H:%M} UTC"
            if state.full_published is not None:
                line += f" from the list published {state.full_published:%Y-%m-%d}"
        if state.daily_imported is not None:
            line += f"; changes applied {state.daily_imported:%Y-%m-%d %H:%M} UTC"
        out.write(line + "\n")


def _licenses(args: argparse.Namespace, database: str, out: TextIO) -> None:
    if args.action == "refresh":
        _refresh(database, out)
        return
    with connect(database) as conn:
        store = LicenseStore(conn)
        if args.action == "import":
            _import(args, store, out)
        else:
            _status(store, out)


def _parks(args: argparse.Namespace, database: str, out: TextIO) -> None:
    if args.action == "refresh":
        _refresh(database, out)
        return
    with connect(database) as conn:
        store = ParkStore(conn)
        if args.action == "import":
            out.write(_parks_said(store.import_file(args.file)) + "\n")
            return
        state = store.state()
        line = f"Parks on the Air: {state.parks} parks"
        if state.imported is None:
            line += ", never loaded"
        else:
            line += f", loaded {state.imported:%Y-%m-%d %H:%M} UTC"
            if state.published is not None:
                line += f" from the list published {state.published:%Y-%m-%d}"
        out.write(line + "\n")


def _uplink(broker: tuple[str, int] | None, out: TextIO, read: ReadFacts | None = None) -> int:
    """Say which link the gateway uses; :data:`EXIT_OK` only on the shop link."""
    if broker is None:
        out.write("no FieldLab broker given (--mqtt or $LABLOG_MQTT)\n")
        return EXIT_NOT_SHOP
    reader = read or (lambda: read_retained(*broker, FACTS_TOPIC, client_id="lablog-engine-uplink"))
    try:
        facts = reader()
    except MqttError as error:
        out.write(f"FieldLab's bus: {error}\n")
        return EXIT_NOT_SHOP
    seen = gateway_uplink(facts, time.time())
    if seen is None:
        out.write("no fresh word from the gateway\n")
        return EXIT_NOT_SHOP
    out.write(f"{seen.network.value}{f' ({seen.provider})' if seen.provider else ''}\n")
    return EXIT_OK if seen.network is Network.SHOP else EXIT_NOT_SHOP


def _schema_ready(database: str, err: TextIO) -> bool:
    """Whether the database is reachable and its schema current; says why not."""
    try:
        with connect(database) as conn:
            check_schema(conn)
    except RefusedError as error:
        err.write(f"refused: {error}\n")
        return False
    except psycopg.Error as error:
        err.write(f"database error: {str(error).strip()}\n")
        return False
    return True


def _secure(folder: Path | None, err: TextIO) -> SecureAddress | None:
    """What ``https://`` needs. Trouble with it never stops the log (Principle V)."""
    if folder is None:
        return None
    try:
        return SecureAddress(folder)
    except SecureAddressError as error:
        err.write(f"no https:// address: {error}\n")
        return None


def main(
    argv: Sequence[str] | None = None,
    out: TextIO = sys.stdout,
    err: TextIO = sys.stderr,
) -> int:
    """Run the command line and return its exit code."""
    args = _parser().parse_args(argv)
    if args.command == "uplink":
        return _uplink(args.mqtt, out)
    database = args.database or default_database()
    if not _schema_ready(database, err):
        return EXIT_REFUSED
    if args.command in {"licenses", "parks"}:
        try:
            (_licenses if args.command == "licenses" else _parks)(args, database, out)
        except (RefusedError, LicenseFileError) as error:
            err.write(f"refused: {error}\n")
            return EXIT_REFUSED
        except psycopg.Error as error:
            err.write(f"database error: {str(error).strip()}\n")
            return EXIT_REFUSED
        return EXIT_OK
    out.write(f"LabLog Engine {__version__}: http://{args.host}:{args.port}/\n")
    secure = _secure(args.https_dir, err)
    if secure is not None:
        out.write(f"and https://{args.host}:{args.port}/, trusted by: {secure.fingerprint}\n")
    out.flush()
    if args.mqtt is None:
        app = create_app(database, secure=secure, secure_url=args.https_url)
    else:
        # In FieldLab, the bus gives the GPS fix and the gateway's word on which link is in use.
        bus = FieldLabBus.at(*args.mqtt)
        bus.start()
        network = partial(gateway_or_address, bus.facts)
        app = create_app(
            database,
            profile_network=network,
            fieldlab=bus,
            secure=secure,
            secure_url=args.https_url,
        )
    app.state.log_watch.start()  # tells every screen when anyone changes the log
    app.state.logbook.start()  # sends QSOs to QRZ logbooks, when operators set that up
    app.state.profiles.start()  # re-checks kept QRZ.com profiles, off Starlink
    if not args.no_license_refresh:
        app.state.licenses.start()  # keeps the FCC and ISED lists current, when online
    http: type[asyncio.Protocol] | Literal["auto"] = "auto"
    if secure is not None:
        http = http_and_https(secure.context)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info", http=http)
    return EXIT_OK


def run() -> None:
    """Console-script entry point."""
    sys.exit(main())
