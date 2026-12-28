# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The Engine's HTTP API, version 1, and the web client it serves.

Everything a client can do goes through these operations (Principle I); the
web client served at ``/`` has no other way in. Every request body is parsed
into a typed, size-limited model before anything else happens (Principle XII).
Every request except signing in and the status check is made by a signed-in
operator, who must hold the permission it needs (Principle XXI): ``view`` to
read, ``log`` to change QSOs. All times are UTC (Principle VIII).

Callsign lookup through QRZ.com is optional: with no login saved, or no
internet, a lookup answers that it could not fill anything in, and logging
works exactly the same (Principle V). So is Logbook of the World: QSOs wait
to be sent until an operator sends them, and a send or a fetch with no
internet changes nothing and says so.

A QSO is logged once the Engine has committed it to the database (Principle
XV). A client may enter a QSO under an ID it chose when the QSO was typed, so
sending it again from its journal never creates a duplicate.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import re
import time
import uuid
from collections import Counter
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Collection,
    Iterable,
    Iterator,
    Mapping,
)
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from importlib.resources import files
from typing import TYPE_CHECKING, Annotated, Final, Literal, Self

import psycopg
from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    computed_field,
    field_validator,
    model_validator,
)
from starlette.concurrency import run_in_threadpool

from loglab_engine import __version__
from loglab_engine.about import CREDITS, build
from loglab_engine.adif import (
    AdifDocument,
    AdifModelError,
    AdiParseError,
    Record,
    export_header,
    parse_adi,
    write_adi,
)
from loglab_engine.adif import Field as AdifField
from loglab_engine.callbook import (
    Callbook,
    Link,
    LoginCheck,
    LookupStatus,
    QrzClient,
    http_fetch,
    http_fetch_large,
)
from loglab_engine.callbook.logbook_sync import LogbookSync
from loglab_engine.callbook.profiles import NetworkSeen, ProfileRefresher, look_at_network
from loglab_engine.callbook.qrz import QrzReplyError, QrzUnreachableError
from loglab_engine.callbook.qrz_logbook import QrzKeyError, QrzLogbookClient, http_post
from loglab_engine.callbook.service import SOURCE as CALLBOOK_SOURCE
from loglab_engine.contests import (
    EVERYDAY,
    Earlier,
    Overlay,
    Worked,
    carried_exchange,
    overlays,
    sent_problems,
)
from loglab_engine.contests import check as contest_check
from loglab_engine.contests.cabrillo import (
    CabrilloError,
    Entered,
    LoggedQso,
    layout_of,
    write_cabrillo,
)
from loglab_engine.contests.cabrillo import Entry as CabrilloEntry
from loglab_engine.contests.limits import band_of, mode_of, offered_bands, offered_modes
from loglab_engine.contests.limits import outside as outside_limits
from loglab_engine.contests.objectives import score as objective_score
from loglab_engine.contests.overlay import (
    Band,
    Cabrillo,
    CabrilloCategory,
    ModeName,
    StatId,
)
from loglab_engine.contests.stamp import OPERATION_FIELD, Station, stamp, stamp_fields
from loglab_engine.contests.stats import Logged, operation_stats
from loglab_engine.demo import NAME as DEMO_NAME
from loglab_engine.demo import Demo
from loglab_engine.fieldlab import FieldLabBus, GpsFix
from loglab_engine.lotw import (
    CertificateError,
    LocationError,
    Lotw,
    LotwClient,
    Place,
    Setup,
    Skipped,
    Transport,
    https,
)
from loglab_engine.lotw import Link as LotwLink
from loglab_engine.lotw import tables as lotw_tables
from loglab_engine.onair import OnAir, Report
from loglab_engine.pairing import LIFETIME, AgentHosts, Pairing, PairingDesk, PairingError
from loglab_engine.personal import personal_stats
from loglab_engine.profile_reads import RadioRead, ReadAsk, ReadDesk, ReadError
from loglab_engine.reference import (
    SECTIONS,
    ZONE_FIELDS,
    ZONES,
    ZoneKind,
    distance_km,
    grid_place,
    place_grid,
    record_place,
    section_for,
    tally_sections,
    tally_zones,
)
from loglab_engine.reference import SOURCE as SECTIONS_SOURCE
from loglab_engine.reference import Place as MapPlace
from loglab_engine.reference.country import (
    Basis,
    CallPlace,
    add_place,
    country_file,
    home_call,
    place_of,
)
from loglab_engine.reference.from_call import FROM_CALL_FIELD, PLACE_FIELDS, settle_edit
from loglab_engine.reference.licenses import FCC_CREDIT, ISED_CREDIT
from loglab_engine.reference.parks import PARKS_CREDIT, Park
from loglab_engine.reference.refresh import Downloads, HttpDownloads, Refresher
from loglab_engine.reference.worked import tally_grids, tally_parks
from loglab_engine.report import (
    Goal,
    Goals,
    ReportQso,
    Subject,
    write_log_report,
    write_stats_report,
)
from loglab_engine.rig import Radio, RigBoard, RigMode, RigState, adif_mode, band_for
from loglab_engine.secure_address import SecureAddress
from loglab_engine.serials import Event as SerialEvent
from loglab_engine.serials import (
    Reservation,
    ReservationNotFoundError,
    SerialConflictError,
    SerialEngine,
)
from loglab_engine.serials.scope import ScopeError, scope_of
from loglab_engine.store import (
    Actor,
    ArchivedError,
    DuplicateImportError,
    HeldVersion,
    IdentityStore,
    LogStore,
    NotAuthorizedError,
    NotSignedInError,
    Permission,
    QsoExistsError,
    QsoFilter,
    QsoNotFoundError,
    QsoVersion,
    SignInError,
    StaleVersionError,
    StoreError,
    WorkspaceStore,
    connect,
)
from loglab_engine.store.agent import AgentKeyError, AgentKeyStore
from loglab_engine.store.callbook import CallbookStore
from loglab_engine.store.lab_profile import (
    LabProfile,
    LabProfileMovedError,
    LabProfileNotFoundError,
    LabProfileStore,
)
from loglab_engine.store.lab_stock import (
    DecidedError,
    LabStockMovedError,
    LabStockNotFoundError,
    LabStockStore,
    Proposal,
    StockSetting,
)
from loglab_engine.store.licenses import COUNTRY, LicenseStore, Source
from loglab_engine.store.lotw import BatchQso, LotwAccountStore, LotwBatch
from loglab_engine.store.objective import ObjectiveStore
from loglab_engine.store.operation import (
    Operation,
    OperationNotFoundError,
    OperationSetup,
    OperationStore,
)
from loglab_engine.store.overlay import OverlayStore
from loglab_engine.store.parks import ParkStore
from loglab_engine.store.qrz_logbook import LogbookStore, LogbookTakenError
from loglab_engine.store.radio_setup import MAX_SETTINGS, RadioSetupStore, Reading
from loglab_engine.store.radio_setup import Radio as KeptRadio
from loglab_engine.store.radio_setup import Setting as KeptSetting
from loglab_engine.store.watch import LogWatch

if TYPE_CHECKING:
    from psycopg.rows import TupleRow

    from loglab_engine.callbook.service import BioResult, LookupResult

SOURCE: Final = "https://github.com/ckarc/loglab"
MAX_FIELDS: Final = 500
MAX_VALUE: Final = 64 * 1024
MAX_NAME: Final = 64
MAX_NOTE: Final = 1000
MAX_LIST: Final = 500
# How many of the latest QSOs a client keeps when logging outside an operation.
COPY_NEWEST: Final = 100
# It also keeps every QSO not uploaded yet; past this many, only those made lately.
COPY_MANY: Final = 5000
COPY_RECENT: Final = timedelta(days=30)
MAX_P12_BASE64: Final = 96 * 1024
# An ADIF file the web client takes in, in base64: about 30 MB of ADIF, or
# some 100,000 QSOs. Bigger logs go in with ``lablog-log import``.
MAX_IMPORT_BASE64: Final = 40 * 1024 * 1024
MAX_IMPORT_WARNINGS: Final = 20
# The web client loads nothing from anywhere else, so it works offline (Principle V).
_CSP: Final = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


# -- Request and response models (the boundary, Principle XII) ---------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class SignIn(_Strict):
    """Sign an operator in at a station."""

    callsign: Annotated[str, StringConstraints(min_length=1, max_length=20)]
    secret: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    station: Annotated[str, StringConstraints(min_length=1, max_length=64)]


class AdifFieldModel(_Strict):
    """One ADIF field: its name as written, its data, and its optional type indicator."""

    name: Annotated[str, StringConstraints(min_length=1, max_length=MAX_NAME)]
    value: Annotated[str, StringConstraints(max_length=MAX_VALUE)]
    type: Annotated[str, StringConstraints(min_length=1, max_length=1)] | None = None


Note = Annotated[str, StringConstraints(max_length=MAX_NOTE)]


class OperationRef(_Strict):
    """The operation a QSO is logged in, and whether it is the GOTA station's.

    The Engine adds the operation's fields to the QSO (see
    :mod:`loglab_engine.contests.stamp`): its station callsign, or its GOTA
    callsign with ``gota``; the signed-in operator as ``OPERATOR``; its
    ``CONTEST_ID``; and its sent exchange.
    """

    id: Annotated[uuid.UUID, Field(strict=False)]
    gota: bool = False


_CALL_PATTERN: Final = r"^[A-Za-z0-9]+(/[A-Za-z0-9]+)*$"
CallSign = Annotated[str, StringConstraints(max_length=20, pattern=_CALL_PATTERN)]


class OnAirIn(_Strict):
    """What a workstation is set to now: the band and mode in its New QSO box.

    ``gota`` says it is the GOTA station, so it is on the air as the GOTA call.
    """

    band: Band | None = None
    mode: ModeName | None = None
    submode: ModeName | None = None
    gota: bool = False


# Text a radio or the Agent names itself with: printable, no control characters.
_PLAIN: Final = r"^[^\x00-\x1f\x7f]*$"


class RadioPathIn(_Strict):
    """How the Agent reaches the radio: Hamlib (and its model), FlexRadio, CI-V, CAT, or pretend."""

    kind: Literal["hamlib", "flex", "civ", "cat", "pretend"]
    model: Annotated[int, Field(ge=1, le=99_999)] | None = None


class RadioIn(_Strict):
    """A radio and its live state, as the radio reported it to the Agent (Principle X)."""

    maker: Annotated[str, StringConstraints(min_length=1, max_length=40, pattern=_PLAIN)]
    model: Annotated[str, StringConstraints(min_length=1, max_length=40, pattern=_PLAIN)]
    path: RadioPathIn
    frequency_hz: Annotated[int, Field(ge=1, le=300_000_000_000)]
    mode: RigMode | None = None
    passband_hz: Annotated[int, Field(ge=1, le=1_000_000)] | None = None
    ptt: bool | None = None
    vfo: Annotated[str, StringConstraints(max_length=16, pattern=_PLAIN)] | None = None


class AgentReportIn(_Strict):
    """What a station's Agent says: its radio's live state, or why it can't read it."""

    agent: Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=_PLAIN)]
    radio: RadioIn | None = None
    problem: Annotated[str, StringConstraints(max_length=300, pattern=_PLAIN)] | None = None


StationName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]

_RadioText = Annotated[str, StringConstraints(min_length=1, max_length=40, pattern=_PLAIN)]
_Serial = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]{1,64}$")]


class RadioSettingIn(_Strict):
    """One setting as the radio sent it: the rig definition's id and label, and its bytes."""

    id: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    label: Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=_PLAIN)]
    bytes: Annotated[str, StringConstraints(pattern=r"^[0-9A-F]{2}( [0-9A-F]{2}){0,63}$")] | None


class RadioReadingIn(_Strict):
    """A reading of every setting a radio exposes, sent by the Agent it is plugged into.

    ``name`` is the setup it is kept as, like FT8; leave it out for the
    radio's as-received record (Principle X).
    """

    maker: _RadioText
    model: _RadioText
    serial: _Serial
    name: _RadioText | None = None
    settings: Annotated[list[RadioSettingIn], Field(min_length=1, max_length=MAX_SETTINGS)]


class RadioReadingOut(BaseModel):
    """A kept reading of a radio's settings."""

    maker: str
    model: str
    serial: str
    name: str | None
    settings: list[RadioSettingIn]
    station: str
    operator: str | None
    saved_at: datetime


class RadioSettingsOut(BaseModel):
    """Everything kept for one radio: its as-received record and its setups."""

    as_received: RadioReadingOut | None
    setups: tuple[RadioReadingOut, ...]


class KeptReadingOut(BaseModel):
    """What became of a reading an Agent sent."""

    created: bool
    reading: RadioReadingOut


class LabStockSettingIn(_Strict):
    """One Lab Stock setting: its id and label, its bytes, and its value in words."""

    id: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    label: Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=_PLAIN)]
    bytes: Annotated[str, StringConstraints(pattern=r"^[0-9A-F]{2}( [0-9A-F]{2}){0,63}$")]
    shown: (
        Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=_PLAIN)] | None
    ) = None


class LabStockProposalIn(_Strict):
    """The settings an Agent read from a radio, proposed as its model's Lab Stock.

    Only an administrator's approval makes it the Lab Stock.
    """

    maker: _RadioText
    model: _RadioText
    serial: _Serial
    note: Annotated[str, StringConstraints(min_length=1, max_length=500, pattern=_PLAIN)] | None = (
        None
    )
    settings: Annotated[list[LabStockSettingIn], Field(min_length=1, max_length=MAX_SETTINGS)]


class LabStockDecisionIn(_Strict):
    """An administrator's approval of a proposal.

    ``against`` is the number of the Lab Stock it was compared with, or None
    if the model had none: if that has changed, nothing is approved.
    """

    against: int | None


class LabStockDecisionOut(BaseModel):
    """An approval or refusal: which, by whom, and when."""

    approved: bool
    by: str
    at: datetime


class LabStockOut(BaseModel):
    """A Lab Stock proposal and where it stands."""

    id: int
    maker: str
    model: str
    status: str
    current: bool
    settings: list[LabStockSettingIn]
    note: str | None
    station: str | None
    serial: str | None
    again_of: int | None
    proposed_by: str | None
    proposed_at: datetime
    decision: LabStockDecisionOut | None


class AgentLabStockOut(BaseModel):
    """A model's Lab Stock now, if an administrator has approved one."""

    lab_stock: LabStockOut | None


Program = Literal["VARA", "FT8", "JS8", "fldigi", "SSTV", "Data2G"]


class ProfileReadAskIn(_Strict):
    """An administrator asking a station's Agent to read its radio for a program's profile."""

    station: StationName
    program: Program


class ProfileReadIn(_Strict):
    """What an Agent read from its radio, for an administrator's request.

    ``settings`` is every setting the Agent may write, as the radio has it;
    ``profile`` is the profile the Agent puts on for the program now, from
    ``profile_from``; ``changed`` names the settings changed on the radio
    since the Agent started or last put a profile on.
    """

    maker: _RadioText
    model: _RadioText
    serial: _Serial
    settings: Annotated[list[LabStockSettingIn], Field(min_length=1, max_length=MAX_SETTINGS)]
    profile: Annotated[list[LabStockSettingIn], Field(max_length=MAX_SETTINGS)]
    profile_from: Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=_PLAIN)]
    changed: Annotated[
        list[Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]],
        Field(max_length=MAX_SETTINGS),
    ]


class ProfileReadFailedIn(_Strict):
    """Why an Agent couldn't read its radio for a request."""

    problem: Annotated[str, StringConstraints(min_length=1, max_length=500, pattern=_PLAIN)]


class ProfileReadOut(BaseModel):
    """A request that a station's Agent read its radio, and its answer once there is one."""

    id: uuid.UUID
    station: str
    program: str
    asked_by: str
    asked_at: datetime
    state: str
    problem: str | None
    maker: str | None
    model: str | None
    serial: str | None
    settings: list[LabStockSettingIn]
    profile: list[LabStockSettingIn]
    profile_from: str | None
    changed: list[str]
    read_at: datetime | None
    # The model's profile for the program saved in LabLog now: what saving
    # replaces (None: the Agent's built-in one).
    against: int | None


class AgentProfileReadOut(BaseModel):
    """A request the Agent is to answer: read the radio for this program."""

    id: uuid.UUID
    program: str


class AgentProfileReadsOut(BaseModel):
    """The requests waiting for the Agent's station."""

    reads: list[AgentProfileReadOut]


class LabProfileSaveIn(_Strict):
    """An administrator making the chosen settings of a reading a program's profile.

    ``against`` is the profile they compared with (None: the Agent's built-in
    one): if it has changed since, nothing is saved.
    """

    read: Annotated[uuid.UUID, Field(strict=False)]
    settings: Annotated[
        list[Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]],
        Field(min_length=1, max_length=MAX_SETTINGS),
    ]
    against: int | None
    note: Annotated[str, StringConstraints(min_length=1, max_length=500, pattern=_PLAIN)] | None = (
        None
    )


class LabProfileAgainIn(_Strict):
    """An administrator going back to an earlier version, compared against the one now."""

    against: int | None


class LabProfileOut(BaseModel):
    """One version of a model's profile for a program."""

    id: int
    maker: str
    model: str
    program: str
    current: bool
    settings: list[LabStockSettingIn]
    note: str | None
    station: str | None
    serial: str | None
    again_of: int | None
    replaces: int | None
    saved_by: str
    saved_at: datetime


class AgentLabProfilesOut(BaseModel):
    """A model's profiles saved in LabLog now, one per program that has one."""

    profiles: list[LabProfileOut]


class PairingAskIn(_Strict):
    """A Station Agent asking to join as a station."""

    station: StationName
    agent: Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=_PLAIN)]


class OperationIn(_Strict):
    """An operation as an administrator sets it up.

    ``sent`` holds the overlay's sent exchange by part, like
    ``{"class": "3A", "section": "KS"}``.
    """

    overlay: Annotated[str, StringConstraints(min_length=1, max_length=32)]
    name: Annotated[str, StringConstraints(min_length=1, max_length=60, strip_whitespace=True)]
    station_call: CallSign
    gota_call: CallSign | None = None
    sent: Annotated[
        dict[
            Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,31}$")],
            Annotated[str, StringConstraints(max_length=40)],
        ],
        Field(max_length=6),
    ] = Field(default_factory=dict)
    ended: bool = False
    starts_at: Annotated[AwareDatetime, Field(strict=False)] | None = None
    ends_at: Annotated[AwareDatetime, Field(strict=False)] | None = None
    practice: bool = False
    bands: Annotated[list[Band], Field(min_length=1, max_length=40)] | None = None
    modes: Annotated[list[ModeName], Field(min_length=1, max_length=60)] | None = None

    @model_validator(mode="after")
    def _hours(self) -> Self:
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            msg = "the operation must end after it starts"
            raise ValueError(msg)
        return self


class TallyOut(BaseModel):
    """How many QSOs share one band and mode group, or one operator."""

    band: str | None = None
    mode_group: str | None = None
    operator: str | None = None
    qsos: int


class OperationSummaryOut(BaseModel):
    """What an operation has logged so far.

    ``counted`` QSOs fall within its hours on a band and mode its overlay
    counts and it takes; ``outside`` were made outside its hours,
    ``not_counted`` on a band or mode it leaves out. Dupes are counted as logged.
    """

    operation: uuid.UUID
    name: str
    qsos: int
    counted: int
    outside: int
    not_counted: int
    by_band_mode: list[TallyOut]
    by_operator: list[TallyOut]


class HourOut(BaseModel):
    """The QSOs made in one UTC hour."""

    start: datetime
    qsos: int


class BandModeOut(BaseModel):
    """Counting QSOs on one band in one mode group, and the points they earn."""

    band: str
    mode: str
    qsos: int
    points: int


class OperatorStatsOut(BaseModel):
    """One operator's QSOs in an operation, in all and in the last hour."""

    operator: str
    qsos: int
    last_hour: int
    points: int


class ActivationOut(BaseModel):
    """One station callsign's QSOs from one park on one UTC day, toward a POTA activation.

    ``qsos`` leaves dupes out; the park is activated (``done``) once it has
    ``goal`` of them. ``p2p`` of them were park to park.
    """

    station_call: str
    park: str
    day: date
    qsos: int
    goal: int
    done: bool
    p2p: int


class OperationStatsOut(BaseModel):
    """How the whole group is doing in an operation, for the Operation stats box.

    ``show`` lists the stats the overlay asks the box to show, in order.
    ``counted`` QSOs count in the contest and are not dupes. ``rate`` is the
    QSOs per hour at the pace of the last ten minutes. ``score`` is the
    overlay's QSO points (``null`` when it gives none), before power
    multipliers and bonus points. ``mine`` says the numbers count only
    ``operator``'s QSOs (the team's still decide dupes); otherwise they
    count the whole team's.
    """

    operation: uuid.UUID
    name: str
    mine: bool
    operator: str
    overlay_name: str
    show: list[StatId]
    now: datetime
    starts_at: datetime | None
    ends_at: datetime | None
    qsos: int
    counted: int
    outside: int
    not_counted: int
    dupes: int
    last_hour: int
    last_10: int
    rate: int
    hourly: list[HourOut]
    best_hour: HourOut | None
    by_band_mode: list[BandModeOut]
    by_mode: dict[str, int]
    operators: list[OperatorStatsOut]
    sections_worked: int
    sections_total: int
    score: int | None
    points: dict[str, int]
    activations: list[ActivationOut] = []
    p2p: int = 0
    goal: int | None = None


class ObjectiveOut(BaseModel):
    """One objective of the operation's contest, and where it stands.

    ``kind`` is ``bands`` or ``modes`` for an objective worked out from the
    log, which nobody ticks, and ``claim`` for one the station claims.
    ``how`` says why it is earned: from the ``log``, ``claimed``, or
    ``earned_by`` another claimed objective (``by``); or ``not_yet``. For a
    bands objective, ``bands_done`` are the bands with ``qsos`` counting
    QSOs and ``bands_short`` the ones with some but fewer; for a modes
    objective, ``groups`` are the mode groups worked. ``changed_by`` and
    ``changed_at`` say who last changed a claim, and when.
    """

    key: str
    name: str
    rule: str
    multiplier: int
    kind: Literal["claim", "bands", "modes"]
    earned: bool
    how: Literal["log", "claimed", "earned_by", "not_yet"]
    claimed: bool
    by: str | None = None
    bands: int | None = None
    qsos: int | None = None
    modes: int | None = None
    bands_done: list[str] = []
    bands_short: dict[str, int] = {}
    groups: list[str] = []
    changed_by: str | None = None
    changed_at: datetime | None = None


class ClaimChangeOut(BaseModel):
    """One change to a claimed objective: who made it, and when."""

    id: int
    objective: str
    name: str
    claimed: bool
    operator: str
    at: datetime


class ObjectivesOut(BaseModel):
    """An operation's objectives and its score, for the Objectives box.

    ``score`` is ``points`` x (``om`` + 1): the QSO points, the objective
    multipliers of every objective earned added up, and 1 for taking part.
    ``objectives`` is empty for a contest with none. ``may_change`` says
    whether the signed-in operator may change the claims; the Engine checks
    it again on every change.
    """

    operation: uuid.UUID
    name: str
    overlay_name: str
    rules_url: str | None
    now: datetime
    points: int
    om: int
    score: int
    earned: int
    archived: bool
    may_change: bool
    objectives: list[ObjectiveOut]
    history: list[ClaimChangeOut]


class ClaimIn(_Strict):
    """Claim an objective, or take the claim back."""

    claimed: bool


class BandModeCountOut(BaseModel):
    """The operator's QSOs on one band in one mode."""

    band: str
    mode: str
    qsos: int


class CountryOut(BaseModel):
    """A country the operator has worked, as their log names it.

    ``worked_out`` of its ``qsos`` name it only because LabLog worked it out
    from the call.

    ``dxcc`` is the DXCC entity number, ``null`` when the log names a country
    that is not on the DXCC list.
    """

    name: str
    dxcc: int | None
    qsos: int
    worked_out: int


class PersonalStatsOut(BaseModel):
    """The signed-in operator's own stats, for everyday logging.

    ``today``, ``week`` (from Monday) and ``year`` start at UTC midnight.
    States and countries are counted from each QSO's ``STATE``, ``DXCC`` and
    ``COUNTRY``; each country says how many of its QSOs had it worked out from
    the call. ``no_country`` QSOs name no country.
    """

    operator: str
    now: datetime
    today: int
    week: int
    year: int
    total: int
    last_qso: datetime | None
    by_band_mode: list[BandModeCountOut]
    states: list[str]
    states_needed: list[str]
    states_total: int
    countries: list[CountryOut]
    no_country: int


