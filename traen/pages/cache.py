"""The page cache: a page is stored per athlete and served until a write makes it stale (WP21).

**The rule.** A page (``PageName``) is a function of the athlete's data, the page's parameters,
the athlete's today and zone, and the code that builds it. So it is stored under exactly that
key: the page and its parameters (``PageRequest.params``), ``as_of``, the zone's label, the build
(``BUILD_COMMIT``, which the deploy sets) and the athlete's **data version**. It is served from the
store only while all five still name the request's. ``generated_at`` is stamped when served; the
requester's identity is the adapter's to add (``traen/app/rest.py``).

**The data version** (``athlete_data_versions``, one number per athlete, no row reading as 0) moves
on every committed write to a table a page reads (``page_tables()``: every table with
``athlete_id`` but those in ``UNREAD_TABLES``), and when ``athletes.timezone`` or ``athletes.sex``
changes: a deferred constraint trigger, ``bump_athlete_data_version`` (migration ``e3b7c5a9d2f4``),
adds one at commit, once per transaction and athlete, whoever wrote and however (a tool, the
dashboard, a Job, the CLI, raw SQL). A stale page is therefore never served, with one accepted
exception (WORKLOG D141): the Profile always reads ``athletes.name`` (since plan-store package 5),
which the trigger does not watch, so a later name change shows at the athlete's next data write or
next day (today only provisioning sets the name). A write to a table in
``UNREAD_TABLES`` moves nothing, because no page reads it: the harness's ``page-cache-reads``
check fails a module the pages import that names one of them. A new table with ``athlete_id``
counts as read until shown otherwise, and ``tests/traen/pages/test_page_cache_schema.py`` fails
until its migration gives it the trigger (or it joins ``UNREAD_TABLES``); a table a page starts
reading leaves ``UNREAD_TABLES`` and gains its trigger in a migration.

**Notification (WP22's seam).** Each bump also sends ``pg_notify`` on the channel
``DATA_VERSION_CHANNEL`` (``athlete_data_version``), delivered when the writer commits, with the
payload a JSON object ``{"athlete_id": "<uuid>", "version": <int>}``: the athlete whose data
changed and the version it now has. A rebuild (``traen.pages.rebuild``: the web's listener, the
sync Job, local midnight) calls ``rebuild_page`` inside that athlete's scope, which builds only a
page the store does not already hold current.

**One build per key (WP22).** A served page and a rebuilt one build through ``traen.pages.flight``:
while one thread builds a key, another asking for it waits and takes that build when it was made
from the data it asked for, so the tick's own refetch takes the rebuild the tick set off. The
request line says ``cache=wait`` then. Each page served is also noted in ``page_views``
(``traen.pages.views``), which tells a rebuild what the athlete opens.

**Never stale, by construction.** The version is read BEFORE the page's data, and the page is
stored only if the version is still the one it read (a compare-and-set in the storing statement):
a write that commits while a page is being built makes the store a no-op, so a row never carries
data newer or older than the version it names. A build during which the database raised (a
swallowed failure, a fail-open read: ``_build_watch``) is served but not stored. A Python exception
a builder swallows does not count: under the same key it raises again, so its fallback page (logged
where it is caught) is stored like any other. The store keeps itself bounded: each store deletes
the athlete's rows that can never be served again (an older version, an earlier day, another build).

**Off** without a known build: ``BUILD_COMMIT`` unset (a checkout, the tests unless a test sets
it) builds every page fresh and touches neither table. The cache is derived: deleting any row of
either table is safe and only costs the next view a build; it is never athlete data.
"""

from __future__ import annotations

import datetime as dt
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from enum import StrEnum
from typing import Any, Literal

import structlog
from pydantic import BaseModel, ConfigDict, TypeAdapter
from sqlalchemy import text

from traen.config import get_settings
from traen.db.context import current_athlete_id
from traen.db.errors import error_fields
from traen.db.session import open_session
from traen.memo import analytics_memo
from traen.pages.flight import FLIGHTS
from traen.pages.views import note_served
from traen.timezone import athlete_today, athlete_zone, zone_label

logger = structlog.get_logger(__name__)

#: The ``pg_notify`` channel every data-version bump is announced on (payload: the docstring).
DATA_VERSION_CHANNEL = "athlete_data_version"

