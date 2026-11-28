"""`traen.db.errors`: what code may say about an exception that can be a database error.

libpq quotes the connection string, password included, into a connection failure, and a
constraint error quotes the row it refused (WP31 fix 3).
"""

from __future__ import annotations

import psycopg
import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

from traen.db.errors import database_error, error_fields, loggable_traceback, safe_text

SECRET_DSN = "postgresql://traen_owner:s3cret-pw@db.example:5432/traen"


def _chained(outer: BaseException, inner: BaseException, *, explicit: bool) -> BaseException:
    try:
        try:
            raise inner
        except BaseException as caught:
            if explicit:
                raise outer from caught
            raise outer
    except BaseException as result:
        return result


def test_a_wrapped_driver_error_is_named_by_the_driver_type_and_sqlstate():
    exc = OperationalError("SELECT 1", {}, psycopg.errors.ConnectionFailure(f"failed: {SECRET_DSN}"))
    assert error_fields(exc) == ("ConnectionFailure", "08006")
    assert safe_text(exc) == "database error (ConnectionFailure, SQLSTATE 08006)"
    assert loggable_traceback(exc) is False


def test_a_driver_error_without_sqlstate_says_its_type():
    exc = psycopg.OperationalError(f"could not connect: {SECRET_DSN}")
    assert safe_text(exc) == "database error (OperationalError)"
    assert error_fields(exc) == ("OperationalError", None)


def test_an_sqlalchemy_error_with_no_driver_error_is_still_a_database_error():
    exc = IntegrityError("INSERT", {}, None)
    assert safe_text(exc) == "database error (IntegrityError)"


@pytest.mark.parametrize("explicit", [True, False])
def test_a_database_error_anywhere_on_the_chain_makes_it_one(explicit):
    exc = _chained(RuntimeError(f"wrapped: {SECRET_DSN}"), psycopg.OperationalError(SECRET_DSN), explicit=explicit)
    assert database_error(exc) is not None
    assert "s3cret-pw" not in safe_text(exc)
    assert loggable_traceback(exc) is False


def test_any_other_error_keeps_its_message_and_traceback():
    exc = KeyError("activityId")
    assert database_error(exc) is None
    assert safe_text(exc) == str(exc)
    assert error_fields(exc) == ("KeyError", None)
    assert loggable_traceback(exc) is exc


@pytest.mark.parametrize("text", [
    f"cannot reach {SECRET_DSN}",
    "connect failed: host=db.example user=traen password=s3cret-pw dbname=traen",
])
def test_a_message_that_quotes_a_connection_string_is_withheld(text):
    exc = RuntimeError(text)
    said = safe_text(exc)
    assert "s3cret-pw" not in said and said.startswith("RuntimeError")


@pytest.mark.parametrize("explicit", [True, False])
def test_a_connection_string_anywhere_on_the_chain_withholds_the_traceback(explicit):
    """The traceback prints the cause's message too: a settings error quoting the URL, wrapped by
    a caller, must not reach a log through ``exc_info``."""
    exc = _chained(RuntimeError("settings failed"), ValueError(f"bad url {SECRET_DSN}"), explicit=explicit)
    assert database_error(exc) is None
    assert loggable_traceback(exc) is False


def test_a_cyclic_chain_ends():
    a, b = RuntimeError("a"), RuntimeError("b")
    a.__context__, b.__context__ = b, a
    assert database_error(a) is None
