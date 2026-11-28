"""The boot retry and the endpoint probe (traen/app/db_probe.py, WP20).

What they must hold: the probe measures a reachable database and reports an unreachable one
by type and SQLSTATE without ever raising; neither the probe's log lines nor the boot gate's
refusal carry a password, a host or a driver message; the retry stops at its deadline; and
nothing runs unless DB_PROBE_URL is set.
"""

from __future__ import annotations

import traceback

import psycopg
import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from structlog.testing import capture_logs

from tests.traen.conftest import TEST_DATABASE_URL
from traen.app import db_probe
from traen.app.server import _assert_rls_enforcing_role

#: Planted in a URL's password: it must appear in no reading, log line or refusal.
SENTINEL = "Sentinel-pw-7f3a"


def _wrong_password_url() -> str:
    return make_url(TEST_DATABASE_URL).set(password=SENTINEL).render_as_string(hide_password=False)


def test_a_reachable_database_is_timed_round_trip_by_round_trip():
    reading = db_probe.measure("serving", TEST_DATABASE_URL, rounds=5)
    assert reading.ok and reading.attempts == 1
    assert reading.error is None and reading.sqlstate is None
    assert reading.connect_ms > 0
    assert 0 < reading.median_ms <= reading.max_ms
    assert isinstance(reading.tls, bool)
    assert reading.network == "name"  # localhost: a name, never resolved


def test_an_unreachable_database_is_reported_by_type_and_never_raises():
    reading = db_probe.measure("probe", _wrong_password_url(), deadline_s=0)
    assert not reading.ok
    assert reading.attempts == 1 and reading.median_ms is None
    assert reading.error == "OperationalError"  # a login that never opened has no SQLSTATE
    assert SENTINEL not in reading.model_dump_json()


def test_the_log_lines_carry_no_password_host_or_message():
    host = make_url(TEST_DATABASE_URL).host
    with capture_logs() as logs:
        readings = db_probe.run_db_probe(TEST_DATABASE_URL, _wrong_password_url(), deadline_s=0)
    assert [(r.role, r.ok) for r in readings] == [("serving", True), ("probe", False)]
    assert [(e["event"], e["role"], e["log_level"]) for e in logs] == [
        ("db_probe", "serving", "info"),
        ("db_probe", "probe", "warning"),
    ]
    text = repr(logs)
    assert SENTINEL not in text and host not in text and "password" not in text


def test_the_probe_runs_only_when_configured(monkeypatch):
    monkeypatch.delenv("DB_PROBE_URL", raising=False)
    assert db_probe.start_db_probe() is None

    monkeypatch.setenv("DB_PROBE_URL", TEST_DATABASE_URL)
    with capture_logs() as logs:
        thread = db_probe.start_db_probe()
        assert thread is not None and thread.daemon
        thread.join(timeout=60)
    assert not thread.is_alive()
    assert [(e["role"], e["ok"]) for e in logs if e["event"] == "db_probe"] == [("serving", True), ("probe", True)]


@pytest.mark.parametrize(
    ("host", "network"),
    [("172.16.4.2", "private"), ("10.0.0.7", "private"), ("51.158.1.2", "public"), ("db.traen.internal", "name")],
)
def test_the_network_is_read_from_the_host_without_resolving_it(host, network):
    assert db_probe.network_of(f"postgresql+psycopg://u:p@{host}:5432/traen") == network


class _FlakyEngine:
    """An engine whose first ``failures`` connects time out."""

    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls = 0

    def connect(self):
        self.calls += 1
        if self.calls <= self.failures:
            raise OperationalError("connect", {}, psycopg.errors.ConnectionTimeout("timed out"))
        return "connection"


class _Clock:
    """A clock that advances only when the retry sleeps."""

    def __init__(self) -> None:
        self.now = 0.0
        self.pauses: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.pauses.append(seconds)
        self.now += seconds


def test_the_retry_backs_off_until_a_connection_opens():
    clock = _Clock()
    conn, attempts = db_probe.connect_within(_FlakyEngine(3), 180, sleep=clock.sleep, clock=clock)
    assert (conn, attempts) == ("connection", 4)
    assert clock.pauses == [2.0, 4.0, 6.0]


def test_the_retry_stops_at_its_deadline_and_chains_no_driver_error():
    clock = _Clock()
    engine = _FlakyEngine(failures=10**6)
    with pytest.raises(db_probe.DatabaseUnreachable) as info:
        db_probe.connect_within(engine, 30, sleep=clock.sleep, clock=clock)
    # Five pauses end exactly at the 30 s deadline; a sixth would end past it, so the sixth
    # attempt is the last.
    assert clock.pauses == [2.0, 4.0, 6.0, 8.0, 10.0]
    assert engine.calls == info.value.attempts == 6
    assert (info.value.error, info.value.sqlstate) == ("ConnectionTimeout", None)
    assert info.value.__cause__ is None and info.value.__suppress_context__


def test_the_boot_gate_refuses_an_unreachable_database_by_type_only(monkeypatch):
    monkeypatch.setenv("APP_DATABASE_URL", _wrong_password_url())
    monkeypatch.setattr(db_probe, "BOOT_CONNECT_DEADLINE_S", 0)
    with pytest.raises(RuntimeError, match="could not verify the runtime DB role") as info:
        _assert_rls_enforcing_role()
    printed = "".join(traceback.format_exception(info.value))
    assert "OperationalError" in printed
    assert SENTINEL not in printed and "password" not in printed


def test_the_boot_gate_passes_an_rls_enforcing_role():
    _assert_rls_enforcing_role()  # the suite's role is NOSUPERUSER NOBYPASSRLS


def test_the_boot_gate_refuses_a_role_that_bypasses_rls(monkeypatch):
    """The boot gate and the bootstrap share one posture read (``traen.db.coach``); the
    boot's refusal still says what it means for the app."""
    monkeypatch.setattr("traen.db.coach._runtime_role_posture", lambda executor: ("app_owner", False, True))
    with pytest.raises(RuntimeError) as info:
        _assert_rls_enforcing_role()
    assert str(info.value) == (
        "runtime DB role 'app_owner' bypasses RLS (superuser=False, bypassrls=True) — "
        "tenant isolation is NOT enforced; point APP_DATABASE_URL at a NOSUPERUSER NOBYPASSRLS role"
    )
