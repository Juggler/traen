"""The census scripts' one read-only connection (``scripts/census_db.py``) and its guard.

Every ``scripts/*_census.py`` runs this branch's code against production's data, as the
read-only role ``claude_readonly``. The same protections were fixed by hand three times: in
WP9's open-bottom census and WP8's manual census, each with its own copy, and then for the swim
census, which let a failure print its full text (libpq's message quotes the connection string,
password included) and read the athlete's zone through the app's default engine, and the
gate-triage census, which connected as the app role with no read-only guard at all. The
connection is now one module, and the ``census-read-only`` harness check holds every census to
it.

Everything here runs on the test database (conftest forces ``DATABASE_URL``): nothing
reaches production.
"""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa

from scripts.harness import ci_infra
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.models import SyncRun
from traen.db.session import get_engine, open_session
from traen.db.tenancy import provision_user
from traen.timezone import athlete_zone

ROOT = Path(__file__).resolve().parents[3]
#: A refused connection whose DSN carries a password the output must never show.
REFUSED = "postgresql://claude_readonly:pw-never-printed@127.0.0.1:1/traen"


def _write(conn: sa.Connection) -> None:
    conn.execute(sa.text("update athletes set name = name where false"))


# ── read-only by construction ────────────────────────────────────────────────


def test_every_census_transaction_is_read_only_whatever_the_dsn_or_the_session_says():
    """A DSN that asks for read-write still gets read-only transactions, and so does a session
    that turned its own default off: the engine states READ ONLY at the start of every
    transaction, so a write fails in Postgres (25006) without the census asking for anything."""
    from scripts.census_db import read_only_engine

    url = sa.engine.make_url(os.environ["DATABASE_URL"])  # the test database (conftest forces it)
    asks_for_writes = url.update_query_dict({"options": "-c default_transaction_read_only=off"})
    engine = read_only_engine(asks_for_writes.render_as_string(hide_password=False))
    try:
        with engine.connect() as conn:
            transaction = conn.begin()
            with pytest.raises(sa.exc.DBAPIError) as refused:
                _write(conn)
            transaction.rollback()
            assert refused.value.orig.sqlstate == "25006"  # read_only_sql_transaction

            with conn.begin():
                conn.exec_driver_sql("SET SESSION CHARACTERISTICS AS TRANSACTION READ WRITE")
            transaction = conn.begin()
            assert conn.exec_driver_sql("SHOW default_transaction_read_only").scalar() == "off"
            with pytest.raises(sa.exc.DBAPIError) as still_refused:
                _write(conn)
            transaction.rollback()
            assert still_refused.value.orig.sqlstate == "25006"
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("query", "env"),
    [
        ({"autocommit": "true"}, {}),
        ({}, {"PGOPTIONS": "-c default_transaction_read_only=off"}),
        ({"options": "-c default_transaction_read_only=off", "autocommit": "true"}, {}),
    ],
    ids=["autocommit", "pgoptions-off", "options-off-and-autocommit"],
)
def test_no_dsn_talks_a_census_transaction_into_a_write(query, env, monkeypatch):
    """The integration review's DSNs. ``autocommit=true`` reached psycopg, and then every statement
    was a transaction of its own: ``SET TRANSACTION READ ONLY`` bound nothing, and a default turned
    off inside a census transaction let the next statement write. The connect arguments keep the
    connection out of autocommit whatever the DSN says, so the transaction is one and stays
    read-only."""
    from scripts.census_db import read_only_engine

    for name, value in env.items():
        monkeypatch.setenv(name, value)
    url = sa.engine.make_url(os.environ["DATABASE_URL"]).update_query_dict(query)
    engine = read_only_engine(url.render_as_string(hide_password=False))
    try:
        with engine.connect() as conn:
            assert conn.connection.dbapi_connection.autocommit is False
            with conn.begin():
                conn.exec_driver_sql("SET default_transaction_read_only = off")
                with pytest.raises(sa.exc.DBAPIError) as refused:
                    _write(conn)
    finally:
        engine.dispose()
    assert refused.value.orig.sqlstate == "25006"


def test_a_census_connection_switched_to_autocommit_is_refused_at_its_next_begin():
    """``isolation_level="AUTOCOMMIT"`` would put the connection back where the DSN could: the
    begin check refuses a transaction it cannot hold read-only, before anything is read."""
    from scripts.census_db import read_only_engine

    engine = read_only_engine(os.environ["DATABASE_URL"])
    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            with pytest.raises(RuntimeError, match="autocommit"):
                conn.begin()
    finally:
        engine.dispose()


