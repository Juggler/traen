"""The current athlete — the tenant every query is scoped to (step 2b).

Multi-tenancy is enforced in Postgres by row-level security: every athlete-owned
row carries an ``athlete_id`` and RLS policies filter to ``current_setting('app.athlete_id')``.
The session layer (`db/session.session_scope`) stamps that setting from this
ContextVar at the start of every transaction, so the app never writes per-query
``WHERE athlete_id = …`` filters — it just sets who the caller is.

- The CLI's default with no ``TRAEN_SUBJECT`` is ``DEFAULT_ATHLETE_ID``, a placeholder
  tenant no user belongs to. Nothing seeds it any more (``traen coach upgrade`` seeds no
  athlete): it exists only where a database was seeded for it, the test suite's and
  production's old row. A person uses the CLI as a provisioned user via ``TRAEN_SUBJECT``;
  a command that acts on one athlete refuses without it (``traen.commands.subject``).
- The tool / REST adapters set the athlete from the authenticated identity per request
  via ``use_athlete``.
- The SERVER (`traen serve`) calls ``require_explicit_athlete()`` at startup: from
  then on an unset context RAISES instead of silently reading/writing the
  default tenant — a code path that forgot ``use_athlete`` must fail loudly, not
  misroute another athlete's data into the phantom default.
"""

from __future__ import annotations

import datetime as dt
import os
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

import structlog

from traen.db.errors import loggable_traceback, safe_text
from traen.timezone import athlete_zone_scope, scope_zone_installed, zone_from_name

logger = structlog.get_logger(__name__)

# The CLI's default tenant when no TRAEN_SUBJECT is set: a placeholder no user belongs
# to, seeded only by the test suite (production keeps its old row; nothing deletes it).
DEFAULT_ATHLETE_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")

#: The environment variable that scopes a whole CLI invocation to one provisioned user
#: (their email) instead of the placeholder tenant above. The CLI's callback enters it
#: and ``--athlete`` defaults to it; ``scripts/prod/traen_prod.py`` always sets it,
#: together with ``TRAEN_REQUIRE_EXPLICIT_ATHLETE=1``.
SUBJECT_ENV = "TRAEN_SUBJECT"

_current_athlete: ContextVar[uuid.UUID | None] = ContextVar("current_athlete_id", default=None)

# Flipped once by the multi-tenant server process; never reset (process-scoped).
_explicit_required: bool = False


class MissingAthleteContextError(RuntimeError):
    """No athlete scope was set on a path where the default tenant is forbidden."""


def require_explicit_athlete() -> None:
    """Fail-closed mode for server processes: unset context raises, never defaults."""
    global _explicit_required
    _explicit_required = True


def _fail_closed() -> bool:
    # The env form exists for uvicorn --reload, whose worker subprocess imports
    # the app factory fresh (a flag set in the CLI process would not survive).
    return _explicit_required or os.environ.get("TRAEN_REQUIRE_EXPLICIT_ATHLETE") == "1"


def current_athlete_id() -> uuid.UUID:
    """The athlete the current context is scoped to."""
    athlete = _current_athlete.get()
    if athlete is None:
        if _fail_closed():
            raise MissingAthleteContextError(
                "no athlete scope on this call — a server path must enter "
                "use_athlete()/athlete_context() before touching the database"
            )
        return DEFAULT_ATHLETE_ID
    return athlete


def athlete_id_for_stamp() -> str:
    """The value the session layer stamps into the ``app.athlete_id`` GUC.

    In fail-closed mode an unset context stamps the EMPTY string instead of
    raising: reads of unscoped registry tables (``users``/``athletes``) keep
    working, while any touch of an RLS-scoped table fails loudly in Postgres —
    the policy's ``''::uuid`` cast errors — so a forgotten ``use_athlete()``
    can never silently read or write the default tenant.
    """
    athlete = _current_athlete.get()
    if athlete is None and _fail_closed():
        return ""
    return str(athlete if athlete is not None else DEFAULT_ATHLETE_ID)


