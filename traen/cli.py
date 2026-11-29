"""traen - the operator's training data toolbelt.

Syncs Garmin data and reads training state (`traen tool`, the read tools the athlete's
Claude runs); check --help where in doubt. The plan is written by the athlete's own
Claude, through the plugin, and so is all coaching.
"""

import logging
import sys

import structlog
import typer
from typer.core import TyperGroup

from traen.commands.athlete import athlete_app
from traen.commands.coach import coach_app
from traen.commands.commitments import commitments_app
from traen.commands.corrections import corrections_app, findings_app
from traen.commands.db import db_app
from traen.commands.doctor import doctor
from traen.commands.flag import flag, flags, unflag
from traen.commands.garmin import garmin_app
from traen.commands.import_activities import import_activities
from traen.commands.notify import notify_app
from traen.commands.plan import plan_app
from traen.commands.serve import serve
from traen.commands.shoes import shoes_app
from traen.commands.swim import swim_app
from traen.commands.sync import sync
from traen.commands.thresholds import thresholds_app
from traen.commands.tool import tool
from traen.commands.users import users_app
from traen.db.errors import loggable_traceback, quotes_connection_string, safe_text


def _logged_exception(exc_info: object) -> BaseException | None:
    """The exception an ``exc_info`` value names: ``True`` (the one being handled), an instance, or
    a ``sys.exc_info()`` tuple."""
    if exc_info is True:
        return sys.exc_info()[1]
    if isinstance(exc_info, BaseException):
        return exc_info
    if isinstance(exc_info, tuple) and len(exc_info) == 3:
        return exc_info[1]
    return None


def withhold_database_text(_logger, _method: str, event_dict: dict) -> dict:
    """structlog processor: a logged exception whose traceback ``loggable_traceback`` withholds
    (a database error on its chain, or a message quoting a connection string) loses its traceback
    and keeps its type and SQLSTATE, as ``withheld`` (a key of its own: a line's ``error`` often
    names the type alone). Any other exception is logged as it was."""
    exc = _logged_exception(event_dict.get("exc_info"))
    if exc is not None and loggable_traceback(exc) is False:
        event_dict["exc_info"] = False
        event_dict["withheld"] = safe_text(exc)
    return event_dict


class WithholdDatabaseText(logging.Filter):
    """``withhold_database_text`` for a stdlib handler: the record's traceback goes, and its message
    ends with the exception's type and SQLSTATE. A message that itself quotes a connection string
    (asyncio's unretrieved-task report prints the task's repr, exception text and all) is withheld
    whole. A filter on a handler sees every record that handler prints, whichever logger made it;
    ``traen serve`` puts it on uvicorn's handlers (``commands.serve.uvicorn_log_config``)."""

    def filter(self, record: logging.LogRecord) -> bool:
        exc = record.exc_info[1] if record.exc_info else None
        if exc is not None and loggable_traceback(exc) is False:
            # The arguments stay (uvicorn's access formatter reads them), so the appended text
            # is %-escaped when the message will be formatted.
            withheld = safe_text(exc).replace("%", "%%") if record.args else safe_text(exc)
            record.msg = f"{record.msg} ({withheld})"
            record.exc_info = None
            record.exc_text = None
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - a filter must never raise into the code that logged
            # A malformed call (message and arguments that do not match): the record passes as it
            # is, and logging's emit reports the formatting error as it always did.
            return True
        if quotes_connection_string(message):
            record.msg = f"{record.name}: message withheld (it quotes a connection string)"
            record.args = None
        return True


class _StderrHandler(logging.StreamHandler):
    """The root's handler: stderr as it is at each record (a test swaps it), WARNING and up in the
    bare message format, as the ``logging.lastResort`` it stands in for, plus the filter."""

    def __init__(self) -> None:
        logging.Handler.__init__(self, logging.WARNING)
        self.addFilter(WithholdDatabaseText())

    @property
    def stream(self):
        return sys.stderr


def configure_logging() -> None:
    """Route logs to stderr: stdout is reserved for command output (scripts parse --json).

    Called from the CLI callback (per invocation), NOT at import time - a module-level
    structlog.configure leaks global state into anything else importing this module.

    structlog's default processors, except that a logged exception prints as a plain
    traceback: the default rich one lists every frame's local variables, and the CLI
    runs against production (``scripts/prod/traen_prod.py``), where a local can hold
    the database URL.

    A traceback that would carry a database error's text (libpq quotes the connection
    string, password included) is dropped here, in one place, for every structlog line
    (``withhold_database_text``) and every stdlib record, whichever logger made it
    (``WithholdDatabaseText`` on the root's one handler, which a record reaches unless its
    logger stops propagation, as only uvicorn's do: ``traen serve`` filters theirs); the
    line keeps the type and SQLSTATE. The harness check ``no-db-exception-text`` judges the
    call sites, and cannot see a broad handler around indirect database work. A process
    ``traen serve --reload`` spawns imports the app fresh and runs without this.
    """
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.dev.set_exc_info,
            withhold_database_text,
            structlog.processors.TimeStamper(fmt="%Y-%m-%d %H:%M:%S", utc=False),
            structlog.dev.ConsoleRenderer(exception_formatter=structlog.dev.plain_traceback),
        ],
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
    )
    root = logging.getLogger()
    if not any(isinstance(handler, _StderrHandler) for handler in root.handlers):
        root.addHandler(_StderrHandler())
    # Garth/garminconnect log the raw 401 + a chained traceback to stderr on a failed
    # login; we surface our own clean GarminAuthError instead, so silence theirs.
    for _noisy in ("garth", "garminconnect", "urllib3"):
        logging.getLogger(_noisy).setLevel(logging.CRITICAL)