class OnAirOut(BaseModel):
    """One workstation on the air in an operation.

    ``active`` means its operator logged a QSO in the operation in the last
    ``active_minutes``; ``clash`` that another workstation is on the same band
    in the same mode group as the same call (Field Day allows one transmitter
    per band and mode). ``mode_group`` is ``null`` outside a contest.

    ``from_radio`` means the station's Agent is reporting its radio, so the
    band (and the mode, unless the radio is set up for data) are the radio's,
    not what was typed (Principle X); ``frequency_hz`` and ``transmitting``
    are then the radio's too.
    """

    operator: str
    station: str
    call: str
    band: str | None
    mode: str | None
    mode_group: str | None
    seen_at: datetime
    last_qso: datetime | None
    active: bool
    clash: bool
    you: bool
    from_radio: bool = False
    frequency_hz: int | None = None
    transmitting: bool | None = None
    pretend: bool = False


class DemoIn(_Strict):
    """Turn demo mode on or off."""

    on: bool


class DemoOut(BaseModel):
    """Whether demo mode is on: pretend operators logging made-up QSOs (Principle XX).

    ``operation`` is the practice operation they log in; ``qsos`` how many
    they have logged since it was turned on; ``problem`` why it stopped by
    itself, if it did; ``erased`` how many pretend QSOs turning it off just
    erased.
    """

    on: bool
    operation: uuid.UUID | None
    operation_name: str | None
    started_by: str | None
    started_at: datetime | None
    qsos: int
    stations: list[str]
    problem: str | None
    erased: int | None = None


class RadioOut(BaseModel):
    """A station's radio, live: what the radio last reported, through its Agent.

    ``mode`` is the radio's own (``USB``, ``CW``, ``DATA-USB``...);
    ``adif_mode`` and ``adif_submode`` are what a QSO would record, or
    ``null`` when the radio is set up for data and the operator says which
    data mode. ``transmitting`` is ``null`` when the radio can't say.
    """

    maker: str
    model: str
    path: str
    frequency_hz: int
    mhz: str
    band: str | None
    mode: str | None
    adif_mode: str | None
    adif_submode: str | None
    passband_hz: int | None
    transmitting: bool | None
    vfo: str | None


class RigOut(BaseModel):
    """The radio at the signed-in station, as its Station Agent reports it.

    ``heard`` is false when no Agent at this station has reported lately;
    ``radio`` is ``null`` when the Agent can't read the radio, and ``problem``
    then says why.
    """

    station: str
    heard: bool
    agent: str | None
    radio: RadioOut | None
    problem: str | None
    heard_at: datetime | None


class LiveOut(BaseModel):
    """What is live right now, one line of ``GET /events``.

    ``log`` is a mark that is different after every change to the log, by
    anyone: a new, edited, deleted, restored or imported QSO. It says only
    that something changed; read the log to see what.
    """

    rig: RigOut
    log: str


class PairingAskOut(BaseModel):
    """The Agent's request: the code it shows, and its private ticket for asking how it stands."""

    id: uuid.UUID
    code: str
    ticket: str
    expires_at: datetime


class PairingStateOut(BaseModel):
    """How an Agent's request stands; ``key`` comes once, when it is approved."""

    state: Literal["waiting", "approved", "refused", "expired"]
    key: str | None


class PairingOut(BaseModel):
    """A request an administrator can approve. ``replaces`` means the station already has a key."""

    id: uuid.UUID
    station: str
    agent: str
    code: str
    asked_at: datetime
    replaces: bool


class AgentKeysOut(BaseModel):
    """The stations whose Agents have a working key."""

    stations: list[str]


class OnAirListOut(BaseModel):
    """Who is on the air in an operation now."""

    operation: uuid.UUID
    name: str
    active_minutes: int
    stations: list[OnAirOut]


class OperationOut(BaseModel):
    """An operation: its overlay, calls, and the exchange it sends."""

    id: uuid.UUID
    overlay: str
    overlay_name: str
    name: str
    station_call: str
    gota_call: str | None
    sent: dict[str, str]
    ended: bool
    starts_at: datetime | None
    ends_at: datetime | None
    archived_at: datetime | None
    created_at: datetime
    changed_at: datetime
    practice: bool
    bands: list[str] | None = None
    modes: list[str] | None = None


class QsoCreate(_Strict):
    """A new QSO: its fields, in order, and optionally the ID its client gave it.

    A client that keeps a journal gives each QSO its ID when it is typed, so
    sending the same QSO again never creates a second one (Principle XV).
    """

    # JSON has no UUID type: the ID arrives as text and must parse as one.
    id: Annotated[uuid.UUID, Field(strict=False)] | None = None
    fields: Annotated[list[AdifFieldModel], Field(min_length=1, max_length=MAX_FIELDS)]
    note: Note | None = None
    operation: OperationRef | None = None
    # The QSO attempt that holds this QSO's sent serial number, in a contest
    # that numbers its QSOs: the Engine logs that number in STX.
    serial: Annotated[uuid.UUID, Field(strict=False)] | None = None


class SerialAsk(_Strict):
    """QSO attempts asking for serial numbers, and what the position is on.

    Each attempt is a new QSO attempt's ID, made by the client. Asking again
    for an attempt returns the number it already holds. More than one
    attempt is a block, held ahead for when the Engine can't be reached;
    only a contest whose template allows blocks takes more than one.
    """

    attempts: Annotated[
        list[Annotated[uuid.UUID, Field(strict=False)]], Field(min_length=1, max_length=21)
    ]
    band: Band | None = None
    mode: ModeName | None = None
    submode: ModeName | None = None


class SerialAbandon(_Strict):
    """Why a serial number is being retired."""

    reason: Annotated[str, StringConstraints(min_length=1, max_length=200)] | None = None


class SerialOut(BaseModel):
    """A serial number held by one QSO attempt, and where it stands."""

    attempt: uuid.UUID
    scope: str
    number: int
    position: str
    reserved_at: datetime
    state: str
    qso_id: uuid.UUID | None
    reason: str | None


class SerialNextOut(BaseModel):
    """The number a scope would hand out next; nothing is reserved."""

    scope: str
    number: int


class SerialCounterOut(BaseModel):
    """A scope's counter: the next number it hands out."""

    scope: str
    next_number: int


class SerialStatusOut(BaseModel):
    """An operation's serial numbers: whether it numbers its QSOs, its counters, every number."""

    numbered: bool
    scope: str | None
    blocks: int
    counters: list[SerialCounterOut]
    numbers: list[SerialOut]


class SerialEventOut(BaseModel):
    """One step in a serial number's life."""

    attempt: uuid.UUID
    scope: str
    number: int
    position: str
    kind: str
    at: datetime
    operator: str
    qso_id: uuid.UUID | None
    reason: str | None


class QsoEdit(_Strict):
    """New fields for a QSO, and the version they were based on."""

    base_version: Annotated[int, Field(ge=1)]
    fields: Annotated[list[AdifFieldModel], Field(min_length=1, max_length=MAX_FIELDS)]
    note: Note | None = None


class QsoChange(_Strict):
    """Why a QSO is being deleted or restored."""

    note: Note | None = None


# The most QSOs one PDF report lists: about two thousand pages.
MAX_REPORT: Final = 100_000
MAX_PATHS: Final = 500  # the most QSOs the world map draws
ModuleId = Literal[
    "entry",
    "profile",
    "journal",
    "log",
    "detail",
    "map",
    "world",
    "cqzones",
    "ituzones",
    "stats",
    "objectives",
    "onair",
]
# A column of a table: one of the fixed columns, or ``field:NAME`` for any ADIF field.
_FIELD_COLUMN: Final = r"field:[A-Za-z][A-Za-z0-9_]{0,63}"
ColumnId = Annotated[
    str,
    StringConstraints(
        pattern=rf"^(date|time|call|band|mode|operator|station|version|changed_at|{_FIELD_COLUMN})$",
    ),
]
SortKey = Annotated[
    str,
    StringConstraints(
        pattern=rf"^(entered|qso_start|call|band|mode|operator|station|version|changed_at|{_FIELD_COLUMN})$",
    ),
]
TableId = Literal["log", "profile"]
# The Map box's tabs (web/maps.js). The world, section and zone maps were
# once boxes of their own; layouts saved then still name them as modules.
MapTab = Literal["world", "beam", "sections", "cq", "itu", "grids", "parks"]
MAX_MAP_TABS: Final = 16
# A panel inside a module, which the operator places on one side of the
# module's main content: the map's list of sections or zones still to work.
PanelId = Literal["map.to-work"]
PanelPlace = Literal["top", "bottom", "left", "right"]


# How small or large a box may draw its contents, in percent.
MIN_SCALE: Final = 50
MAX_SCALE: Final = 200


class ModuleLayout(_Strict):
    """One module of the workspace: its width, side, scale, and whether it is shown.

    A quarter sits on the left, middle-left, middle-right or right; a third
    on the left, middle or right; a half or two thirds on the left or right;
    a full-width box ignores it. ``scale`` is how large the box draws what is inside it,
    in percent of the normal size.
    """

    id: ModuleId
    width: Literal["quarter", "third", "half", "two-thirds", "full"] = "full"
    side: Literal["left", "middle-left", "middle", "middle-right", "right"] = "left"
    scale: Annotated[int, Field(ge=MIN_SCALE, le=MAX_SCALE)] = 100
    hidden: bool = False

    @model_validator(mode="after")
    def _side_fits_width(self) -> Self:
        if self.side == "middle" and self.width != "third":
            msg = "only a third can sit on the middle side"
            raise ValueError(msg)
        if self.side in ("middle-left", "middle-right") and self.width != "quarter":
            msg = "only a quarter can sit middle-left or middle-right"
            raise ValueError(msg)
        return self


class TableLayout(_Strict):
    """One table's columns, in the order shown, and how it is sorted."""

    columns: Annotated[list[ColumnId], Field(min_length=1, max_length=40)]
    sort: SortKey = "entered"
    descending: bool = True

    @model_validator(mode="after")
    def _each_column_once(self) -> Self:
        if len(self.columns) != len({c.lower() for c in self.columns}):
            msg = "each column may appear only once"
            raise ValueError(msg)
        return self


FieldName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")]


class DetailLayout(_Strict):
    """The ADIF fields a QSO's detail always shows, in order, even when empty."""

    fields: Annotated[list[FieldName], Field(max_length=80)]

    @model_validator(mode="after")
    def _each_field_once(self) -> Self:
        if len(self.fields) != len({f.upper() for f in self.fields}):
            msg = "each field may appear only once"
            raise ValueError(msg)
        return self


OverlayId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,31}$")]


class OverlayArrangement(_Strict):
    """How an operator arranged the page in one overlay, kept while they use another."""

    modules: Annotated[list[ModuleLayout], Field(min_length=1, max_length=32)]
    tables: dict[TableId, TableLayout] = Field(default_factory=dict)


# How many overlays an operator's arrangements are kept for: all of LabLog's own
# and a club's. The database's limit on a layout's size leaves room for them.
MAX_ARRANGEMENTS: Final = 32

# The most QSOs the Log may show before its bar; past that, lock it open.
MAX_LOG_ROWS = 100

# The boxes whose growing part folds under a bar, and may be locked open.
ExpandableId = Literal["stats", "profile", "log", "onair"]


def _auto_expand() -> list[ExpandableId]:
    """The boxes that open by themselves when the pointer rests in them, until the operator says."""
    return ["stats", "profile", "onair"]


class Layout(_Strict):
    """An operator's workspace: its modules in order, its tables, panels, and a QSO's fields.

    ``detail`` is ``None`` until the operator chooses, and the page's default is used.
    ``theme`` is light, dark, or ``auto`` to follow the computer's setting.
    ``operation`` is the operation the operator logs in, or ``None`` for
    everyday logging under their own call. ``overlay`` is the overlay
    ``modules`` and ``tables`` are arranged for (``None`` in layouts saved
    before it was noted), and ``starting`` is whether they are still a
    starting layout the operator never arranged. ``by_overlay`` keeps how they
    arranged the page in each other overlay, to bring back when they return.
    ``world_qsos`` is how many of the latest QSOs the world map draws.
    ``map_tabs`` is the Map box's tab the operator picked in each overlay,
    where it is not the one the overlay starts on. ``map_look`` is how the
    maps are drawn, dark or light, whatever the page's theme.
    ``log_mine`` is whether the Log, in an operation, shows only the
    operator's own QSOs rather than everyone's. ``stats_mine`` is whether
    the Operation stats box counts only the operator's QSOs ("Me") rather
    than the whole team's ("Team"). ``log_rows`` is how many QSOs the Log
    shows before its bar (the bar opens the rest).
    ``bio_open`` is whether the station profile shows a biography opened
    (closed until the operator opens one). ``stats_open`` is whether the
    Operation stats box shows its hourly chart and tables unfolded (folded
    until the operator opens them); the page now keeps that in ``expanded``,
    the boxes whose growing part the operator locked open, and reads this
    only from layouts saved before. ``auto_expand`` is the boxes that open
    by themselves when the pointer rests in them (the others open from
    their bar). ``distance_unit`` is how the
    station profile gives the distance to a station, in miles or kilometres.
    ``quickstart`` is whether Quickstart opens when the operator signs in while
    logging everyday.
    """

    version: Literal[1] = 1
    modules: Annotated[list[ModuleLayout], Field(min_length=1, max_length=32)]
    tables: dict[TableId, TableLayout] = Field(default_factory=dict)
    panels: dict[PanelId, PanelPlace] = Field(default_factory=dict)
    detail: DetailLayout | None = None
    theme: Literal["auto", "light", "dark"] = "auto"
    operation: OperationRef | None = None
    overlay: OverlayId | None = None
    starting: bool = False
    by_overlay: Annotated[
        dict[OverlayId, OverlayArrangement], Field(max_length=MAX_ARRANGEMENTS)
    ] = Field(default_factory=dict)
    world_qsos: Annotated[int, Field(ge=1, le=MAX_PATHS)] = 50
    map_tabs: Annotated[dict[OverlayId, MapTab], Field(max_length=MAX_MAP_TABS)] = Field(
        default_factory=dict
    )
    map_look: Literal["dark", "light"] = "dark"
    bio_open: bool = False
    stats_open: bool = False
    expanded: Annotated[list[ExpandableId], Field(max_length=8)] = Field(default_factory=list)
    auto_expand: Annotated[list[ExpandableId], Field(max_length=8)] = Field(
        default_factory=_auto_expand
    )
    log_mine: bool = True
    stats_mine: bool = False
    log_rows: Annotated[int, Field(ge=1, le=MAX_LOG_ROWS)] = 10
    distance_unit: Literal["mi", "km"] = "mi"
    quickstart: bool = True

    @model_validator(mode="after")
    def _each_module_once(self) -> Self:
        ids = [m.id for m in self.modules]
        if len(ids) != len(set(ids)):
            msg = "each module may appear only once"
            raise ValueError(msg)
        return self


class LookupQuery(_Strict):
    """Which call to look up, and whether to fetch a fresh copy instead of the kept one."""

    model_config = ConfigDict(extra="forbid", strict=False, frozen=True)

    call: Annotated[
        str,
        StringConstraints(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9]+(/[A-Za-z0-9]+)*$"),
    ]
    refresh: bool = False


class LookupOut(BaseModel):
    """What the license lists and the callbook say about a call, or why they could not say.

    ``status`` is ``found``, ``not_found``, ``not_set_up`` (no QRZ.com login),
    ``unreachable`` (no internet, or QRZ.com is down), or ``login_failed``.
    ``sources`` names where the answer came from: ``fcc`` or ``ised`` (the
    license lists the Engine keeps) and ``qrz``.
    """

    status: str
    call: str
    name: str | None
    qth: str | None
    state: str | None
    country: str | None
    grid: str | None
    photo: bool
    bio: bool
    cached: bool
    fetched_at: datetime | None
    message: str
    sources: list[str]
    license_class: str | None
    license_expires: date | None


class CallPlaceOut(BaseModel):
    """The country and zones a call is worked out to be in: never something it sent.

    ``dxcc`` is ``null`` when the call doesn't say (an unknown prefix, or
    ``/MM``), and a zone is when the call could be in more than one. ``basis``
    says what it rests on: the call's ``prefix`` and number, the Country Files'
    entry for this very call (``listed``), the ``state`` asked with, or the
    state on the ``license``. ``source`` and ``released`` are the Country Files used.
    """

    call: str
    dxcc: int | None
    country: str | None
    continent: str | None
    cq_zone: int | None
    itu_zone: int | None
    basis: Basis | None
    source: str
    released: date


class CallPlaceQuery(_Strict):
    """Which call to place, and the state or province the QSO gives, if any."""

    model_config = ConfigDict(extra="forbid", strict=False, frozen=True)

    call: Annotated[
        str,
        StringConstraints(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9]+(/[A-Za-z0-9]+)*$"),
    ]
    state: Annotated[str, StringConstraints(max_length=32)] | None = None


class BioOut(BaseModel):
    """A call's QRZ.com biography as plain text, or why there is none.

    ``status`` is ``found``, ``not_found`` (no biography), ``not_set_up``,
    ``unreachable``, or ``login_failed``.
    """

    status: str
    call: str
    text: str | None
    fetched_at: datetime | None
    message: str


class QrzLoginIn(_Strict):
    """The operator's own QRZ.com username and password."""

    username: Annotated[str, StringConstraints(min_length=1, max_length=64, strip_whitespace=True)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class LicenseSourceOut(BaseModel):
    """How current one of the license lists the Engine keeps is."""

    source: str
    country: str
    calls: int
    published: datetime | None
    imported: datetime | None
    changes_published: datetime | None
    changes_imported: datetime | None
    credit: str


class LicensesOut(BaseModel):
    """The US and Canadian license lists: how current each is, and the last refresh problem."""

    sources: list[LicenseSourceOut]
    problem: str | None


class ParkOut(BaseModel):
    """One Parks on the Air park, from the park list the Engine keeps."""

    reference: str
    name: str
    active: bool
    locations: list[str]
    latitude: float | None
    longitude: float | None
    grid: str | None


class ParksOut(BaseModel):
    """Parks that match a search."""

    parks: list[ParkOut]


class ParkListOut(BaseModel):
    """How current the park list is, and the last refresh problem."""

    parks: int
    published: datetime | None
    imported: datetime | None
    problem: str | None
    credit: str


class QrzLoginOut(BaseModel):
    """Whether the operator has a QRZ.com login saved. The password is never returned."""

    username: str | None
    status: str | None
    checked: bool
    message: str


class ProfileRefreshIn(_Strict):
    """When kept QRZ.com profiles are re-checked: ``auto`` (off Starlink), ``always``, ``off``."""

    mode: Literal["auto", "always", "off"]


# At least a week, so this week's lookups are never cleared out from under an operator.
CleanupDays = Annotated[int, Field(ge=7, le=3650)]


class CleanupQuery(_Strict):
    """How old a kept lookup of a never-logged call must be to count."""

    model_config = ConfigDict(extra="forbid", strict=False, frozen=True)

    days: CleanupDays = 90


class CleanupIn(_Strict):
    """Clear kept lookups of never-logged calls older than ``days``."""

    days: CleanupDays


class CleanupOut(BaseModel):
    """Kept lookups of calls never logged, older than ``days``: how many, and their size."""

    days: int
    calls: int
    photos_and_bios: int
    bytes: int


class CleanupDone(BaseModel):
    """How many never-logged calls' kept lookups were cleared."""

    days: int
    removed: int


class ProfileRefreshOut(BaseModel):
    """When kept QRZ.com profiles are re-checked, who said so, and how the last check went."""

    mode: str
    changed_by: str | None
    changed_at: datetime | None
    last_checked_at: datetime | None
    network: str | None
    message: str | None


class QrzLogbookIn(_Strict):
    """A QRZ logbook's API key, and the callsign that logbook is for."""

    api_key: Annotated[
        str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9-]{8,64}$")
    ]
    book_call: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True, max_length=20, pattern=r"^[A-Za-z0-9]+(/[A-Za-z0-9]+)*$"
            ),
        ]
        | None
    ) = None


class QrzLogbookOut(BaseModel):
    """Where the operator's QSOs go on QRZ.com, and how they stand. The key is never sent back."""

    book_call: str | None
    sent: int
    waiting: int
    refused: int
    last_refusal: str | None
    problem: str | None
    message: str


class LayoutOut(BaseModel):
    """The operator's saved layout, or ``None`` to use the page's default."""

    layout: Layout | None


class SessionOut(BaseModel):
    """A signed-in session."""

    token: str | None
    operator: str
    station: str
    permissions: list[str]
    expires_at: datetime | None


class QsoOut(BaseModel):
    """One version of a QSO, with the audit record of the change that made it."""

    id: uuid.UUID
    version: int
    action: str
    deleted: bool
    fields: list[AdifFieldModel]
    call: str | None
    qso_start: datetime | None
    band: str | None
    mode: str | None
    changed_at: datetime
    operator: str
    station: str
    note: str | None
    import_id: int | None
    import_file: str | None


class CopiedQsoOut(QsoOut):
    """A QSO in a client's copy of the log; ``entry`` orders QSOs as they were entered.

    ``settled``: it is in a QRZ.com logbook or in LoTW as it now stands, or is
    a practice QSO, which never goes there.
    """

    entry: int
    settled: bool


class LogCopyOut(BaseModel):
    """Part of the log for a client to keep, or what changed in it since last time.

    ``count`` is how many QSOs the whole copy holds once these are merged in;
    ``full`` says ``qsos`` is all of them. Ask next time with
    ``changed_since=as_of``. When ``made_since`` is set, a QSO made before it
    is kept only while it is among the latest 100. ``mark`` is ``LiveOut.log`` as this was read.
    """

    operation: uuid.UUID | None
    full: bool
    as_of: datetime
    made_since: datetime | None
    count: int
    mark: str
    qsos: list[CopiedQsoOut]


class HeldQso(_Strict):
    """One QSO version in a client's copy of the log."""

    id: Annotated[uuid.UUID, Field(strict=False)]
    version: Annotated[int, Field(ge=1, le=2**31 - 1)]
    changed_at: Annotated[AwareDatetime, Field(strict=False)]


class HeldQsos(_Strict):
    """The QSOs a client would like to let go of."""

    held: Annotated[list[HeldQso], Field(min_length=1, max_length=MAX_LIST)]


class NotHeldOut(BaseModel):
    """Which of those the log does not hold, exactly as the client has them."""

    missing: list[uuid.UUID]


class QsoWritten(BaseModel):
    """The QSO as it stands after a change, which is now logged (Principle XV)."""

    qso: QsoOut
    created: bool
    message: str


class SectionOut(BaseModel):
    """One ARRL or RAC section, and how many QSOs in the log are with it."""

    code: str
    name: str
    division: str
    country: str
    qsos: int


class ValueCount(BaseModel):
    """A field value and how many QSOs carry it."""

    value: str
    qsos: int


class SectionsOut(BaseModel):
    """Every ARRL and RAC section and how many QSOs the log has in each.

    A QSO's section is its ADIF ``ARRL_SECT`` field. ``unrecognized`` lists the
    values that name no section; ``without_section`` counts QSOs with none.
    """

    sections: list[SectionOut]
    worked: int
    unrecognized: list[ValueCount]
    without_section: int
    source: str


class ZoneOut(BaseModel):
    """One CQ or ITU zone, and how many QSOs in the log are with it.

    ``worked_out`` of them have it only because LabLog worked it out from the call.
    """

    zone: int
    qsos: int
    worked_out: int


class ZonesOut(BaseModel):
    """Every CQ zone, or every ITU zone, and how many QSOs the log has in each.

    A QSO's zone is its ADIF ``CQZ`` or ``ITUZ`` field, named in ``field``.
    ``unrecognized`` lists the values that name no zone; ``without_zone``
    counts QSOs with none.
    """

    kind: ZoneKind
    field: str
    zones: list[ZoneOut]
    worked: int
    unrecognized: list[ValueCount]
    without_zone: int


class PlaceOut(BaseModel):
    """A point on the Earth, in degrees: latitude north, longitude east."""

    lat: float
    lon: float


class GridOut(BaseModel):
    """One grid square (four characters, like ``EM18``) and how many QSOs are in it."""

    grid: str
    qsos: int


class GridsOut(BaseModel):
    """Every grid square the log has a QSO in, from ``GRIDSQUARE`` and ``VUCC_GRIDS``.

    ``unrecognized`` lists the values that name no grid square;
    ``without_grid`` counts QSOs with neither field.
    """

    grids: list[GridOut]
    worked: int
    unrecognized: list[ValueCount]
    without_grid: int


class WorkedParkOut(BaseModel):
    """A park with QSOs, and where it is when the park list knows it."""

    reference: str
    name: str | None
    latitude: float | None
    longitude: float | None
    qsos: int


