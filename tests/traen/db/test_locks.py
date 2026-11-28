"""traen/db/locks.py — the cross-machine busy signals.

Real-Postgres tests (the suite DB): advisory-lock semantics are exactly what
the CLI sync's serialization and the deploy gate rely on, so they are proven
against the real thing rather than a fake.
"""

import threading

import pytest

from traen.db import locks

TEST_KEY = 0x7472_00FF  # a key of our own — never the production ones


def test_probe_sees_holder_and_release():
    assert locks.is_held(TEST_KEY) is False
    with locks.hold_advisory_lock(TEST_KEY, lock_timeout_s=5, what="test"):
        assert locks.is_held(TEST_KEY) is True
    assert locks.is_held(TEST_KEY) is False


def test_second_holder_times_out_loudly():
    """A wedged holder must surface as LockWaitTimeout, not an opaque DB error."""
    entered = threading.Event()
    release = threading.Event()

    def holder() -> None:
        with locks.hold_advisory_lock(TEST_KEY, lock_timeout_s=5, what="holder"):
            entered.set()
            release.wait(20)

    t = threading.Thread(target=holder, daemon=True)
    t.start()
    assert entered.wait(10), "holder thread never acquired the lock"
    try:
        with pytest.raises(locks.LockWaitTimeout):
            with locks.hold_advisory_lock(TEST_KEY, lock_timeout_s=1, what="contender"):
                pass
    finally:
        release.set()
        t.join(10)
    assert locks.is_held(TEST_KEY) is False


def test_wait_for_idle_reports_busy_then_idle():
    with locks.hold_advisory_lock(TEST_KEY, lock_timeout_s=5, what="test"):
        idle, _ = locks.wait_for_idle((TEST_KEY,), max_wait_s=0, sleep=lambda s: None)
        assert idle is False
    idle, _ = locks.wait_for_idle((TEST_KEY,), max_wait_s=0)
    assert idle is True


#: The deploy gate's name: `traen db wait-idle` (the migrate Job's). Its `traen routine
#: wait-idle` alias went with `traen routine` (2026-10-29).
WAIT_IDLE_GROUPS = ["db"]


@pytest.mark.parametrize("group", WAIT_IDLE_GROUPS)
@pytest.mark.parametrize("key", [locks.SYNC_RUN_LOCK_KEY], ids=["cli-sync"])
def test_wait_idle_cli_exit_codes(group, key):
    """The deploy gate's contract: exit 0 on idle, exit 1 while a CLI sync is in
    flight — through the real CLI root."""
    from typer.testing import CliRunner

    from traen.cli import app

    runner = CliRunner()
    ok = runner.invoke(app, [group, "wait-idle", "--max-minutes", "0"])
    assert ok.exit_code == 0, ok.output
    assert "no CLI sync in flight" in ok.stdout

    with locks.hold_advisory_lock(key, lock_timeout_s=5, what="test"):
        busy = runner.invoke(app, [group, "wait-idle", "--max-minutes", "0"])
    assert busy.exit_code == 1, busy.output
    assert "a CLI sync still holds its lock" in busy.stderr


@pytest.mark.parametrize("group", WAIT_IDLE_GROUPS)
def test_wait_idle_cli_json(group):
    """`--json` prints one object on stdout, whichever way the gate answers."""
    import json

    from typer.testing import CliRunner

    from traen.cli import app

    runner = CliRunner()
    ok = runner.invoke(app, [group, "wait-idle", "--max-minutes", "0", "--json"])
    assert ok.exit_code == 0, ok.output
    answer = json.loads(ok.stdout)
    assert answer["idle"] is True and isinstance(answer["waited_s"], int)

    with locks.hold_advisory_lock(locks.SYNC_RUN_LOCK_KEY, lock_timeout_s=5, what="test"):
        busy = runner.invoke(app, [group, "wait-idle", "--max-minutes", "0", "--json"])
    assert busy.exit_code == 1, busy.output
    answer = json.loads(busy.stdout)
    assert answer["idle"] is False and set(answer) == {"idle", "waited_s"}


