"""One read-only census connection: what every census script that reads a database opens
(today ``scripts/hr_coverage_census.py`` and ``scripts/perf/tool_call_census.py``), and the one
place its protections are said.

A census runs this branch's code against PRODUCTION's data, so its connection keeps four rules.
Kept by hand in each census, they were broken twice (a failure printed in full and the zone read
through the app's engine; the app role with no read-only guard), so they live here, once:

- **Read-only by construction, whatever the DSN says.** The connection opens with
  ``default_transaction_read_only=on`` and out of autocommit (the connect arguments replace an
  ``options`` or an ``autocommit`` the DSN carries: an ``autocommit=true`` DSN reached psycopg,
  and every statement then ran in a transaction of its own, which ``SET TRANSACTION READ ONLY``
  never bound), and every transaction on the engine states ``SET TRANSACTION READ ONLY`` and
  checks it took, at its ``begin``, before anything is read; a connection switched to
  autocommit since is refused there. So a session that turned its own default off is still
  read-only, and a write fails in Postgres (SQLSTATE 25006) rather than landing.
- **Tenancy through** ``use_athlete()`` **and RLS, never a** ``WHERE athlete_id``. The engine
  carries the app's own tenant stamp (``traen.db.session._bind_tenant``): each transaction
  stamps ``app.athlete_id`` from the athlete scope it begins in, exactly as in the app.
  :func:`athlete_session` enters that scope first.
- **The athlete's calendar, read on this connection.** ``use_athlete`` alone resolves the
  athlete's zone through the app's default engine (``traen.db.context._read_stored_zone``),
  which is not the database a census reads: "today" and every day key would come from another
  database, or from nowhere. :func:`athlete_session` reads ``athletes.timezone`` here and pins
  it for the block; nothing stored, or a name tzdata does not know, is the process zone, as in
  the app — so run a census in the deployment's zone (the Dockerfile's ``ENV TZ``).
- **Nothing secret printed.** libpq's error text quotes the connection string, password
  included (on 2026-10-06 a truncated copy got past a scrubber). :func:`failure_line` is a
  failure's exception type and SQLSTATE, never its text; a census prints that and exits
  non-zero, never the message and never a traceback.

**The role is the read-only one**: ``claude_readonly`` (``scripts/prod_readonly_role.sql``),
whose URL is the ``CLAUDE_READONLY_URL`` secret ("for agents, not runtime"): SELECT only,
NOBYPASSRLS. Never the app's runtime role ``traen_app``, which can write, and never the owner
role, which bypasses RLS and would read every athlete inside each athlete's scope. A census
reads it from ``TRAEN_CENSUS_DSN`` (:func:`census_dsn`).

The ``census-read-only`` harness check holds every census script to this module (each
``scripts/*_census.py``, and every other script that names a census connection string or imports
this module): a census that connects imports it, opens no engine or connection of its own, scopes
no athlete by hand, and hands a failure to :func:`failure_line` and nothing else.
"""

from __future__ import annotations

import datetime as dt
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.orm import Session

from traen.db.context import use_athlete
from traen.db.identity import Athlete
from traen.db.session import _bind_tenant
from traen.timezone import local_zone, use_athlete_zone, zone_from_name

#: Where a census finds its connection string: the read-only role's URL, never echoed.
CENSUS_DSN_ENV = "TRAEN_CENSUS_DSN"
#: The role a census connects as (``scripts/prod_readonly_role.sql``).
READ_ONLY_ROLE = "claude_readonly"


def census_dsn() -> str:
    """The census's connection string, from ``TRAEN_CENSUS_DSN``; unset, the census stops and
    says which role's URL to set."""
    dsn = os.environ.get(CENSUS_DSN_ENV)
    if not dsn:
        raise SystemExit(
            f"set {CENSUS_DSN_ENV} to the read-only role's URL ({READ_ONLY_ROLE}: the CLAUDE_READONLY_URL "
            "secret; scripts/prod_readonly_role.sql)"
        )
    return dsn