class WorkedParksOut(BaseModel):
    """Parks on the Air parks in the log.

    ``hunted``: the other station's parks (``POTA_REF``); ``activated``: the
    logging station's own (``MY_POTA_REF``). A park the local park list does
    not have comes with no name or place. ``unrecognized`` lists values that
    name no park; ``park_list`` is how many parks the local list holds (none
    until it is first downloaded).
    """

    hunted: list[WorkedParkOut]
    activated: list[WorkedParkOut]
    unrecognized: list[ValueCount]
    park_list: int


class PathOut(BaseModel):
    """One QSO drawn on the world map: from the station to the other station."""

    id: uuid.UUID
    call: str | None
    qso_start: datetime | None
    band: str | None
    mode: str | None
    station: PlaceOut
    other: PlaceOut
    km: int


class HomeOut(PlaceOut):
    """Where the station is, and how the Engine knows.

    ``gps``: FieldLab's GPS fix, measured. ``qso``: a QSO's own location.
    ``saved``: the LoTW station location or the callbook's grid for the
    operator's own call. Only ``gps`` is measured; a grid is a square's centre.
    """

    source: Literal["gps", "qso", "saved"]


class PathsOut(BaseModel):
    """The latest QSOs that can be drawn on the world map.

    ``home`` is where the station is: in FieldLab, the trailer's GPS fix when
    a recent one has been heard; else the latest of these QSOs' own location
    (``MY_GRIDSQUARE``, or ``MY_LAT`` and ``MY_LON``), or else the grid of
    the station location saved for LoTW, or else the grid the callbook gave
    for the operator's own call when it was last looked up. ``without_place``
    counts the QSOs among the latest that have no location for the other
    station (no ``GRIDSQUARE``, or ``LAT`` and ``LON``); ``without_home``
    those with none for the station.
    """

    home: HomeOut | None
    paths: list[PathOut]
    without_place: int
    without_home: int


class ContestCheckIn(_Strict):
    """A QSO to check against the log in a contest overlay, before or after it is stored.

    ``station_call`` is the call the QSO is made as; without it, the QSO's
    own ``STATION_CALLSIGN`` or ``OPERATOR``, else the signed-in operator.
    ``exclude`` leaves out the QSO being edited, so it is not its own dupe.
    """

    fields: Annotated[list[AdifFieldModel], Field(min_length=1, max_length=MAX_FIELDS)]
    station_call: Annotated[str, StringConstraints(max_length=20, pattern=_CALL_PATTERN)] | None = (
        None
    )
    exclude: Annotated[uuid.UUID, Field(strict=False)] | None = None
    operation: OperationRef | None = None


class WorkedOut(BaseModel):
    """An earlier QSO with the same call in the same contest."""

    id: uuid.UUID
    band: str | None
    mode_group: str | None
    qso_start: datetime | None
    operator: str


class ProblemOut(BaseModel):
    """A part of the received exchange that does not look right."""

    field: str
    label: str
    message: str


class CarriedOut(BaseModel):
    """A value a station probably sends again, and the earlier QSO it was logged in.

    It was not received in the QSO being made (``source`` says how far away it
    comes from: this ``operation``, the same ``contest`` before, or an
    ``other_contest``), so a client shows it as not yet heard. ``box`` is the
    New QSO box it goes in and ``field`` the ADIF field.
    """

    box: str
    field: str
    label: str
    value: str
    source: Literal["operation", "contest", "other_contest"]
    qso_id: uuid.UUID
    qso_start: datetime | None
    band: str | None
    contest_id: str


class ContestCheckOut(BaseModel):
    """Whether a QSO is a dupe in the overlay, and whether it counts at all.

    ``status`` is ``new``, ``dupe``, ``not_counted`` (a band or mode the
    contest leaves out), ``incomplete`` (no call, band or mode yet), or
    ``no_check`` (an overlay that never checks for dupes, like Everyday).
    A dupe is only reported: it can still be stored.
    """

    overlay: str
    status: str
    station_call: str
    year: int
    band: str | None
    mode_group: str | None
    dupes: list[WorkedOut]
    worked: list[WorkedOut]
    problems: list[ProblemOut]
    message: str


class OverlayOut(Overlay):
    """An overlay, and where it comes from.

    ``builtin`` overlays ship with the Engine and can only be copied; the
    others were made in the editor, and carry their ``version``, whether they
    are ``retired``, and who saved them last.
    """

    builtin: bool
    version: int = 0
    retired: bool = False
    saved_by: str | None = None
    saved_at: datetime | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def offered_bands(self) -> list[str]:
        """The bands an operation under this overlay can be set to take: those its rules count."""
        return list(offered_bands(self))

    @computed_field  # type: ignore[prop-decorator]
    @property
    def offered_modes(self) -> list[str]:
        """The modes an operation under this overlay can be set to take: those its rules count."""
        return list(offered_modes(self))


class OverlaySave(_Strict):
    """An overlay from the editor, and the version it was opened at (0 when new)."""

    definition: Overlay
    base_version: Annotated[int, Field(ge=0)]

    @field_validator("definition", mode="before")
    @classmethod
    def _as_json(cls, value: object) -> object:
        """Read the definition as JSON, as the shipped overlay files are read."""
        if isinstance(value, dict):
            return Overlay.model_validate(value, strict=False)
        return value


class StationHereOut(BaseModel):
    """The station whose Agent runs on the asking computer, if one is known."""

    station: str | None


class SecureAddressOut(BaseModel):
    """Where LabLog answers at ``https://``, and what a computer must trust for it, if anything."""

    available: bool
    url: str | None = None
    name: str | None = None
    fingerprint: str | None = None


class CreditOut(BaseModel):
    """One source of data in LabLog, with its license (Principle VI)."""

    used_for: str
    source: str
    license: str | None


class AboutOut(BaseModel):
    """The About page: this Engine, the build running, and the credits."""

    name: str
    version: str
    commit: str | None
    built: datetime | None
    source: str
    license: str
    credits: list[CreditOut]


class StatusOut(BaseModel):
    """What this Engine is, and where its source is (AGPL-3.0, Licensing)."""

    name: str
    version: str
    source: str
    license: str
    api: str


def _qso_out(version: QsoVersion) -> QsoOut:
    return QsoOut(
        id=version.qso_id,
        version=version.version,
        action=version.action.value,
        deleted=version.deleted,
        fields=[
            AdifFieldModel(name=f.name, value=f.value, type=f.type_indicator)
            for f in version.record.fields
        ],
        call=version.call,
        qso_start=version.qso_start,
        band=version.band,
        mode=version.mode,
        changed_at=version.changed_at,
        operator=version.operator,
        station=version.station,
        note=version.note,
        import_id=version.import_id,
        import_file=version.import_file,
    )


_DONE: Final = {
    "create": "Logged",
    "edit": "Saved version {version} of",
    "delete": "Marked deleted:",
    "restore": "Restored",
}


def _written(version: QsoVersion, *, created: bool = False) -> QsoWritten:
    what = _DONE[version.action.value].format(version=version.version)
    message = f"{what} {version.call or 'QSO'}, by {version.operator} at {version.station}."
    if version.action.value == "create" and not created:
        message = f"Already logged: {version.call or 'QSO'}. Nothing was added."
    return QsoWritten(qso=_qso_out(version), created=created, message=message)


def _record(fields: list[AdifFieldModel]) -> Record:
    try:
        return Record(tuple(AdifField(f.name, f.value, f.type) for f in fields))
    except AdifModelError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error


class AdifImportIn(_Strict):
    """An ADIF file to take into the log, in base64, and the operation to log it in.

    With ``operation``, each QSO gets the operation's fields as if it had
    been typed there (see :class:`OperationRef`), and QSOs made outside the
    operation's hours are left out.
    """

    file_name: Annotated[str, StringConstraints(min_length=1, max_length=255)]
    data_base64: Annotated[str, StringConstraints(min_length=1, max_length=MAX_IMPORT_BASE64)]
    operation: OperationRef | None = None
    note: Annotated[str, StringConstraints(max_length=MAX_NOTE)] | None = None


class AdifImportOut(BaseModel):
    """What happened to each QSO in an imported file.

    Every record is counted once: ``added``, ``already_logged``,
    ``already_deleted``, ``repeated`` (the same contact earlier in the same
    file), ``outside_hours``, ``outside_limits`` (on a band or mode the
    operation does not take) or ``no_time``. ``already_imported`` names the
    earlier import when this exact file was taken in before, and then
    nothing is added.
    """

    file_name: str
    records: int
    import_id: int | None
    added: int
    already_logged: int
    already_deleted: int
    repeated: int
    outside_hours: int
    outside_limits: int = 0
    no_time: int
    already_imported: int | None
    warnings: list[str]


class ExportQuery(_Strict):
    """Which QSOs an exported file holds: an ``operation``'s, your own (``mine``), or all."""

    model_config = ConfigDict(extra="forbid", strict=False, frozen=True)

    operation: uuid.UUID | None = None
    mine: bool = False


class PdfExportQuery(ExportQuery):
    """Which QSOs, and which report of them: the ``stats``, or the ``log`` itself."""

    report: Literal["stats", "log"] = "stats"


_HeaderText = Annotated[str, StringConstraints(max_length=75, pattern=_PLAIN)]


class CabrilloIn(_Strict):
    """What the entrant says about a contest entry: the header lines the log can't fill in.

    ``gota`` writes the GOTA station's file instead of the operation's own.
    ``fill_reports`` puts 59 or 599 where a QSO has no sent signal report.
    """

    gota: bool = False
    location: Annotated[str, StringConstraints(max_length=8, pattern=r"^[A-Za-z]*$")] | None = None
    categories: Annotated[
        dict[
            Annotated[str, StringConstraints(pattern=r"^[a-z]{1,32}$")],
            Annotated[str, StringConstraints(max_length=32, pattern=r"^[A-Z0-9.-]*$")],
        ],
        Field(max_length=9),
    ] = Field(default_factory=dict)
    claimed_score: Annotated[int, Field(ge=0, le=10**12)] | None = None
    club: _HeaderText = ""
    name: _HeaderText = ""
    email: Annotated[str, StringConstraints(max_length=75, pattern=r"^([^\s@]+@[^\s@]+)?$")] = ""
    address: Annotated[
        list[Annotated[str, StringConstraints(max_length=45, pattern=_PLAIN)]], Field(max_length=6)
    ] = Field(default_factory=list)
    comments: Annotated[str, StringConstraints(max_length=5000)] = ""
    fill_reports: bool = False


class CabrilloFormOut(BaseModel):
    """What to ask before writing an operation's Cabrillo file.

    ``location`` is known when the sent exchange has it; ``claimed_score``
    when LabLog works out the contest's whole score.
    """

    operation: uuid.UUID
    contest: str
    station_call: str
    gota_call: str | None
    location: str | None
    claimed_score: int | None
    categories: list[CabrilloCategory]
    sends_report: bool
    submit: str | None
    notes: list[str]


class CabrilloProblemOut(BaseModel):
    """A QSO to look at before sending the file in; ``left_out`` when the sponsor will skip it.

    ``fields`` are the ADIF fields it lacks.
    """

    qso_id: uuid.UUID
    call: str
    qso_start: datetime | None
    message: str
    left_out: bool
    fields: list[str]


class CabrilloOut(BaseModel):
    """A Cabrillo file, and what to know before sending it in."""

    file_name: str
    text: str
    qsos: int
    left_out: int
    problems: list[CabrilloProblemOut]
    notes: list[str]


class AgentQsoIn(_Strict):
    """A QSO a program on the station's computer logged, sent by its Station Agent.

    ``adif`` is the program's own ADIF for the one QSO, exactly as it sent
    it (WSJT-X's "Logged ADIF" message, say); ``id`` is the one the Agent
    gave it in its journal, so a re-send never logs it twice (Principle XV).
    """

    id: Annotated[uuid.UUID, Field(strict=False)]
    adif: Annotated[str, StringConstraints(min_length=1, max_length=MAX_VALUE)]
    program: Annotated[str, StringConstraints(min_length=1, max_length=MAX_NAME)]


class AgentQsoOut(BaseModel):
    """What became of a QSO an Agent sent."""

    qso_id: uuid.UUID
    created: bool
    operator: str
    message: str


class AgentStationOut(BaseModel):
    """Who a program at the Agent's station logs as, for setting the program up.

    ``operator`` is who is signed in there now, if anyone. ``station_call`` is
    the call QSOs logged there are made as: the operation's (or its GOTA
    call) when the operator chose one, else the operator's own. ``grid`` is
    where the station is: FieldLab's GPS fix (``gps``, measured) when a
    recent one has been heard, else the operator's saved location
    (``saved``: LoTW's station location, or the callbook's grid for their
    call). Nothing is looked up to answer (Principle V).
    """

    station: str
    operator: str | None
    station_call: str | None
    operation: str | None
    grid: str | None
    grid_source: Literal["gps", "saved"] | None


class LotwCertificateIn(_Strict):
    """A LoTW callsign certificate: TrustedQSL's ``.p12`` file, in base64, and its password."""

    p12_base64: Annotated[str, StringConstraints(min_length=1, max_length=MAX_P12_BASE64)]
    password: Annotated[str, StringConstraints(max_length=128)]


class LotwLoginIn(_Strict):
    """The operator's LoTW website username and password, for fetching confirmations."""

    username: Annotated[str, StringConstraints(min_length=1, max_length=64, strip_whitespace=True)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class LotwLocationModel(_Strict):
    """Where the station is, as LoTW records it with each upload.

    The call and DXCC entity come from the certificate. US stations name a
    state and may name a county; Canadian stations name a province.
    """

    grid: Annotated[str, StringConstraints(min_length=4, max_length=6, strip_whitespace=True)]
    ituz: Annotated[int, Field(ge=1, le=90)]
    cqz: Annotated[int, Field(ge=1, le=40)]
    us_state: Annotated[str, StringConstraints(max_length=2)] | None = None
    us_county: Annotated[str, StringConstraints(max_length=40)] | None = None
    ca_province: Annotated[str, StringConstraints(max_length=2)] | None = None


class LotwCertificateOut(BaseModel):
    """What the saved certificate says. Its key and password are never returned."""

    call: str
    dxcc: int
    entity: str
    qso_first: date
    qso_last: date | None
    expires: datetime


class LotwBatchQsoOut(BaseModel):
    """A QSO in a LoTW batch, as it was when the batch was prepared."""

    id: uuid.UUID
    version: int
    call: str | None
    qso_start: datetime | None
    band: str | None
    mode: str | None
    sent: bool


class LotwBatchOut(BaseModel):
    """A batch of QSOs for LoTW.

    ``state`` is ``ready`` (waiting for the operator's review), ``sent`` or
    ``cancelled``. LoTW numbers neither uploads nor QSOs, so ``id`` is
    LabLog's own batch number. ``qsos`` is listed only for one batch.
    """

    id: int
    station_call: str
    state: str
    prepared_at: datetime
    finished_at: datetime | None
    answer: str | None
    count: int
    sent: int
    qsos: list[LotwBatchQsoOut] | None = None


class LotwSetupOut(BaseModel):
    """The operator's LoTW set-up, how many of their QSOs wait, and any batch to review.

    ``problem`` says what stops sending, if anything is set up wrongly.
    """

    certificate: LotwCertificateOut | None
    username: str | None
    location: LotwLocationModel | None
    waiting: int
    qsl_since: str | None
    problem: str | None
    message: str
    batch: LotwBatchOut | None


class LotwSkippedOut(BaseModel):
    """A waiting QSO that was not sent, and why."""

    id: uuid.UUID
    call: str | None
    reason: str


class LotwPrepareOut(BaseModel):
    """What preparing a batch did; nothing is sent until the batch is.

    ``status`` is ``done``, ``nothing``, ``not_set_up`` or
    ``certificate_problem``.
    """

    status: str
    batch: LotwBatchOut | None
    skipped: list[LotwSkippedOut]
    remaining: int
    message: str


class LotwUploadOut(BaseModel):
    """What sending a batch did.

    ``status`` is ``done``, ``nothing``, ``not_set_up``, ``unreachable``,
    ``rejected`` or ``certificate_problem``.
    """

    status: str
    sent: int
    skipped: list[LotwSkippedOut]
    remaining: int
    message: str


class LotwDownloadOut(BaseModel):
    """What fetching confirmations did.

    ``status`` is ``done``, ``not_set_up``, ``unreachable`` or ``login_failed``.
    """

    status: str
    confirmed: int
    already: int
    unmatched: int
    message: str


class LotwPlaceOut(BaseModel):
    """A state or province a station location can name, with its (ITU, CQ) zones."""

    code: str
    name: str
    zones: list[tuple[int, int]]
    counties: list[str]


class LotwPlacesOut(BaseModel):
    """The places LoTW lists, for the station-location form."""

    us_states: list[LotwPlaceOut]
    ca_provinces: list[LotwPlaceOut]
    source: str


# -- Dependencies -------------------------------------------------------------


def _connection(request: Request) -> Iterator[psycopg.Connection[TupleRow]]:
    database: str = request.app.state.database
    with connect(database) as conn:
        yield conn


Conn = Annotated[psycopg.Connection["TupleRow"], Depends(_connection)]


def _actor(conn: Conn, authorization: Annotated[str | None, Header()] = None) -> Actor:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "sign in first (Principle XXI)",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return IdentityStore(conn).authenticate(token.strip())


Signed = Annotated[Actor, Depends(_actor)]


def _sync(request: Request) -> LogbookSync:
    sync: LogbookSync = request.app.state.logbook
    return sync


Sync = Annotated[LogbookSync, Depends(_sync)]


def _watch(request: Request) -> LogWatch:
    watch: LogWatch = request.app.state.log_watch
    return watch


Watch = Annotated[LogWatch, Depends(_watch)]

# Which mark (LiveOut.log) a list of QSOs was read at.
LOG_MARK_HEADER: Final = "LabLog-Log-Mark"


def _require(conn: psycopg.Connection[TupleRow], who: Actor, permission: Permission) -> None:
    IdentityStore(conn).require(who, permission)


def _session_out(conn: psycopg.Connection[TupleRow], who: Actor) -> SessionOut:
    identity = IdentityStore(conn)
    return SessionOut(
        token=None,
        operator=who.operator,
        station=who.station,
        permissions=[p.value for p in Permission if identity.may(who, p)],
        expires_at=None,
    )


class QsoQuery(_Strict):
    """Which QSOs to list. ``mine`` keeps only those the signed-in operator made."""

    model_config = ConfigDict(extra="forbid", strict=False, frozen=True)

    call: Annotated[str, StringConstraints(max_length=20)] | None = None
    limit: Annotated[int, Field(ge=1, le=MAX_LIST)] = 50
    include_deleted: bool = False
    newest_first: bool = True
    sort: SortKey = "entered"
    operation: uuid.UUID | None = None
    mine: bool = False


# -- Operations ---------------------------------------------------------------

api = APIRouter(prefix="/api/v1")


@api.get("/status")
def get_status() -> StatusOut:
    """Name, version, and source location. No sign-in needed."""
    return StatusOut(
        name="LabLog Engine",
        version=__version__,
        source=SOURCE,
        license="AGPL-3.0-only",
        api="v1",
    )


@api.get("/about")
def get_about() -> AboutOut:
    """The About page: version, build, license, source, credits. No sign-in needed."""
    running = build()
    return AboutOut(
        name="LabLog",
        version=__version__,
        commit=running.commit if running else None,
        built=running.made if running else None,
        source=SOURCE,
        license="AGPL-3.0-only",
        credits=[
            CreditOut(used_for=c.used_for, source=c.source, license=c.license) for c in CREDITS
        ],
    )


def _station_here(request: Request) -> str | None:
    """The station whose Agent, holding an approved key, speaks from the asking address."""
    hosts: AgentHosts = request.app.state.agent_hosts
    if request.client is None:
        return None
    return hosts.station(request.client.host, time.monotonic())


@api.get("/station-here")
def station_here(request: Request) -> StationHereOut:
    """The station whose Station Agent runs on the computer asking, for the sign-in page.

    No sign-in needed: it is part of signing in (Principle XXI). A browser
    on FL-1 learns ``fl-1``, and signing in there is at ``fl-1``.
    """
    return StationHereOut(station=_station_here(request))


@api.get("/secure-address")
def secure_address(request: Request) -> SecureAddressOut:
    """Where LabLog answers at ``https://``.

    ``url`` is an address every computer trusts already. Without one, it is
    this same address and port, once the computer trusts the certificate
    ``name``. No sign-in needed, like the certificate itself: a computer
    reaches the Engine this way before anyone signs in there (Principle XXI).
    """
    url: str | None = request.app.state.secure_url
    secure: SecureAddress | None = request.app.state.secure
    return SecureAddressOut(
        available=url is not None or secure is not None,
        url=url,
        name=secure.name if secure else None,
        fingerprint=secure.fingerprint if secure else None,
    )


@api.get("/secure-address/certificate", response_class=Response)
def secure_address_certificate(request: Request) -> Response:
    """The certificate a computer trusts to open LabLog at ``https://``. It holds no secret."""
    secure: SecureAddress | None = request.app.state.secure
    if secure is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This Engine has no https:// address.")
    return Response(
        secure.authority,
        media_type="application/x-x509-ca-cert",
        headers={"Content-Disposition": 'attachment; filename="LabLog.crt"'},
    )


@api.post("/sessions", status_code=status.HTTP_201_CREATED)
def sign_in(body: SignIn, conn: Conn, request: Request) -> SessionOut:
    """Sign in at a station. Send the token as ``Authorization: Bearer`` from then on.

    On a computer whose Station Agent is linked, the station is the Agent's,
    whatever was sent: the operator is sitting at that radio.
    """
    station = _station_here(request) or body.station
    session = IdentityStore(conn).sign_in(body.callsign, body.secret, station)
    out = _session_out(conn, session.actor)
    return out.model_copy(update={"token": session.token, "expires_at": session.expires_at})


@api.get("/sessions/current")
def whoami(who: Signed, conn: Conn) -> SessionOut:
    """Who is signed in with this token, and what they may do."""
    return _session_out(conn, who)


@api.delete("/sessions/current", status_code=status.HTTP_204_NO_CONTENT)
def sign_out(
    who: Signed, conn: Conn, board: Board, authorization: Annotated[str, Header()]
) -> None:
    """End this session, and take it off the On air list."""
    IdentityStore(conn).sign_out(authorization.partition(" ")[2].strip())
    board.leave(who.session_id)


# Boxes and tables the page no longer has: the FT8 box and FT8 waterfall,
# removed with LabLog's own FT8 decoder. A layout saved while they existed
# keeps everything else.
_RETIRED_MODULES: Final = frozenset({"ft8", "waterfall"})
_RETIRED_TABLES: Final = frozenset({"ft8"})


def _without_retired(saved: dict[str, object], *, overlays: bool = True) -> dict[str, object]:
    """``saved`` without retired boxes and tables, in its own arrangement and each overlay's."""
    kept = dict(saved)
    modules = kept.get("modules")
    if isinstance(modules, list):
        kept["modules"] = [
            m for m in modules if not (isinstance(m, dict) and m.get("id") in _RETIRED_MODULES)
        ]
    tables = kept.get("tables")
    if isinstance(tables, dict):
        kept["tables"] = {k: v for k, v in tables.items() if k not in _RETIRED_TABLES}
    by_overlay = kept.get("by_overlay")
    if overlays and isinstance(by_overlay, dict):
        kept["by_overlay"] = {
            k: _without_retired(v, overlays=False) if isinstance(v, dict) else v
            for k, v in by_overlay.items()
        }
    return kept


@api.get("/layout")
def get_layout(who: Signed, conn: Conn) -> LayoutOut:
    """The signed-in operator's workspace layout; it follows them to any workstation."""
    saved = WorkspaceStore(conn).layout(who)
    if saved is None:
        return LayoutOut(layout=None)
    try:
        return LayoutOut(layout=Layout.model_validate(_without_retired(saved), strict=False))
    except ValidationError:
        return LayoutOut(layout=None)  # saved by an older page: start from the default


@api.put("/layout")
def put_layout(body: Layout, who: Signed, conn: Conn) -> LayoutOut:
    """Save the signed-in operator's workspace layout."""
    WorkspaceStore(conn).save_layout(who, body.model_dump(mode="json"))
    return LayoutOut(layout=body)


@api.get("/qsos")
def list_qsos(
    who: Signed,
    conn: Conn,
    query: Annotated[QsoQuery, Query()],
    response: Response,
    watch: Watch,
) -> list[QsoOut]:
    """Current QSOs, newest first by default.

    ``sort`` orders the whole log by a column (``call``, ``band``,
    ``qso_start``, ...) or any ADIF field (``field:FREQ``); ``newest_first``
    then means descending. The ``LabLog-Log-Mark`` header says where the log
    stood: once ``log`` on ``GET /events`` differs, there is something new.
    """
    _require(conn, who, Permission.VIEW)
    response.headers[LOG_MARK_HEADER] = watch.mark()  # before the log is read
    found = LogStore(conn).find(
        QsoFilter(
            call=query.call or None,
            operation=query.operation,
            operator=who.operator if query.mine else None,
            include_deleted=query.include_deleted,
        ),
        limit=query.limit,
        newest_first=query.newest_first,
        sort=query.sort,
    )
    return [_qso_out(v) for v in found]


@api.get("/log-copy")
def get_log_copy(
    who: Signed,
    conn: Conn,
    watch: Watch,
    operation: uuid.UUID | None = None,
    changed_since: AwareDatetime | None = None,
) -> LogCopyOut:
    """The part of the log a client keeps, to show and check dupes from with no Engine.

    With ``operation``, every QSO in it, by every operator. With none, the
    latest 100 in the whole log, and every older one that is not in a QRZ.com
    logbook or LoTW yet; if that is over 5,000, only the older ones made in
    the last 30 days. With ``changed_since``, only those changed after it,
    deleted ones included; with no operation, the client then leaves out the
    ones no longer among the latest 100 that are ``settled`` or were made
    before ``made_since``. The Engine's log
    stays the authority (Principle II): the copy only stands in for it.
    """
    _require(conn, who, Permission.VIEW)
    mark = watch.mark()  # before the log is read
    store = LogStore(conn)
    if operation is None:
        copy = store.copy_everyday(COPY_NEWEST, changed_since, many=COPY_MANY, recent=COPY_RECENT)
    else:
        copy = store.copy_operation(operation, changed_since)
    return LogCopyOut(
        operation=operation,
        full=changed_since is None,
        as_of=copy.as_of,
        made_since=copy.made_since,
        count=copy.count,
        mark=mark,
        qsos=[
            CopiedQsoOut(entry=q.entry, settled=q.settled, **_qso_out(q.version).model_dump())
            for q in copy.qsos
        ],
    )


@api.post("/log-copy/not-held")
def list_not_held(body: HeldQsos, who: Signed, conn: Conn) -> NotHeldOut:
    """Which of a client's copied QSOs this log does not hold. Changes nothing.

    A client lets go of a copied QSO only once this says the database holds
    that exact version, current or in the QSO's history.
    """
    _require(conn, who, Permission.VIEW)
    missing = LogStore(conn).not_held(
        [HeldVersion(h.id, h.version, h.changed_at) for h in body.held]
    )
    return NotHeldOut(missing=sorted(missing))


@api.get("/sections")
def list_sections(
    who: Signed,
    conn: Conn,
    operation: Annotated[uuid.UUID | None, Query()] = None,
) -> SectionsOut:
    """The ARRL and RAC sections, each with how many current QSOs are in it.

    This is what the Field Day section map colours in. Deleted QSOs do not
    count; with ``operation``, only the QSOs logged in that operation do.
    """
    _require(conn, who, Permission.VIEW)
    tally = tally_sections(LogStore(conn).field_counts("ARRL_SECT", operation))
    return SectionsOut(
        sections=[
            SectionOut(
                code=s.code,
                name=s.name,
                division=s.division,
                country=s.country,
                qsos=tally.worked.get(s.code, 0),
            )
            for s in SECTIONS
        ],
        worked=len(tally.worked),
        unrecognized=[ValueCount(value=v, qsos=n) for v, n in sorted(tally.unrecognized.items())],
        without_section=tally.without_section,
        source=SECTIONS_SOURCE,
    )


@api.get("/zones")
def list_zones(
    who: Signed,
    conn: Conn,
    kind: Annotated[ZoneKind, Query()],
    operation: Annotated[uuid.UUID | None, Query()] = None,
) -> ZonesOut:
    """The CQ or ITU zones, each with how many current QSOs are in it.

    This is what the zone maps colour in. Deleted QSOs do not count; with
    ``operation``, only the QSOs logged in that operation do.
    """
    _require(conn, who, Permission.VIEW)
    names = (ZONE_FIELDS[kind], FROM_CALL_FIELD)
    tally = tally_zones(kind, LogStore(conn).fields_counts(names, operation))
    return ZonesOut(
        kind=kind,
        field=ZONE_FIELDS[kind],
        zones=[
            ZoneOut(zone=z, qsos=tally.worked.get(z, 0), worked_out=tally.worked_out.get(z, 0))
            for z in range(1, ZONES[kind] + 1)
        ],
        worked=len(tally.worked),
        unrecognized=[ValueCount(value=v, qsos=n) for v, n in sorted(tally.unrecognized.items())],
        without_zone=tally.without_zone,
    )


@api.get("/grids")
def list_grids(
    who: Signed,
    conn: Conn,
    operation: Annotated[uuid.UUID | None, Query()] = None,
) -> GridsOut:
    """The grid squares with current QSOs, each with how many.

    This is what the Map box's Grids tab fills in. Deleted QSOs do not count;
    with ``operation``, only the QSOs logged in that operation do.
    """
    _require(conn, who, Permission.VIEW)
    tally = tally_grids(LogStore(conn).fields_counts(("GRIDSQUARE", "VUCC_GRIDS"), operation))
    return GridsOut(
        grids=[GridOut(grid=g, qsos=n) for g, n in sorted(tally.worked.items())],
        worked=len(tally.worked),
        unrecognized=[ValueCount(value=v, qsos=n) for v, n in sorted(tally.unrecognized.items())],
        without_grid=tally.without,
    )


@api.get("/worked-parks")
def list_worked_parks(
    who: Signed,
    conn: Conn,
    operation: Annotated[uuid.UUID | None, Query()] = None,
) -> WorkedParksOut:
    """The POTA parks with current QSOs: hunted and activated, each with how many.

    This is what the Map box's Parks tab draws. Places come from the local
    park list (Principle V). Deleted QSOs do not count; with ``operation``,
    only the QSOs logged in that operation do.
    """
    _require(conn, who, Permission.VIEW)
    log = LogStore(conn)
    parks = ParkStore(conn)
    hunted = tally_parks(log.fields_counts(("POTA_REF", "SIG", "SIG_INFO"), operation))
    activated = tally_parks(log.fields_counts(("MY_POTA_REF", "MY_SIG", "MY_SIG_INFO"), operation))

    def out(worked: Mapping[str, int]) -> list[WorkedParkOut]:
        rows = []
        for reference, qsos in sorted(worked.items()):
            park = parks.find(reference)
            rows.append(
                WorkedParkOut(
                    reference=reference,
                    name=None if park is None else park.name,
                    latitude=None if park is None else park.latitude,
                    longitude=None if park is None else park.longitude,
                    qsos=qsos,
                )
            )
        return rows

    unrecognized = dict(hunted.unrecognized)
    for value, n in activated.unrecognized.items():
        unrecognized[value] = unrecognized.get(value, 0) + n
    return WorkedParksOut(
        hunted=out(hunted.worked),
        activated=out(activated.worked),
        unrecognized=[ValueCount(value=v, qsos=n) for v, n in sorted(unrecognized.items())],
        park_list=parks.state().parks,
    )


def _saved_grid(conn: Conn, who: Actor) -> str | None:
    """The operator's saved grid: LoTW's station location, else the callbook's."""
    account = LotwAccountStore(conn).get(who)
    grid = (account.location or {}).get("grid") if account is not None else None
    if not isinstance(grid, str):
        cached = CallbookStore(conn).cached(CALLBOOK_SOURCE, who.operator)
        grid = cached.entry.get("grid") if cached is not None and cached.found else None
    return grid if isinstance(grid, str) and grid_place(grid) is not None else None


def _station_home(conn: Conn, who: Actor) -> MapPlace | None:
    """Where the operator's station is, when a QSO does not say."""
    return grid_place(_saved_grid(conn, who))


def _gps_fix(request: Request) -> GpsFix | None:
    bus: FieldLabBus | None = request.app.state.fieldlab
    return None if bus is None else bus.fix()


@api.get("/paths")
def list_paths(
    who: Signed,
    conn: Conn,
    gps: Annotated[GpsFix | None, Depends(_gps_fix)],
    limit: Annotated[int, Query(ge=1, le=MAX_PATHS)] = 50,
    operation: Annotated[uuid.UUID | None, Query()] = None,
) -> PathsOut:
    """The latest ``limit`` QSOs by QSO time, each from the station to the other station.

    This is what the world map draws. Places come from the QSOs' own fields;
    nothing is looked up (Principle V). Deleted QSOs are left out; with
    ``operation``, only the QSOs logged in that operation count.
    """
    _require(conn, who, Permission.VIEW)
    latest = LogStore(conn).find(
        QsoFilter(operation=operation), limit=limit, newest_first=True, sort="qso_start"
    )
    fallback = _station_home(conn, who)
    paths: list[PathOut] = []
    home: MapPlace | None = None
    home_source: Literal["gps", "qso", "saved"] = "qso"
    without_place = without_home = 0
    for v in latest:
        other = record_place(v.record)
        station = record_place(v.record, mine=True) or fallback
        if other is None:
            without_place += 1
            continue
        if station is None:
            without_home += 1
            continue
        home = home or station
        paths.append(
            PathOut(
                id=v.qso_id,
                call=v.call,
                qso_start=v.qso_start,
                band=v.band,
                mode=v.mode,
                station=PlaceOut(lat=station.lat, lon=station.lon),
                other=PlaceOut(lat=other.lat, lon=other.lon),
                km=round(distance_km(station, other)),
            )
        )
    if gps is not None:
        home, home_source = MapPlace(lat=gps.lat, lon=gps.lon), "gps"
    elif home is None:
        home, home_source = fallback, "saved"
    return PathsOut(
        home=None if home is None else HomeOut(lat=home.lat, lon=home.lon, source=home_source),
        paths=paths,
        without_place=without_place,
        without_home=without_home,
    )


def _operation_out(conn: Conn, op: Operation) -> OperationOut:
    found = _find(conn, op.overlay, include_retired=True)
    return OperationOut(
        id=op.id,
        overlay=op.overlay,
        overlay_name=found.name if found is not None else op.overlay,
        name=op.name,
        station_call=op.station_call,
        gota_call=op.gota_call,
        sent=dict(op.sent),
        ended=op.ended,
        starts_at=op.starts_at,
        ends_at=op.ends_at,
        archived_at=op.archived_at,
        created_at=op.created_at,
        changed_at=op.changed_at,
        practice=op.practice,
        bands=None if op.bands is None else list(op.bands),
        modes=None if op.modes is None else list(op.modes),
    )


def _station(
    conn: Conn,
    who: Actor,
    ref: OperationRef,
    made: datetime | None = None,
    *,
    hours: bool = True,
) -> tuple[Overlay, Station, Operation]:
    """The overlay and station a QSO logged in operation ``ref`` is made under.

    With ``hours``, a QSO ``made`` outside the operation's hours is refused,
    and once the end time has passed the operation takes only QSOs made
    during its hours: one typed in a browser that could not reach the Engine
    until later is still logged (Principle XV).
    """
    op = OperationStore(conn).get(ref.id)
    if op.ended:
        raise HTTPException(status.HTTP_409_CONFLICT, f"the operation {op.name} has ended")
    if hours and made is not None and not op.open_at(made):
        raise HTTPException(status.HTTP_409_CONFLICT, _outside(op, made))
    if hours and made is None and op.over(datetime.now(UTC)):
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"the operation {op.name} ended at {_utc(op.ends_at)}"
        )
    found = _find(conn, op.overlay)
    if found is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"the operation {op.name} uses an overlay that was retired"
        )
    if ref.gota and op.gota_call is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"the operation {op.name} has no GOTA call"
        )
    call = op.gota_call if ref.gota and op.gota_call else op.station_call
    station = Station(station_call=call, operator=who.operator, sent=op.sent, operation=str(op.id))
    return found, station, op


