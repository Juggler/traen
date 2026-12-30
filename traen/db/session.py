"""Engine + session helpers over the single Postgres database.

One database is the source of truth; both the Garmin-mirror tables (models.py)
and the canonical plan tables (coach_models.py) share the one `Base`
metadata. The schema is created and evolved by Alembic (tests migrate the test
database too).
"""

import json
import threading
from contextlib import contextmanager
from functools import partial

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session

from traen.config import get_settings
from traen.db.context import athlete_id_for_stamp

#: Every engine's JSON: never NaN or Infinity, which neither json nor jsonb takes. Postgres refuses
#: one by quoting the text beside it into its log; here it fails before it is sent. The backstop:
#: the plan writes refuse such a number by name (``traen.coach.write.refuse_not_finite``).
_JSON = partial(json.dumps, allow_nan=False)


def _bind_tenant(engine: Engine) -> None:
    """Stamp ``app.athlete_id`` at the start of every transaction on this engine.

    RLS policies and the ``athlete_id`` column default both read this setting;
    binding it on the ``begin`` event re-applies it after any intermediate commit
    (so multi-commit paths like sync stay scoped) and, being ``SET LOCAL``, it
    resets at transaction end so nothing leaks to the next pooled checkout. It is
    read once, at the begin: a ``use_athlete`` entered later in the same
    transaction does not reach it (``traen.db.context.use_athlete``).
    """

    @event.listens_for(engine, "begin")
    def _set_athlete(conn):  # noqa: ANN001,ANN202 (SQLAlchemy event signature)
        # athlete_id_for_stamp: '' in a server process with no scope set —
        # registry (unscoped) reads work; scoped tables fail loudly in Postgres.
        conn.exec_driver_sql(
            "SELECT set_config('app.athlete_id', %(aid)s, true)",
            {"aid": athlete_id_for_stamp()},
        )


#: libpq's TCP keepalives on the read-only engine (:func:`create_read_only_engine`): the first probe
#: after 30 s idle, then one every 10 s, and the link is declared dead after 6 unanswered.
READ_ONLY_KEEPALIVES = {"keepalives": 1, "keepalives_idle": 30, "keepalives_interval": 10, "keepalives_count": 6}


def create_read_only_engine() -> Engine:
    """An engine on the runtime URL whose every transaction is READ ONLY.

    For the censuses and dry runs that must compute on production data and write
    nothing (``traen db retransform --dry-run``): Postgres refuses any write on it,
    so a code path that writes fails loudly instead of landing. Tenancy is stamped
    exactly as on the runtime engine (``_bind_tenant``). Its own engine, never the
    shared pool, so the setting cannot leak onto a connection a writer later uses.
    The ``options`` connect argument replaces any ``options`` the URL carries.

    Its runs are long and are made from the owner's PC over the internet, where a
    connection has dropped partway before. libpq's TCP keepalives (``READ_ONLY_KEEPALIVES``)
    turn a dead link into an error within about 90 s, where a read on it otherwise
    waits for the OS, and ``pool_pre_ping`` replaces a pooled connection that died
    while idle. A replacement keeps both guarantees: READ ONLY is a connect argument, so
    every new connection carries it, and the tenant is stamped per transaction.
    """
    settings = get_settings()
    engine = create_engine(
        settings.app_database_url or settings.database_url,
        connect_args={"options": "-c default_transaction_read_only=on", **READ_ONLY_KEEPALIVES},
        pool_pre_ping=True,
        json_serializer=_JSON,
    )
    _bind_tenant(engine)
    return engine


_ENGINE_LOCK = threading.Lock()
_ENGINES: dict[str, Engine] = {}


def get_engine() -> Engine:
    """The shared, pooled runtime engine (lazily built, one per database URL).

    Built from ``settings.app_database_url`` when set, else ``settings.database_url``.
    Runtime queries must connect as a NOBYPASSRLS role so RLS scopes every query;
    ``database_url`` is the migration role, which owns the tables (in production
    ``traen_owner``: neither superuser nor BYPASSRLS, so FORCE binds it too, but as
    owner it could switch a table's row security off), so it is only the fallback
    for a single-tenant local/test DB. Migrations do NOT use this
    engine — Alembic reads ``database_url`` directly (see ``alembic/env.py``).

    Every runtime read/write path goes through this. Connections are pooled and
    reused across requests instead of paying a fresh TCP+TLS handshake to the
    (remote) Postgres on every call — the single biggest dashboard-latency
    lever. ``pool_pre_ping`` revalidates a pooled connection the server or the
    network may have dropped while it sat idle. Keyed by resolved URL so a test that repoints
    ``DATABASE_URL`` gets its own engine; ``dispose_engines()`` clears the cache.
    Tenancy is stamped on the ``begin`` event (``_bind_tenant``), so pooling never
    leaks an athlete scope across transactions.
    """
    settings = get_settings()
    url = settings.app_database_url or settings.database_url
    engine = _ENGINES.get(url)
    if engine is None:
        with _ENGINE_LOCK:
            engine = _ENGINES.get(url)
            if engine is None:
                engine = create_engine(
                    url, pool_pre_ping=True, pool_size=5, max_overflow=10, pool_recycle=1800, json_serializer=_JSON,
                )
                _bind_tenant(engine)
                _ENGINES[url] = engine
    return engine