def test_the_migrate_job_runs_the_gate_then_the_upgrade_and_the_cli_has_both():
    """The deploy's migrate Job (infra/scaleway/jobs.tf) waits on `traen db wait-idle`, then
    runs `traen coach upgrade`. A Job naming a command the image no longer has fails every
    deploy at its first step, so each command it names must be one the CLI answers."""
    import re
    import shlex
    from pathlib import Path

    from typer.testing import CliRunner

    from traen.cli import app

    jobs_tf = (Path(__file__).resolve().parents[3] / "infra" / "scaleway" / "jobs.tf").read_text(encoding="utf-8")
    migrate = re.search(
        r'resource "scaleway_job_definition" "migrate" \{.*?startup_command\s*=\s*\["sh", "-c", "([^"]+)"\]',
        jobs_tf, flags=re.S,
    )
    assert migrate is not None, "the migrate Job's startup command moved out of the shape this test reads"
    steps = [shlex.split(part) for part in migrate.group(1).split("&&")]
    assert [step[:3] for step in steps] == [["traen", "db", "wait-idle"], ["traen", "coach", "upgrade"]]
    runner = CliRunner()
    for step in steps:
        answer = runner.invoke(app, [*step[1:3], "--help"])
        assert answer.exit_code == 0, (step, answer.output)


def test_a_non_blocking_hold_refuses_a_second_holder_and_releases_once():
    """``sync_now``'s hold (m002 D-011): taken without waiting, refused while held."""
    first = locks.try_hold_advisory_lock(TEST_KEY, what="first")
    assert first is not None and locks.is_held(TEST_KEY) is True
    assert locks.try_hold_advisory_lock(TEST_KEY, what="second") is None
    first.release()
    first.release()  # idempotent: the teardown may run it twice
    assert locks.is_held(TEST_KEY) is False


def test_athlete_pull_keys_are_their_own_space():
    """``sync_now``'s per-athlete pull lock: one key per athlete, never the deploy gate's."""
    import uuid

    athletes = [uuid.uuid4() for _ in range(2000)]
    keys = {locks.athlete_pull_lock_key(a) for a in athletes}
    assert len(keys) == 2000
    assert all(0 < k < 2**63 and k >> 48 == locks.ATHLETE_PULL_LOCK_SPACE for k in keys)
    assert not keys & {*locks.CLI_SYNC_LOCK_KEYS, TEST_KEY}
    assert locks.athlete_pull_lock_key(athletes[0]) == locks.athlete_pull_lock_key(athletes[0])


def _holder_pid(key: int) -> int:
    """The backend pid holding advisory lock ``key`` in this database (``pg_locks`` lists every
    database's, and a parallel worker holds the same key in its own; a key under 2**32 is classid 0,
    objid the key)."""
    from traen.db.session import get_engine

    with get_engine().connect() as conn:
        return conn.exec_driver_sql(
            "SELECT pid FROM pg_locks WHERE locktype = 'advisory' AND classid = 0 AND objid = %(k)s AND granted"
            " AND database = (SELECT oid FROM pg_database WHERE datname = current_database())",
            {"k": key},
        ).scalar_one()


def test_the_blocking_hold_leaves_no_lock_timeout_on_its_pooled_connection():
    """The wait bound is the acquire's own: the next borrower of the lock's pooled connection must not
    inherit its ``lock_timeout`` (a session-level ``set_config`` stayed on it)."""
    from traen.db.session import get_engine

    get_engine().dispose()  # an empty pool: after the block it holds the lock's and the probe's
    with locks.hold_advisory_lock(TEST_KEY, lock_timeout_s=7, what="test"):
        pid = _holder_pid(TEST_KEY)
    with get_engine().connect() as first, get_engine().connect() as second:
        seen = {
            c.exec_driver_sql("SELECT pg_backend_pid()").scalar_one():
                c.exec_driver_sql("SHOW lock_timeout").scalar_one()
            for c in (first, second)
        }
    assert pid in seen, "the pool no longer hands back the lock's connection; the test reads nothing"
    assert seen[pid] == "0"


def _released(key: int, within_s: float = 5.0) -> bool:
    """Whether ``key`` is free within ``within_s``: a discarded connection's server session ends a
    moment after the client closes it, and only then is its lock released."""
    import time

    deadline = time.monotonic() + within_s
    while locks.is_held(key):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    return True


class _RefusesUnlock:
    """A real pooled connection whose ``pg_advisory_unlock`` raises, and that records its invalidation."""

    def __init__(self, conn) -> None:
        self._conn, self.invalidated = conn, False

    def exec_driver_sql(self, sql, *args):
        if "pg_advisory_unlock" in sql:
            raise RuntimeError("the unlock failed")
        return self._conn.exec_driver_sql(sql, *args)

    def invalidate(self) -> None:
        self.invalidated = True
        self._conn.invalidate()

    def __getattr__(self, name):
        return getattr(self._conn, name)