def _where(conn: Conn, call: str, state: str | None) -> CallPlace | None:
    """Where ``call`` is, by the Country Files and the license lists kept here."""
    if place_of(call) is None:
        return None  # not a call, or in no country
    held = LicenseStore(conn).find(home_call(call))
    return place_of(call, state=state, license_state=None if held is None else held.state)


def _with_place(conn: Conn, record: Record, received: Collection[str] = ()) -> Record:
    """``record`` with the country and zones worked out from its call, marked as such.

    ``received`` are the fields the contest's exchange receives: they hold
    what was heard, or nothing (Principle XX).
    """
    fields = _fields_of(record)
    place = _where(conn, fields.get("CALL", ""), fields.get("STATE"))
    return add_place(record, place, received=received)


def _received(found: Overlay) -> frozenset[str]:
    """The ADIF fields that hold what ``found``'s exchange receives."""
    parts = found.exchange.received if found.exchange is not None else ()
    kinds = (part.either or (part,) for part in parts)
    return frozenset(kind.field for each in kinds for kind in each if kind.field is not None)


def _off_limits(op: Operation, found: Overlay, fields: Mapping[str, str]) -> str | None:
    """Why a QSO with ``fields`` is not on ``op``'s bands and modes, or ``None`` if it is."""
    why = outside_limits(fields, op.bands, op.modes, found)
    if why is None:
        return None
    call = fields.get("CALL", "").strip().upper() or "a QSO"
    return f"{op.name} doesn't take the QSO with {call}: {why}"


def _fields_of(record: Record) -> dict[str, str]:
    """A record's fields by name, the first of each name winning."""
    return {f.name.upper(): f.value for f in reversed(record.fields)}


def _require_limits(op: Operation, found: Overlay, record: Record) -> None:
    """Refuse a QSO in ``op`` that is not on its bands and modes."""
    why = _off_limits(op, found, _fields_of(record))
    if why is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, why)


def _outside(op: Operation, made: datetime) -> str:
    return (
        f"a QSO at {_utc(made)} is outside {op.name}'s hours"
        f" ({_utc(op.starts_at)} to {_utc(op.ends_at)}), so it can't be logged in it"
    )


def _utc(when: datetime | None) -> str:
    return when.astimezone(UTC).strftime("%Y-%m-%d %H%M UTC") if when else "an open time"


def _made(fields: Mapping[str, str]) -> datetime | None:
    """When a QSO was made, from its ``QSO_DATE`` and ``TIME_ON``, if both are valid."""
    day = fields.get("QSO_DATE", "").strip()
    time = fields.get("TIME_ON", "").strip().replace(":", "")[:4]
    try:
        return datetime.strptime(f"{day}{time}", "%Y%m%d%H%M").replace(tzinfo=UTC)
    except ValueError:
        return None


def _setup(conn: Conn, body: OperationIn) -> OperationSetup:
    found = _overlay(conn, body.overlay)
    problems = sent_problems(found, body.sent)
    unknown = set(body.sent) - {p.key for p in (found.exchange.sent if found.exchange else ())}
    if problems or unknown:
        detail = " ".join(p.message for p in problems)
        if unknown:
            detail = f"{detail} {found.name} does not send {', '.join(sorted(unknown))}.".strip()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    if body.gota_call is not None and not found.gota:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"{found.name} has no GOTA station"
        )
    if body.gota_call is not None and body.gota_call.upper() == body.station_call.upper():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "the GOTA call must differ from the station call (ARRL Field Day Rule 4.1.1.1)",
        )
    sent = {k: v.strip().upper() for k, v in body.sent.items()}
    bands = _picked("band", body.bands, offered_bands(found), found.name, str.lower)
    modes = _picked("mode", body.modes, offered_modes(found), found.name, str.upper)
    return OperationSetup(
        overlay=found.id,
        name=body.name,
        station_call=body.station_call,
        gota_call=body.gota_call,
        sent=sent,
        ended=body.ended,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
        practice=body.practice,
        bands=bands,
        modes=modes,
    )


def _picked(
    kind: str,
    picked: list[str] | None,
    offered: tuple[str, ...],
    overlay_name: str,
    case: Callable[[str], str],
) -> tuple[str, ...] | None:
    """The bands or modes an operation takes, in the order offered, refusing any not offered."""
    if picked is None:
        return None
    chosen = {case(p.strip()) for p in picked}
    refused = sorted(chosen - set(offered))
    if refused:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{overlay_name} does not take the {kind}{'s' if len(refused) > 1 else ''}"
            f" {', '.join(refused)}",
        )
    return tuple(o for o in offered if o in chosen)


def _may_set_up(conn: Conn, who: Actor, body: OperationIn) -> None:
    if IdentityStore(conn).may(who, Permission.ADMIN):
        return
    _require(conn, who, Permission.LOG)
    if body.station_call.upper() != who.operator or body.gota_call is not None:
        raise NotAuthorizedError(
            f"only an administrator sets up an operation under a call other than {who.operator}"
        )


@api.get("/operations")
def list_operations(
    who: Signed,
    conn: Conn,
    include_ended: Annotated[bool, Query()] = False,  # noqa: FBT002
) -> list[OperationOut]:
    """The operations operators can log in, newest first; ended ones on request."""
    _require(conn, who, Permission.VIEW)
    now = datetime.now(UTC)
    return [
        _operation_out(conn, op)
        for op in OperationStore(conn).list(include_ended=include_ended)
        if include_ended or not op.over(now)
    ]


@api.get("/operations/{operation_id}")
def get_operation(operation_id: uuid.UUID, who: Signed, conn: Conn) -> OperationOut:
    """One operation."""
    _require(conn, who, Permission.VIEW)
    return _operation_out(conn, OperationStore(conn).get(operation_id))


@api.get("/operations/{operation_id}/summary")
def summarize_operation(operation_id: uuid.UUID, who: Signed, conn: Conn) -> OperationSummaryOut:
    """How many QSOs an operation has logged, by band and mode group and by operator."""
    _require(conn, who, Permission.VIEW)
    op = OperationStore(conn).get(operation_id)
    found = _find(conn, op.overlay, include_retired=True)
    by_band_mode: Counter[tuple[str, str]] = Counter()
    by_operator: Counter[str] = Counter()
    qsos = outside = not_counted = 0
    for v in LogStore(conn).operation_qsos(op.id):
        qsos += 1
        fields = {f.name.upper(): f.value for f in reversed(v.record.fields)}
        by_operator[fields.get("OPERATOR", "").strip().upper() or v.operator] += 1
        if v.qso_start is not None and not op.open_at(v.qso_start):
            outside += 1
            continue
        if found is not None and _off_limits(op, found, fields) is not None:
            not_counted += 1
            continue
        band, group = (v.band or "").lower() or None, None
        if found is not None and found.bands is not None and found.modes is not None:
            band = found.bands.key(v.band, fields.get("PROP_MODE"))
            group = found.modes.group(fields.get("MODE"), fields.get("SUBMODE"))
            if band is None or group is None:
                not_counted += 1
                continue
        by_band_mode[(band or "", group or "")] += 1
    return OperationSummaryOut(
        operation=op.id,
        name=op.name,
        qsos=qsos,
        counted=qsos - outside - not_counted,
        outside=outside,
        not_counted=not_counted,
        by_band_mode=[
            TallyOut(band=b or None, mode_group=g or None, qsos=n)
            for (b, g), n in sorted(by_band_mode.items())
        ],
        by_operator=[TallyOut(operator=o, qsos=n) for o, n in by_operator.most_common()],
    )


class StatsQuery(_Strict):
    """Whose stats: the whole team's, or (``mine``) only the signed-in operator's."""

    model_config = ConfigDict(extra="forbid", strict=False, frozen=True)

    mine: bool = False


@api.get("/operations/{operation_id}/stats")
def operation_stats_out(
    operation_id: uuid.UUID,
    who: Signed,
    conn: Conn,
    query: Annotated[StatsQuery, Query()],
) -> OperationStatsOut:
    """The whole group's stats in an operation: rate, hours, bands, operators, score.

    Every operating position asks for the same numbers, so they all agree
    (Principle II). Which stats a box shows is set by the overlay. With
    ``mine``, only the signed-in operator's QSOs count; the team's still
    decide what is a dupe.
    """
    _require(conn, who, Permission.VIEW)
    op = OperationStore(conn).get(operation_id)
    found = _find(conn, op.overlay, include_retired=True)
    logged = [
        Logged(
            fields={f.name.upper(): f.value for f in reversed(v.record.fields)},
            qso_start=v.qso_start,
            operator=v.operator,
        )
        for v in LogStore(conn).operation_qsos(op.id)
    ]
    stats = operation_stats(
        found,
        logged,
        starts_at=op.starts_at,
        ends_at=op.ends_at,
        now=datetime.now(UTC),
        bands=op.bands,
        modes=op.modes,
        only=who.operator if query.mine else None,
    )
    return OperationStatsOut(
        operation=op.id,
        name=op.name,
        mine=query.mine,
        operator=who.operator,
        overlay_name=found.name if found is not None else op.overlay,
        show=list(found.shown_stats if found is not None else ("rate", "hourly", "operators")),
        now=stats.now,
        starts_at=op.starts_at,
        ends_at=op.ends_at,
        qsos=stats.qsos,
        counted=stats.counted,
        outside=stats.outside,
        not_counted=stats.not_counted,
        dupes=stats.dupes,
        last_hour=stats.last_hour,
        last_10=stats.last_10,
        rate=stats.last_10 * 6,
        hourly=[HourOut(start=h.start, qsos=h.qsos) for h in stats.hourly],
        best_hour=(
            HourOut(start=stats.best_hour.start, qsos=stats.best_hour.qsos)
            if stats.best_hour is not None
            else None
        ),
        by_band_mode=[
            BandModeOut(band=b.band, mode=b.mode, qsos=b.qsos, points=b.points)
            for b in stats.by_band_mode
        ],
        by_mode=dict(stats.by_mode),
        operators=[
            OperatorStatsOut(
                operator=o.operator, qsos=o.qsos, last_hour=o.last_hour, points=o.points
            )
            for o in stats.operators
        ],
        sections_worked=stats.sections_worked,
        sections_total=stats.sections_total,
        score=stats.score,
        points=dict(stats.points),
        activations=[
            ActivationOut(
                station_call=a.station_call,
                park=a.park,
                day=a.day,
                qsos=a.qsos,
                goal=a.goal,
                done=a.done,
                p2p=a.p2p,
            )
            for a in stats.activations
        ],
        p2p=stats.p2p,
        goal=found.program.goal if found is not None and found.program is not None else None,
    )


def _objectives_out(conn: Conn, who: Actor, op: Operation) -> ObjectivesOut:
    found = _find(conn, op.overlay, include_retired=True)
    logged = [
        Logged(
            fields={f.name.upper(): f.value for f in reversed(v.record.fields)},
            qso_start=v.qso_start,
            operator=v.operator,
        )
        for v in LogStore(conn).operation_qsos(op.id)
    ]
    stats = operation_stats(
        found,
        logged,
        starts_at=op.starts_at,
        ends_at=op.ends_at,
        now=datetime.now(UTC),
        bands=op.bands,
        modes=op.modes,
    )
    store = ObjectiveStore(conn)
    current = store.current(op.id)
    names = {o.key: o.name for o in found.objectives} if found is not None else {}
    points = stats.score or 0
    progress = (
        objective_score(
            found,
            points=points,
            by_band_mode=stats.by_band_mode,
            claimed={k for k, c in current.items() if c.claimed},
        )
        if found is not None
        else None
    )
    try:
        _may_change(conn, who, op)
        may = op.archived_at is None
    except NotAuthorizedError:
        may = False
    out: list[ObjectiveOut] = []
    for p in progress.objectives if progress is not None else ():
        o, last = p.objective, current.get(p.objective.key)
        out.append(
            ObjectiveOut(
                key=o.key,
                name=o.name,
                rule=o.rule,
                multiplier=o.multiplier,
                kind=o.kind,
                earned=p.earned,
                how=p.how,
                claimed=p.claimed,
                by=p.by,
                bands=o.bands,
                qsos=o.qsos,
                modes=o.modes,
                bands_done=list(p.bands),
                bands_short=dict(p.short),
                groups=list(p.groups),
                changed_by=last.operator if last is not None and o.kind == "claim" else None,
                changed_at=last.at if last is not None and o.kind == "claim" else None,
            )
        )
    return ObjectivesOut(
        operation=op.id,
        name=op.name,
        overlay_name=found.name if found is not None else op.overlay,
        rules_url=found.rules.url if found is not None and found.rules is not None else None,
        now=stats.now,
        points=points,
        om=progress.om if progress is not None else 0,
        score=progress.total if progress is not None else points,
        earned=progress.earned if progress is not None else 0,
        archived=op.archived_at is not None,
        may_change=may,
        objectives=out,
        history=[
            ClaimChangeOut(
                id=c.id,
                objective=c.objective,
                name=names.get(c.objective, c.objective),
                claimed=c.claimed,
                operator=c.operator,
                at=c.at,
            )
            for c in store.history(op.id)
        ],
    )


@api.get("/operations/{operation_id}/objectives")
def operation_objectives(operation_id: uuid.UUID, who: Signed, conn: Conn) -> ObjectivesOut:
    """An operation's objectives and its score: QSO points x (objective multipliers + 1).

    Objectives about bands and modes are worked out from the log; the rest
    are what the station claims, shared by the whole team (Principle II).
    """
    _require(conn, who, Permission.VIEW)
    return _objectives_out(conn, who, OperationStore(conn).get(operation_id))