#: The athlete-owned tables no page reads, and what each holds: the only exceptions to "a table with
#: ``athlete_id`` is read" (``page_tables``). A write to one leaves every stored page current; were
#: they triggered, a timer tick or a heartbeat would empty the cache.
UNREAD_TABLES = {
    "coach_threads": "the in-app coach chat's thread (/api/coach)",
    "coach_epochs": "the chat's spans between compactions",
    "coach_messages": "the chat's messages",
    "coach_turns": "the chat's turns",
    "coach_looks": "what the coach looked at between two weekly reviews",
    "answers": "check-in answers (/api/state)",
    "answer_history": "what a check-in answer was before it was changed",
    "garmin_credentials": "the Garmin key",
    "llm_cost_events": "the model-spend ledger",
    "notification_log": "the push-notification log",
    "notification_preferences": "which pushes the athlete wants",
    "page_cache": "this store itself",
    "page_views": "when each page was last served (traen.pages.views)",
    "athlete_data_versions": "the versions themselves",
    "athlete_inputs": "when the athlete gave input in the app (the brief token's input mark)",
    "push_subscriptions": "the athlete's push devices",
    "questions": "check-ins (/api/state)",
    "second_opinions": "the second opinions on a block, a taper or a return (/api/memory)",
    "session_comments": "session comments (/api/state)",
    "session_timers": "session clocks (/api/state)",
    "shoe_pick_jobs": "the shoe pick's queue (the pick itself lands in session_shoes)",
    "suggestions": "the athlete's suggestions to the developers",
    "swim_parse_jobs": "the swim parse's queue and heartbeats (the parsed report lands in session_reports)",
    "tool_calls": "one row per tool call (the call recorder)",
    "users": "the login identity and last_seen_at",
}


def page_tables() -> frozenset[str]:
    """The athlete-owned tables a page may read: every ORM table with ``athlete_id`` that is not in
    ``UNREAD_TABLES``. Each carries the ``bump_athlete_data_version`` trigger.

    Read by default, so a new table is stale-safe until someone shows no page reads it. The
    ``athletes`` registry is not here: its own trigger fires on ``timezone`` and ``sex`` only. A
    page also reads its ``name`` (the Profile, always), which the trigger
    does not watch: a name change waits for the next data write or day (WORKLOG D141).
    """
    from traen.db.base import Base
    from traen.db.session import register_models

    register_models()
    return frozenset(
        table.name for table in Base.metadata.tables.values()
        if "athlete_id" in table.c and table.name not in UNREAD_TABLES
    )


class PageName(StrEnum):
    """The pages the store holds: the dashboard reads that are a build."""

    TODAY = "today"
    STATS = "stats"  # Stats and Profile: /api/snapshot
    WEEK = "week"
    SESSION = "session"
    ACTIVITY = "activity"
    PLAN = "plan"  # the Plan screen: /api/plan
    GRID = "grid"  # the Calendar's wide-screen grid: /api/plan/grid
    EFFORT_ASK = "effort_ask"  # Today's question about a hard session: /api/effort-ask
    STRENGTH = "strength"  # the Strength screen: /api/strength


