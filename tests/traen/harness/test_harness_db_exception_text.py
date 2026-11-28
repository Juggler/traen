"""The ``no-db-exception-text`` harness check: no code under ``traen/`` or ``scripts/`` prints,
logs or stores the text of an exception that can be a database error.

Each case plants one module under ``tmp_path``. The failing shapes are the three the check was
written for (WP31 fix 3), as they were: the restore drill's failure line, the failed sync's
``SyncRun.error`` and ``record_seen``'s traceback.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from scripts.harness import architecture

ROOT = Path(__file__).resolve().parents[3]


def _check(tmp_path: Path, source: str, rel: str = "traen/planted.py"):
    target = tmp_path / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(textwrap.dedent(source).lstrip(), encoding="utf-8")
    (tmp_path / "traen").mkdir(exist_ok=True)
    (tmp_path / "scripts").mkdir(exist_ok=True)
    return architecture.check_no_db_exception_text(tmp_path)


def test_the_shipped_tree_passes():
    result = architecture.check_no_db_exception_text()
    assert result.ok, result.detail


def test_the_restore_drill_as_it_was_fails(tmp_path):
    result = _check(tmp_path, '''
        import sys

        import psycopg
        from scripts.infra.scw_cli import ScwError


        def main():
            try:
                return drill()
            except (ScwError, psycopg.Error) as exc:
                print(f"FAILED: {type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}",
                      file=sys.stderr)
                return 1
    ''', rel="scripts/infra/drill.py")
    assert not result.ok
    assert "scripts/infra/drill.py:10" in result.detail


def test_the_failed_sync_row_as_it_was_fails(tmp_path):
    result = _check(tmp_path, '''
        from traen.db.models import SyncRun


        def sync(self):
            try:
                self._sync_activities()
            except Exception as exc:
                self._db.add(SyncRun(status="failed", error=str(exc)[:1000]))
                raise
    ''')
    assert not result.ok and "traen/planted.py:7" in result.detail


def test_record_seen_as_it_was_fails(tmp_path):
    result = _check(tmp_path, '''
        from traen.db.session import open_session


        def record_seen(subject):
            try:
                with open_session() as s:
                    s.execute("update users")
            except Exception:
                logger.warning("last-seen stamp failed", subject=subject, exc_info=True)
    ''')
    assert not result.ok and "traen/planted.py:8" in result.detail


@pytest.mark.parametrize("use", [
    'print(exc)',
    'logger.warning("failed: %s", exc)',
    'logger.warning("failed", error=exc)',
    'raise RuntimeError(f"failed: {exc!r}") from None',
    'message = "failed: %s" % exc',
    'message = "failed: {}".format(exc)',
    'message = repr(exc)',
    'message = exc.args[0]',
    'typer.echo(f"failed: {exc}", err=True)',
])
def test_each_way_of_rendering_the_text_fails(tmp_path, use):
    result = _check(tmp_path, f'''
        def pull():
            try:
                fetch()
            except Exception as exc:
                {use}
    ''')
    assert not result.ok, use


@pytest.mark.parametrize("use", [
    'logger.exception("failed")',
    'logger.error("failed", exc_info=exc)',
    'text = traceback.format_exc()',
    # the renderer by its bare name, after `from traceback import ...` (round 2's survey, K-6)
    'print(format_exc())',
    'print_exc()',
    'text = render(exc)',
])
def test_a_traceback_from_a_handler_around_database_work_fails(tmp_path, use):
    result = _check(tmp_path, f'''
        import traceback
        from traceback import format_exc, print_exc
        from traceback import format_exception as render


        def stamp(session):
            try:
                session.commit()
            except Exception as exc:
                {use}
    ''')
    assert not result.ok, use


def test_a_traceback_around_a_savepoint_fails(tmp_path):
    """``begin_nested`` opens a savepoint, which is database work (WP39: ``sync/service.py`` hid
    a traceback behind one)."""
    result = _check(tmp_path, '''
        def attach(db):
            try:
                with db.begin_nested():
                    attach_report()
            except Exception:
                logger.warning("could not attach", exc_info=True)
    ''')
    assert not result.ok and "traen/planted.py:5" in result.detail, result.detail


def test_a_traceback_from_a_handler_that_names_a_database_error_fails(tmp_path):
    result = _check(tmp_path, '''
        from sqlalchemy.exc import OperationalError


        def pull():
            try:
                fetch()
            except OperationalError:
                logger.warning("failed", exc_info=True)
    ''')
    assert not result.ok


def test_a_traceback_around_work_that_touches_no_database_passes(tmp_path):
    """A traceback is kept where the try body does no database work itself: an analysis bug
    needs it, and the text tier still holds the message."""
    result = _check(tmp_path, '''
        def classify(structure):
            try:
                return compare(structure)
            except Exception:
                logger.warning("comparator failed", exc_info=True)
                return None
    ''')
    assert result.ok, result.detail


def test_the_safe_forms_pass(tmp_path):
    result = _check(tmp_path, '''
        import psycopg
        from traen.db.errors import error_fields, loggable_traceback, safe_text


        def stamp(session):
            try:
                session.commit()
            except psycopg.Error as exc:
                error, sqlstate = error_fields(exc)
                logger.warning("failed", error_type=type(exc).__name__, sqlstate=exc.sqlstate)
                logger.warning("failed", error=safe_text(exc), exc_info=loggable_traceback(exc))
                logger.warning("failed", sqlstate=getattr(exc, "sqlstate", None))
                raise RuntimeError(f"stamp failed ({error}, {sqlstate})") from None
    ''')
    assert result.ok, result.detail


def test_a_handler_that_cannot_catch_a_database_error_is_not_judged(tmp_path):
    result = _check(tmp_path, '''
        from scripts.infra.scw_cli import ScwError


        def main():
            try:
                drill()
            except ScwError as exc:
                print(f"FAILED: {exc}")
            except ValueError as exc:
                print(str(exc))
    ''')
    assert result.ok, result.detail


def test_a_name_is_resolved_through_its_import(tmp_path):
    """``Error`` is a database error only when it was imported from a database package."""
    passing = _check(tmp_path, '''
        from yaml import Error


        def load():
            try:
                parse()
            except Error as exc:
                print(exc)
    ''')
    assert passing.ok, passing.detail
    failing = _check(tmp_path, '''
        from psycopg import Error


        def load():
            try:
                parse()
            except Error as exc:
                print(exc)
    ''', rel="traen/other.py")
    assert not failing.ok and "traen/other.py" in failing.detail


def test_a_nested_handler_is_judged_alone(tmp_path):
    """The inner handler's traceback is its own: the outer one does nothing wrong."""
    result = _check(tmp_path, '''
        def sync(self):
            try:
                pull()
            except Exception as exc:
                try:
                    self._db.rollback()
                except Exception:
                    logger.warning("could not record", exc_info=True)
                raise
    ''')
    assert not result.ok
    assert "traen/planted.py:7" in result.detail and "traen/planted.py:4" not in result.detail


def test_the_refusal_context_does_not_trip_it(tmp_path):
    """A comment, a docstring or a string that states the rule names no exception."""
    result = _check(tmp_path, '''
        def stamp(session):
            """Never print the exception text: not str(exc), not f"{exc}", not exc_info=True."""
            try:
                session.commit()
            except Exception as exc:
                # never print the exception text (str(exc)): libpq quotes the password
                logger.warning("failed; the text of exc is never printed", error_type=type(exc).__name__)
    ''')
    assert result.ok, result.detail