def _read_stored_zone(athlete_id: uuid.UUID) -> dt.tzinfo | None:
    """The athlete's stored calendar zone (``athletes.timezone``), or None.

    The ``athletes`` table is unscoped, so it is readable before the RLS stamp
    means anything — but the read opens its own session, which costs the tenant
    stamp AND the select (2 statements), so ``_stored_zone`` below decides HOW
    OFTEN this runs and ``athlete_zone`` decides WHETHER it runs at all.

    Fail-open on purpose: this runs under ``use_athlete``, which provisioning
    enters BEFORE the schema is at head (``provision_user`` scopes, then runs
    ``migrate_to_head``; on a database behind head a later table or column is not there
    yet — an empty database never gets this far, ``users add`` fails at its
    subject lookup first), so a missing table or column must read as "nothing
    stored" rather than kill the migration. That is also why anything OTHER than a
    missing schema is logged at WARNING rather than debug: a persistent registry
    failure silently moves an athlete's whole calendar onto the process zone —
    wrong load days, wrong ISO weeks — and a debug line nobody reads is not a
    signal. A stored name tzdata no longer knows is treated the same way.
    """
    try:
        from sqlalchemy import select

        from traen.db.identity import Athlete
        from traen.db.session import open_session

        with open_session() as s:
            name = s.execute(select(Athlete.timezone).where(Athlete.id == athlete_id)).scalar_one_or_none()
    except Exception as exc:  # noqa: BLE001 — fail-open; see the docstring
        if _looks_like_missing_schema(exc):
            logger.debug(
                "athlete timezone lookup before the schema exists; using the process zone",
                exc_info=loggable_traceback(exc),
            )
        else:
            logger.warning(
                "athlete timezone lookup failed; this athlete's day keys fall back to the process zone",
                athlete_id=str(athlete_id),
                error=safe_text(exc),
                exc_info=loggable_traceback(exc),
            )
        return None
    if not name:
        return None
    try:
        return zone_from_name(name)
    except ValueError:
        logger.warning("stored athlete timezone is not an IANA zone; using the process zone", timezone=name)
        return None


def _looks_like_missing_schema(exc: BaseException) -> bool:
    """True for the case the fail-open exists for — a database behind head, whose
    later table or column is not there yet (``provision_user`` scopes, THEN
    migrates). Anything else is a real outage and gets a warning."""
    from sqlalchemy.exc import ProgrammingError

    text = str(exc).lower()
    return isinstance(exc, ProgrammingError) and any(
        marker in text for marker in ("does not exist", "undefinedtable", "undefinedcolumn")
    )


def _stored_zone(athlete_id: uuid.UUID) -> dt.tzinfo | None:
    """``_read_stored_zone`` at most ONCE per athlete per request.

    Every ``use_athlete`` entry used to pay its own read, and a request enters
    the scope more than once — the snapshot builders several times (the retired inbox, twice) —
    which put four statements on a 22-statement budget
    (``tests/traen/app/test_read_round_trips.py``). Under an active request memo
    the answer is cached per athlete; outside one this is a plain call, so a CLI
    one-shot behaves exactly as before. ``traen.memo`` is a stdlib-only leaf
    (contextvars), so this adds no layering edge — and the key carries the
    athlete explicitly rather than ``tenant_key()``, because the scope being
    entered is the athlete being asked about, which is not yet the ambient one
    on the first entry.
    """
    from traen.memo import memoized

    return memoized(("athlete_timezone", str(athlete_id)), lambda: _read_stored_zone(athlete_id))


@contextmanager
def use_athlete(athlete_id: uuid.UUID):
    """Scope a block to ``athlete_id`` (adapters set this from the authed identity).

    **Enter it before the session's transaction begins.** The database's athlete
    (``app.athlete_id``, which row-level security and every ``athlete_id`` column default
    read) is stamped once per transaction, when it begins, from this scope as it is then
    (``traen.db.session._bind_tenant``). A scope entered inside an open transaction changes
    the Python side (:func:`current_athlete_id`, the zone) and not that stamp: until the
    next commit every statement still reads and writes as the athlete the transaction began
    under, silently. A loop over athletes opens a session (or commits) inside each scope:
    ``for a in athletes: with use_athlete(a), open_session() as s: ...``.

    Also installs the athlete's calendar zone for the block
    (``traen.timezone.athlete_zone``), so every day-keyed read inside the scope —
    load days, ISO weeks, plan matching, supersession — converts on the athlete's
    calendar without a query of its own. Nothing stored means the process zone,
    exactly as before the column existed.

    The zone is installed LAZILY and read at most once per athlete per request:
    a provider, resolved by the first day key the block actually computes (a
    block that computes none pays nothing), memoised under an
    active request memo, and skipped outright when re-entering the same
    athlete's scope. Those three together are what keeps the tenancy hook off
    the round-trip budget.
    """
    reentry = _current_athlete.get() == athlete_id and scope_zone_installed()
    token = _current_athlete.set(athlete_id)
    try:
        if reentry:
            # Same athlete, zone already installed (resolved or still pending):
            # re-installing would only queue a second read of the same row.
            yield
        else:
            with athlete_zone_scope(lambda: _stored_zone(athlete_id)):
                yield
    finally:
        _current_athlete.reset(token)