class PageRequest(BaseModel):
    """One page and its parameters: what a viewer asked for, before the athlete's day is known."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    page: PageName
    #: WEEK: the ISO weeks asked for, in the order asked; GRID: its focus week alone. None = the
    #: athlete's current week.
    weeks: tuple[str, ...] | None = None
    #: SESSION: the plan session's id.
    session_id: str | None = None
    #: ACTIVITY: the provider activity id the route names.
    activity_key: str | None = None

    def params(self) -> str:
        """The parameters as canonical JSON: the row's key beside the page's name."""
        return json.dumps(self.model_dump(mode="json", exclude={"page"}), sort_keys=True, separators=(",", ":"))


class ServedPage(BaseModel):
    """A page's JSON as served, or None for a page that does not exist (the adapter's 404)."""

    model_config = ConfigDict(frozen=True)

    document: dict[str, Any] | None
    #: ``hit`` (from the store), ``miss`` (built here) or ``wait`` (another thread's build of the
    #: same key, waited for) while the cache is on; None while it is off (no build named).
    cache: Literal["hit", "miss", "wait"] | None


#: What a rebuild did: built and stored; found the page already ``current``; built but not stored
#: (a write landed meanwhile, or the build was degraded); ``waited`` for another thread's build of
#: the key; ``off`` (no build named); ``failed`` (the cache's own read failed: nothing built).
RebuildOutcome = Literal["built", "current", "unstored", "waited", "off", "failed"]


class _Key(BaseModel):
    """Everything a stored page must match to be served, but the data version."""

    model_config = ConfigDict(frozen=True)

    page: PageName
    params: str
    as_of: dt.date
    zone: str
    build: str


_STAMP = TypeAdapter(dt.datetime)


def cache_build() -> str | None:
    """The build pages are stored under (``BUILD_COMMIT``), or None, which turns the cache off.

    Deliberately not ``traen.build_info.build_commit``, which falls back to the checkout's HEAD: a
    checkout's uncommitted edits would serve pages an earlier edit built.
    """
    return (get_settings().build_commit or "").strip() or None


# ── the build watch: a database error during a build keeps it out of the store ──────────────

_WATCH: ContextVar[list[str] | None] = ContextVar("page_build_watch", default=None)
_WATCH_INSTALLED = False
_WATCH_LOCK = threading.Lock()


def _on_database_error(context) -> None:
    """Note a database error raised while a page builds, swallowed or not (SQLAlchemy ``handle_error``).

    The builders keep a page up through a failed read (a fail-open zone lookup, a lap read caught
    and skipped): what they serve then is a degraded page, fine for one view and wrong to keep.
    A failed pre-ping is the pool replacing a dropped connection, not a failed read. Never raises.
    """
    try:
        errors = _WATCH.get()
        if errors is not None and not getattr(context, "is_pre_ping", False):
            errors.append(type(context.original_exception).__name__)
    except Exception:  # pragma: no cover - defensive: an instrument must not fail a query
        pass


def _install_watch() -> None:
    """Listen on the Engine CLASS, once per process: every engine a build may use is watched."""
    global _WATCH_INSTALLED
    with _WATCH_LOCK:
        if not _WATCH_INSTALLED:
            from sqlalchemy import Engine, event

            event.listen(Engine, "handle_error", _on_database_error)
            _WATCH_INSTALLED = True


@contextmanager
def _build_watch() -> Iterator[list[str]]:
    """The database errors raised inside the block, in this context."""
    _install_watch()
    errors: list[str] = []
    token = _WATCH.set(errors)
    try:
        yield errors
    finally:
        _WATCH.reset(token)


# ── serving ──────────────────────────────────────────────────────────────────────────────────


def serve_page(request: PageRequest, *, generated_at: dt.datetime) -> ServedPage:
    """The page for the athlete in scope: from the store when it is current, else built (and stored).

    Call inside ``use_athlete``. A miss builds through the flights, so a build of the same key
    already in progress is waited for rather than repeated (``cache=wait``). A builder's exception
    propagates, as it did before the cache; a failure of the cache's own reads or writes is logged
    (its type and SQLSTATE) and the page is built and served as if the cache were off.
    """
    build = cache_build()
    if build is not None:
        note_served(current_athlete_id(), request.page.value)
    with analytics_memo(), _build_watch() as errors:
        as_of = athlete_today()
        if build is None:
            return ServedPage(document=_build_document(request, as_of, generated_at), cache=None)
        key = _key(request, as_of, build)
        version, stored = _lookup(key)
        if stored is not None:
            return ServedPage(document=_stamped(stored, generated_at), cache="hit")
        if version is None:  # the cache's own read failed: build as if it were off
            return ServedPage(document=_build_document(request, as_of, generated_at), cache="miss")
        (document, _stored), how = FLIGHTS.run(
            (current_athlete_id(), key), version,
            lambda: _build_and_store(request, key, version, as_of, generated_at, errors),
        )
    if how == "waited":
        # Another thread's page: stamped for this request on a copy, as a stored page would be.
        return ServedPage(document=None if document is None else _stamped(dict(document), generated_at),
                          cache="wait")
    return ServedPage(document=document, cache="miss")


def rebuild_page(request: PageRequest, *, generated_at: dt.datetime) -> RebuildOutcome:
    """Build the page for the athlete in scope and store it, unless the store already holds it
    current: the rebuild after a write, a sync or midnight (``traen.pages.rebuild``).

    Call inside ``use_athlete``. The same rules as ``serve_page``: the version is read first, a
    degraded build is not stored, one build per key at a time, and nothing is built while the cache
    is off. A builder's exception propagates.
    """
    build = cache_build()
    if build is None:
        return "off"
    with analytics_memo(), _build_watch() as errors:
        as_of = athlete_today()
        key = _key(request, as_of, build)
        version, current = _probe(key)
        if version is None:
            return "failed"
        if current:
            return "current"
        (_document, stored), how = FLIGHTS.run(
            (current_athlete_id(), key), version,
            lambda: _build_and_store(request, key, version, as_of, generated_at, errors),
        )
    if how == "waited":
        return "waited"
    return "built" if stored else "unstored"


def _key(request: PageRequest, as_of: dt.date, build: str) -> _Key:
    return _Key(page=request.page, params=request.params(), as_of=as_of, zone=zone_label(athlete_zone()), build=build)


def _build_and_store(
    request: PageRequest, key: _Key, version: int, as_of: dt.date, generated_at: dt.datetime, errors: list[str],
) -> tuple[tuple[dict[str, Any] | None, bool], bool]:
    """Build the page and store it if the build was whole: ``((document, stored), whole)``, the
    shape ``Flights.run`` takes (a waiter may take a whole build)."""
    before = len(errors)
    document = _build_document(request, as_of, generated_at)
    degraded = errors[before:]
    if degraded:
        logger.warning("page_cache.not_stored", page=request.page.value, errors=sorted(set(degraded)))
        return (document, False), False
    stored = document is not None and _store(key, version, document)
    return (document, stored), True


def _build_document(request: PageRequest, as_of: dt.date, generated_at: dt.datetime) -> dict[str, Any] | None:
    from traen.pages.build import build_page

    with open_session() as session:
        page = build_page(session, request, as_of=as_of, generated_at=generated_at)
    return None if page is None else page.model_dump(mode="json")


def _stamped(document: dict[str, Any], generated_at: dt.datetime) -> dict[str, Any]:
    """A stored page as served: ``generated_at`` is when it was served, as on a fresh build."""
    if "generated_at" in document:
        document["generated_at"] = _STAMP.dump_python(generated_at, mode="json")
    return document


def _encode(document: dict[str, Any]) -> bytes:
    # The serialisation FastAPI's JSONResponse renders, so a stored page reads back as built. Not
    # compressed here: Postgres compresses a large value on disk itself (TOAST).
    return json.dumps(document, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _decode(payload: bytes) -> dict[str, Any]:
    return json.loads(payload)


# The athlete in scope, as the session stamps it: the versions are unscoped, like `athletes`.
_ME = "current_setting('app.athlete_id')::uuid"
_VERSION = f"coalesce((SELECT version FROM athlete_data_versions WHERE athlete_id = {_ME}), 0)"

_LOOKUP = text(f"""
SELECT {_VERSION} AS version,
       (SELECT payload FROM page_cache
         WHERE page = :page AND params = :params AND as_of = :as_of AND zone = :zone AND build = :build
           AND data_version = {_VERSION}) AS payload