def configure_output_encoding() -> None:
    """Force UTF-8 on stdout/stderr.

    Windows consoles default to a legacy codepage (cp1252) that cannot encode
    characters used in human output (e.g. '->' in week headers), crashing the
    command with UnicodeEncodeError. Agents capture bytes, so UTF-8 is safe.
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


class TraenGroup(TyperGroup):
    """The CLI's root group. An uncaught exception whose text ``loggable_traceback`` withholds (a
    database error, or a message quoting a connection string) prints as ``error: database error
    (Type, SQLSTATE x)`` and exits 2, "the command could not run", in every command. The console
    script and the tests' ``CliRunner`` both run through it. Anything else is raised as before."""

    def invoke(self, ctx: typer.Context):
        try:
            return super().invoke(ctx)
        except (typer.Exit, typer.Abort):
            raise  # a command's own exit, even one raised in a handler of a database error
        except Exception as exc:
            # A usage error (Typer's vendored ClickException, which carries an exit code) is the
            # command's own too; anything whose traceback is safe is raised as before.
            if getattr(exc, "exit_code", None) is not None or loggable_traceback(exc) is not False:
                raise
            typer.echo(f"error: {safe_text(exc)}", err=True)
            raise typer.Exit(2) from None


app = typer.Typer(
    name="traen",
    cls=TraenGroup,
    help=__doc__,
    no_args_is_help=True,
    # Any other uncaught error prints without its frames' locals, for configure_logging's reason.
    pretty_exceptions_show_locals=False,
)

app.command(name="sync")(sync)
app.command(name="doctor")(doctor)
app.command(name="serve")(serve)
app.command(name="flag")(flag)
app.command(name="unflag")(unflag)
app.command(name="flags")(flags)
app.command(name="import-activities")(import_activities)
app.command(name="tool")(tool)
app.add_typer(
    commitments_app,
    name="commitments",
    help=(
        "Standing commitments: recurring activity the athlete does regardless of "
        "training — a commute, a dog walk, a weekly club ride, a physical job. "
        "Declared once here and expanded on read; the plan accounts for them and "
        "may never author or modify one. Ended, never deleted."
    ),
)
app.add_typer(
    thresholds_app,
    name="thresholds",
    help=(
        "Declare a physiological threshold anchor the athlete reports; "
        "read the anchors with `traen tool thresholds`."
    ),
)
app.add_typer(
    findings_app,
    name="findings",
    help="The heart-rate detector over the stored recordings: `findings scan [--dry-run]` (counts only).",
)
app.add_typer(
    corrections_app,
    name="corrections",
    help=(
        "Heart-rate corrections, a layer over a recording, withdrawn and never deleted: `corrections apply`, "
        "`withdraw`, `list`; `corrections holdout` measures the estimates (numbers only)."
    ),
)
app.add_typer(
    shoes_app,
    name="shoes",
    help="The athlete's kind corrections as shoe-pick eval cases: `shoes kind-corrections OUT` (counts only).",
)
app.add_typer(
    swim_app,
    name="swim",
    help="The athlete's recorded swim reports as swim-parse eval cases: `swim recorded-cases OUT` (counts only).",
)
app.add_typer(users_app, name="users", help="Provision authenticated users (subject -> athlete).")
app.add_typer(
    athlete_app,
    name="athlete",
    help="The athlete's own settings: `athlete timezone` / `athlete set-timezone <IANA>` (the calendar zone).",
)
app.add_typer(garmin_app, name="garmin", help="Per-user Garmin onboarding (`garmin onboard`).")
app.add_typer(notify_app, name="notify", help="Mobile push notifications (`notify keygen`, `notify test`).")
app.add_typer(
    plan_app,
    name="plan",
    help="The plan store's one-shot operator commands (`plan carry-over`, plan-store package 5).",
)
app.add_typer(
    db_app,
    name="db",
    help=(
        "Database maintenance: `db retransform` rebuilds derived rows; `db wait-idle` is the deploy gate."
    ),
)
app.add_typer(
    coach_app,
    name="coach",
    help="The canonical plan store (Postgres): `coach upgrade` (schema migrations).",
)


@app.callback()
def main(ctx: typer.Context) -> None:
    """The athlete's training data toolbelt. Sync Garmin data, read training state."""
    import os

    from traen.db.context import SUBJECT_ENV

    configure_output_encoding()
    configure_logging()
    # With TRAEN_SUBJECT a command acts on that provisioned user. Without it, a command
    # that acts on one athlete refuses (`commands.subject.require_subject`) rather than
    # touch the CLI's default tenant, a placeholder no user belongs to.
    subject = os.environ.get(SUBJECT_ENV)
    if subject:
        from traen.db.context import use_athlete
        from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id

        try:
            athlete = resolve_athlete_id(subject)
        except UnknownSubjectError as exc:
            typer.echo(f"error: {SUBJECT_ENV}: {exc}", err=True)
            raise typer.Exit(1) from exc
        ctx.with_resource(use_athlete(athlete))


if __name__ == "__main__":
    app()
