"""Shared fixtures for the traen test suite.

The whole suite runs against a real Postgres (``traen_test``), never the dev/prod
database. We force DATABASE_URL to the test DB at import time, create the schema
once per session, and reset it (every row deleted, the default athlete reseeded)
before any test that follows a write — the Postgres analogue of the old "fresh
SQLite file per test". Tests run as the default athlete (RLS
scopes every query to it).

Under pytest-xdist each worker gets a database of its own, ``traen_test_<worker>``,
created on first use (the ``traen`` role needs CREATEDB), so parallel workers never
see each other's rows. They share the source tree, so no test writes into it: a test
that plants a file (an offender a guard must catch, an untracked probe) plants it in
a copy, the ``scratch_tree`` fixture's (tests/traen/tree_copy.py) or its own under
``tmp_path``, because every worker, and every process a test starts, reads the real
tree. CI mounts the source read-only for the suite, so a write there fails at its line.

Settings are hermetic too: the suite sees the process environment and the declared
defaults, never the developer's on-disk ``.env`` (see the dotenv note below).
"""

import importlib
import logging
import os
import subprocess

import pytest
import structlog
from sqlalchemy.engine import make_url

_BASE_TEST_DATABASE_URL = os.environ.get(
    "TRAEN_TEST_DATABASE_URL", "postgresql+psycopg://traen:traen@localhost:5432/traen_test"
)
#: ``gw0``, ``gw1``, … in a pytest-xdist worker; unset in a plain run.
_XDIST_WORKER = os.environ.get("PYTEST_XDIST_WORKER")


def _worker_database_url(base: str, worker: str | None) -> str:
    """The base test database in a plain run; ``<base>_<worker>`` in an xdist worker."""
    if not worker:
        return base
    url = make_url(base)
    return url.set(database=f"{url.database}_{worker}").render_as_string(hide_password=False)


# Force the test database BEFORE any settings are read. A separate override exists
# for CI; the safety guard below refuses to reset anything not named "*test*".
TEST_DATABASE_URL = _worker_database_url(_BASE_TEST_DATABASE_URL, _XDIST_WORKER)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
# Pin the runtime-engine URL to the test DB too — config gained ``app_database_url``
# (the RLS-enforced runtime role), and a prod ``APP_DATABASE_URL`` sitting in a local
# ``.env`` must never reach the suite.
os.environ["APP_DATABASE_URL"] = TEST_DATABASE_URL
# No shoe-pick sweep in an app a test builds, nor in the e2e server, which inherits this environment: a sweep
# would write picks beside a test's own and call a model (``traen.shoes.pick_job``; its tests drive it directly).
os.environ["SHOE_PICK_SWEEP"] = "false"
os.environ["COACH_SWEEP"] = "false"

from pathlib import Path  # noqa: E402  (after the env is forced)

from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy import text as sa_text  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402

from tests.traen import tree_copy  # noqa: E402
from tests.traen.engines import create_db_engine  # noqa: E402
from traen.config import TraenSettings  # noqa: E402
from traen.db.coach import seed_athlete  # noqa: E402
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete  # noqa: E402
from traen.db.migrate import run_migrations  # noqa: E402
from traen.timezone import athlete_today  # noqa: E402

# Drop the on-disk ``.env`` from the settings sources for the whole suite: a test
# reads the process environment and the declared defaults, nothing else.
#
# pydantic-settings layers the dotenv file UNDER the process env but OVER the field
# defaults, and it reads that file itself — it never exports into ``os.environ``. So
# ``monkeypatch.setenv`` still wins (which is why most tests are unaffected), but
# ``monkeypatch.delenv`` CANNOT clear a value a populated repo ``.env`` supplies.
# Every test asserting on an ABSENT setting — no Google credentials, no FRESHENER_KEY (retired),
# no GARMIN_VAULT_KEY — therefore passed in CI, which has no ``.env``, and failed on
# any developer machine that had one. Ignoring the file outright is what makes a local
# run mean the same thing as a CI run. (The forced DATABASE_URL/APP_DATABASE_URL above
# stay: they PIN the test DB, which un-setting alone would not do.)
#
# ``tests/traen/test_config.py::test_settings_ignore_an_on_disk_dotenv`` pins this.
TraenSettings.model_config["env_file"] = None


#: The session-long clock shift the time-travel canary asks for, kept referenced so
#: it lives exactly as long as the session.
_CLOCK_OFFSET_TRAVEL = None