@api.put("/operations/{operation_id}/objectives/{objective}")
def claim_objective(
    operation_id: uuid.UUID, objective: str, body: ClaimIn, who: Signed, conn: Conn
) -> ObjectivesOut:
    """Claim one of the operation's objectives, or take the claim back.

    Only an administrator, or the operator whose own call the operation is
    under, may (the database checks it too). An objective worked out from
    the log can't be claimed. Every change is kept, with who made it.
    """
    op = OperationStore(conn).get(operation_id)
    _may_change(conn, who, op)
    found = _find(conn, op.overlay, include_retired=True)
    wanted = found.objective(objective) if found is not None else None
    if wanted is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{op.name} has no objective {objective}")
    if wanted.kind != "claim":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{wanted.name} is worked out from the log, so it can't be ticked",
        )
    ObjectiveStore(conn).change(who, op.id, wanted.key, claimed=body.claimed)
    return _objectives_out(conn, who, op)


@api.get("/stats/personal")
def personal_stats_out(who: Signed, conn: Conn) -> PersonalStatsOut:
    """The signed-in operator's own stats: today, this week and year, bands, states, countries.

    Every QSO they made counts, in any operation or none; deleted and pretend
    QSOs do not.
    """
    _require(conn, who, Permission.VIEW)
    stats = personal_stats(LogStore(conn).operator_qsos(who.operator), now=datetime.now(UTC))
    return PersonalStatsOut(
        operator=who.operator,
        now=stats.now,
        today=stats.today,
        week=stats.week,
        year=stats.year,
        total=stats.total,
        last_qso=stats.last_qso,
        by_band_mode=[
            BandModeCountOut(band=b.band, mode=b.mode, qsos=b.qsos) for b in stats.by_band_mode
        ],
        states=list(stats.states),
        states_needed=list(stats.states_needed),
        states_total=stats.states_total,
        countries=[
            CountryOut(name=c.name, dxcc=c.dxcc, qsos=c.qsos, worked_out=c.worked_out)
            for c in stats.countries
        ],
        no_country=stats.no_country,
    )


ACTIVE: Final = timedelta(minutes=15)


def _on_air(request: Request) -> OnAir:
    board: OnAir = request.app.state.on_air
    return board


Board = Annotated[OnAir, Depends(_on_air)]


def _rigs(request: Request) -> RigBoard:
    rigs: RigBoard = request.app.state.rig
    return rigs


Rigs = Annotated[RigBoard, Depends(_rigs)]


def _from_radio(report: Report, radio: Radio) -> Report:
    """A workstation's line with the band, and the mode unless it is data, from its radio."""
    adif = adif_mode(radio.mode)
    mode, submode = adif if adif is not None else (report.mode, report.submode)
    return replace(report, band=band_for(radio.frequency_hz), mode=mode, submode=submode)


def _on_air_out(
    conn: Conn, who: Actor, board: OnAir, rigs: RigBoard, op: Operation
) -> OnAirListOut:
    now = datetime.now(UTC)
    found = _find(conn, op.overlay, include_retired=True)
    last: dict[str, datetime] = {}
    for v in LogStore(conn).operation_qsos(op.id):
        name = (v.record.get("OPERATOR") or v.operator).strip().upper()
        if v.qso_start is not None and (name not in last or v.qso_start > last[name]):
            last[name] = v.qso_start
    entered = board.current(op.id, now)
    radios: dict[str, Radio] = {}
    for r in entered:
        live = rigs.current(r.station, now)
        if live is not None and live.radio is not None:
            radios[r.station] = live.radio
    reports = [_from_radio(r, radios[r.station]) if r.station in radios else r for r in entered]

    def group(r: Report) -> str | None:
        if found is None or found.modes is None:
            return None
        return found.modes.group(r.mode, r.submode)

    def slot(r: Report) -> tuple[str, str, str] | None:
        g = group(r)
        return (r.call, r.band, g) if r.band and g else None

    slots = Counter(s for s in map(slot, reports) if s is not None)
    return OnAirListOut(
        operation=op.id,
        name=op.name,
        active_minutes=int(ACTIVE.total_seconds() // 60),
        stations=[
            OnAirOut(
                operator=r.operator,
                station=r.station,
                call=r.call,
                band=r.band,
                mode=r.submode or r.mode,
                mode_group=group(r),
                seen_at=r.seen_at,
                last_qso=last.get(r.operator),
                active=r.operator in last and now - last[r.operator] <= ACTIVE,
                clash=(s := slot(r)) is not None and slots[s] > 1,
                you=r.session_id == who.session_id,
                from_radio=r.station in radios,
                frequency_hz=radios[r.station].frequency_hz if r.station in radios else None,
                transmitting=radios[r.station].ptt if r.station in radios else None,
                pretend=r.pretend,
            )
            for r in reports
        ],
    )


@api.get("/operations/{operation_id}/on-air")
def list_on_air(
    operation_id: uuid.UUID, who: Signed, conn: Conn, board: Board, rigs: Rigs
) -> OnAirListOut:
    """The workstations on the air in an operation now, with their band and mode."""
    _require(conn, who, Permission.VIEW)
    return _on_air_out(conn, who, board, rigs, OperationStore(conn).get(operation_id))


@api.put("/operations/{operation_id}/on-air")
def report_on_air(  # noqa: PLR0913 - the board and the rigs are both live state
    operation_id: uuid.UUID,
    body: OnAirIn,
    *,
    who: Signed,
    conn: Conn,
    board: Board,
    rigs: Rigs,
) -> OnAirListOut:
    """Say what this workstation is set to now; the answer is who is on the air.

    A browser sends this every so often while it is in the operation. Live
    state only: nothing is written to the log.
    """
    _require(conn, who, Permission.LOG)
    op = OperationStore(conn).get(operation_id)
    if op.ended or op.over(datetime.now(UTC)):
        board.leave(who.session_id)
        raise HTTPException(status.HTTP_409_CONFLICT, f"the operation {op.name} has ended")
    call = op.gota_call if body.gota and op.gota_call else op.station_call
    board.report(
        Report(
            session_id=who.session_id,
            operation=op.id,
            operator=who.operator,
            station=who.station,
            call=call,
            band=body.band,
            mode=body.mode,
            submode=body.submode,
            seen_at=datetime.now(UTC),
        )
    )
    return _on_air_out(conn, who, board, rigs, op)


@api.delete("/operations/{operation_id}/on-air", status_code=status.HTTP_204_NO_CONTENT)
def leave_on_air(operation_id: uuid.UUID, who: Signed, board: Board) -> None:
    """Take this workstation off the On air list, as when it leaves the operation."""
    del operation_id  # a session is on the air in one operation at a time
    board.leave(who.session_id)


# -- Demo mode -----------------------------------------------------------------


def _demo(request: Request) -> Demo:
    demo: Demo = request.app.state.demo
    return demo


DemoMode = Annotated[Demo, Depends(_demo)]


def _demo_out(demo: Demo) -> DemoOut:
    state = demo.state()
    return DemoOut(
        on=state.on,
        operation=state.operation,
        operation_name=state.operation_name,
        started_by=state.started_by,
        started_at=state.started_at,
        qsos=state.qsos,
        stations=list(state.stations),
        problem=state.problem,
    )


def _demo_operation(conn: Conn, who: Actor) -> Operation:
    """The open practice operation demo mode logs in, set up now if there is none."""
    operations = OperationStore(conn)
    for op in operations.list():
        if op.practice and op.name == DEMO_NAME and op.archived_at is None:
            return op
    found = LicenseStore(conn).find(who.operator)
    section = section_for(found.state) if found is not None and found.state else None
    return operations.create(
        who,
        OperationSetup(
            overlay="arrl-fd",
            name=DEMO_NAME,
            station_call=who.operator,
            gota_call=None,
            sent={"class": "3A", "section": section.code if section is not None else "DX"},
            practice=True,
        ),
    )


@api.get("/demo")
def get_demo(who: Signed, conn: Conn, demo: DemoMode) -> DemoOut:
    """Whether demo mode is on, and where."""
    _require(conn, who, Permission.VIEW)
    return _demo_out(demo)


@api.put("/demo")
def set_demo(body: DemoIn, who: Signed, conn: Conn, demo: DemoMode) -> DemoOut:
    """Turn demo mode on or off (administrators).

    On, pretend operators Q1PRE, Q2PRE and Q3PRE go on the air at stations
    demo-1 to demo-3 with pretend radios, in the practice operation Demo
    Field Day (set up now if need be), and log pretend QSOs with real calls
    from the license lists, each marked pretend, in this administrator's
    session (Principles XX and XXI). Off, they leave the air and every pretend QSO in Demo
    Field Day is erased, the erasure recorded (Principle VII, as amended in
    Constitution 2.1.0). Nothing ever goes to LoTW or QRZ.com.
    """
    _require(conn, who, Permission.ADMIN)
    if not body.on:
        demo.stop()
        store = LogStore(conn)
        erased = sum(
            store.erase_pretend(op.id, actor=who)
            for op in OperationStore(conn).list(include_ended=True)
            if op.practice and op.name == DEMO_NAME
        )
        return _demo_out(demo).model_copy(update={"erased": erased})
    op = _demo_operation(conn, who)
    found = _find(conn, op.overlay, include_retired=True)
    if found is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"the overlay {op.overlay} is missing")
    demo.start(who, op, found)
    return _demo_out(demo)


# -- The station's radio, through its Station Agent ---------------------------

# How often a stream re-checks that its session is still live.
_RECHECK_SECONDS: Final = 60.0
# How often a stream says something even when nothing has changed, so a
# browser can tell a quiet radio from a lost connection.
_KEEPALIVE_SECONDS: Final = 10.0
_STREAM_POLL_SECONDS: Final = 0.2


def _agent_station(
    request: Request, conn: Conn, authorization: Annotated[str | None, Header()] = None
) -> str:
    scheme, _, key = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not key.strip():
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "send this station's key (Principle XXI)",
            headers={"WWW-Authenticate": "Bearer"},
        )
    station = AgentKeyStore(conn).authenticate(key.strip())
    if request.client is not None:
        hosts: AgentHosts = request.app.state.agent_hosts
        hosts.heard(request.client.host, station, time.monotonic())
    return station


AgentStation = Annotated[str, Depends(_agent_station)]


def _radio_path(path: RadioPathIn) -> str:
    if path.kind == "pretend":
        return "pretend"
    if path.kind == "flex":
        return "FlexRadio API"
    if path.kind == "civ":
        return "Icom CI-V"
    if path.kind == "cat":
        return "Yaesu CAT"
    return f"Hamlib model {path.model}" if path.model is not None else "Hamlib"


def _rig_out(station: str, state: RigState | None) -> RigOut:
    if state is None:
        return RigOut(
            station=station, heard=False, agent=None, radio=None, problem=None, heard_at=None
        )
    radio = state.radio
    out = None
    if radio is not None:
        adif = adif_mode(radio.mode)
        hz = radio.frequency_hz
        out = RadioOut(
            maker=radio.maker,
            model=radio.model,
            path=radio.path,
            frequency_hz=hz,
            mhz=f"{hz // 1_000_000}.{hz % 1_000_000:06d}",
            band=band_for(hz),
            mode=radio.mode,
            adif_mode=adif[0] if adif else None,
            adif_submode=adif[1] if adif else None,
            passband_hz=radio.passband_hz,
            transmitting=radio.ptt,
            vfo=radio.vfo,
        )
    return RigOut(
        station=station,
        heard=True,
        agent=state.agent,
        radio=out,
        problem=state.problem,
        heard_at=state.heard_at,
    )


@api.put("/agent/rig", status_code=status.HTTP_204_NO_CONTENT)
def report_rig(body: AgentReportIn, station: AgentStation, rigs: Rigs) -> None:
    """A Station Agent reports its radio's live state, with its station key.

    The Agent sends this whenever the radio reports a change, and every few
    seconds otherwise. Live state only: nothing is written to the log, and
    nothing goes back to the radio (Principle X).
    """
    radio = body.radio
    rigs.report(
        RigState(
            station=station,
            agent=body.agent,
            radio=None
            if radio is None
            else Radio(
                maker=radio.maker,
                model=radio.model,
                path=_radio_path(radio.path),
                frequency_hz=radio.frequency_hz,
                mode=radio.mode,
                passband_hz=radio.passband_hz,
                ptt=radio.ptt,
                vfo=radio.vfo,
            ),
            problem=body.problem if radio is None else None,
            heard_at=datetime.now(UTC),
        )
    )


def _reading_out(reading: Reading) -> RadioReadingOut:
    return RadioReadingOut(
        maker=reading.radio.maker,
        model=reading.radio.model,
        serial=reading.radio.serial,
        name=reading.name,
        settings=[RadioSettingIn(id=s.id, label=s.label, bytes=s.bytes) for s in reading.settings],
        station=reading.station,
        operator=reading.operator,
        saved_at=reading.saved_at,
    )


@api.post("/agent/radio-settings", status_code=status.HTTP_201_CREATED)
def keep_radio_reading(
    body: RadioReadingIn, station: AgentStation, conn: Conn, response: Response
) -> KeptReadingOut:
    """Keep a reading of a radio's settings, sent by the Agent it is plugged into.

    Without a name it is the radio's as-received record: kept the first time
    and never replaced, so a later one is answered 200 with the one already
    kept. With a name it becomes the newest version of that setup. The
    Engine only keeps settings; it never sends one to a radio (Principle X).
    """
    reading, created = RadioSetupStore(conn).keep(
        station,
        KeptRadio(body.maker, body.model, body.serial),
        body.name,
        tuple(KeptSetting(s.id, s.label, s.bytes) for s in body.settings),
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return KeptReadingOut(created=created, reading=_reading_out(reading))


@api.get("/agent/radio-settings")
def radio_settings(
    maker: _RadioText, model: _RadioText, serial: _Serial, station: AgentStation, conn: Conn
) -> RadioSettingsOut:
    """A radio's as-received record and the newest version of each of its setups.

    Any station's Agent may ask, so a radio carried to another station is
    recognized there.
    """
    del station
    store = RadioSetupStore(conn)
    radio = KeptRadio(maker, model, serial)
    found = store.as_received(radio)
    return RadioSettingsOut(
        as_received=None if found is None else _reading_out(found),
        setups=tuple(_reading_out(r) for r in store.setups(radio)),
    )


def _lab_stock_out(found: Proposal) -> LabStockOut:
    decision = found.decision
    return LabStockOut(
        id=found.id,
        maker=found.maker,
        model=found.model,
        status=found.status.value,
        current=found.current,
        settings=[
            LabStockSettingIn(id=s.id, label=s.label, bytes=s.bytes, shown=s.shown)
            for s in found.settings
        ],
        note=found.note,
        station=found.station,
        serial=found.serial,
        again_of=found.again_of,
        proposed_by=found.proposed_by,
        proposed_at=found.proposed_at,
        decision=None
        if decision is None
        else LabStockDecisionOut(approved=decision.approved, by=decision.by, at=decision.at),
    )


@api.post("/agent/lab-stock", status_code=status.HTTP_201_CREATED)
def propose_lab_stock(body: LabStockProposalIn, station: AgentStation, conn: Conn) -> LabStockOut:
    """Propose the settings an Agent read from its radio as that model's Lab Stock.

    A proposal changes nothing: it becomes the Lab Stock only when an
    administrator approves it in LabLog. A station key can never approve.
    """
    return _lab_stock_out(
        LabStockStore(conn).propose(
            station,
            body.maker,
            body.model,
            body.serial,
            tuple(StockSetting(s.id, s.label, s.bytes, s.shown) for s in body.settings),
            note=body.note,
        )
    )


@api.get("/agent/lab-stock")
def agent_lab_stock(
    maker: _RadioText, model: _RadioText, station: AgentStation, conn: Conn
) -> AgentLabStockOut:
    """A model's Lab Stock now: the proposal an administrator approved most recently.

    The Agent puts it on a radio only when the operator there asks and
    confirms (Principle X).
    """
    del station
    found = LabStockStore(conn).current(maker, model)
    return AgentLabStockOut(lab_stock=None if found is None else _lab_stock_out(found))


@api.get("/lab-stock")
def list_lab_stock(who: Signed, conn: Conn) -> list[LabStockOut]:
    """Every Lab Stock proposal, newest first, with what became of each. Administrators only."""
    _require(conn, who, Permission.ADMIN)
    return [_lab_stock_out(p) for p in LabStockStore(conn).all()]


@api.post("/lab-stock/{proposal_id}/approve")
def approve_lab_stock(
    proposal_id: int, body: LabStockDecisionIn, who: Signed, conn: Conn
) -> LabStockOut:
    """Approve a proposal, making it its model's Lab Stock. Administrators only.

    Refused with 409 if it was already decided, or if the model's Lab Stock
    is no longer the one it was compared ``against``.
    """
    _require(conn, who, Permission.ADMIN)
    return _lab_stock_out(
        LabStockStore(conn).decide(who, proposal_id, approve=True, against=body.against)
    )


@api.post("/lab-stock/{proposal_id}/refuse")
def refuse_lab_stock(proposal_id: int, who: Signed, conn: Conn) -> LabStockOut:
    """Refuse a proposal: it is kept, and never becomes the Lab Stock. Administrators only."""
    _require(conn, who, Permission.ADMIN)
    return _lab_stock_out(LabStockStore(conn).decide(who, proposal_id, approve=False))


@api.post("/lab-stock/{proposal_id}/again", status_code=status.HTTP_201_CREATED)
def propose_lab_stock_again(proposal_id: int, who: Signed, conn: Conn) -> LabStockOut:
    """Propose an earlier proposal's settings again, to go back to them. Administrators only.

    The new proposal still needs its own approval.
    """
    _require(conn, who, Permission.ADMIN)
    return _lab_stock_out(LabStockStore(conn).propose_again(who, proposal_id))


def _reads(request: Request) -> ReadDesk:
    desk: ReadDesk = request.app.state.profile_reads
    return desk


Reads = Annotated[ReadDesk, Depends(_reads)]


def _setting_out(s: StockSetting) -> LabStockSettingIn:
    return LabStockSettingIn(id=s.id, label=s.label, bytes=s.bytes, shown=s.shown)


def _setting_in(s: LabStockSettingIn) -> StockSetting:
    return StockSetting(s.id, s.label, s.bytes, s.shown)


def _lab_profile_out(found: LabProfile) -> LabProfileOut:
    return LabProfileOut(
        id=found.id,
        maker=found.maker,
        model=found.model,
        program=found.program,
        current=found.current,
        settings=[_setting_out(s) for s in found.settings],
        note=found.note,
        station=found.station,
        serial=found.serial,
        again_of=found.again_of,
        replaces=found.replaces,
        saved_by=found.saved_by,
        saved_at=found.saved_at,
    )


def _read_out(found: ReadAsk, conn: psycopg.Connection[TupleRow]) -> ProfileReadOut:
    read = found.read
    against = None
    if read is not None:
        against = next(
            (
                p.id
                for p in LabProfileStore(conn).current(read.maker, read.model)
                if p.program == found.program
            ),
            None,
        )
    return ProfileReadOut(
        id=found.id,
        station=found.station,
        program=found.program,
        asked_by=found.asked_by,
        asked_at=found.asked_at,
        state=found.state,
        problem=found.problem,
        maker=None if read is None else read.maker,
        model=None if read is None else read.model,
        serial=None if read is None else read.serial,
        settings=[] if read is None else [_setting_out(s) for s in read.settings],
        profile=[] if read is None else [_setting_out(s) for s in read.profile],
        profile_from=None if read is None else read.profile_from,
        changed=[] if read is None else list(read.changed),
        read_at=None if read is None else read.read_at,
        against=against,
    )


@api.post("/profile-reads", status_code=status.HTTP_201_CREATED)
def ask_profile_read(
    body: ProfileReadAskIn, who: Signed, conn: Conn, reads: Reads
) -> ProfileReadOut:
    """Ask a station's Agent to read its radio, to make a program's lab profile from it.

    The Agent finds the request within a few seconds and answers with what
    the radio has now; reading changes nothing on the radio (Principle X).
    Administrators only.
    """
    _require(conn, who, Permission.ADMIN)
    try:
        found = reads.ask(body.station, body.program, who.operator, datetime.now(UTC))
    except ReadError as error:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(error)) from error
    return _read_out(found, conn)


@api.get("/profile-reads/{read_id}")
def profile_read(read_id: uuid.UUID, who: Signed, conn: Conn, reads: Reads) -> ProfileReadOut:
    """A request to read a station's radio, and what the Agent read once it has.

    Administrators only.
    """
    _require(conn, who, Permission.ADMIN)
    try:
        found = reads.get(read_id, datetime.now(UTC))
    except ReadError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    return _read_out(found, conn)


@api.get("/agent/profile-reads")
def agent_profile_reads(station: AgentStation, reads: Reads) -> AgentProfileReadsOut:
    """The requests for this station's Agent to read its radio, oldest first."""
    return AgentProfileReadsOut(
        reads=[
            AgentProfileReadOut(id=a.id, program=a.program)
            for a in reads.waiting_for(station, datetime.now(UTC))
        ]
    )


@api.post("/agent/profile-reads/{read_id}", status_code=status.HTTP_204_NO_CONTENT)
def answer_profile_read(
    read_id: uuid.UUID,
    body: ProfileReadIn | ProfileReadFailedIn,
    station: AgentStation,
    reads: Reads,
) -> None:
    """The Agent answers a request: what it read from its radio, or why it couldn't."""
    now = datetime.now(UTC)
    try:
        if isinstance(body, ProfileReadFailedIn):
            reads.answer(station, read_id, now, problem=body.problem)
            return
        settings = tuple(_setting_in(s) for s in body.settings)
        profile = tuple(_setting_in(s) for s in body.profile)
        if len({s.id for s in settings}) != len(settings):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "a setting is there twice")
        reads.answer(
            station,
            read_id,
            now,
            read=RadioRead(
                maker=body.maker,
                model=body.model,
                serial=body.serial,
                settings=settings,
                profile=profile,
                profile_from=body.profile_from,
                changed=tuple(body.changed),
                read_at=now,
            ),
        )
    except ReadError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error


@api.post("/lab-profiles", status_code=status.HTTP_201_CREATED)
def save_lab_profile(
    body: LabProfileSaveIn, who: Signed, conn: Conn, reads: Reads
) -> LabProfileOut:
    """Make the chosen settings of a radio reading its model's profile for the program.

    Every enrolled radio of that model gets it as the program starts, in
    place of the Agent's built-in one. Refused with 409 if the profile is no
    longer the one it was compared ``against``. Administrators only.
    """
    _require(conn, who, Permission.ADMIN)
    try:
        found = reads.get(body.read, datetime.now(UTC))
    except ReadError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    if found.read is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "the Agent hasn't read the radio yet")
    return _lab_profile_out(
        LabProfileStore(conn).save(
            who,
            found.station,
            found.read,
            found.program,
            tuple(body.settings),
            against=body.against,
            note=body.note,
        )
    )


@api.get("/lab-profiles")
def list_lab_profiles(who: Signed, conn: Conn) -> list[LabProfileOut]:
    """Every version of every lab profile, newest first. Administrators only."""
    _require(conn, who, Permission.ADMIN)
    return [_lab_profile_out(p) for p in LabProfileStore(conn).all()]


@api.post("/lab-profiles/{profile_id}/again", status_code=status.HTTP_201_CREATED)
def save_lab_profile_again(
    profile_id: int, body: LabProfileAgainIn, who: Signed, conn: Conn
) -> LabProfileOut:
    """Go back to an earlier version: it is saved again, as the newest. Administrators only."""
    _require(conn, who, Permission.ADMIN)
    return _lab_profile_out(LabProfileStore(conn).again(who, profile_id, against=body.against))


@api.get("/agent/lab-profiles")
def agent_lab_profiles(
    maker: _RadioText, model: _RadioText, station: AgentStation, conn: Conn
) -> AgentLabProfilesOut:
    """A model's profiles saved in LabLog now, one per program that has one.

    The Agent puts one on an enrolled radio as its program starts, in place
    of its built-in one, and keeps a copy for when LabLog can't be reached.
    """
    del station
    return AgentLabProfilesOut(
        profiles=[_lab_profile_out(p) for p in LabProfileStore(conn).current(maker, model)]
    )