#: How long a side session (:func:`side_session`) waits for a pooled connection, and for a new
#: connection's connect, in seconds (libpq's ``connect_timeout`` takes whole seconds).
SIDE_POOL_TIMEOUT = 2
_SIDE_ENGINES: dict[str, Engine] = {}


def get_side_engine() -> Engine:
    """A second, small pooled engine for a fail-open side write that must never hold a caller up
    for long: the call recorder (``traen.app.mcp.calls``).

    Its own pool, so a shared pool that is full (``get_engine``'s waits 30 s for a connection)
    never queues it, and that pool is small (one connection kept, two more for a burst) and
    bounded: a checkout waits at most ``SIDE_POOL_TIMEOUT`` and then raises SQLAlchemy's
    ``TimeoutError``, and opening a new connection gives up after as long. Tenancy is stamped as
    on the shared engine (``_bind_tenant``). Keyed by URL, as ``get_engine`` is."""
    settings = get_settings()
    url = settings.app_database_url or settings.database_url
    engine = _SIDE_ENGINES.get(url)
    if engine is None:
        with _ENGINE_LOCK:
            engine = _SIDE_ENGINES.get(url)
            if engine is None:
                engine = create_engine(
                    url, pool_pre_ping=True, pool_size=1, max_overflow=2, pool_recycle=1800,
                    pool_timeout=SIDE_POOL_TIMEOUT, connect_args={"connect_timeout": SIDE_POOL_TIMEOUT},
                    json_serializer=_JSON,
                )
                _bind_tenant(engine)
                _SIDE_ENGINES[url] = engine
    return engine


def dispose_engines() -> None:
    """Close every pooled connection and drop the engine caches (tests/shutdown)."""
    with _ENGINE_LOCK:
        for engine in (*_ENGINES.values(), *_SIDE_ENGINES.values()):
            engine.dispose()
        _ENGINES.clear()
        _SIDE_ENGINES.clear()


def register_models() -> None:
    """Import every ORM model module, so ``Base.metadata`` holds the WHOLE schema.

    SQLAlchemy registers a table on the shared metadata only when the module that
    declares it is imported. The suite gets away with a partial list because test
    collection imports most of these transitively — but the ORM carries cross-module
    foreign keys (``session_reports`` → ``raw_activities``), and in a
    fresh interpreter ``create_all`` on a metadata missing one side of such a key dies
    with ``NoReferencedTableError`` (gap 11's bootstrap, 2026-08-06). Alembic is the only
    bootstrap (``traen.db.coach.migrate_to_head``: schema *and* RLS); this list exists for
    any caller that enumerates ``Base.metadata.tables`` and needs the enumeration to be the
    whole schema (Alembic's ``env.py``, the head-schema test's rendering of the models).

    ``tests/traen/db/test_register_models.py`` asserts this list against
    every ``__tablename__`` declared under ``traen/db/``, in a fresh interpreter, so a
    new model module cannot be forgotten here silently.
    """
    import traen.db.coach_chat_models  # noqa: F401  (register the in-app coach chat)
    import traen.db.coach_models  # noqa: F401  (register the plan tables)
    import traen.db.commitment_models  # noqa: F401  (register the standing commitments)
    import traen.db.cost_models  # noqa: F401  (register the llm_cost_events ledger)
    import traen.db.estimate_models  # noqa: F401  (register the AI estimates)
    import traen.db.feedback_models  # noqa: F401  (register the suggestions table)
    import traen.db.garmin_models  # noqa: F401  (register the garmin-credentials table)
    import traen.db.hr_quality_models  # noqa: F401  (register the heart-rate findings)
    import traen.db.identity  # noqa: F401  (register the athletes/users registry)
    import traen.db.interactions_models  # noqa: F401  (register the interactive-layer tables)
    import traen.db.models  # noqa: F401  (register the Garmin-mirror tables)
    import traen.db.notification_models  # noqa: F401  (register the push-notification tables)
    import traen.db.own_hr_models  # noqa: F401  (register the athlete's own heart-rate line)
    import traen.db.page_cache_models  # noqa: F401  (register the page cache and data versions)
    import traen.db.plan_item_models  # noqa: F401  (register the item store, fenced)
    import traen.db.second_opinion_models  # noqa: F401  (register the second opinions)
    import traen.db.session_report_models  # noqa: F401  (register the post-session record)
    import traen.db.shoe_models  # noqa: F401  (register the shoes and their picks)
    import traen.db.strength_models  # noqa: F401  (register the typed maxes)
    import traen.db.tool_call_models  # noqa: F401  (register the tool-call record)


@contextmanager
def session_scope(engine: Engine):
    session = Session(engine, expire_on_commit=False)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def open_session():
    """Convenience contextmanager: a session on the shared pooled engine.

    Usage::

        with open_session() as session:
            ...
    """
    with session_scope(get_engine()) as session:
        yield session


@contextmanager
def side_session():
    """:func:`open_session` on the side engine (:func:`get_side_engine`): a session whose
    connection checkout is bounded."""
    with session_scope(get_side_engine()) as session:
        yield session