class _EngineOf:
    def __init__(self, engine, wrap) -> None:
        self._engine, self._wrap, self.conns = engine, wrap, []

    def connect(self):
        conn = self._wrap(self._engine.connect())
        self.conns.append(conn)
        return conn


@pytest.mark.parametrize("hold", ["blocking", "non-blocking"])
def test_a_failed_unlock_discards_the_connection_rather_than_pooling_the_lock(monkeypatch, hold):
    """A pooled connection whose unlock failed would carry the lock to its next borrower; closing
    the session is what releases it, so both holds discard the connection, and neither raises."""
    from traen.db import session

    real = session.get_engine()
    fake = _EngineOf(real, _RefusesUnlock)
    monkeypatch.setattr(session, "get_engine", lambda: fake)
    if hold == "blocking":
        with locks.hold_advisory_lock(TEST_KEY, lock_timeout_s=5, what="test"):
            pass
    else:
        held = locks.try_hold_advisory_lock(TEST_KEY, what="test")
        assert held is not None
        held.release()
    monkeypatch.setattr(session, "get_engine", lambda: real)
    assert [c.invalidated for c in fake.conns] == [True]
    assert _released(TEST_KEY)


@pytest.mark.parametrize("hold", ["blocking", "non-blocking"])
def test_a_keepalive_touch_still_in_flight_is_never_raced_by_the_unlock(monkeypatch, hold):
    """The connection is single-threaded: a touch that outlives the release's join leaves the
    connection to be discarded (which releases the lock), never unlocked beside the touch."""
    from traen.db import session

    in_touch, let_go = threading.Event(), threading.Event()

    def stuck_keepalive(conn, stop, what) -> None:
        in_touch.set()
        let_go.wait(10)  # a touch that hangs past the release's join

    class _Recording(_RefusesUnlock):
        def exec_driver_sql(self, sql, *args):
            if "pg_advisory_unlock" in sql:
                self.unlocked = True
            return self._conn.exec_driver_sql(sql, *args)

    real = session.get_engine()
    fake = _EngineOf(real, _Recording)
    monkeypatch.setattr(session, "get_engine", lambda: fake)
    monkeypatch.setattr(locks, "_keepalive", stuck_keepalive)
    monkeypatch.setattr(locks, "_KEEPALIVE_JOIN_S", 0.2)
    try:
        if hold == "blocking":
            with locks.hold_advisory_lock(TEST_KEY, lock_timeout_s=5, what="test"):
                assert in_touch.wait(5)
        else:
            held = locks.try_hold_advisory_lock(TEST_KEY, what="test")
            assert held is not None and in_touch.wait(5)
            held.release()
    finally:
        let_go.set()
    monkeypatch.setattr(session, "get_engine", lambda: real)
    (conn,) = fake.conns
    assert conn.invalidated and not getattr(conn, "unlocked", False)
    assert _released(TEST_KEY)


class _RefusesCommit(_RefusesUnlock):
    """A real pooled connection whose commit raises (after a try-lock the server may have granted)."""

    def exec_driver_sql(self, sql, *args):
        return self._conn.exec_driver_sql(sql, *args)

    def commit(self):
        raise RuntimeError("the commit failed")


@pytest.mark.parametrize("probe, wrap", [
    ("try-hold", _RefusesCommit),  # the try-lock was granted, then the commit failed
    ("is-held", _RefusesUnlock),  # the probe took the key, then its unlock failed
])
def test_a_probe_that_fails_after_taking_the_key_discards_its_connection(monkeypatch, probe, wrap):
    """Either probe may hold the key when it fails, and a pooled connection would carry it to its
    next borrower (the page rebuilder probes ``is_held`` over and over): the connection is
    discarded, and the error still raises."""
    from traen.db import session

    real = session.get_engine()
    fake = _EngineOf(real, wrap)
    monkeypatch.setattr(session, "get_engine", lambda: fake)
    with pytest.raises(RuntimeError, match="failed"):
        if probe == "try-hold":
            locks.try_hold_advisory_lock(TEST_KEY, what="test")
        else:
            locks.is_held(TEST_KEY)
    monkeypatch.setattr(session, "get_engine", lambda: real)
    assert [c.invalidated for c in fake.conns] == [True]
    assert _released(TEST_KEY)