@api.get("/agent/station")
def agent_station(
    station: AgentStation,
    conn: Conn,
    gps: Annotated[GpsFix | None, Depends(_gps_fix)],
) -> AgentStationOut:
    """Who programs at the Agent's station log as, and where the station is.

    The Agent asks this so it can say who QSOs will be logged as, and so the
    programs it sets up (WSJT-X, JS8Call, fldigi) send the right call and
    grid. Nothing here is the operator's secret: their callsign, the
    operation's name and call, and a 6-character grid (Principle XXI).
    """
    who = IdentityStore(conn).at_station(station)
    grid = None if gps is None else place_grid(MapPlace(lat=gps.lat, lon=gps.lon))
    source: Literal["gps", "saved"] | None = None if grid is None else "gps"
    if who is None:
        return AgentStationOut(
            station=station,
            operator=None,
            station_call=None,
            operation=None,
            grid=grid,
            grid_source=source,
        )
    if grid is None:
        grid = _saved_grid(conn, who)
        source = None if grid is None else "saved"
    call, name = who.operator, None
    ref = _chosen_operation(conn, who)
    if ref is not None:
        try:
            op = OperationStore(conn).get(ref.id)
        except OperationNotFoundError:
            op = None
        if op is not None and not op.over(datetime.now(UTC)):
            name = op.name
            call = op.gota_call if ref.gota and op.gota_call else op.station_call
    return AgentStationOut(
        station=station,
        operator=who.operator,
        station_call=call,
        operation=name,
        grid=grid,
        grid_source=source,
    )


def _chosen_operation(conn: Conn, who: Actor) -> OperationRef | None:
    """The operation the operator is logging in now, as their saved layout says."""
    layout = WorkspaceStore(conn).layout(who) or {}
    chosen = layout.get("operation")
    if not isinstance(chosen, dict):
        return None
    try:
        return OperationRef.model_validate(chosen)
    except ValidationError:
        return None


@api.post("/agent/qsos", status_code=status.HTTP_201_CREATED)
def agent_log_qso(
    body: AgentQsoIn, station: AgentStation, conn: Conn, response: Response, sync: Sync
) -> AgentQsoOut:
    """Log a QSO a program at the Agent's station logged, as the operator signed in there.

    The QSO is logged exactly as if that operator had typed it at that
    station: in the operation they chose, with its fields and its hours
    (Principle XXI). With nobody signed in at the station, it is refused
    with 503, and the Agent keeps it in its journal until someone signs in
    (Principle XV). A QSO already in the log, the same call, band and mode
    in the same UTC minute, is answered with that QSO, never logged twice.
    """
    who = IdentityStore(conn).at_station(station)
    if who is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"nobody is signed in to LabLog at {station}",
        )
    if not IdentityStore(conn).may(who, Permission.LOG):
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{who.operator}, signed in at {station}, may not log"
        )
    try:
        parsed = parse_adi(body.adif.encode())
    except AdiParseError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{body.program} sent ADIF LabLog can't read: {error}",
        ) from error
    if len(parsed.document.records) != 1:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{body.program} sent {len(parsed.document.records)} QSOs; one at a time, please",
        )
    record = parsed.document.records[0]
    ref = _chosen_operation(conn, who)
    received: frozenset[str] = frozenset()
    if ref is not None:
        made = _made({f.name.upper(): f.value for f in reversed(record.fields)})
        found, station_fields, op = _station(conn, who, ref, made)
        _require_limits(op, found, record)
        record = stamp(record, found, station_fields)
        received = _received(found)
    record = _with_place(conn, record, received)
    store = LogStore(conn)
    match = store.already_logged([record])[0]
    if match is not None and match.qso_id != body.id:
        response.status_code = status.HTTP_200_OK
        return AgentQsoOut(
            qso_id=match.qso_id,
            created=False,
            operator=who.operator,
            message=f"{record.get('CALL') or 'That QSO'} is already in the log; nothing was added.",
        )
    note = f"Logged in {body.program} at {station}; sent by its Station Agent."
    version, created = store.enter_qso(record, actor=who, qso_id=body.id, note=note)
    if not created:
        response.status_code = status.HTTP_200_OK
    sync.wake()
    return AgentQsoOut(
        qso_id=version.qso_id,
        created=created,
        operator=who.operator,
        message=_written(version, created=created).message,
    )


def _desk(request: Request) -> PairingDesk:
    desk: PairingDesk = request.app.state.pairings
    return desk


Desk = Annotated[PairingDesk, Depends(_desk)]


@api.post("/agent/pairings", status_code=status.HTTP_201_CREATED)
def ask_to_pair(body: PairingAskIn, desk: Desk) -> PairingAskOut:
    """A Station Agent with no key asks to join as a station. No sign-in needed.

    The request grants nothing: an administrator must approve it, after
    checking that the code the Agent shows matches (Principle XXI).
    """
    now = datetime.now(UTC)
    try:
        pairing, ticket = desk.ask(body.station, body.agent, now)
    except PairingError as error:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(error)) from error
    return PairingAskOut(
        id=pairing.id, code=pairing.code, ticket=ticket, expires_at=pairing.asked_at + LIFETIME
    )


@api.get("/agent/pairings/{pairing_id}")
def pairing_state(
    pairing_id: uuid.UUID, desk: Desk, authorization: Annotated[str | None, Header()] = None
) -> PairingStateOut:
    """How an Agent's request stands, asked with its ticket; the key comes once."""
    scheme, _, ticket = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not ticket.strip():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "send the request's ticket")
    state, key = desk.collect(pairing_id, ticket.strip(), datetime.now(UTC))
    return PairingStateOut(state=state, key=key)


def _pairing_out(pairing: Pairing, keyed: set[str]) -> PairingOut:
    return PairingOut(
        id=pairing.id,
        station=pairing.station,
        agent=pairing.agent,
        code=pairing.code,
        asked_at=pairing.asked_at,
        replaces=pairing.station in keyed,
    )


@api.get("/agent/pairings")
def list_pairings(who: Signed, conn: Conn, desk: Desk) -> list[PairingOut]:
    """The Agents waiting to join, for an administrator to approve or refuse."""
    _require(conn, who, Permission.ADMIN)
    keyed = set(AgentKeyStore(conn).stations())
    return [_pairing_out(p, keyed) for p in desk.waiting(datetime.now(UTC))]


@api.post("/agent/pairings/{pairing_id}/approve", status_code=status.HTTP_204_NO_CONTENT)
def approve_pairing(pairing_id: uuid.UUID, who: Signed, conn: Conn, desk: Desk) -> None:
    """Let the Agent join: make its station's key, which the Agent then collects.

    Any key the station had before stops working.
    """
    _require(conn, who, Permission.ADMIN)
    now = datetime.now(UTC)
    try:
        pairing = desk.find(pairing_id, now)
        key = AgentKeyStore(conn).make(who, pairing.station)
        desk.decide(pairing_id, who.operator, key, now)
    except PairingError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error


@api.post("/agent/pairings/{pairing_id}/refuse", status_code=status.HTTP_204_NO_CONTENT)
def refuse_pairing(pairing_id: uuid.UUID, who: Signed, conn: Conn, desk: Desk) -> None:
    """Turn an Agent's request down; it gets no key."""
    _require(conn, who, Permission.ADMIN)
    try:
        desk.decide(pairing_id, who.operator, None, datetime.now(UTC))
    except PairingError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error


@api.get("/agent/keys")
def list_agent_keys(who: Signed, conn: Conn) -> AgentKeysOut:
    """The stations whose Agents have a working key."""
    _require(conn, who, Permission.ADMIN)
    return AgentKeysOut(stations=list(AgentKeyStore(conn).stations()))


@api.delete("/agent/keys/{station}", status_code=status.HTTP_204_NO_CONTENT)
def end_agent_key(station: str, who: Signed, conn: Conn) -> None:
    """End a station's key, so its Agent is refused until it joins again."""
    _require(conn, who, Permission.ADMIN)
    AgentKeyStore(conn).end(who, station)


@api.get("/rig")
def get_rig(who: Signed, conn: Conn, rigs: Rigs) -> RigOut:
    """The radio at the signed-in operator's station, as its Agent last reported it."""
    _require(conn, who, Permission.VIEW)
    return _rig_out(who.station, rigs.current(who.station, datetime.now(UTC)))


async def _stream(
    request: Request,
    authorization: str | None,
    max_seconds: int,
    line: Callable[[Actor], BaseModel],
    version: Callable[[Actor], object],
) -> StreamingResponse:
    """Send ``line`` as JSON whenever ``version`` changes, and every few seconds regardless.

    It ends after ``max_seconds``, or when the session ends or loses ``view``.
    """
    database: str = request.app.state.database

    def check() -> Actor:
        with connect(database) as conn:
            who = _actor(conn, authorization)
            _require(conn, who, Permission.VIEW)
            return who

    who = await run_in_threadpool(check)

    async def lines() -> AsyncIterator[bytes]:
        started = checked = time.monotonic()
        seen: object = None
        said = 0.0
        while time.monotonic() - started < max_seconds:
            if time.monotonic() - checked >= _RECHECK_SECONDS:
                try:
                    await run_in_threadpool(check)
                except (StoreError, HTTPException):
                    return
                checked = time.monotonic()
            now_seen = version(who)
            if now_seen != seen or time.monotonic() - said >= _KEEPALIVE_SECONDS:
                yield (line(who).model_dump_json() + "\n").encode()
                seen, said = now_seen, time.monotonic()
            if await request.is_disconnected():
                return
            await asyncio.sleep(_STREAM_POLL_SECONDS)

    return StreamingResponse(lines(), media_type="application/x-ndjson")


def _rig_now(rigs: RigBoard, who: Actor) -> RigOut:
    return _rig_out(who.station, rigs.current(who.station, datetime.now(UTC)))


def _rig_version(rigs: RigBoard, who: Actor) -> tuple[int, bool]:
    heard = rigs.current(who.station, datetime.now(UTC)) is not None
    return rigs.version(who.station), heard


StreamSeconds = Annotated[int, Query(ge=1, le=3600)]


@api.get("/events", response_model=None)
async def stream_events(
    request: Request,
    rigs: Rigs,
    watch: Watch,
    max_seconds: StreamSeconds = 600,
    authorization: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    """Everything live, on one connection: one JSON line (``LiveOut``) per change.

    ``rig`` is the radio at the signed-in operator's station, shaped like
    ``GET /rig``. ``log`` is a mark that changes as soon as anyone, at any
    station, changes the log; when it differs from the ``LabLog-Log-Mark``
    header the log was last read with, read it again. A line also comes every
    few seconds when nothing changes. The stream ends after ``max_seconds`` or
    when the session ends; a client then opens a new one, and its first line
    says whether anything was missed.
    """
    return await _stream(
        request,
        authorization,
        max_seconds,
        lambda who: LiveOut(rig=_rig_now(rigs, who), log=watch.mark()),
        lambda who: (_rig_version(rigs, who), watch.mark()),
    )


@api.get("/rig/stream", response_model=None)
async def stream_rig(
    request: Request,
    rigs: Rigs,
    max_seconds: StreamSeconds = 600,
    authorization: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    """The radio at the signed-in operator's station, live: one JSON line per change.

    Each line is shaped like ``GET /rig``. A line also comes every few seconds
    when nothing changes. The stream ends after ``max_seconds`` or when the
    session ends; a client then opens a new one. ``GET /events`` carries the
    same and the log's changes too.
    """
    return await _stream(
        request,
        authorization,
        max_seconds,
        lambda who: _rig_now(rigs, who),
        lambda who: _rig_version(rigs, who),
    )


@api.post("/operations", status_code=status.HTTP_201_CREATED)
def create_operation(body: OperationIn, who: Signed, conn: Conn) -> OperationOut:
    """Set up an operation, such as Field Day under a club call.

    Under a club call (any call but your own, or with a GOTA call), only an
    administrator can; under your own call, anyone who may log.
    """
    _may_set_up(conn, who, body)
    return _operation_out(conn, OperationStore(conn).create(who, _setup(conn, body)))


def _may_change(conn: Conn, who: Actor, op: Operation) -> None:
    if IdentityStore(conn).may(who, Permission.ADMIN):
        return
    _require(conn, who, Permission.LOG)
    if op.station_call != who.operator or op.gota_call is not None:
        raise NotAuthorizedError("only an administrator changes a club's operation")


@api.put("/operations/{operation_id}")
def update_operation(
    operation_id: uuid.UUID, body: OperationIn, who: Signed, conn: Conn
) -> OperationOut:
    """Change an operation, ended or not, or end it with ``ended``.

    QSOs already logged keep their fields. An archived operation can't be changed.
    """
    _may_set_up(conn, who, body)
    _may_change(conn, who, OperationStore(conn).get(operation_id))
    return _operation_out(conn, OperationStore(conn).update(who, operation_id, _setup(conn, body)))


@api.post("/operations/{operation_id}/archive")
def archive_operation(operation_id: uuid.UUID, who: Signed, conn: Conn) -> OperationOut:
    """End an operation and archive it, for good, once its log has been submitted.

    From then on neither the operation nor any QSO logged in it can be
    changed, so the log always matches what was sent in.
    """
    store = OperationStore(conn)
    _may_change(conn, who, store.get(operation_id))
    return _operation_out(conn, store.archive(who, operation_id))


def _catalog(conn: Conn) -> list[OverlayOut]:
    """Every overlay: the Engine's own, then those made in the editor, retired ones too."""
    out = [OverlayOut.model_validate({**o.model_dump(), "builtin": True}) for o in overlays()]
    shipped = {o.id for o in out}
    for saved in OverlayStore(conn).current():
        if saved.overlay_id in shipped:
            continue  # a built-in overlay always wins its id
        definition = saved.definition
        if definition is None:
            previous = OverlayStore(conn).latest_definition(saved.overlay_id)
            if previous is None:
                continue
            definition = previous
        try:
            found = Overlay.model_validate(definition, strict=False)
        except ValidationError:
            continue  # saved under rules this Engine no longer accepts
        out.append(
            OverlayOut.model_validate(
                {
                    **found.model_dump(),
                    "builtin": False,
                    "version": saved.version,
                    "retired": saved.retired,
                    "saved_by": saved.saved_by,
                    "saved_at": saved.saved_at,
                }
            )
        )
    out.sort(
        key=lambda o: (
            o.id != EVERYDAY,
            o.retired,
            o.is_contest or o.program is not None,
            o.name.lower(),
        )
    )
    return out


def _find(conn: Conn, overlay_id: str, *, include_retired: bool = False) -> OverlayOut | None:
    return next(
        (o for o in _catalog(conn) if o.id == overlay_id and (include_retired or not o.retired)),
        None,
    )


def _overlay(conn: Conn, overlay_id: str) -> OverlayOut:
    found = _find(conn, overlay_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"there is no overlay called {overlay_id}")
    return found


@api.get("/overlays")
def list_overlays(
    who: Signed,
    conn: Conn,
    include_retired: Annotated[bool, Query()] = False,  # noqa: FBT002
) -> list[OverlayOut]:
    """Every operation overlay: Everyday first, then the others (Principle III).

    ``builtin`` overlays ship with the Engine and cannot be changed, only copied.
    """
    _require(conn, who, Permission.VIEW)
    return [o for o in _catalog(conn) if include_retired or not o.retired]


@api.get("/overlays/{overlay_id}")
def get_overlay(overlay_id: str, who: Signed, conn: Conn) -> OverlayOut:
    """One operation overlay, retired or not."""
    _require(conn, who, Permission.VIEW)
    found = _find(conn, overlay_id, include_retired=True)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"there is no overlay called {overlay_id}")
    return found


def _editable(conn: Conn, overlay_id: str) -> OverlayOut | None:
    """The editor's overlay ``overlay_id`` as it stands, refusing a built-in one."""
    found = _find(conn, overlay_id, include_retired=True)
    if found is not None and found.builtin:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{found.name} is built in and cannot be changed; save a copy under another name",
        )
    return found


@api.put("/overlays/{overlay_id}")
def save_overlay(overlay_id: str, body: OverlaySave, who: Signed, conn: Conn) -> OverlayOut:
    """Save an overlay made in the editor, as a new version. Administrators only.

    ``base_version`` is the version it was opened at (0 for a new overlay); a
    save over someone else's newer one is refused. Built-in overlays are
    refused: copy one under a new id instead.
    """
    _require(conn, who, Permission.ADMIN)
    if body.definition.id != overlay_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "the overlay's id must match its address"
        )
    current = _editable(conn, overlay_id)
    name = body.definition.name.strip().lower()
    if any(
        o.id != overlay_id and not o.retired and o.name.strip().lower() == name
        for o in _catalog(conn)
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"another overlay is already called {body.definition.name}; give this one its own name",
        )
    if (current.version if current else 0) != body.base_version:
        raise StaleVersionError(
            f"the overlay {overlay_id} was changed by someone else; open it again"
        )
    OverlayStore(conn).save(
        who, overlay_id, body.base_version + 1, body.definition.model_dump(mode="json")
    )
    return _overlay(conn, overlay_id)


@api.delete("/overlays/{overlay_id}")
def retire_overlay(
    overlay_id: str,
    who: Signed,
    conn: Conn,
    base_version: Annotated[int, Query(ge=1)],
) -> OverlayOut:
    """Retire an overlay made in the editor. Its versions are kept; saving it again brings it back.

    An overlay an operation still uses can't be retired until that operation ends.
    """
    _require(conn, who, Permission.ADMIN)
    current = _editable(conn, overlay_id)
    if current is None or current.retired:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"there is no overlay called {overlay_id}")
    if current.version != base_version:
        raise StaleVersionError(
            f"the overlay {overlay_id} was changed by someone else; open it again"
        )
    using = [op.name for op in OperationStore(conn).list() if op.overlay == overlay_id]
    if using:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{current.name} is in use by {', '.join(using)}; end that operation first",
        )
    OverlayStore(conn).save(who, overlay_id, base_version + 1, None)
    found = _find(conn, overlay_id, include_retired=True)
    assert found is not None  # noqa: S101 - just saved
    return found


def _day(qso_date: str | None) -> date:
    try:
        return datetime.strptime((qso_date or "").strip(), "%Y%m%d").replace(tzinfo=UTC).date()
    except ValueError:
        return datetime.now(UTC).date()


def _year(qso_date: str | None) -> int:
    return _day(qso_date).year


def _worked_out(worked: Iterable[Worked]) -> list[WorkedOut]:
    return [
        WorkedOut(
            id=w.qso_id, band=w.band, mode_group=w.group, qso_start=w.qso_start, operator=w.operator
        )
        for w in worked
    ]


@api.get("/overlays/{overlay_id}/carried")
def carried(
    overlay_id: str,
    who: Signed,
    conn: Conn,
    call: Annotated[str, Query(min_length=1, max_length=20)],
    operation: Annotated[uuid.UUID | None, Query()] = None,
) -> list[CarriedOut]:
    """What ``call`` sent in earlier contest QSOs that it probably sends again.

    Serial numbers and signal reports are never carried over. Any operator's
    QSOs count: the log is the whole station's.
    """
    _require(conn, who, Permission.VIEW)
    found = _overlay(conn, overlay_id)
    if found.contest_id is None or found.exchange is None:
        return []
    earlier = [
        Earlier(
            qso_id=v.qso_id,
            fields=_fields_of(v.record),
            qso_start=v.qso_start,
            operator=v.operator,
        )
        for v in LogStore(conn).contests_with(call, operation=operation)
    ]
    return [
        CarriedOut(
            box=c.box,
            field=c.field,
            label=c.label,
            value=c.value,
            source=c.source,
            qso_id=c.earlier.qso_id,
            qso_start=c.earlier.qso_start,
            band=c.earlier.fields.get("BAND", "").strip().lower() or None,
            contest_id=c.earlier.fields.get("CONTEST_ID", "").strip(),
        )
        for c in carried_exchange(found, earlier, operation)
    ]


@api.post("/overlays/{overlay_id}/check")
def check_qso(overlay_id: str, body: ContestCheckIn, who: Signed, conn: Conn) -> ContestCheckOut:
    """Check a QSO for dupes and its exchange under a contest overlay's rules.

    Two QSOs are dupes when they are with the same call, made as the same
    station callsign, carry the overlay's ``CONTEST_ID``, fall in the same
    UTC year, and agree on whatever the overlay's dupe rule lists (for both
    Field Days, the band and the mode group). Under a program like POTA they
    carry its ``MY_SIG`` instead and fall on the same UTC day, and the rule
    also compares the parks. Nothing is stored.
    """
    _require(conn, who, Permission.VIEW)
    found = _overlay(conn, overlay_id)
    fields: dict[str, str] = {}
    for f in body.fields:
        fields.setdefault(f.name.upper(), f.value)
    op: Operation | None = None
    if body.operation is not None:
        in_operation, at, op = _station(conn, who, body.operation, hours=False)
        if in_operation.id != found.id:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"that operation uses the {in_operation.name} overlay, not {found.name}",
            )
        for name, value in stamp_fields(found, at):
            fields.setdefault(name, value)
    station = (
        body.station_call
        or fields.get("STATION_CALLSIGN", "").strip()
        or fields.get("OPERATOR", "").strip()
        or who.operator
    ).upper()
    year = _year(fields.get("QSO_DATE"))
    earlier: tuple[QsoVersion, ...] = ()
    call = fields.get("CALL", "").strip()
    if found.contest_id is not None and call:
        earlier = LogStore(conn).contest_qsos(
            contest_id=found.contest_id,
            station_call=station,
            call=call,
            year=year,
            exclude=body.exclude,
        )
    elif found.program is not None and call:
        earlier = LogStore(conn).program_qsos(
            sig=found.program.sig,
            station_call=station,
            call=call,
            day=_day(fields.get("QSO_DATE")),
            exclude=body.exclude,
        )
    result = contest_check(
        found,
        fields,
        (
            Earlier(
                qso_id=v.qso_id,
                fields={f.name.upper(): f.value for f in reversed(v.record.fields)},
                qso_start=v.qso_start,
                operator=v.operator,
            )
            for v in earlier
        ),
    )
    status_, message = result.status, result.message
    made = _made(fields)
    if op is not None and made is not None and not op.open_at(made) and status_ != "incomplete":
        status_ = "not_counted"
        outside = _outside(op, made)
        message = f"{outside[:1].upper()}{outside[1:]}."
    elif op is not None and status_ != "incomplete":
        off = _off_limits(op, found, fields)
        if off is not None:
            status_, message = "not_counted", f"{off}."
    return ContestCheckOut(
        overlay=found.id,
        status=status_,
        station_call=station,
        year=year,
        band=result.band,
        mode_group=result.group,
        dupes=_worked_out(result.dupes),
        worked=_worked_out(result.worked),
        problems=[
            ProblemOut(field=p.field, label=p.label, message=p.message) for p in result.problems
        ],
        message=message,
    )


@api.get("/qsos/{qso_id}")
def get_qso(qso_id: uuid.UUID, who: Signed, conn: Conn) -> QsoOut:
    """A QSO as it stands now (it may be deleted)."""
    _require(conn, who, Permission.VIEW)
    return _qso_out(LogStore(conn).current(qso_id))


@api.get("/qsos/{qso_id}/history")
def get_history(qso_id: uuid.UUID, who: Signed, conn: Conn) -> list[QsoOut]:
    """Every version of a QSO, oldest first (Principle VII)."""
    _require(conn, who, Permission.VIEW)
    return [_qso_out(v) for v in LogStore(conn).history(qso_id)]


@api.post("/qsos", status_code=status.HTTP_201_CREATED)
def create_qso(
    body: QsoCreate, who: Signed, conn: Conn, response: Response, sync: Sync
) -> QsoWritten:
    """Log a new QSO, under the ID its client gave it if any (Principle XV).

    Sending a QSO again with the same ID and fields returns it as it stands
    (200, ``created`` false) instead of logging it twice.

    The country (``COUNTRY``, ``DXCC``) and zones (``CQZ``, ``ITUZ``) it doesn't
    give are worked out from its call and named in ``APP_LOGLAB_FROM_CALL``,
    except those the contest's exchange receives.
    """
    _require(conn, who, Permission.LOG)
    store = LogStore(conn)
    record = _record(body.fields)
    held: tuple[uuid.UUID, Reservation] | None = None
    received: frozenset[str] = frozenset()
    if body.operation is not None:
        made = _made({f.name.upper(): f.value for f in reversed(record.fields)})
        found, station, op = _station(conn, who, body.operation, made)
        _require_limits(op, found, record)
        if body.serial is not None:
            reservation = _serial_for(conn, found, op, body.serial, record)
            station = replace(station, serial=reservation.number)
            held = (op.id, reservation)
        record = stamp(record, found, station)
        received = _received(found)
    elif body.serial is not None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "a serial number goes only with a QSO logged in an operation",
        )
    record = _with_place(conn, record, received)
    # The QSO and its serial number are kept together or not at all (Principle XIV).
    with conn.transaction():
        if body.id is None:
            version, created = store.create_qso(record, actor=who, note=body.note), True
        else:
            version, created = store.enter_qso(record, actor=who, qso_id=body.id, note=body.note)
        if held is not None:
            SerialEngine(conn).commit(held[0], held[1].attempt, version.qso_id, actor=who)
    if not created:
        response.status_code = status.HTTP_200_OK
    sync.wake()
    return _written(version, created=created)