def test_set_transaction_read_only_holds_on_an_ordinary_connection():
    """``read_only`` is the statement the engine runs at every begin: on a read-write
    connection of the app's own it still refuses the write that follows."""
    from scripts.census_db import read_only

    with get_engine().connect() as conn, conn.begin():
        read_only(conn)
        with pytest.raises(sa.exc.DBAPIError) as refused:
            _write(conn)
    assert refused.value.orig.sqlstate == "25006"


# ── tenancy through use_athlete, the zone on the census's own connection ──────


def test_a_census_session_is_one_athletes_scope_on_their_own_calendar(monkeypatch):
    """``athlete_session`` scopes through ``use_athlete`` — the app's own tenant stamp, so RLS
    shows that athlete's rows and nobody else's, with no ``WHERE athlete_id`` — and pins the
    zone it read on the census's connection. ``use_athlete`` alone resolves it through the app's
    default engine, which in production is not the database the census reads."""
    import traen.db.context as context
    from scripts.census_db import athlete_session, read_only_engine

    athlete = provision_user("census-a@example.invalid")
    other = provision_user("census-b@example.invalid")
    window = {"window_start": dt.date(2026, 10, 12), "window_end": dt.date(2026, 10, 14), "status": "ok"}
    with use_athlete(athlete), open_session() as s:
        set_athlete_timezone(s, "America/New_York")
        s.add(SyncRun(**window))
    with use_athlete(other), open_session() as s:
        s.add_all([SyncRun(**window), SyncRun(**window)])

    def through_the_default_engine(_athlete_id):
        raise AssertionError("the census read the athlete's zone through the app's default engine")

    monkeypatch.setattr(context, "_read_stored_zone", through_the_default_engine)
    engine = read_only_engine(os.environ["DATABASE_URL"])
    try:
        with athlete_session(engine, athlete) as session:
            stamped = session.execute(sa.text("select current_setting('app.athlete_id')")).scalar()
            runs = session.execute(sa.select(sa.func.count()).select_from(SyncRun)).scalar()
            zone = athlete_zone()
        with pytest.raises(sa.exc.DBAPIError) as refused, athlete_session(engine, athlete) as session:
            session.execute(sa.text("update athletes set name = name where false"))
    finally:
        engine.dispose()
    assert (stamped, runs) == (str(athlete), 1)
    assert zone == ZoneInfo("America/New_York")
    assert refused.value.orig.sqlstate == "25006"


def test_an_athlete_with_no_stored_zone_reads_the_process_zone():
    """As the product reads it: nothing stored, or a name tzdata does not know, is the process zone."""
    from scripts.census_db import calendar_zone
    from traen.timezone import local_zone

    assert calendar_zone("America/New_York") == ZoneInfo("America/New_York")
    assert calendar_zone(None) == local_zone()
    assert calendar_zone("Not/A_Zone") == local_zone()


# ── nothing secret printed ───────────────────────────────────────────────────


def test_a_failure_line_is_the_type_and_sqlstate_never_the_text():
    from scripts.census_db import failure_line

    class InvalidPassword(Exception):
        sqlstate = "28P01"

    text = 'connection to "postgresql://claude_readonly:s3cret-pw@db/traen" failed'
    assert failure_line("x_census", InvalidPassword(text)) == "x_census failed: InvalidPassword, SQLSTATE 28P01"
    wrapped = sa.exc.OperationalError("select 1", {}, InvalidPassword(text))
    line = failure_line("x_census", wrapped)
    assert line == "x_census failed: OperationalError (InvalidPassword), SQLSTATE 28P01"
    assert "s3cret" not in failure_line("x_census", ValueError(text))


