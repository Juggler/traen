"""No log line or terminal output carries a database exception's text (WP39: O11, F74).

libpq quotes the connection string, password included, into a connection failure. The CLI's logging
(``traen.cli.configure_logging``) keeps a logged exception's type and SQLSTATE and drops its text and
traceback when ``traen.db.errors.loggable_traceback`` says to, on structlog and on the stdlib loggers
that log tracebacks; an uncaught database error in a command prints the same and exits 2. Any other
traceback is logged and raised as it always was.
"""

from __future__ import annotations

import logging

import psycopg
import pytest
import structlog
from sqlalchemy.exc import OperationalError
from typer.testing import CliRunner

from traen.cli import app, configure_logging

SECRET = "hunter2-wp39"

#: The stdlib loggers that log tracebacks (the modules' own) and uvicorn's error logger.
STDLIB_LOGGERS = (
    "traen.analytics.execution",
    "traen.analytics.session_analysis.history",
    "traen.analytics.session_analysis.subject",
    "uvicorn.error",
)


def _database_error() -> OperationalError:
    """A connection failure as SQLAlchemy raises it, quoting a connection string."""
    orig = psycopg.OperationalError(f'connection to server failed: user=traen password={SECRET} host=db')
    try:
        try:
            raise orig
        except psycopg.Error as exc:
            raise OperationalError("SELECT 1", {}, exc) from exc
    except OperationalError as wrapped:
        return wrapped


def _ordinary_error() -> ValueError:
    try:
        raise ValueError("an ordinary bug in a split")
    except ValueError as exc:
        return exc


@pytest.fixture
def restore_uvicorn_logging():
    """uvicorn's own dictConfig points its handlers at this test's stderr; put them back after."""
    loggers = [logging.getLogger(name) for name in ("uvicorn", "uvicorn.error", "uvicorn.access")]
    saved = [(lg, lg.handlers[:], lg.propagate, lg.level) for lg in loggers]
    yield
    for lg, handlers, propagate, level in saved:
        lg.handlers[:] = handlers
        lg.propagate, lg.level = propagate, level


def _log_through_structlog(exc: BaseException) -> None:
    log = structlog.get_logger("traen.planted")
    try:
        raise exc
    except BaseException:
        log.exception("export failed")
        log.warning("export failed, as True", exc_info=True)
    log.warning("export failed, as an instance", exc_info=exc)
    log.warning("export failed, as a tuple", exc_info=(type(exc), exc, exc.__traceback__))


def _uvicorn_as_serve_starts_it() -> None:
    """uvicorn configures its loggers (own handlers, no propagation) from the config ``traen serve``
    hands it."""
    import uvicorn

    from traen.commands.serve import uvicorn_log_config

    uvicorn.Config("traen.app.server:build_app", factory=True, log_config=uvicorn_log_config())


def test_a_logged_database_error_prints_no_connection_text(capsys, monkeypatch, restore_uvicorn_logging):
    configure_logging()

    _log_through_structlog(_database_error())
    err = capsys.readouterr().err
    assert SECRET not in err and "password=" not in err, err
    assert err.count("export failed") == 4 and "OperationalError" in err and "Traceback" not in err

    _bare_root(monkeypatch)
    configure_logging()
    for name in STDLIB_LOGGERS[:3]:
        try:
            raise _database_error()
        except OperationalError:
            logging.getLogger(name).warning("live adherence failed", exc_info=True)
    err = capsys.readouterr().err
    assert err.count("live adherence failed") == 3, err
    assert SECRET not in err and "Traceback" not in err and "OperationalError" in err, err

    _uvicorn_as_serve_starts_it()
    logging.getLogger("uvicorn.error").error("Exception in ASGI application", exc_info=_database_error())
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d', "10.0.0.1", "GET", "/", "1.1", 500, exc_info=_database_error()
    )
    out, err = capsys.readouterr()
    assert "Exception in ASGI application" in err and "OperationalError" in err, err
    assert '"GET / HTTP/1.1" 500' in out, out  # the access formatter still reads its arguments
    assert SECRET not in err + out and "Traceback" not in err + out, err + out


