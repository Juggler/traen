"""Whether a thread under test is blocked on a lock, read off Postgres rather than a fixed sleep.

A race test holds a lock and starts a thread that must wait for it. Sleeping a fixed time and
finding the thread unfinished shows only that it was slow; this polls ``pg_stat_activity`` for a
backend of the test's own database waiting on a lock (each xdist worker has its own database, so
another worker's waits are not seen). It reads on a connection of its own in autocommit, because
a transaction keeps the view's first snapshot, and outside the app's engine, whose tenancy hooks
a fail-closed test would trip.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from traen.db.session import get_engine

_LOCK_WAITERS = text(
    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
)


def blocked_on_a_lock(finished: Callable[[], bool], timeout: float = 30.0) -> bool:
    """True once a backend of this database waits on a lock while ``finished()`` is still False: the
    thread it stands for is held. False as soon as ``finished()`` is True with no wait seen (the
    thread went through). Fails the test after ``timeout`` seconds of neither."""
    engine = create_engine(get_engine().url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    deadline = time.monotonic() + timeout
    try:
        with engine.connect() as conn:
            while time.monotonic() < deadline:
                if conn.execute(_LOCK_WAITERS).scalar_one():
                    return not finished()
                if finished():
                    return False
                time.sleep(0.01)
    finally:
        engine.dispose()
    raise AssertionError(f"no backend waited on a lock and the thread did not finish within {timeout} s")