def pytest_configure(config):
    """Move Python's wall clock ``TRAEN_TEST_CLOCK_OFFSET_SECONDS`` into the future.

    For the time-travel canary (.github/workflows/time-travel.yml), which runs
    this suite as if it were 7 or 45 days from now — at 23:15 UTC, when the UTC and
    Copenhagen dates differ — to find the tests that will go red on main by
    themselves when the calendar reaches them. September 2026's 86-hour red main
    was one: test_claims.py pinned a date and compared it with the database's
    ``now()``, and nothing failed until the day came.

    Both clocks have to move together. Postgres runs under libfaketime (the
    workflow starts it with the same offset), so ``now()`` and ``CURRENT_DATE``
    shift in SQL; this shifts ``datetime.now()``, ``date.today()`` and
    ``time.time()`` in Python. ``tick=True`` keeps the clock running, so the two
    stay seconds apart for the whole run. Nested ``time_machine.travel`` in a test
    still wins inside that test, as it should.

    Not libfaketime for Python: libfaketime 0.9.10 breaks Python 3.12's
    ``time.sleep`` (``clock_nanosleep`` fails with EINVAL, or hangs when the
    monotonic clock is faked too). time-machine moves only the wall clock, so
    sleeps and timeouts stay real. Child processes see the real clock.

    It also sets structlog's logging for the session (``_structlog_defaults_with_plain_tracebacks``).
    """
    global _CLOCK_OFFSET_TRAVEL
    _structlog_defaults_with_plain_tracebacks()
    offset = os.environ.get("TRAEN_TEST_CLOCK_OFFSET_SECONDS")
    if not offset:
        return
    from datetime import datetime, timedelta, timezone

    import time_machine

    destination = datetime.now(timezone.utc) + timedelta(seconds=int(offset))
    _CLOCK_OFFSET_TRAVEL = time_machine.travel(destination, tick=True)
    _CLOCK_OFFSET_TRAVEL.start()


def pytest_unconfigure(config):
    if _CLOCK_OFFSET_TRAVEL is not None:
        _CLOCK_OFFSET_TRAVEL.stop()


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    """Keep only this CI shard's files when ``TRAEN_TEST_SHARD=I/N`` is set (tests/traen/shards.py)."""
    spec = os.environ.get("TRAEN_TEST_SHARD")
    if not spec:
        return
    from tests.traen import shards

    index, count = shards.parse(spec)
    files = [item.nodeid.split("::", 1)[0] for item in items]
    mine = set(shards.assign(files, shards.load_weights(), count)[index - 1])
    keep = [item for item, file in zip(items, files) if file in mine]
    config.hook.pytest_deselected(items=[item for item, file in zip(items, files) if file not in mine])
    items[:] = keep


#: Connections one xdist worker can hold at once. Measured 2026-09-24 at four workers:
#: 3-7 at the median but 23-31 at the peak (thread-pool concurrency tests, the e2e app
#: server's own pool, engines not yet collected), and four peaks together exhausted a
#: default max_connections=100 server — `remaining connection slots are reserved`,
#: failing whichever test connected next. The measured peak plus a margin.
_CONNECTIONS_PER_WORKER = 35


