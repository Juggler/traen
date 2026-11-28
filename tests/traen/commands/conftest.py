"""Fixtures the command tests share."""

import time
from collections.abc import Iterator

import pytest
from psycopg.errors import InsufficientPrivilege
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import ProgrammingError

from traen.config import get_settings
from traen.db.session import dispose_engines


def _drop_database(admin: Engine, name: str) -> None:
    """``WITH (FORCE)``, for a pooled connection a migration left. A new database is also where
    autovacuum goes next, and a worker is a process this role may not terminate: "permission denied
    to terminate process", the first teardown it happened to. It is gone in moments, so ask again."""
    for attempt in range(60):
        try:
            with admin.connect() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
            return
        except ProgrammingError as exc:
            if not isinstance(exc.orig, InsufficientPrivilege) or attempt == 59:
                raise
            time.sleep(0.5)


@pytest.fixture
def fresh_database(monkeypatch) -> Iterator[Engine]:
    """An empty database of its own, the command's only input: Alembic and the runtime engine
    both read the URL from the settings, and the settings read the environment."""
    base = make_url(get_settings().database_url)
    name = f"{base.database}_fresh_upgrade"
    assert "test" in name  # the guard conftest holds for every database it builds
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    _drop_database(admin, name)
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = base.set(database=name).render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("APP_DATABASE_URL", url)
    engine = create_engine(url)
    try:
        yield engine
    finally:
        engine.dispose()
        dispose_engines()  # the command's pooled engine on this database
        _drop_database(admin, name)
        admin.dispose()