def test_a_withheld_line_keeps_the_sqlstate(capsys, monkeypatch):
    """The reduced line keeps the SQLSTATE even when the call site already names the error's type
    (``request.failed`` logs ``error=type(exc).__name__``)."""
    from psycopg.errors import UniqueViolation
    from sqlalchemy.exc import IntegrityError

    def constraint_error() -> IntegrityError:
        try:
            try:
                raise UniqueViolation(f"duplicate key; row quoted: {SECRET}")
            except psycopg.Error as exc:
                raise IntegrityError("INSERT", {}, exc) from exc
        except IntegrityError as wrapped:
            return wrapped

    assert UniqueViolation.sqlstate == "23505"
    configure_logging()
    structlog.get_logger("traen.planted").error("request.failed", error="IntegrityError", exc_info=constraint_error())
    err = capsys.readouterr().err
    assert "23505" in err and SECRET not in err, err

    _bare_root(monkeypatch)
    configure_logging()
    logging.getLogger("traen.analytics.execution").warning("live adherence failed", exc_info=constraint_error())
    err = capsys.readouterr().err
    assert "23505" in err and SECRET not in err, err


def test_an_ordinary_traceback_is_logged_as_before(capsys, monkeypatch, restore_uvicorn_logging):
    configure_logging()

    _log_through_structlog(_ordinary_error())
    err = capsys.readouterr().err
    assert err.count("ValueError: an ordinary bug in a split") == 4 and err.count("Traceback") == 4, err

    _bare_root(monkeypatch)
    configure_logging()
    for name in STDLIB_LOGGERS[:3]:
        logging.getLogger(name).warning("comparator failed", exc_info=_ordinary_error())
    err = capsys.readouterr().err
    assert err.count("ValueError: an ordinary bug in a split") == 3, err

    _uvicorn_as_serve_starts_it()
    logging.getLogger("uvicorn.error").error("Exception in ASGI application", exc_info=_ordinary_error())
    err = capsys.readouterr().err
    assert "Traceback" in err and "ValueError: an ordinary bug in a split" in err, err


def _bare_root(monkeypatch) -> None:
    """The root logger as a CLI process starts it, with none of pytest's capture handlers (added
    as the test's call begins, so this runs in the test body): what a stdlib record prints then
    reaches stderr (``capsys``). The handlers come back after the test."""
    monkeypatch.setattr(logging.getLogger(), "handlers", [])


#: Loggers no module of traen configures: SQLAlchemy's pool (where a connection error's libpq text
#: surfaces), asyncio's unretrieved-task report, and a name nobody has heard of.
ANY_STDLIB_LOGGERS = ("sqlalchemy.pool", "asyncio", "wp39.nobody.has.heard.of.this")


@pytest.mark.parametrize("name", ANY_STDLIB_LOGGERS)
def test_any_stdlib_logger_prints_no_database_text(capsys, monkeypatch, name):
    from psycopg.errors import UniqueViolation
    from sqlalchemy.exc import IntegrityError

    _bare_root(monkeypatch)
    try:
        try:
            raise UniqueViolation(f"duplicate key; user=traen password={SECRET}")
        except psycopg.Error as exc:
            raise IntegrityError("INSERT", {}, exc) from exc
    except IntegrityError:
        configure_logging()
        logging.getLogger(name).error("Exception during reset or similar", exc_info=True)
    err = capsys.readouterr().err
    assert "Exception during reset or similar" in err, err
    assert SECRET not in err and "Traceback" not in err, err
    assert "UniqueViolation" in err and "23505" in err, err