""")

_PROBE = text(f"""
SELECT {_VERSION} AS version,
       EXISTS (SELECT 1 FROM page_cache
                WHERE page = :page AND params = :params AND as_of = :as_of AND zone = :zone AND build = :build
                  AND data_version = {_VERSION}) AS current
""")

# Stored only while the version is the one read before the build (the compare-and-set).
_STORE = text(f"""
INSERT INTO page_cache (page, params, as_of, zone, build, data_version, payload)
SELECT :page, :params, :as_of, :zone, :build, :version, :payload
 WHERE {_VERSION} = :version
ON CONFLICT (athlete_id, page, params) DO UPDATE
   SET as_of = excluded.as_of, zone = excluded.zone, build = excluded.build,
       data_version = excluded.data_version, payload = excluded.payload, built_at = now()
""")

# The rows no request can be served from again: an older version, an earlier day, another build.
_PRUNE = text(f"""
DELETE FROM page_cache WHERE data_version < {_VERSION} OR as_of < :as_of OR build <> :build
""")


def _cache_failed(what: str, exc: Exception) -> None:
    # SEC: the type and SQLSTATE only; a driver's message can quote a connection string.
    error_type, sqlstate = error_fields(exc)
    logger.error("page_cache.failed", step=what, error_type=error_type, sqlstate=sqlstate)


def _lookup(key: _Key) -> tuple[int | None, dict[str, Any] | None]:
    """The athlete's data version, read before any of the page's data, and the stored page if current."""
    try:
        with open_session() as session:
            row = session.execute(_LOOKUP, {
                "page": key.page.value, "params": key.params, "as_of": key.as_of, "zone": key.zone,
                "build": key.build,
            }).one()
        return int(row.version), (None if row.payload is None else _decode(row.payload))
    except Exception as exc:  # noqa: BLE001 - the cache never costs a page
        _cache_failed("lookup", exc)
        return None, None


def _probe(key: _Key) -> tuple[int | None, bool]:
    """The athlete's data version and whether the store holds the page current, without its payload."""
    try:
        with open_session() as session:
            row = session.execute(_PROBE, {
                "page": key.page.value, "params": key.params, "as_of": key.as_of, "zone": key.zone,
                "build": key.build,
            }).one()
        return int(row.version), bool(row.current)
    except Exception as exc:  # noqa: BLE001 - the cache never costs a page
        _cache_failed("probe", exc)
        return None, False


def _store(key: _Key, version: int, document: dict[str, Any]) -> bool:
    """Store the page built at ``version``; whether it was stored (not when a write landed since)."""
    try:
        payload = _encode(document)
        with open_session() as session:
            session.execute(_PRUNE, {"as_of": key.as_of, "build": key.build})
            stored = session.execute(_STORE, {
                "page": key.page.value, "params": key.params, "as_of": key.as_of, "zone": key.zone,
                "build": key.build, "version": version, "payload": payload,
            }).rowcount
        return stored == 1
    except Exception as exc:  # noqa: BLE001 - the cache never costs a page
        _cache_failed("store", exc)
        return False
