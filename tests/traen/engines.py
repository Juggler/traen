"""An engine of a test's own, for the few tests that need one.

A test reaches the database as production does, through the shared pool: the ``db_session`` and
``engine`` fixtures (``tests/traen/conftest.py``), ``traen.db.session.open_session()`` for a
session inline, ``get_engine()`` where the code under test takes an engine. The schema is
Alembic's, built once per worker (``_pg_schema``).

``create_db_engine`` is for a test whose engine must be its own: one that listens to every
statement on it and must hear no other code's, holds connections across a schema change, or must
outlive the settings a test repoints. Not a test module: it defines no ``test_*`` function (the
``test-discovery`` check).
"""

from __future__ import annotations

from sqlalchemy import Engine, create_engine

from traen.config import get_settings
from traen.db.session import _JSON, _bind_tenant


def create_db_engine() -> Engine:
    """A new engine of its own, not the shared pool, on the runtime URL (``app_database_url``,
    else ``database_url``), its tenant stamped on every transaction as on ``get_engine``'s.

    The caller disposes of it (a fixture's teardown, or a ``finally``): an engine left to the
    garbage collector keeps its connections open, and they count against the worker's
    connection budget (``_CONNECTIONS_PER_WORKER``)."""
    settings = get_settings()
    engine = create_engine(settings.app_database_url or settings.database_url, json_serializer=_JSON)
    _bind_tenant(engine)
    return engine