@pytest.mark.parametrize("name", ANY_STDLIB_LOGGERS)
def test_any_stdlib_logger_prints_an_ordinary_traceback_as_before(capsys, monkeypatch, name):
    _bare_root(monkeypatch)
    configure_logging()
    logging.getLogger(name).error("Exception during reset or similar", exc_info=_ordinary_error())
    err = capsys.readouterr().err
    assert "Exception during reset or similar" in err and "Traceback" in err, err
    assert "ValueError: an ordinary bug in a split" in err, err


@pytest.mark.parametrize("name", ["wp39.malformed", "uvicorn.error"], ids=["root handler", "uvicorn handler"])
def test_a_malformed_record_never_raises_into_the_caller(capsys, monkeypatch, restore_uvicorn_logging, name):
    """A filter that raises is not caught by logging (``handleError`` wraps ``emit`` only), so a
    record whose message and arguments do not match must pass the filter untouched; logging
    reports its formatting error as always. Its database traceback still goes."""
    _bare_root(monkeypatch)
    configure_logging()
    _uvicorn_as_serve_starts_it()
    monkeypatch.setattr(logging, "raiseExceptions", True)
    logger = logging.getLogger(name)

    logger.warning("%s %s", "one")
    logger.warning("%s %s", "one", exc_info=_database_error())

    err = capsys.readouterr().err
    assert "--- Logging error ---" in err, err  # logging's own report of the bad call, as before
    assert SECRET not in err, err


@pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)
def test_a_dead_swim_parse_task_logs_no_database_text():
    """``swim_jobs``' dead-task line renders the exception outside any handler, where the harness
    check cannot see it, so it says it through ``safe_text``."""
    import asyncio

    from structlog.testing import capture_logs

    from traen.interactions.swim_jobs import SwimJobRegistry

    async def dies():
        raise _database_error()

    async def finished_task():
        task = asyncio.ensure_future(dies())
        await asyncio.gather(task, return_exceptions=True)
        return task

    task = asyncio.run(finished_task())
    with capture_logs() as logs:
        SwimJobRegistry()._reap("job-1", task)
    (line,) = [entry for entry in logs if entry["event"] == "swim parse job task died unexpectedly"]
    assert SECRET not in line["error"] and line["error"].startswith("database error (OperationalError"), line


def test_an_uncaught_database_error_prints_its_type_and_exits_2(monkeypatch):
    def broken_session(*args, **kwargs):
        raise _database_error()

    monkeypatch.setattr("traen.db.session.open_session", broken_session)
    result = CliRunner().invoke(app, ["users", "list"])

    assert result.exit_code == 2, result.output
    assert isinstance(result.exception, SystemExit)
    assert "error: database error (OperationalError" in result.stderr, result.output
    assert SECRET not in result.output


def test_an_uncaught_ordinary_error_is_raised_as_before(monkeypatch):
    def broken_session(*args, **kwargs):
        raise _ordinary_error()

    monkeypatch.setattr("traen.db.session.open_session", broken_session)
    result = CliRunner().invoke(app, ["users", "list"])

    assert result.exit_code == 1
    assert isinstance(result.exception, ValueError)


def test_doctor_exits_2_when_the_database_is_unreachable(monkeypatch):
    """F74: exit 2 is "the command could not run", as doctor's docstring says, and the line
    names the error's type, never libpq's text (which names the host)."""
    from traen.db.session import dispose_engines

    url = f"postgresql+psycopg://traen:{SECRET}@127.0.0.1:1/traen_test_unreachable"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("APP_DATABASE_URL", url)
    try:
        results = [
            # The callback's subject lookup is the first database call when TRAEN_SUBJECT is set,
            # as scripts/prod/traen_prod.py always sets it.
            CliRunner().invoke(app, ["doctor", "--all"], env={"TRAEN_SUBJECT": subject})
            for subject in ("", "someone@example.com")
        ]
    finally:
        dispose_engines()

    for result in results:
        assert result.exit_code == 2, result.output
        assert "error: database error (OperationalError" in result.stderr, result.output
        assert SECRET not in result.output and "127.0.0.1" not in result.output