@pytest.hookimpl(optionalhook=True)  # xdist's hook: a run without xdist must not reject it
def pytest_xdist_auto_num_workers(config):
    """`-n auto`: a worker per CPU, but never more than the test server has connections for.

    On CI's two-CPU runner that is two either way; on a many-core laptop against a
    stock Postgres it is two instead of sixteen, which is the difference between a
    fast suite and a flaky one. Raise the server's max_connections to use more.
    """
    cpus = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
    engine = create_engine(_BASE_TEST_DATABASE_URL)
    try:
        with engine.connect() as conn:
            available = conn.execute(sa_text(
                "SELECT current_setting('max_connections')::int"
                " - current_setting('superuser_reserved_connections')::int"
                " - coalesce(current_setting('reserved_connections', true), '0')::int"
            )).scalar()
    except DBAPIError:
        return None  # xdist's own default; the session fixture reports the unreachable database
    finally:
        engine.dispose()
    return max(1, min(cpus, available // _CONNECTIONS_PER_WORKER))


def _ensure_worker_database() -> None:
    """Create this xdist worker's own database if it does not exist yet.

    Connects to the base test database (which must exist) and issues CREATE
    DATABASE as the ``traen`` role, so the role needs CREATEDB — checks.yml,
    time-travel.yml, scripts/dev_postgres.sh and scripts/cloud_bootstrap.sh
    grant it. CREATEDB bypasses nothing: row-level
    security binds a role unless it is a superuser or BYPASSRLS, and ``traen``
    is neither. The database outlives the run on purpose; the next session
    reuses it, and _pg_schema rebuilds its schema.
    """
    if not _XDIST_WORKER:
        return
    name = make_url(TEST_DATABASE_URL).database
    admin = create_engine(_BASE_TEST_DATABASE_URL, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            if conn.execute(sa_text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}).scalar():
                return
            try:
                conn.execute(sa_text(f'CREATE DATABASE "{name}"'))
            except DBAPIError as exc:
                raise RuntimeError(
                    f"could not create {name!r}, this xdist worker's own test database: {exc.orig}. "
                    "The parallel suite needs the traen role to hold CREATEDB — run "
                    "`bash scripts/dev_postgres.sh`, or as a superuser `ALTER ROLE traen CREATEDB`."
                ) from exc
    finally:
        admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def _pg_schema():
    """Reset traen_test to a clean, Alembic-migrated schema once per session."""
    if "test" not in TEST_DATABASE_URL:  # never build/reset a non-test database
        raise RuntimeError(f"refusing to run tests against non-test DB: {TEST_DATABASE_URL}")
    _ensure_worker_database()
    engine = create_db_engine()
    try:
        # Drop/recreate the app schema outright, then migrate to head — the real
        # schema path. Dropping the schema (rather than DROP OWNED, which fails when
        # the role owns database-required objects) is robust whatever the role owns.
        with engine.begin() as conn:
            conn.execute(sa_text("DROP SCHEMA public CASCADE"))
            conn.execute(sa_text("CREATE SCHEMA public"))
        run_migrations()
        with use_athlete(DEFAULT_ATHLETE_ID):  # named: the first test may run fail-closed
            seed_athlete(engine)  # seed the default athlete
        yield
    finally:
        engine.dispose()
        if _reset_engine is not None:
            _reset_engine.dispose()


#: The folders of ``tests/traen`` whose every test runs fail-closed: each tests a surface that runs
#: that way in production (``pytest_runtest_setup`` below). A test elsewhere opts in with
#: ``@pytest.mark.fail_closed`` (a module with ``pytestmark``); the ``fail-closed-tests`` check names
#: a test elsewhere that can reach the server without the mark.
FAIL_CLOSED_DIRS = ("app", "commands", "e2e", "garmin")


def runs_fail_closed(item: pytest.Item) -> bool:
    """Whether ``item`` runs in production's tenancy mode: under a ``FAIL_CLOSED_DIRS`` folder, or marked."""
    folder = item.path.relative_to(Path(__file__).parent).parts[0]
    return folder in FAIL_CLOSED_DIRS or item.get_closest_marker("fail_closed") is not None


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    """Each test starts in the tenancy mode of the surface it tests, whatever the last test left, and
    so does every fixture its setup builds, at any scope: this runs before pytest sets up the first.

    The flag (``traen.db.context.require_explicit_athlete``) is process-global. Production sets it
    for the whole server process (``traen serve``: every request, ``/mcp`` call and job the app
    runs) and for ``sync``, ``doctor``, the ``db`` replays and ``tool`` (``scripts/prod/traen_prod.py``
    sets it for every command it runs). There a path that forgot ``use_athlete()`` fails: an unscoped
    read or write of an athlete's table errors in Postgres. Tests of those surfaces
    (``runs_fail_closed``) run the same way, so such a path cannot pass the suite on the default
    athlete it would never have in production; their own seeding names its athlete. Every other
    test keeps the CLI's implicit default athlete, which the per-test reset seeds. A module- or
    session-scoped fixture is built in the mode of the first test that asks for it, so one that
    touches an athlete's table names its athlete (``_pg_schema``).
    """
    import traen.db.context as _ctx

    _ctx._explicit_required = runs_fail_closed(item)
    os.environ.pop("TRAEN_REQUIRE_EXPLICIT_ATHLETE", None)


@pytest.fixture(autouse=True)
def _reset_athlete_zone():
    """No test may hand its calendar to the next one.

    The athlete zone lives in ContextVars (``traen.timezone``), and pytest runs
    every test in ONE context — so a bare ``set`` that outlives its block is
    process-wide for the rest of the session. That is a real defect when it
    happens in product code (fixed: ``set_scope_zone``), but the fixture is the
    guard, because the symptom appears in a DIFFERENT file from the cause and
    only where the local and UTC dates differ: a UTC runner at 23:21Z read
    Copenhagen's next-day date and failed eight sync/manual assertions that have
    nothing to do with timezones. Reset both vars around every test so a failure
    like that can only ever be about the test that caused it.
    """
    import traen.timezone as _tz

    scope, override = _tz._SCOPE_ZONE.set(None), _tz._OVERRIDE_ZONE.set(None)
    try:
        yield
    finally:
        _tz._SCOPE_ZONE.reset(scope)
        _tz._OVERRIDE_ZONE.reset(override)


@pytest.fixture
def copenhagen_midday():
    """Wednesday 14 October 2026 (2026-W42), midday on a Copenhagen athlete's clock: the process clock
    frozen there and the athlete zone pinned, for the module that asks for it
    (``pytestmark = pytest.mark.usefixtures("copenhagen_midday")``)."""
    import datetime as dt
    from zoneinfo import ZoneInfo

    import time_machine

    from traen.timezone import use_athlete_zone

    cph = ZoneInfo("Europe/Copenhagen")
    with time_machine.travel(dt.datetime(2026, 10, 14, 12, 0, tzinfo=cph), tick=False), use_athlete_zone(cph):
        yield


# ── the per-test reset ───────────────────────────────────────────────────────
#
# It used to be `TRUNCATE <all 51 tables> RESTART IDENTITY CASCADE` on an engine
# built and disposed before EVERY test: 246 ms each, 76% of a 40-minute suite in
# which half the test bodies take under 10 ms. TRUNCATE also recreates every table
# and index file, ~1.7M fsyncs a CI run. Measured after the change (2026-09-24, one
# serial run): 2,476 resets for 6,296 tests — 61% need none — at 4.2 ms each, and
# the serial suite went from 14m39s to 7m17s on the same machine.
#
# - Skip it when nothing wrote. Every SQLAlchemy engine in the process — the app's
#   pooled one, Alembic's, a test's own — reports its statements to
#   `_note_statement`, and anything but a read or a transaction verb marks the
#   database dirty. A subprocess can write where no listener hears it, so starting
#   one marks it dirty too.
# - When dirty, `DELETE FROM athletes`. Every other table's athlete_id references
#   athletes ON DELETE CASCADE (tests/traen/db/test_reset_cascade.py fails a table
#   that does not), and an FK cascade is not subject to row-level security, so the
#   one statement empties every athlete's rows — including rows the RLS-bound
#   `traen` role cannot even see. Then rewind every sequence (what RESTART IDENTITY
#   did) and reseed.
# - One engine for the whole session, not one per test.
# - A process the suite starts and keeps running (the browser tests' app server)
#   reports each transaction that changed a row to a write log (`db_write_log`),
#   read before every reset decision: its writes count as this process's do.
# - Rows several tests only read can be seeded once for all of them (`shared_seed`):
#   the database keeps them until something writes or a test that did not ask for
#   them comes next.

#: Statements that cannot change a row. Anything else — INSERT, UPDATE, DELETE,
#: TRUNCATE, DDL, a CTE, a statement led by a comment — counts as a write; a false
#: "dirty" costs one reset, a false "clean" leaks rows into the next test.
_READ_ONLY_VERBS = ("select", "show", "set", "begin", "commit", "rollback", "savepoint", "release", "explain")

_db_dirty = True  # the session fixture migrates and seeds before the first test
_resetting = False
_reset_engine: Engine | None = None
#: The `shared_seed` call whose rows the database holds on top of the reset's, or None.
#: They are exactly that call's rows while `_db_dirty` is False.
_held_seed: tuple | None = None
#: Each write log (`db_write_log`) and its size when last read.
_write_logs: dict[Path, int] = {}


def _note_statement(conn, cursor, statement, parameters, context, executemany):
    global _db_dirty
    if not _resetting and not statement.lstrip()[:9].lower().startswith(_READ_ONLY_VERBS):
        _db_dirty = True


def _note_logged_writes() -> None:
    """Mark the database dirty if a write log grew since it was last read."""
    global _db_dirty
    for path, seen in _write_logs.items():
        size = path.stat().st_size
        if size != seen:
            _write_logs[path] = size
            _db_dirty = True


event.listen(Engine, "before_cursor_execute", _note_statement)

_popen_init = subprocess.Popen.__init__


def _popen_marks_dirty(self, *args, **kwargs):
    global _db_dirty
    _db_dirty = True
    _popen_init(self, *args, **kwargs)


subprocess.Popen.__init__ = _popen_marks_dirty


def _reset_database() -> None:
    global _reset_engine, _resetting
    if _reset_engine is None:
        _reset_engine = create_db_engine()
    _resetting = True
    try:
        with _reset_engine.begin() as conn:
            conn.execute(sa_text("DELETE FROM athletes"))
            conn.execute(sa_text(
                "SELECT setval(format('%I.%I', schemaname, sequencename)::regclass, 1, false) "
                "FROM pg_sequences WHERE schemaname = 'public'"
            ))
        with use_athlete(DEFAULT_ATHLETE_ID):  # named, since a fail-closed test can reset here (shared_seed)
            seed_athlete(_reset_engine)  # the default athlete (schema is at head)
    finally:
        _resetting = False


def _reset() -> None:
    """Reset the database to the default athlete alone, and mark it clean."""
    global _db_dirty, _held_seed, _reset_engine
    try:
        _reset_database()
    except DBAPIError:
        # A pooled connection can go stale under a test that rebuilt the schema
        # (test_live_schema's round trip recreates enum types, and a plan psycopg
        # prepared against the old ones fails once). A fresh connection is the fix.
        _reset_engine.dispose()
        _reset_engine = None
        _reset_database()
    _db_dirty, _held_seed = False, None


@pytest.fixture(autouse=True)
def _pg_clean(request):
    """Hand every test a clean, freshly seeded database — resetting only after a write.

    A test that asks for ``shared_seed`` is handed the rows a ``shared_seed`` call left, if nothing
    has written since: its own call decides whether they are the ones it needs.
    """
    _note_logged_writes()
    if _db_dirty or (_held_seed is not None and "shared_seed" not in request.fixturenames):
        _reset()
    yield


@pytest.fixture
def shared_seed():
    """Seed rows that several tests only read once for all of them: ``shared_seed(seed, *args, **kwargs)``.

    Calls ``seed(*args, **kwargs)`` on a reset database, unless the database holds what the same call
    wrote there today and nothing has written since. Either way the test reads exactly the rows that
    call writes on a reset database. Any write the reset hears ends the sharing, the app server's
    included (``db_write_log``), so a test that writes stays correct and costs the next one a seed.
    Call it before the test's own first write: a reseed would lose that write, so it is refused.
    """

    def _seed(seed, *args, **kwargs) -> None:
        global _db_dirty, _held_seed
        if _db_dirty:
            pytest.fail("shared_seed() must come before the test's own writes, which a reseed would lose")
        key = (seed.__module__, seed.__qualname__, args, sorted(kwargs.items()), athlete_today())
        _note_logged_writes()
        if key == _held_seed and not _db_dirty:
            return
        if _db_dirty or _held_seed is not None:
            _reset()
        seed(*args, **kwargs)
        _db_dirty, _held_seed = False, key

    return _seed


@pytest.fixture(scope="session")
def db_write_log(tmp_path_factory) -> Path:
    """A file for a process the suite starts to append one byte to per transaction that changes a
    row in this database (``tests/traen/e2e/_serve.py``, which ``_note_statement`` cannot hear).
    Each reset decision reads it first, and a log that grew is a write."""
    path = tmp_path_factory.mktemp("db-writes") / "writes.log"
    path.touch()
    _write_logs[path] = 0
    return path


@pytest.fixture
def engine() -> Engine:
    """The shared, pooled runtime engine (``get_engine``), for a test that hands an engine to the code
    under test or opens sessions on it. Never dispose of it: the pool is the whole worker's. A test
    whose engine must be its own builds one with ``tests/traen/engines.py``."""
    from traen.db.session import get_engine

    return get_engine()


@pytest.fixture
def db_session():
    """A session on the shared pool, as production opens one (``open_session``), committed when the
    test ends. Each transaction stamps the athlete in scope when it begins: the default athlete
    outside the fail-closed folders, and none inside them (``pytest_runtest_setup``), where the test
    enters ``use_athlete`` before its first query. Inline, ``with open_session() as s`` is the same."""
    from traen.db.session import open_session

    with open_session() as session:
        yield session


@pytest.fixture
def seed_coach_db(tmp_path):
    """Factory: write plan text to temp files and import them into the plan store.

    Test fixtures keep their readable YAML literals; the importer (``tests/traen/plan_import.py``)
    reconciles the store to the files. It seeds the athlete in scope, or the default athlete, named,
    when none is: a test that runs fail-closed seeds as one that does not.

        seed_coach_db(plan_yaml="notes: x\\n", weeks={"2026-W28": WEEK_YAML})
    """
    from contextlib import nullcontext

    import traen.db.context as _ctx
    from tests.traen.plan_import import import_files
    from traen.db.coach import seed_athlete
    from traen.db.session import get_engine

    def _seed(*, plan_yaml: str | None = None, weeks: dict[str, str] | None = None) -> None:
        plan_root = tmp_path / "_seed_src" / "plan"
        (plan_root / "weeks").mkdir(parents=True, exist_ok=True)
        if plan_yaml is not None:
            (plan_root / "plan.yaml").write_text(plan_yaml, encoding="utf-8")
        for iso_week, text in (weeks or {}).items():
            (plan_root / "weeks" / f"{iso_week}.yaml").write_text(text, encoding="utf-8")
        engine = get_engine()
        scoped = _ctx._current_athlete.get() is not None
        with nullcontext() if scoped else use_athlete(DEFAULT_ATHLETE_ID):
            seed_athlete(engine)  # schema is already at head (see _pg_schema)
            # allow_empty: seeds legitimately hold no plan.yaml / weeks
            import_files(engine, plan_root, reason="test seed", allow_empty=True)

    return _seed


#: The checkout the suite runs from: the tree a planting test must never write.
_REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def _tree_copy(tmp_path_factory):
    """This worker's private copy of the repository, built the first time a test asks."""
    copy = tmp_path_factory.mktemp("scratch-tree")
    return copy, tree_copy.build(_REPO, copy)


@pytest.fixture
def scratch_tree(_tree_copy, monkeypatch):
    """A private copy of the repository for a test that plants code, with the harness reading it.

    Plant here, never in the real tree (tests/traen/tree_copy.py says what that cost).
    For the test's duration every path of ``scripts/harness/paths.py`` under the checkout
    (``ROOT``, ``TRAEN``, …) points into the copy; every harness module reads them from
    that one module at call time, so a guard called with no argument reads the copy.
    Whatever the test changed, created or deleted in it is put back afterwards.
    """
    copy, state = _tree_copy
    harness_paths = importlib.import_module("scripts.harness.paths")
    for name, path in tree_copy.rebased(vars(harness_paths), _REPO, copy).items():
        monkeypatch.setattr(harness_paths, name, path)
    yield copy
    tree_copy.reset(copy, _REPO, state)


#: The user ``cli_subject`` provisions: a subject, not an email.
CLI_SUBJECT = "test|cli-ambient"


@pytest.fixture
def cli_subject(monkeypatch) -> str:
    """Run the CLI as a provisioned user on the default tenant, where the suite seeds.

    A command that acts on one athlete refuses without ``TRAEN_SUBJECT``
    (``traen.commands.subject.require_subject``). This user is mapped onto
    ``DEFAULT_ATHLETE_ID``, so a test that seeds the default tenant and then runs such
    a command reads and writes the same rows. Opt in per test or module; never autouse,
    which would hide the refusal.
    """
    from traen.db.context import DEFAULT_ATHLETE_ID, SUBJECT_ENV
    from traen.db.tenancy import provision_user

    provision_user(CLI_SUBJECT, athlete_id=DEFAULT_ATHLETE_ID)
    monkeypatch.setenv(SUBJECT_ENV, CLI_SUBJECT)
    return CLI_SUBJECT


def _structlog_defaults_with_plain_tracebacks() -> None:
    """structlog's default configuration, except that a logged exception prints as a plain traceback.

    The default renderer's rich traceback lists every frame's local variables, and rendering one
    cost the suite 1.5-8 s for each exception a test logs (a refused route, a failed sign-in, a raw
    that fails to transform). Production logs plain ones too (``traen.cli.configure_logging``).
    """
    structlog.reset_defaults()
    *processors, _renderer = structlog.get_config()["processors"]
    structlog.configure(processors=[
        *processors, structlog.dev.ConsoleRenderer(exception_formatter=structlog.dev.plain_traceback),
    ])


@pytest.fixture(autouse=True)
def _reset_structlog():
    """Undo any structlog.configure done by CLI invocations under test.

    traen.cli.configure_logging() runs in the Typer callback, so CliRunner-based
    tests mutate structlog's global config; without a reset that leaks into the
    rest of the repo's suite (app tests assert on captured log output). The root
    logger's handler it installs goes too.
    """
    yield
    _structlog_defaults_with_plain_tracebacks()
    root = logging.getLogger()
    for handler in [h for h in root.handlers if type(h).__name__ == "_StderrHandler"]:
        root.removeHandler(handler)


