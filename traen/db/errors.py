"""What code may say about an exception that can be a database error (WP31 fix 3).

libpq quotes the connection string, password included, into a connection failure, and a
constraint error quotes the row it refused; a traceback carries that message, and a wrapping
exception (``raise X(f"... {exc}") from exc``) may have copied it. So wherever an exception
could be a database error, code prints, logs and stores it only through these:

- ``safe_text(exc)``: a database error (the exception or anything on its ``__cause__`` /
  ``__context__`` chain) as ``database error (Type, SQLSTATE x)``; a validation error whose text
  it carries (``pydantic.ValidationError`` quotes each refused input, and a stored self-report's
  input is the athlete's words) as ``validation_text``; otherwise ``message_text``.
- ``message_text(exc)``: ``exc``'s own message, or its type alone when the message quotes a
  connection string; the chain is not read. For a reader shown the message alone, never a
  traceback: a tool's caller (``traen.app.mcp.toolspec.tool_error_text``).
- ``failure_text(exc)``: ``safe_text`` led by the type, for a stored failure (``SyncRun.error``).
- ``error_fields(exc)``: the type and SQLSTATE, for a structured log line.
- ``loggable_traceback(exc)``: the value for ``exc_info=``: the exception when its traceback
  is safe, False when a database error or a validation error is on its chain or any message on
  it quotes a connection string (a traceback prints every message of the chain).
- ``log_swallowed(log, event, exc)``: the structlog warning for a failure a reader catches to
  serve a fallback: its type and that traceback.

The harness check ``no-db-exception-text`` (``scripts/harness/check_repo.py``) holds every
handler under ``traen/`` and ``scripts/`` to this. What it cannot see, a broad handler around
indirect database work or an exception nobody catches, ``traen.cli`` reduces the same way: its
logging drops such a traceback, and its root group prints such an uncaught error.
"""

from __future__ import annotations

import re
from typing import Any

import psycopg
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

#: Postgres's SQLSTATE for a unique violation (``unique_violation``), as ``error_fields`` reads it.
UNIQUE_VIOLATION = "23505"
#: Postgres's SQLSTATE for a wait that ran past ``lock_timeout`` (``lock_not_available``).
LOCK_NOT_AVAILABLE = "55P03"

#: A message that quotes a connection string, URL (``scheme://user:pw@host``) or keyword
#: (``password=…``) form: its text is withheld whatever raised it.
_CONNECTION_STRING = re.compile(r"[a-z][a-z0-9+.-]*://[^\s/@]*@|\bpassword\s*=", re.IGNORECASE)


def _chain(exc: BaseException):
    """The exception, then its causes and contexts, each once."""
    seen: set[int] = set()
    pending: list[BaseException] = [exc]
    while pending:
        current = pending.pop(0)
        if id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        pending.extend(e for e in (current.__cause__, current.__context__) if e is not None)


def database_error(exc: BaseException) -> BaseException | None:
    """The first database error on ``exc``'s chain, as the driver's own exception when
    SQLAlchemy wraps one (its type is the telling one and it carries the SQLSTATE)."""
    for current in _chain(exc):
        if isinstance(current, DBAPIError) and current.orig is not None:
            return current.orig
        if isinstance(current, (SQLAlchemyError, psycopg.Error)):
            return current
    return None


def error_fields(exc: BaseException) -> tuple[str, str | None]:
    """The type and SQLSTATE of the database error on ``exc``'s chain, else ``exc``'s type and None."""
    found = database_error(exc)
    if found is None:
        return type(exc).__name__, None
    return type(found).__name__, getattr(found, "sqlstate", None)


def safe_text(exc: BaseException) -> str:
    """What may be printed, logged or stored about ``exc`` (the module docstring)."""
    found = database_error(exc)
    if found is not None:
        sqlstate = getattr(found, "sqlstate", None)
        kind = type(found).__name__
        return f"database error ({kind}, SQLSTATE {sqlstate})" if sqlstate else f"database error ({kind})"
    invalid = _validation_error(exc)
    if invalid is not None and (exc is invalid or _QUOTED_INPUT in str(exc)):
        return validation_text(invalid)
    return message_text(exc)


#: What every ``pydantic.ValidationError`` line quotes a refused input after; a wrapping
#: exception whose message carries it copied the validation error's text.
_QUOTED_INPUT = "input_value="


def _validation_error(exc: BaseException) -> ValidationError | None:
    """The first ``pydantic.ValidationError`` on ``exc``'s chain, else None."""
    return next((e for e in _chain(exc) if isinstance(e, ValidationError)), None)


def validation_text(exc: ValidationError) -> str:
    """A validation error by its model, count and each error's type and place, never an input or
    a message (a custom validator's message may quote the input): ``ManualActivityLog failed
    validation: 1 error (extra_forbidden at title)``."""
    errors = exc.errors(include_url=False, include_context=False, include_input=False)
    where = "; ".join(f"{e['type']} at {'.'.join(str(p) for p in e['loc']) or 'the top'}" for e in errors[:3])
    more = f" (+{len(errors) - 3} more)" if len(errors) > 3 else ""
    counted = "1 error" if len(errors) == 1 else f"{len(errors)} errors"
    return f"{exc.title} failed validation: {counted} ({where}{more})"


def message_text(exc: BaseException) -> str:
    """``exc``'s own message, or its type alone when it quotes a connection string (the module
    docstring). Unlike ``safe_text`` it does not read the chain, so a refusal raised while handling
    a database error keeps its words."""
    text = str(exc)
    if _CONNECTION_STRING.search(text):
        return f"{type(exc).__name__} (message withheld: it quotes a connection string)"
    return text


def failure_text(exc: BaseException) -> str:
    """A stored failure (``SyncRun.error``): ``safe_text`` led by the type when it is not a
    database error, so an operator tells a Garmin login failure
    (``GarminConnectAuthenticationError: …``) from a network one
    (``GarminConnectConnectionError: …``) from ``database error (…)``."""
    text = safe_text(exc)
    if database_error(exc) is not None or text.startswith(f"{type(exc).__name__} (message withheld"):
        return text
    return f"{type(exc).__name__}: {text}"


def quotes_connection_string(text: str) -> bool:
    """True when ``text`` quotes a connection string (a URL with credentials, or ``password=``):
    the test ``safe_text`` withholds a message by."""
    return bool(_CONNECTION_STRING.search(text))


def loggable_traceback(exc: BaseException) -> BaseException | bool:
    """``exc_info=`` for ``exc``: the exception itself, or False when its traceback would carry
    a database error's text or a connection string. The traceback prints every exception on the
    chain, so every message on it is read, not only ``exc``'s own."""
    if database_error(exc) is not None or _validation_error(exc) is not None \
            or any(_CONNECTION_STRING.search(str(e)) for e in _chain(exc)):
        return False
    return exc


def log_swallowed(log: Any, event: str, exc: BaseException, **fields: Any) -> None:
    """Log ``exc``, a failure a reader catches to serve a fallback, on the caller's structlog ``log``
    at warning: ``error_type`` and the traceback ``loggable_traceback`` allows."""
    log.warning(event, error_type=type(exc).__name__, exc_info=loggable_traceback(exc), **fields)