def test_the_dsn_is_the_read_only_roles(monkeypatch):
    """Unset, the census says which role to use; a stored ``postgresql://`` URL gets the
    project's driver (another would be a driver this project does not install)."""
    from scripts.census_db import census_dsn, census_url

    monkeypatch.delenv("TRAEN_CENSUS_DSN", raising=False)
    with pytest.raises(SystemExit) as unset:
        census_dsn()
    assert "claude_readonly" in str(unset.value)
    monkeypatch.setenv("TRAEN_CENSUS_DSN", REFUSED)
    assert census_dsn() == REFUSED
    assert census_url("postgresql://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert census_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert census_url("postgresql+psycopg://u:p@h/db") == "postgresql+psycopg://u:p@h/db"


# ── the guard: every census connects through the module ──────────────────────


def test_every_census_script_connects_through_the_shared_module():
    result = ci_infra.check_census_read_only()
    assert result.ok, result.detail


_SHARED = (
    "def read_only_engine(dsn):\n    ...\n\n\n"
    "def athlete_session(engine, athlete_id):\n    ...\n\n\n"
    "def failure_line(label, exc):\n    ...\n"
)
_THROUGH_THE_MODULE = (
    "from scripts.census_db import athlete_session, failure_line, read_only_engine\n\n\n"
    "def main():\n"
    "    engine = read_only_engine('dsn')\n"
    "    try:\n"
    "        with engine.connect() as conn, conn.begin():\n"
    "            conn.exec_driver_sql('select 1')\n"
    "    except Exception as exc:\n"
    "        print(failure_line('good_census', exc))\n"
)
_OWN_CONNECTIONS = {
    "own_engine_census.py": "import sqlalchemy as sa\nfrom scripts.census_db import failure_line\n\n"
                            "engine = sa.create_engine('postgresql://x')\n",
    "aliased_census.py": "from sqlalchemy import create_engine as make\nfrom scripts.census_db import failure_line\n\n"
                         "make('postgresql://x')\n",
    "dbapi_census.py": "import psycopg\nfrom scripts.census_db import failure_line\n\npsycopg.connect('x')\n",
    "bare_connect_census.py": "from psycopg import connect\n\nconnect('x')\n",
    "app_engine_census.py": "from traen.db.session import open_session\n\nwith open_session() as s:\n    pass\n",
    # The integration review's evasions: a factory bound to a name first, handed on, or reached
    # through getattr or importlib; the factory's own module; a DBAPI connect bound to a name; a
    # Session on the app's engine, its cache included.
    "assigned_factory_census.py": "import sqlalchemy as sa\n\nmake = sa.create_engine\nmake('postgresql://x')\n",
    "partial_factory_census.py": "import functools\nimport sqlalchemy as sa\n\n"
                                 "functools.partial(sa.create_engine, 'x')()\n",
    "getattr_factory_census.py": "import sqlalchemy as sa\n\ngetattr(sa, 'create_engine')('x')\n",
    "imported_factory_census.py": "import importlib\n\nimportlib.import_module('sqlalchemy').create_engine('x')\n",
    "engine_module_census.py": "import sqlalchemy.engine\n\nsqlalchemy.engine.create_engine('x')\n",
    "engine_module_alias_census.py": "from sqlalchemy.engine import create_engine as ce\n\nce('x')\n",
    "dbapi_alias_census.py": "import psycopg as pg\n\npg.connect('x')\n",
    "dbapi_assigned_census.py": "import psycopg\n\nopen_db = psycopg.connect\nopen_db('x')\n",
    "dbapi_class_census.py": "from psycopg import Connection as C\n\nC.connect('x')\n",
    "app_session_census.py": "from sqlalchemy.orm import Session\nfrom traen.db.session import get_engine\n\n"
                             "with Session(get_engine()) as s:\n    pass\n",
    "app_session_module_census.py": "from sqlalchemy.orm import Session\nimport traen.db.session as dbs\n\n"
                                    "Session(bind=dbs.create_read_only_engine())\n",
    "app_engine_cache_census.py": "from sqlalchemy.orm import Session\nfrom traen.db import session as dbs\n\n"
                                  "Session(bind=next(iter(dbs._ENGINES.values())))\n",
    "app_sessionmaker_census.py": "from sqlalchemy.orm import sessionmaker\n"
                                  "from traen.db.session import get_engine\n\n"
                                  "e = get_engine()\nsessionmaker(bind=e)()\n",
    # The census's own engine, but under it: no begin listener states READ ONLY or stamps the tenant.
    "raw_dbapi_census.py": "from scripts.census_db import failure_line, read_only_engine\n\n"
                           "read_only_engine('x').raw_connection().cursor()\nfailure_line\n",
    "raw_driver_census.py": "from scripts.census_db import failure_line, read_only_engine\n\n"
                            "with read_only_engine('x').connect() as conn:\n"
                            "    conn.connection.dbapi_connection.cursor()\nfailure_line\n",
}


def _plant(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def test_the_guard_passes_a_census_through_the_module_and_one_that_reads_no_database(tmp_path):
    check = ci_infra.check_census_read_only
    _plant(tmp_path, {
        "scripts/census_db.py": _SHARED,
        "scripts/good_census.py": _THROUGH_THE_MODULE,
        "scripts/files_census.py": "import json\n\nprint(json.dumps({}))\n",  # no database at all
        "scripts/prod_query.py": "import sqlalchemy as sa\n\nsa.create_engine('x')\n",  # not a census: out of scope
    })
    result = check(tmp_path)
    assert result.ok, result.detail


def test_the_guard_refuses_a_census_that_opens_its_own_connection(tmp_path):
    check = ci_infra.check_census_read_only
    _plant(tmp_path, {"scripts/census_db.py": _SHARED, "scripts/good_census.py": _THROUGH_THE_MODULE})
    _plant(tmp_path, {f"scripts/{name}": text for name, text in _OWN_CONNECTIONS.items()})
    result = check(tmp_path)
    assert not result.ok
    for name in _OWN_CONNECTIONS:
        assert f"scripts/{name}" in result.detail, name
    assert "scripts/good_census.py" not in result.detail


def test_the_guard_refuses_a_census_whose_failure_skips_the_failure_line(tmp_path):
    """The text of a connection failure is the leak, so a census that connects says what
    failed through ``failure_line`` and nothing else."""
    check = ci_infra.check_census_read_only
    _plant(tmp_path, {
        "scripts/census_db.py": _SHARED,
        "scripts/loud_census.py": "from scripts.census_db import read_only_engine\n\n"
                                  "engine = read_only_engine('dsn')\n",
    })
    result = check(tmp_path)
    assert not result.ok and "scripts/loud_census.py" in result.detail and "failure_line" in result.detail


def test_the_guard_refuses_a_shared_module_that_lost_a_piece(tmp_path):
    check = ci_infra.check_census_read_only
    _plant(tmp_path, {
        "scripts/census_db.py": _SHARED.replace("def athlete_session", "def a_session"),
        "scripts/good_census.py": _THROUGH_THE_MODULE,
    })
    result = check(tmp_path)
    assert not result.ok and "scripts/census_db.py" in result.detail and "athlete_session" in result.detail
    (tmp_path / "scripts" / "census_db.py").unlink()
    result = check(tmp_path)
    assert not result.ok and "scripts/census_db.py" in result.detail


# ── a failure's text: only failure_line may hold it ───────────────────────────


#: A census that connects through the module and then lets a failure's text out, one way each.
_LEAKS = {
    "print_str": "print(str(exc))",
    "print_exc": "print(exc)",
    "fstring": "print(f'failed: {exc}')",
    "repr": "print(repr(exc))",
    "args": "print(exc.args)",
    "exit_text": "raise SystemExit(str(exc))",
    "chained": "raise RuntimeError('census failed') from exc",
    "beside_the_line": "print(failure_line('x', exc), str(exc))",
    "reraised": "raise",
    "traceback": "import traceback\n        traceback.print_exc()",
    "logged": "import logging\n        logging.getLogger(__name__).exception('census failed')",
    "exc_info": "import logging\n        logging.getLogger(__name__).error('census failed', exc_info=True)",
}


def _handling(caught: str, body: str) -> str:
    """A census that connects through the module, whose first ``except`` catches ``caught`` and
    runs ``body``; a second hands its failure to ``failure_line`` as it should."""
    return (
        "import sqlalchemy as sa\nfrom scripts.census_db import failure_line, read_only_engine\n\n\n"
        "def main():\n"
        "    engine = read_only_engine('dsn')\n"
        "    try:\n"
        "        with engine.connect() as conn:\n"
        "            conn.exec_driver_sql('select 1')\n"
        f"    except {caught} as exc:\n"
        f"        {body}\n"
        "    try:\n"
        "        pass\n"
        "    except Exception as exc:\n"
        "        print(failure_line('x', exc))\n"
    )


@pytest.mark.parametrize("leak", list(_LEAKS))
def test_the_guard_refuses_a_census_that_lets_a_failures_text_out(tmp_path, leak):
    """libpq's message for a failed connection quotes the DSN, password included: an ``except``
    that can catch one hands its exception to ``failure_line`` and nowhere else, and nothing in
    a census prints a traceback."""
    check = ci_infra.check_census_read_only
    _plant(tmp_path, {
        "scripts/census_db.py": _SHARED,
        f"scripts/{leak}_census.py": _handling("Exception", _LEAKS[leak]),
    })
    result = check(tmp_path)
    assert not result.ok and f"scripts/{leak}_census.py" in result.detail, result.detail


@pytest.mark.parametrize("caught", ["sa.exc.DBAPIError", "(ValueError, sa.exc.OperationalError)", "BaseException"])
def test_a_database_error_handler_is_held_to_it_too(tmp_path, caught):
    check = ci_infra.check_census_read_only
    _plant(tmp_path, {"scripts/census_db.py": _SHARED, "scripts/db_census.py": _handling(caught, "print(str(exc))")})
    assert "scripts/db_census.py" in check(tmp_path).detail


def test_an_error_no_connection_raises_may_say_what_it_was(tmp_path):
    """A ValueError from the census's own arguments or files carries no connection string."""
    check = ci_infra.check_census_read_only
    _plant(tmp_path, {
        "scripts/census_db.py": _SHARED,
        "scripts/files_census.py": _handling("ValueError", "print(str(exc))"),
    })
    result = check(tmp_path)
    assert result.ok, result.detail


# ── the scope: every script that reads a census connection ────────────────────


def test_the_guard_reads_every_script_that_names_a_census_connection(tmp_path):
    """Not only ``*_census.py``: the replay, coverage and labelled-set censuses and the claims eval
    read ``TRAEN_CENSUS_DSN`` too, and a script that names the read-only role's secret, or imports
    the module, is held to the same rules. The owner's administration (``scripts/infra/``) and the
    production runner (``scripts/prod/``) are not censuses, nor is a script that names none of them."""
    check = ci_infra.check_census_read_only
    own = "import sqlalchemy as sa\n\nsa.create_engine({dsn})\n"
    _plant(tmp_path, {
        "scripts/census_db.py": _SHARED,
        "scripts/replay.py": "import os\n" + own.format(dsn="os.environ['TRAEN_CENSUS_DSN']"),
        "scripts/eval/claims.py": "import os\n" + own.format(dsn="os.getenv('TRAEN_CENSUS_DSN')"),
        "scripts/secret_reader.py": "# the CLAUDE_READONLY_URL secret\n" + own.format(dsn="'x'"),
        "scripts/through_module.py": "from scripts import census_db\n" + own.format(dsn="'x'"),
        "scripts/infra/bootstrap.py": "import os\n\nimport psycopg\n\n"
                                      "psycopg.connect(os.environ['CLAUDE_READONLY_URL'])\n",
        "scripts/prod/runner.py": "import sqlalchemy as sa\n\n"
                                  "READ_SECRET = 'CLAUDE_READONLY_URL'\nsa.create_engine('x')\n",
        "scripts/local_tool.py": own.format(dsn="'x'"),
    })
    detail = check(tmp_path).detail
    for rel in ("scripts/replay.py", "scripts/eval/claims.py", "scripts/secret_reader.py", "scripts/through_module.py"):
        assert rel in detail, rel
    for rel in ("scripts/infra/bootstrap.py", "scripts/prod/runner.py", "scripts/local_tool.py"):
        assert rel not in detail, rel


def test_the_guard_refuses_a_census_that_scopes_the_athlete_by_hand(tmp_path):
    """``use_athlete`` alone reads the athlete's zone through the app's default engine, another
    database in production; a tenant stamped in the census's own SQL is the copy the module
    replaced. A docstring may still say what not to do."""
    check = ci_infra.check_census_read_only
    _plant(tmp_path, {
        "scripts/census_db.py": _SHARED,
        "scripts/scoped_census.py": "from traen.db.context import use_athlete\n\nwith use_athlete(1):\n    pass\n",
        "scripts/stamped_census.py": "import sqlalchemy as sa\n\n"
                                     "STAMP = sa.text(\"select set_config('app.athlete_id', :aid, true)\")\n",
        "scripts/documented_census.py": "\"\"\"Never select set_config('app.athlete_id', ...) by hand.\"\"\"\n",
    })
    detail = check(tmp_path).detail
    assert "scripts/scoped_census.py" in detail and "scripts/stamped_census.py" in detail
    assert "scripts/documented_census.py" not in detail