def census_url(dsn: str) -> str:
    """The DSN with SQLAlchemy's psycopg scheme: a stored ``postgresql://`` URL would otherwise
    pick a driver this project does not install."""
    for plain in ("postgresql://", "postgres://"):
        if dsn.startswith(plain):
            return "postgresql+psycopg://" + dsn[len(plain):]
    return dsn


def read_only(conn: sa.Connection) -> None:
    """State the transaction just begun READ ONLY and check it is, before anything is read.

    A connection in autocommit is refused first: each statement there is a transaction of its
    own, so the statement below would bind nothing, and a default turned off between two
    statements would let the second write. Run at every ``begin`` on a :func:`read_only_engine`;
    public so a test can apply it to a connection of another engine."""
    if getattr(conn.connection.dbapi_connection, "autocommit", False):
        raise RuntimeError("the census connection is in autocommit: no transaction to hold read-only")
    conn.exec_driver_sql("SET TRANSACTION READ ONLY")
    if conn.exec_driver_sql("SHOW transaction_read_only").scalar() != "on":
        raise RuntimeError("the census transaction is not read-only")


def read_only_engine(dsn: str) -> sa.Engine:
    """The census's engine: every connection opens read-only and out of autocommit, and every
    transaction is stated READ ONLY and checked (:func:`read_only`), then stamped with the
    athlete scope it begins in (the app's ``_bind_tenant``), in that order."""
    engine = sa.create_engine(
        census_url(dsn),
        connect_args={"connect_timeout": 30, "options": "-c default_transaction_read_only=on", "autocommit": False},
    )
    event.listen(engine, "begin", read_only)
    _bind_tenant(engine)
    return engine


def calendar_zone(stored: str | None) -> dt.tzinfo:
    """The zone the product reads for an athlete: the stored name, else — none stored, or a name
    tzdata no longer knows (``traen.db.context._read_stored_zone``) — the process zone."""
    if stored:
        try:
            return zone_from_name(stored)
        except ValueError:
            pass
    return local_zone()


def stored_zone(session: Session, athlete_id: uuid.UUID) -> dt.tzinfo:
    """The athlete's calendar zone, read on the census's own connection (``athletes`` is an
    unscoped registry; read through the entity, so a census at the live schema reads it too)."""
    athlete = session.get(Athlete, athlete_id)
    return calendar_zone(athlete.timezone if athlete is not None else None)


@contextmanager
def athlete_session(engine: sa.Engine, athlete_id: uuid.UUID) -> Iterator[Session]:
    """One read-only transaction scoped to one athlete, on that athlete's own calendar.

    The scope is entered before the transaction begins, so the engine's tenant stamp names the
    athlete and RLS scopes every query; the zone read on this connection is pinned over the one
    ``use_athlete`` would resolve through the app's engine."""
    with use_athlete(athlete_id), engine.connect() as conn, conn.begin(), Session(bind=conn) as session:
        with use_athlete_zone(stored_zone(session, athlete_id)):
            yield session


def census_athletes(engine: sa.Engine) -> list[uuid.UUID]:
    """Every athlete but the CLI's seeded default, by id, in one read-only transaction
    (``athletes`` is an unscoped registry)."""
    query = sa.text("select id from athletes where coalesce(name, '') <> 'default' order by id")
    with engine.connect() as conn, conn.begin():
        return [row[0] for row in conn.execute(query)]


def failure_line(label: str, exc: BaseException) -> str:
    """What a census may print about a failure: the exception's type and SQLSTATE, never its
    text (libpq's quotes the connection string, password included)."""
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(exc, "sqlstate", None)
    kind = type(exc).__name__ if orig is None else f"{type(exc).__name__} ({type(orig).__name__})"
    return f"{label} failed: {kind}, SQLSTATE {sqlstate or 'none'}"