def _serial_for(
    conn: Conn, found: Overlay, op: Operation, attempt: uuid.UUID, record: Record
) -> Reservation:
    """The reserved serial number a new QSO in ``op`` is logged with.

    The number must still be open (not abandoned, not used by another QSO),
    and the QSO must be on what the number was reserved for: a 20 m number
    is never logged on 40 m, where it could repeat one of 40 m's own.
    """
    if found.exchange is None or not found.exchange.numbered(op.sent):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{op.name} doesn't send serial numbers",
        )
    reservation = SerialEngine(conn).get(op.id, attempt)
    if reservation is None:
        raise ReservationNotFoundError(f"no serial number is held for attempt {attempt}")
    fields = _fields_of(record)
    try:
        scope = scope_of(found, fields, position=reservation.position, when=reservation.reserved_at)
    except ScopeError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    if scope != reservation.scope:
        msg = (
            f"number {reservation.number} was handed out for {reservation.scope}, "
            f"but the QSO is for {scope}"
        )
        raise HTTPException(status.HTTP_409_CONFLICT, msg)
    typed = fields.get("STX", "").strip()
    if typed and typed.lstrip("0") != str(reservation.number):
        msg = f"the QSO says {typed} was sent, but its serial number is {reservation.number}"
        raise HTTPException(status.HTTP_409_CONFLICT, msg)
    return reservation


def _serial_out(r: Reservation) -> SerialOut:
    return SerialOut(
        attempt=r.attempt,
        scope=r.scope,
        number=r.number,
        position=r.position,
        reserved_at=r.reserved_at,
        state=r.state,
        qso_id=r.qso_id,
        reason=r.reason,
    )


def _numbered(conn: Conn, who: Actor, operation_id: uuid.UUID) -> tuple[Overlay, Operation]:
    """The overlay and operation, refusing an operation that sends no serial numbers."""
    found, _, op = _station(conn, who, OperationRef(id=operation_id), hours=False)
    if found.exchange is None or not found.exchange.numbered(op.sent):
        raise HTTPException(status.HTTP_409_CONFLICT, f"{op.name} doesn't send serial numbers")
    return found, op


def _ask_fields(body: SerialAsk) -> dict[str, str]:
    fields: dict[str, str] = {}
    for name, value in (("BAND", body.band), ("MODE", body.mode), ("SUBMODE", body.submode)):
        if value:
            fields[name] = value
    return fields


@api.post("/operations/{operation_id}/serials")
def reserve_serials(
    operation_id: uuid.UUID, body: SerialAsk, who: Signed, conn: Conn
) -> list[SerialOut]:
    """Hand each QSO attempt the next serial number, or the one it already holds.

    The numbers come from the scope the contest's template sets (the whole
    operation, the band, the mode, the position or the period), worked out
    from the band and mode given and the signed-in position. A number is
    handed out once, ever (brian's rules, 2026-12-27).
    """
    _require(conn, who, Permission.LOG)
    found, op = _numbered(conn, who, operation_id)
    serial = found.exchange.serial if found.exchange is not None else None
    allowed = 1 + (serial.blocks if serial is not None else 0)
    if len(body.attempts) > allowed:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{op.name} hands out at most {allowed} number(s) at a time",
        )
    try:
        scope = scope_of(found, _ask_fields(body), position=who.station, when=datetime.now(UTC))
    except ScopeError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    engine = SerialEngine(conn)
    return [_serial_out(engine.reserve(op.id, a, scope, actor=who)) for a in body.attempts]


@api.get("/operations/{operation_id}/serials")
def serial_status(operation_id: uuid.UUID, who: Signed, conn: Conn) -> SerialStatusOut:
    """Whether the operation numbers its QSOs, its counters, and every number handed out."""
    _require(conn, who, Permission.VIEW)
    op = OperationStore(conn).get(operation_id)
    found = _find(conn, op.overlay)
    serial = found.exchange.serial if found is not None and found.exchange is not None else None
    numbered = found is not None and found.exchange is not None and found.exchange.numbered(op.sent)
    engine = SerialEngine(conn)
    return SerialStatusOut(
        numbered=numbered,
        scope=serial.scope if serial is not None and numbered else None,
        blocks=serial.blocks if serial is not None and numbered else 0,
        counters=[
            SerialCounterOut(scope=c.scope, next_number=c.next_number)
            for c in engine.counters(op.id)
        ],
        numbers=[_serial_out(r) for r in engine.reservations(op.id)],
    )


@api.get("/operations/{operation_id}/serials/next")
def peek_serial(
    operation_id: uuid.UUID,
    who: Signed,
    conn: Conn,
    band: Annotated[Band | None, Query()] = None,
    mode: Annotated[ModeName | None, Query()] = None,
) -> SerialNextOut:
    """The number this position would be handed next; nothing is reserved."""
    _require(conn, who, Permission.VIEW)
    found, op = _numbered(conn, who, operation_id)
    ask = SerialAsk(attempts=[uuid.uuid4()], band=band, mode=mode)
    try:
        scope = scope_of(found, _ask_fields(ask), position=who.station, when=datetime.now(UTC))
    except ScopeError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    return SerialNextOut(scope=scope, number=SerialEngine(conn).peek(op.id, scope))


@api.get("/operations/{operation_id}/serials/audit")
def serial_audit(operation_id: uuid.UUID, who: Signed, conn: Conn) -> list[SerialEventOut]:
    """Every step of every serial number of the operation, in the order it happened."""
    _require(conn, who, Permission.VIEW)
    op = OperationStore(conn).get(operation_id)
    return [_serial_event_out(e) for e in SerialEngine(conn).audit(op.id)]


def _serial_event_out(e: SerialEvent) -> SerialEventOut:
    return SerialEventOut(
        attempt=e.attempt,
        scope=e.scope,
        number=e.number,
        position=e.position,
        kind=e.kind,
        at=e.at,
        operator=e.operator,
        qso_id=e.qso_id,
        reason=e.reason,
    )


@api.get("/operations/{operation_id}/serials/{attempt}")
def get_serial(operation_id: uuid.UUID, attempt: uuid.UUID, who: Signed, conn: Conn) -> SerialOut:
    """The serial number a QSO attempt holds, for a position that restarted or reconnected."""
    _require(conn, who, Permission.VIEW)
    found = SerialEngine(conn).get(operation_id, attempt)
    if found is None:
        raise ReservationNotFoundError(f"no serial number is held for attempt {attempt}")
    return _serial_out(found)


@api.post("/operations/{operation_id}/serials/{attempt}/transmitted")
def serial_transmitted(
    operation_id: uuid.UUID, attempt: uuid.UUID, who: Signed, conn: Conn
) -> SerialOut:
    """Record that the number may have gone out on the air."""
    _require(conn, who, Permission.LOG)
    return _serial_out(SerialEngine(conn).mark_transmitted(operation_id, attempt, actor=who))


@api.post("/operations/{operation_id}/serials/{attempt}/abandon")
def abandon_serial(
    operation_id: uuid.UUID, attempt: uuid.UUID, body: SerialAbandon, who: Signed, conn: Conn
) -> SerialOut:
    """Retire the number for good: it is never handed out again (it may have been sent)."""
    _require(conn, who, Permission.LOG)
    reason = body.reason
    return _serial_out(SerialEngine(conn).abandon(operation_id, attempt, actor=who, reason=reason))


def _contact(record: Record) -> tuple[str, datetime, str, str] | None:
    """What makes two records the same contact (as :meth:`LogStore.already_logged` decides)."""
    fields = {f.name.upper(): f.value for f in reversed(record.fields)}
    call = fields.get("CALL", "").strip().upper()
    made = _made(fields)
    if not call or made is None:
        return None
    return (
        call,
        made,
        fields.get("BAND", "").strip().lower(),
        fields.get("MODE", "").strip().upper(),
    )


def _in_operation(
    conn: Conn, who: Actor, ref: OperationRef, records: list[Record], out: AdifImportOut
) -> list[Record]:
    """The records made during the operation's hours, each with the operation's fields added."""
    found, station, op = _station(conn, who, ref, hours=False)
    kept: list[Record] = []
    for record in records:
        made = _made({f.name.upper(): f.value for f in reversed(record.fields)})
        if made is None:
            out.no_time += 1
        elif not op.open_at(made):
            out.outside_hours += 1
        elif _off_limits(op, found, _fields_of(record)) is not None:
            out.outside_limits += 1
        else:
            kept.append(stamp(record, found, station))
    return kept


def _not_yet_logged(store: LogStore, records: list[Record], out: AdifImportOut) -> list[Record]:
    """The records that are not in the log yet, each contact once."""
    new: list[Record] = []
    seen: set[tuple[str, datetime, str, str]] = set()
    for record, match in zip(records, store.already_logged(records), strict=True):
        if match is not None:
            if match.deleted:
                out.already_deleted += 1
            else:
                out.already_logged += 1
            continue
        contact = _contact(record)
        if contact is not None:
            if contact in seen:
                out.repeated += 1
                continue
            seen.add(contact)
        new.append(record)
    return new


@api.post("/imports", status_code=status.HTTP_201_CREATED)
def import_adif(
    body: AdifImportIn, who: Signed, conn: Conn, response: Response, sync: Sync
) -> AdifImportOut:
    """Take in the QSOs of an ADIF file that the log does not already have.

    A QSO already in the log (the same call, band and mode in the same UTC
    minute) is left alone, so a program's log file can be taken in again and
    again and only its new QSOs are added (Principle XV). One that was
    deleted stays deleted (Principle VII). Every field of every QSO taken in
    is kept as the file has it (Principle IV); the import as a whole is one
    audited change (Principle VII), all or nothing (Principle XIV).
    """
    _require(conn, who, Permission.LOG)
    try:
        data = base64.b64decode(body.data_base64, validate=True)
    except binascii.Error as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "the file is not base64"
        ) from error
    try:
        parsed = parse_adi(data)
    except AdiParseError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{body.file_name} is not an ADIF file LabLog can read: {error}",
        ) from error
    warnings = [
        f"{'header' if w.record is None else f'QSO {w.record}'}"
        f"{f' {w.field}' if w.field else ''}: {w.message}"
        for w in parsed.warnings[:MAX_IMPORT_WARNINGS]
    ]
    records = list(parsed.document.records)
    out = AdifImportOut(
        file_name=body.file_name,
        records=len(records),
        import_id=None,
        added=0,
        already_logged=0,
        already_deleted=0,
        repeated=0,
        outside_hours=0,
        outside_limits=0,
        no_time=0,
        already_imported=None,
        warnings=warnings,
    )
    sha256 = hashlib.sha256(data).hexdigest()
    store = LogStore(conn)
    with conn.transaction():
        out.already_imported = store.import_of_file(sha256)
        if out.already_imported is not None:
            response.status_code = status.HTTP_200_OK
            return out
        if body.operation is not None:
            records = _in_operation(conn, who, body.operation, records, out)
        new = _not_yet_logged(store, records, out)
        if new:
            try:
                summary = store.import_document(
                    AdifDocument(parsed.document.header, tuple(new)),
                    file_name=body.file_name,
                    file_sha256=sha256,
                    actor=who,
                    note=body.note,
                )
            except DuplicateImportError as error:  # imported meanwhile, from another workstation
                raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
            out.import_id = summary.import_id
            out.added = len(summary.qso_ids)
    if not new:
        response.status_code = status.HTTP_200_OK
    sync.wake()
    return out


# -- Exporting ----------------------------------------------------------------


def _file_name(text: str, ending: str) -> str:
    """A plain file name made from ``text``."""
    return (re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-") or "log") + ending


@api.get(
    "/exports/adif",
    response_class=Response,
    responses={200: {"content": {"text/plain": {}}}},
)
def export_adif(who: Signed, conn: Conn, query: Annotated[ExportQuery, Query()]) -> Response:
    """The log, one operation, or the operator's own QSOs as an ADIF (.adi) file.

    Every field of every QSO is written as the log holds it (Principle IV);
    deleted QSOs are left out.
    """
    _require(conn, who, Permission.VIEW)
    now = datetime.now(UTC)
    what, name = "the whole log", "LabLog"
    if query.operation is not None:
        op = OperationStore(conn).get(query.operation)
        what, name = op.name, f"{op.station_call} {op.name}"
    if query.mine:
        what, name = f"{who.operator}'s QSOs in {what}", f"{name} {who.operator}"
    document = LogStore(conn).export_log(
        export_header(what, now),
        QsoFilter(operation=query.operation, operator=who.operator if query.mine else None),
    )
    file_name = _file_name(f"{name} {now:%Y%m%d}", ".adi")
    return Response(
        write_adi(document),
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{file_name}"',
            "X-LabLog-QSOs": str(len(document.records)),
        },
    )


def _sent_facts(op: Operation, found: Overlay | None) -> list[str]:
    """What an operation's report says under its title."""
    facts: list[str] = []
    if found is not None and found.name.casefold() not in op.name.casefold():
        facts.append(found.name)
    keys = [p.key for p in found.exchange.sent] if found is not None and found.exchange else []
    sent = " ".join(op.sent[k] for k in keys if op.sent.get(k))
    if sent:
        facts.append(f"Exchange sent: {sent}")
    if op.gota_call:
        facts.append(f"GOTA station: {op.gota_call}")
    return facts


@api.get(
    "/exports/pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def export_pdf(who: Signed, conn: Conn, query: Annotated[PdfExportQuery, Query()]) -> Response:
    """An operation, the operator's own QSOs, or the whole log as a report to print or keep.

    ``report=stats`` has the totals, charts, a map and how the operators
    compare; ``report=log`` lists every QSO. Deleted QSOs are left out.
    What counts and what is a dupe is as the operation's stats have it;
    outside an operation every QSO counts. With ``mine`` in an operation the
    team's QSOs still decide what is a dupe, and there is no score.
    """
    _require(conn, who, Permission.VIEW)
    now = datetime.now(UTC)
    only = who.operator if query.mine else None
    log = LogStore(conn)
    op = found = None
    if query.operation is not None:
        op = OperationStore(conn).get(query.operation)
        found = _find(conn, op.overlay, include_retired=True)
        versions = log.operation_qsos(op.id)
    else:
        versions = log.find(QsoFilter(operator=only), limit=MAX_REPORT, sort="qso_start")
        if len(versions) == MAX_REPORT:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"the log is too long for one PDF ({MAX_REPORT:,} QSOs or more);"
                " export an operation, or use ADIF",
            )
    qsos = [
        ReportQso(
            _fields_of(v.record),
            v.qso_start,
            v.operator,
            station=record_place(v.record, mine=True),
            other=record_place(v.record),
        )
        for v in versions
    ]
    stats = operation_stats(
        found,
        [Logged(q.fields, q.qso_start, q.operator) for q in qsos],
        starts_at=op.starts_at if op is not None else None,
        ends_at=op.ends_at if op is not None else None,
        now=now,
        bands=op.bands if op is not None else None,
        modes=op.modes if op is not None else None,
        only=only,
    )
    if only is not None:
        qsos = [q for q in qsos if q.made_by == only.strip().upper()]
    if op is None:
        subject = Subject(
            title=f"{only}'s QSOs" if only is not None else "The whole log",
            call=only or "",
        )
    else:
        facts = _sent_facts(op, found)
        goals = None
        if only is not None:
            facts.insert(0, f"Only the QSOs {only} made")
        elif found is not None and found.objectives:
            score = _objectives_out(conn, who, op)
            goals = Goals(
                points=score.points,
                multiplier=score.om + 1,
                score=score.score,
                all=tuple(Goal(o.name, o.multiplier, o.earned) for o in score.objectives),
            )
        subject = Subject(
            title=op.name,
            call=op.station_call,
            facts=tuple(facts),
            overlay=found,
            starts_at=op.starts_at,
            ends_at=op.ends_at,
            practice=op.practice,
            station_call=op.station_call,
            goals=goals,
        )
    whose = only if op is not None else None
    name = " ".join(filter(None, (subject.call, subject.title, whose)))
    file_name = _file_name(f"{name} {now:%Y%m%d} {query.report}", ".pdf")
    return Response(
        write_log_report(subject, qsos, stats.standings, now)
        if query.report == "log"
        else write_stats_report(subject, qsos, stats, now),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{file_name}"',
            "X-LabLog-QSOs": str(len(qsos)),
        },
    )


def _contest_of(conn: Conn, op: Operation) -> tuple[Overlay, Cabrillo]:
    """The contest an operation is, and how its Cabrillo file is written."""
    found = _find(conn, op.overlay, include_retired=True)
    layout = layout_of(found) if found is not None else None
    if found is None or layout is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{op.name} is not a contest, so it has no Cabrillo file; export it as ADIF",
        )
    return found, layout


@api.get("/operations/{operation_id}/cabrillo")
def cabrillo_form(operation_id: uuid.UUID, who: Signed, conn: Conn) -> CabrilloFormOut:
    """What the entrant is asked before an operation's Cabrillo file is written."""
    _require(conn, who, Permission.VIEW)
    op = OperationStore(conn).get(operation_id)
    found, layout = _contest_of(conn, op)
    return CabrilloFormOut(
        operation=op.id,
        contest=found.contest_id or "",
        station_call=op.station_call,
        gota_call=op.gota_call,
        location=op.sent.get(layout.location) if layout.location is not None else None,
        claimed_score=_objectives_out(conn, who, op).score if found.objectives else None,
        categories=list(layout.categories),
        sends_report=any("RST_SENT" in c.fields for c in layout.sent),
        submit=layout.submit,
        notes=list(layout.notes),
    )


@api.post("/operations/{operation_id}/cabrillo")
def write_cabrillo_file(
    operation_id: uuid.UUID, body: CabrilloIn, who: Signed, conn: Conn
) -> CabrilloOut:
    """An operation's log as a Cabrillo file, to send to the contest's sponsor.

    Nothing is sent anywhere, and nothing in the log changes. A QSO that
    can't be entered as it stands is an ``X-QSO`` line, and is listed in
    ``problems`` with why.
    """
    _require(conn, who, Permission.VIEW)
    op = OperationStore(conn).get(operation_id)
    found, _ = _contest_of(conn, op)
    if body.gota and op.gota_call is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"the operation {op.name} has no GOTA call"
        )
    call = op.gota_call if body.gota and op.gota_call else op.station_call
    try:
        made = write_cabrillo(
            found,
            Entered(op.sent, op.starts_at, op.ends_at, op.bands, op.modes, op.practice),
            [
                LoggedQso(v.qso_id, _fields_of(v.record), v.qso_start, v.operator)
                for v in LogStore(conn).operation_qsos(op.id)
            ],
            CabrilloEntry(
                call=call,
                location=body.location,
                categories=body.categories,
                claimed_score=body.claimed_score,
                club=body.club,
                name=body.name,
                email=body.email,
                address=tuple(body.address),
                comments=body.comments,
                fill_reports=body.fill_reports,
            ),
        )
    except CabrilloError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    return CabrilloOut(
        # Winter Field Day takes only a file named after the callsign.
        file_name=_file_name(call, ".log"),
        text=made.text,
        qsos=made.qsos,
        left_out=made.left_out,
        problems=[
            CabrilloProblemOut(
                qso_id=p.qso_id,
                call=p.call,
                qso_start=p.qso_start,
                message=p.message,
                left_out=p.left_out,
                fields=list(p.fields),
            )
            for p in made.problems
        ],
        notes=list(made.notes),
    )


@api.put("/qsos/{qso_id}")
def edit_qso(qso_id: uuid.UUID, body: QsoEdit, who: Signed, conn: Conn, sync: Sync) -> QsoWritten:
    """Replace a QSO's fields as a new version; refused if it changed since ``base_version``.

    A QSO in an operation can't be moved onto a band or mode the operation
    does not take. One already on such a band or mode, logged before the
    operation's bands and modes were narrowed, can still be edited otherwise.

    With a new call or state, the country and zones LabLog had worked out from
    the call are worked out again; one the operator changes is theirs.
    """
    _require(conn, who, Permission.LOG)
    record = _record(body.fields)
    _edit_within_limits(conn, qso_id, record)
    record, again = settle_edit(LogStore(conn).current(qso_id).record, record)
    if again:
        record = _with_place(conn, record, set(PLACE_FIELDS) - again)
    version = LogStore(conn).edit_qso(
        qso_id,
        record,
        actor=who,
        base_version=body.base_version,
        note=body.note,
    )
    sync.wake()
    return _written(version)


def _edit_within_limits(conn: Conn, qso_id: uuid.UUID, record: Record) -> None:
    """Refuse an edit that moves a QSO onto a band or mode its operation does not take."""
    fields = _fields_of(record)
    named = fields.get(OPERATION_FIELD, "").strip().lower()
    try:
        op = OperationStore(conn).get(uuid.UUID(named)) if named else None
    except (ValueError, OperationNotFoundError):
        return  # no such operation: the log's own checks answer for it
    found = None if op is None else _find(conn, op.overlay, include_retired=True)
    if op is None or found is None:
        return
    why = _off_limits(op, found, fields)
    if why is None:
        return
    before = _fields_of(LogStore(conn).current(qso_id).record)
    stayed = before.get(OPERATION_FIELD, "").strip().lower() == named and (
        band_of(before),
        mode_of(before),
    ) == (band_of(fields), mode_of(fields))
    if not stayed:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, why)


@api.post("/qsos/{qso_id}/delete")
def delete_qso(
    qso_id: uuid.UUID, body: QsoChange, who: Signed, conn: Conn, sync: Sync
) -> QsoWritten:
    """Mark a QSO deleted. Its fields and history are kept; restore brings it back."""
    _require(conn, who, Permission.LOG)
    written = _written(LogStore(conn).delete_qso(qso_id, actor=who, note=body.note))
    sync.wake()
    return written


@api.post("/qsos/{qso_id}/restore")
def restore_qso(
    qso_id: uuid.UUID, body: QsoChange, who: Signed, conn: Conn, sync: Sync
) -> QsoWritten:
    """Recover a deleted QSO."""
    _require(conn, who, Permission.LOG)
    written = _written(LogStore(conn).restore_qso(qso_id, actor=who, note=body.note))
    sync.wake()
    return written


def _callbook(request: Request, conn: Conn) -> Callbook:
    link: Link = request.app.state.qrz
    return Callbook(conn, link)


Books = Annotated[Callbook, Depends(_callbook)]


def _lookup_out(result: LookupResult) -> LookupOut:
    entry = result.entry
    return LookupOut(
        status=result.status.value,
        call=result.call,
        name=None if entry is None else entry.name,
        qth=None if entry is None else entry.qth,
        state=None if entry is None else entry.state,
        country=None if entry is None else entry.country,
        grid=None if entry is None else entry.grid,
        photo=entry is not None and entry.image is not None,
        bio=entry is not None and entry.bio,
        cached=result.cached,
        fetched_at=result.fetched_at,
        message=result.message,
        sources=list(result.sources),
        license_class=None if result.license is None else result.license.license_class,
        license_expires=None if result.license is None else result.license.expires,
    )


@api.get("/lookup")
def lookup(
    who: Signed, conn: Conn, books: Books, query: Annotated[LookupQuery, Query()]
) -> LookupOut:
    """Who and where a call is: the US and Canadian license lists, then QRZ.com.

    Always answers 200; ``status`` says whether anything was found. The license
    lists answer with no internet; QRZ.com, with the operator's login, fills in
    what they lack (Principle VI). A call is fetched from QRZ.com once and
    kept; ``refresh`` fetches it again.
    """
    _require(conn, who, Permission.VIEW)
    return _lookup_out(books.lookup(who, query.call.upper(), refresh=query.refresh))


@api.get("/place")
def place(who: Signed, conn: Conn, query: Annotated[CallPlaceQuery, Query()]) -> CallPlaceOut:
    """The country, CQ zone and ITU zone a call is in, worked out from the call.

    It works with no internet. It is an inference: a client shows it as one,
    and never as something the station sent (Principle XX).
    """
    _require(conn, who, Permission.VIEW)
    call = query.call.upper()
    found = _where(conn, call, query.state)
    table = country_file()
    return CallPlaceOut(
        call=call,
        dxcc=None if found is None else found.dxcc,
        country=None if found is None else found.country,
        continent=None if found is None else found.continent,
        cq_zone=None if found is None else found.cq_zone,
        itu_zone=None if found is None else found.itu_zone,
        basis=None if found is None else found.basis,
        source=table.source,
        released=date.fromisoformat(table.released),
    )


def _bio_out(result: BioResult) -> BioOut:
    return BioOut(
        status=result.status.value,
        call=result.call,
        text=result.text,
        fetched_at=result.fetched_at,
        message=result.message,
    )


@api.get("/lookup/bio")
def lookup_bio(
    who: Signed, conn: Conn, books: Books, query: Annotated[LookupQuery, Query()]
) -> BioOut:
    """The biography a call wrote on QRZ.com, as plain text, once the call has been looked up.

    Always answers 200. Only the words are kept, never the page's markup
    (Principle XII). It is fetched once and kept (Principle VI); ``refresh``
    fetches it again.
    """
    _require(conn, who, Permission.VIEW)
    return _bio_out(books.biography(who, query.call.upper(), refresh=query.refresh))


@api.get(
    "/lookup/photo",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}, "image/png": {}}}, 404: {}},
)
def lookup_photo(
    who: Signed, conn: Conn, books: Books, query: Annotated[LookupQuery, Query()]
) -> Response:
    """The call's photo from QRZ.com, once the call has been looked up; 404 if there is none.

    Only a JPEG, PNG, GIF or WebP picture is ever served. It is fetched once
    and kept (Principle VI), so it shows with no internet; ``refresh``
    fetches it again.
    """
    _require(conn, who, Permission.VIEW)
    photo = books.photo(query.call.upper(), refresh=query.refresh)
    if photo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no photo of {query.call.upper()}")
    return Response(photo.content, media_type=photo.content_type)


_LOGIN_MESSAGE: Final = {
    None: "Saved. QRZ.com accepted your login.",
    LookupStatus.LOGIN_FAILED: "Saved, but QRZ.com refused this username and password.",
    LookupStatus.UNREACHABLE: "Saved. QRZ.com can't be reached right now to check it.",
}


@api.get("/callbook/qrz")
def get_qrz_login(who: Signed, books: Books) -> QrzLoginOut:
    """The QRZ.com username the signed-in operator saved, if any."""
    saved = books.login_name(who)
    if saved is None:
        return QrzLoginOut(
            username=None, status=None, checked=False, message="QRZ.com is not set up."
        )
    username, checked = saved
    message = f"Using QRZ.com as {username}."
    if not checked:
        message += " QRZ.com has not accepted this login yet."
    return QrzLoginOut(username=username, status=None, checked=checked, message=message)


@api.put("/callbook/qrz")
def put_qrz_login(body: QrzLoginIn, who: Signed, books: Books) -> QrzLoginOut:
    """Save the signed-in operator's QRZ.com login, and try it if QRZ.com can be reached."""
    result = books.save_login(who, body.username, body.password)
    return QrzLoginOut(
        username=body.username,
        status=None if result.status is None else result.status.value,
        checked=result.status is None,
        message=_login_message(result),
    )


def _login_message(result: LoginCheck) -> str:
    """What to tell the operator, in QRZ.com's own words where it gave any."""
    message = _LOGIN_MESSAGE[result.status]
    if result.status is LookupStatus.LOGIN_FAILED:
        reason = result.note or "no reason given"
        return (
            f"{message} QRZ.com said: {reason}. The username is your callsign, not your"
            " email address, and the password is the one you sign in to qrz.com with."
        )
    if result.note:
        message += f" QRZ.com said: {result.note}"
    return message


@api.delete("/callbook/qrz", status_code=status.HTTP_204_NO_CONTENT)
def delete_qrz_login(who: Signed, books: Books) -> None:
    """Remove the signed-in operator's QRZ.com login."""
    books.remove_login(who)


def _profile_refresh_out(request: Request, conn: Conn) -> ProfileRefreshOut:
    refresher: ProfileRefresher = request.app.state.profiles
    setting = CallbookStore(conn).refresh_setting()
    last = refresher.last_report()
    return ProfileRefreshOut(
        mode=setting.mode,
        changed_by=setting.changed_by,
        changed_at=setting.changed_at,
        last_checked_at=None if last is None else last.at,
        network=None if last is None or last.network is None else last.network.value,
        message=None if last is None else last.message,
    )


@api.get("/callbook/refresh")
def get_profile_refresh(request: Request, who: Signed, conn: Conn) -> ProfileRefreshOut:
    """When the Engine re-checks kept QRZ.com profiles in the background, and how it last went."""
    _require(conn, who, Permission.VIEW)
    return _profile_refresh_out(request, conn)


@api.put("/callbook/refresh")
def put_profile_refresh(
    request: Request, body: ProfileRefreshIn, who: Signed, conn: Conn
) -> ProfileRefreshOut:
    """Set when kept QRZ.com profiles are re-checked (admins only), and check soon."""
    _require(conn, who, Permission.ADMIN)
    CallbookStore(conn).save_refresh_mode(who, body.mode)
    refresher: ProfileRefresher = request.app.state.profiles
    refresher.wake()
    return _profile_refresh_out(request, conn)


@api.get("/callbook/cleanup")
def get_callbook_cleanup(
    who: Signed, conn: Conn, query: Annotated[CleanupQuery, Query()]
) -> CleanupOut:
    """How many kept QRZ.com lookups are of calls never logged, older than ``days`` (admins)."""
    _require(conn, who, Permission.ADMIN)
    count = CallbookStore(conn).unlogged(CALLBOOK_SOURCE, timedelta(days=query.days))
    return CleanupOut(
        days=query.days,
        calls=count.entries,
        photos_and_bios=count.media,
        bytes=count.media_bytes,
    )


@api.post("/callbook/cleanup")
def post_callbook_cleanup(body: CleanupIn, who: Signed, conn: Conn) -> CleanupDone:
    """Clear kept QRZ.com lookups of calls never logged, older than ``days`` (admins).

    Only the lookup cache goes; a call in any QSO, deleted ones too, is kept,
    and the log is never touched. A cleared call is fetched again if typed.
    """
    _require(conn, who, Permission.ADMIN)
    removed = CallbookStore(conn).forget_unlogged(CALLBOOK_SOURCE, timedelta(days=body.days))
    return CleanupDone(days=body.days, removed=removed)


_CREDIT: Final = {Source.FCC: FCC_CREDIT, Source.ISED: ISED_CREDIT}


@api.get("/licenses")
def get_licenses(request: Request, who: Signed, conn: Conn) -> LicensesOut:
    """How current the US (FCC) and Canadian (ISED) license lists are (Principle VI)."""
    _require(conn, who, Permission.VIEW)
    refresher: Refresher = request.app.state.licenses
    report = refresher.last_report()
    problems = [] if report is None else report.problems
    return LicensesOut(
        sources=[
            LicenseSourceOut(
                source=state.source.value,
                country=COUNTRY[state.source],
                calls=state.calls,
                published=state.full_published,
                imported=state.full_imported,
                changes_published=state.daily_published,
                changes_imported=state.daily_imported,
                credit=_CREDIT[state.source],
            )
            for state in LicenseStore(conn).states()
        ],
        problem=problems[0] if problems else None,
    )


@api.post("/licenses/refresh", status_code=status.HTTP_202_ACCEPTED)
def refresh_licenses(request: Request, who: Signed, conn: Conn) -> None:
    """Check for newer license lists now, in the background (admins only)."""
    _require(conn, who, Permission.ADMIN)
    refresher: Refresher = request.app.state.licenses
    refresher.wake()


def _park_out(park: Park) -> ParkOut:
    return ParkOut(
        reference=park.reference,
        name=park.name,
        active=park.active,
        locations=[] if park.locations is None else park.locations.split(","),
        latitude=park.latitude,
        longitude=park.longitude,
        grid=park.grid,
    )


ParkSearch = Annotated[str, Query(min_length=1, max_length=100)]


@api.get("/parks")
def search_parks(who: Signed, conn: Conn, q: ParkSearch, limit: int = 20) -> ParksOut:
    """Parks whose reference or name matches ``q``, from the local list (Principle V)."""
    _require(conn, who, Permission.VIEW)
    return ParksOut(parks=[_park_out(p) for p in ParkStore(conn).search(q, limit)])


@api.get("/parks/{reference}")
def get_park(who: Signed, conn: Conn, reference: str) -> ParkOut:
    """One park by its reference, like ``US-1234``; 404 if the local list does not have it."""
    _require(conn, who, Permission.VIEW)
    park = ParkStore(conn).find(reference)
    if park is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such park in the park list")
    return _park_out(park)


@api.get("/park-list")
def get_park_list(request: Request, who: Signed, conn: Conn) -> ParkListOut:
    """How current the POTA park list is (Principle VI)."""
    _require(conn, who, Permission.VIEW)
    refresher: Refresher = request.app.state.licenses
    report = refresher.last_report()
    problems = [] if report is None else report.park_problems
    state = ParkStore(conn).state()
    return ParkListOut(
        parks=state.parks,
        published=state.published,
        imported=state.imported,
        problem=problems[0] if problems else None,
        credit=PARKS_CREDIT,
    )


@api.post("/park-list/refresh", status_code=status.HTTP_202_ACCEPTED)
def refresh_park_list(request: Request, who: Signed, conn: Conn) -> None:
    """Check for a newer park list now, in the background (admins only)."""
    _require(conn, who, Permission.ADMIN)
    refresher: Refresher = request.app.state.licenses
    refresher.wake()


def _lotw(request: Request, conn: Conn) -> Lotw:
    link: LotwLink = request.app.state.lotw
    return Lotw(conn, link, f"LabLog Engine {__version__}")


LotwService = Annotated[Lotw, Depends(_lotw)]


def _setup_out(setup: Setup) -> LotwSetupOut:
    cert = setup.certificate
    location = setup.location
    if cert is None:
        message = "LoTW is not set up."
    elif location is None:
        message = f"Certificate for {cert.call} saved. Add your station location to send QSOs."
    elif setup.batch is not None:
        n = setup.batch.count
        message = (
            f"Batch {setup.batch.id} ({n} QSO{'' if n == 1 else 's'}) is waiting for your review."
        )
    else:
        waiting = setup.waiting
        message = (
            f"Nothing is waiting to go to LoTW as {cert.call}."
            if waiting == 0
            else f"{waiting} QSO{'' if waiting == 1 else 's'} waiting to go to LoTW as {cert.call}."
        )
    return LotwSetupOut(
        certificate=None
        if cert is None
        else LotwCertificateOut(
            call=cert.call,
            dxcc=cert.dxcc,
            entity=cert.entity,
            qso_first=cert.qso_first,
            qso_last=cert.qso_last,
            expires=cert.expires,
        ),
        username=setup.username,
        location=None
        if location is None
        else LotwLocationModel(
            grid=location.grid,
            ituz=location.ituz,
            cqz=location.cqz,
            us_state=location.us_state,
            us_county=location.us_county,
            ca_province=location.ca_province,
        ),
        waiting=setup.waiting,
        qsl_since=setup.qsl_since,
        problem=setup.problem,
        message=setup.problem or message,
        batch=None if setup.batch is None else _batch_out(setup.batch),
    )


def _batch_out(batch: LotwBatch, qsos: tuple[BatchQso, ...] | None = None) -> LotwBatchOut:
    return LotwBatchOut(
        id=batch.id,
        station_call=batch.station_call,
        state=batch.state,
        prepared_at=batch.prepared_at,
        finished_at=batch.finished_at,
        answer=batch.answer,
        count=batch.count,
        sent=batch.sent,
        qsos=None
        if qsos is None
        else [
            LotwBatchQsoOut(
                id=q.qso_id,
                version=q.version,
                call=q.call,
                qso_start=q.qso_start,
                band=q.band,
                mode=q.mode,
                sent=q.sent,
            )
            for q in qsos
        ],
    )


def _skipped_out(skipped: tuple[Skipped, ...]) -> list[LotwSkippedOut]:
    return [LotwSkippedOut(id=s.qso_id, call=s.call, reason=s.reason) for s in skipped]


@api.get("/lotw")
def get_lotw(who: Signed, lotw: LotwService) -> LotwSetupOut:
    """The signed-in operator's LoTW set-up, and how many QSOs wait to be sent."""
    return _setup_out(lotw.setup(who))


@api.get("/lotw/places")
def get_lotw_places(who: Signed) -> LotwPlacesOut:
    """The US states and counties and Canadian provinces LoTW knows, with their zones."""
    del who  # signed in is enough
    t = lotw_tables()

    def out(place: Place) -> LotwPlaceOut:
        return LotwPlaceOut(
            code=place.code,
            name=place.name,
            zones=list(place.zones),
            counties=list(place.counties),
        )

    return LotwPlacesOut(
        us_states=[out(p) for p in t.us_states.values()],
        ca_provinces=[out(p) for p in t.ca_provinces.values()],
        source=t.source,
    )


@api.put("/lotw/certificate")
def put_lotw_certificate(body: LotwCertificateIn, who: Signed, lotw: LotwService) -> LotwSetupOut:
    """Save the operator's callsign certificate, after checking it opens with its password."""
    try:
        p12 = base64.b64decode(body.p12_base64, validate=True)
    except binascii.Error as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "the certificate file is not base64"
        ) from error
    try:
        lotw.save_certificate(who, p12, body.password)
    except CertificateError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    return _setup_out(lotw.setup(who))


@api.put("/lotw/login")
def put_lotw_login(body: LotwLoginIn, who: Signed, lotw: LotwService) -> LotwSetupOut:
    """Save the operator's LoTW website login, for fetching confirmations."""
    lotw.save_login(who, body.username, body.password)
    return _setup_out(lotw.setup(who))


@api.put("/lotw/location")
def put_lotw_location(body: LotwLocationModel, who: Signed, lotw: LotwService) -> LotwSetupOut:
    """Save the station location LoTW records with each upload."""
    try:
        lotw.save_location(who, body.model_dump())
    except LocationError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    return _setup_out(lotw.setup(who))


@api.delete("/lotw", status_code=status.HTTP_204_NO_CONTENT)
def delete_lotw(who: Signed, lotw: LotwService) -> None:
    """Remove the operator's whole LoTW set-up: certificate, login and location."""
    lotw.remove(who)


@api.post("/lotw/batches")
def lotw_prepare(who: Signed, conn: Conn, lotw: LotwService) -> LotwPrepareOut:
    """Gather the operator's waiting QSOs into a batch for review. Nothing is sent.

    Always answers 200; ``status`` says what happened. While a batch waits for
    review, this answers with it rather than making another.
    """
    _require(conn, who, Permission.LOG)
    result = lotw.prepare(who)
    batch = None
    if result.batch is not None:
        found = lotw.batch(who, result.batch.id)
        batch = None if found is None else _batch_out(*found)
    return LotwPrepareOut(
        status=result.outcome.value,
        batch=batch,
        skipped=_skipped_out(result.skipped),
        remaining=result.remaining,
        message=result.message,
    )


@api.get("/lotw/batches")
def lotw_batches(who: Signed, lotw: LotwService) -> list[LotwBatchOut]:
    """The operator's latest LoTW batches, newest first."""
    return [_batch_out(b) for b in lotw.batches(who)]


@api.get("/lotw/batches/{batch_id}")
def lotw_batch(batch_id: int, who: Signed, lotw: LotwService) -> LotwBatchOut:
    """One of the operator's LoTW batches, with its QSOs as they were when prepared."""
    found = lotw.batch(who, batch_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"you have no LoTW batch {batch_id}")
    return _batch_out(*found)


@api.post("/lotw/batches/{batch_id}/send")
def lotw_send(batch_id: int, who: Signed, conn: Conn, lotw: LotwService) -> LotwUploadOut:
    """Sign the QSOs in the operator's reviewed batch and send them to LoTW.

    Always answers 200; ``status`` says what happened. QSOs LoTW took get
    ``LOTW_QSL_SENT`` ``Y``, as a new audited version (Principle VII). A QSO
    changed since the batch was prepared is not sent.
    """
    _require(conn, who, Permission.LOG)
    result = lotw.release(who, batch_id)
    return LotwUploadOut(
        status=result.outcome.value,
        sent=result.sent,
        skipped=_skipped_out(result.skipped),
        remaining=result.remaining,
        message=result.message,
    )


@api.post("/lotw/batches/{batch_id}/cancel")
def lotw_cancel(batch_id: int, who: Signed, conn: Conn, lotw: LotwService) -> LotwBatchOut:
    """Cancel the operator's batch waiting for review; its QSOs keep waiting. Nothing is sent."""
    _require(conn, who, Permission.LOG)
    if not lotw.cancel(who, batch_id):
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"LoTW batch {batch_id} is not waiting for review"
        )
    found = lotw.batch(who, batch_id)
    assert found is not None  # noqa: S101 - it was just cancelled
    return _batch_out(*found)


@api.post("/lotw/download")
def lotw_download(who: Signed, conn: Conn, lotw: LotwService) -> LotwDownloadOut:
    """Fetch new confirmations from LoTW and mark the QSOs they confirm.

    Always answers 200; ``status`` says what happened. Confirmed QSOs get
    ``LOTW_QSL_RCVD`` ``Y``, as a new audited version (Principle VII).
    """
    _require(conn, who, Permission.LOG)
    result = lotw.download(who)
    return LotwDownloadOut(
        status=result.outcome.value,
        confirmed=result.confirmed,
        already=result.already,
        unmatched=result.unmatched,
        message=result.message,
    )


def _logbook_out(
    conn: psycopg.Connection[TupleRow], who: Actor, sync: LogbookSync
) -> QrzLogbookOut:
    store = LogbookStore(conn)
    book = store.mine(who)
    if book is None:
        return QrzLogbookOut(
            book_call=None,
            sent=0,
            waiting=0,
            refused=0,
            last_refusal=None,
            problem=None,
            message="QSOs are not being sent to a QRZ logbook.",
        )
    counts = store.counts(book)
    state = sync.state(book.book_call)
    problem = None if state is None else state.problem
    message = f"New QSOs for {book.book_call} go to its QRZ logbook: {counts.sent} sent"
    message += f", {counts.waiting} waiting." if counts.waiting else "."
    return QrzLogbookOut(
        book_call=book.book_call,
        sent=counts.sent,
        waiting=counts.waiting,
        refused=counts.refused,
        last_refusal=counts.last_refusal,
        problem=problem,
        message=message,
    )


@api.get("/logbook/qrz")
def get_qrz_logbook(who: Signed, conn: Conn, sync: Sync) -> QrzLogbookOut:
    """The QRZ logbook the operator's QSOs go to, and how many are sent or waiting."""
    return _logbook_out(conn, who, sync)


@api.put("/logbook/qrz")
def put_qrz_logbook(body: QrzLogbookIn, who: Signed, conn: Conn, sync: Sync) -> QrzLogbookOut:
    """Save the operator's QRZ logbook API key and check it if QRZ.com can be reached.

    QSOs entered from now on, for the logbook's callsign (the operator's own
    unless ``book_call`` names another, such as a club call), are sent to it.
    The key is saved even with no internet; QSOs wait until QRZ.com is reached.
    """
    book_call = (body.book_call or who.operator).upper()
    LogbookStore(conn).save(who, body.api_key, book_call)
    try:
        sync.client.status(body.api_key)
    except QrzKeyError as error:
        checked = f"Saved, but QRZ.com refused this API key: {error}"
    except (QrzUnreachableError, QrzReplyError):
        checked = "Saved. QRZ.com can't be reached right now to check it."
    else:
        checked = "Saved. QRZ.com accepted the API key."
    sync.wake()
    out = _logbook_out(conn, who, sync)
    return out.model_copy(update={"message": f"{checked} {out.message}"})


@api.delete("/logbook/qrz", status_code=status.HTTP_204_NO_CONTENT)
def delete_qrz_logbook(who: Signed, conn: Conn) -> None:
    """Stop sending the operator's QSOs to QRZ.com and forget the key."""
    LogbookStore(conn).remove(who)


_STATUS_FOR: Final[tuple[tuple[type[StoreError], int], ...]] = (
    (SignInError, status.HTTP_401_UNAUTHORIZED),
    (AgentKeyError, status.HTTP_401_UNAUTHORIZED),
    (NotSignedInError, status.HTTP_401_UNAUTHORIZED),
    (NotAuthorizedError, status.HTTP_403_FORBIDDEN),
    (QsoNotFoundError, status.HTTP_404_NOT_FOUND),
    (LabStockNotFoundError, status.HTTP_404_NOT_FOUND),
    (DecidedError, status.HTTP_409_CONFLICT),
    (LabStockMovedError, status.HTTP_409_CONFLICT),
    (LabProfileNotFoundError, status.HTTP_404_NOT_FOUND),
    (LabProfileMovedError, status.HTTP_409_CONFLICT),
    (OperationNotFoundError, status.HTTP_404_NOT_FOUND),
    (ReservationNotFoundError, status.HTTP_404_NOT_FOUND),
    (SerialConflictError, status.HTTP_409_CONFLICT),
    (QsoExistsError, status.HTTP_409_CONFLICT),
    (ArchivedError, status.HTTP_409_CONFLICT),
    (StaleVersionError, status.HTTP_409_CONFLICT),
    (LogbookTakenError, status.HTTP_409_CONFLICT),
)


def _store_error(_request: Request, error: Exception) -> JSONResponse:
    code = next(
        (code for kind, code in _STATUS_FOR if isinstance(error, kind)),
        status.HTTP_422_UNPROCESSABLE_CONTENT,
    )
    if isinstance(error, SignInError) and "too many" in str(error):
        code = status.HTTP_429_TOO_MANY_REQUESTS
    headers = {"WWW-Authenticate": "Bearer"} if code == status.HTTP_401_UNAUTHORIZED else {}
    return JSONResponse({"detail": str(error)}, status_code=code, headers=headers)


async def _security_headers(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    response = await call_next(request)
    if not request.url.path.startswith("/api/docs"):
        response.headers["Content-Security-Policy"] = _CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


# -- The application ----------------------------------------------------------


def create_app(  # noqa: PLR0913 - one stand-in for each outside service
    database: str,
    *,
    qrz_fetch: Callable[[str], bytes] = http_fetch,
    qrz_post: Callable[[str, bytes, str], bytes] = http_post,
    qrz_fetch_large: Callable[[str, int], bytes] = http_fetch_large,
    lotw_transport: Transport = https,
    license_downloads: Downloads | None = None,
    profile_network: Callable[[], NetworkSeen] = look_at_network,
    fieldlab: FieldLabBus | None = None,
    secure: SecureAddress | None = None,
    secure_url: str | None = None,
) -> FastAPI:
    """The Engine's API and web client, using the PostgreSQL database ``database``.

    ``qrz_fetch`` and ``qrz_post`` are how the Engine reaches QRZ.com's lookup
    and logbook services, ``qrz_fetch_large`` its biographies and photos,
    ``lotw_transport`` how it reaches LoTW, and ``license_downloads`` how it
    fetches the FCC and ISED license lists, and ``profile_network`` how it
    tells which network its internet comes through; tests give them stand-ins.
    ``fieldlab`` is FieldLab's MQTT bus, when the Engine runs there: its GPS
    fix is the station's home, and its gateway holds large downloads on a
    metered link. ``secure`` is what computers must trust for ``https://``,
    when the Engine answers there too, and ``secure_url`` the ``https://``
    address of a proxy in front of it that computers trust already.
    The QRZ logbook sender runs in the background once
    ``app.state.logbook.start()`` is called, the license lists are kept current
    once ``app.state.licenses.start()`` is, and kept QRZ.com profiles are
    re-checked once ``app.state.profiles.start()`` is. Clients hear of changes
    to the log once ``app.state.log_watch.start()`` is.
    """
    app = FastAPI(
        title="LabLog Engine",
        version=__version__,
        summary="The log, operators, and sign-in. Every client uses these operations.",
        license_info={"name": "AGPL-3.0-only", "url": f"{SOURCE}/blob/main/LICENSE"},
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
    )
    app.state.database = database
    app.state.qrz = Link(QrzClient(f"LabLog-{__version__}", qrz_fetch, qrz_fetch_large))
    app.state.profiles = ProfileRefresher(database, app.state.qrz, profile_network)
    app.state.lotw = LotwLink(LotwClient(lotw_transport))
    app.state.fieldlab = fieldlab
    app.state.secure = secure
    app.state.secure_url = secure_url
    app.state.licenses = Refresher(
        database,
        license_downloads or HttpDownloads(f"LabLog/{__version__} ({SOURCE})"),
        hold=fieldlab.download_hold if fieldlab is not None else lambda: None,
    )
    app.state.logbook = LogbookSync(database, QrzLogbookClient(f"LabLog/{__version__}", qrz_post))
    app.state.on_air = OnAir()
    app.state.rig = RigBoard()
    app.state.log_watch = LogWatch(database)
    app.state.pairings = PairingDesk()
    app.state.agent_hosts = AgentHosts()
    app.state.profile_reads = ReadDesk()
    app.state.demo = Demo(database, app.state.on_air, app.state.rig)
    app.include_router(api)
    app.add_exception_handler(StoreError, _store_error)
    app.middleware("http")(_security_headers)

    web = files("loglab_engine") / "web"

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(str(web / "index.html"), media_type="text/html")

    @app.get("/sw.js", include_in_schema=False)
    def service_worker() -> FileResponse:
        """The page's service worker, which must come from the top to serve every page."""
        return FileResponse(str(web / "sw.js"), media_type="text/javascript")

    app.mount("/static", StaticFiles(directory=str(web)), name="static")
    return app
