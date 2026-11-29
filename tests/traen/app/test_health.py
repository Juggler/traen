"""``GET /health`` (``traen.app.health``): the route the uptime check and the deploy's smoke test read.

It answers 200 only when the app's own pool runs a query in time, and 503 otherwise within its
deadline, whatever the database does: refuses the connection, leaves the pool full, or never
answers. Neither answer carries an error's text (libpq quotes the connection string). It needs no
sign-in, the SPA's catch-all does not shadow it, nothing caches it, and a healthy check is not
logged. A broken database is an engine of the test's own put in place of ``get_engine``.
"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from structlog.testing import capture_logs

from traen.app import health
from traen.app.server import build_app
from traen.build_info import build_commit
from traen.config import get_settings

#: A password and host that must never reach an answer or a log line.
SECRET = "a-password-never-shown"
UNREACHABLE = f"postgresql+psycopg://traen:{SECRET}@127.0.0.1:9/nowhere"


@pytest.fixture(autouse=True)
def _no_check_left_running():
    """Each test starts and ends with no check out, so one test's stuck check cannot answer the next."""
    yield
    assert health._CHECK_RUNNING.acquire(timeout=15), "a health check never came back"
    health._CHECK_RUNNING.release()


def _runtime_url() -> str:
    settings = get_settings()
    return settings.app_database_url or settings.database_url


def test_a_working_database_answers_ok_with_the_build(client):
    answer = client.get("/health")
    assert answer.status_code == 200
    assert answer.json() == {"status": "ok", "commit": build_commit()}
    assert answer.headers["content-type"].startswith("application/json")
    assert answer.headers["cache-control"] == "no-store"


def test_it_needs_no_sign_in(client, monkeypatch):
    """Signed out, the API refuses and ``/health`` still answers, as ``/me`` does."""
    monkeypatch.delenv("DEV_SUBJECT", raising=False)
    assert client.get("/api/snapshot").status_code == 401
    assert client.get("/health").status_code == 200


def test_the_spa_does_not_shadow_it(tmp_path, monkeypatch):
    """With the dashboard built, ``/health`` is still the route's JSON, never the shell with a 200."""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>traen</title>", encoding="utf-8")
    monkeypatch.setenv("WEB_DIST", str(dist))
    with TestClient(build_app()) as client:
        assert "<!doctype html>" in client.get("/calendar").text  # the catch-all is mounted
        answer = client.get("/health")
    assert answer.status_code == 200 and answer.json()["status"] == "ok"


def test_an_unreachable_database_answers_503_without_its_text(client, monkeypatch):
    engine = create_engine(UNREACHABLE, connect_args={"connect_timeout": 2})
    monkeypatch.setattr(health, "get_engine", lambda: engine)
    try:
        with capture_logs() as logs:
            answer = client.get("/health")
    finally:
        engine.dispose()
    assert answer.status_code == 503
    assert answer.json() == {"status": "unavailable", "commit": build_commit()}
    assert answer.headers["cache-control"] == "no-store"
    (line,) = [entry for entry in logs if entry["event"] == "health.unavailable"]
    assert line["error"] == "OperationalError" and line["reason"] == "the check failed"
    for text in (answer.text, repr(logs)):
        assert SECRET not in text and "127.0.0.1" not in text


def test_a_full_pool_answers_503_within_the_deadline_then_ok_once_a_connection_is_free(client, monkeypatch):
    """The pool's own checkout would wait 10 s here (30 s on the shared engine); the route waits
    its deadline, a second request meanwhile answers at once, and the stuck check comes back."""
    engine = create_engine(_runtime_url(), pool_size=1, max_overflow=0, pool_timeout=10)
    monkeypatch.setattr(health, "get_engine", lambda: engine)
    monkeypatch.setattr(health, "CHECK_DEADLINE_S", 0.5)
    held = engine.connect()
    try:
        started = time.monotonic()
        first = client.get("/health")
        second = client.get("/health")
        waited = time.monotonic() - started
        assert (first.status_code, second.status_code) == (503, 503)
        assert second.json()["status"] == "unavailable"
        assert waited < 3, f"a full pool held the caller {waited:.1f} s"
    finally:
        held.close()
    try:
        assert health._CHECK_RUNNING.acquire(timeout=10), "the stuck check never came back"
        health._CHECK_RUNNING.release()
        assert client.get("/health").status_code == 200
    finally:
        engine.dispose()


def test_the_check_runs_under_its_statement_timeout(monkeypatch):
    """The timeout is set in the check's own transaction, before ``SELECT 1``. (It is not left to
    fire here: the time-travel canary's Postgres never fires a timer.)"""
    engine = create_engine(_runtime_url())
    statements: list[tuple[str, object]] = []

    @event.listens_for(engine, "before_cursor_execute")
    def _heard(conn, cursor, statement, parameters, context, executemany):
        statements.append((statement, parameters))

    monkeypatch.setattr(health, "get_engine", lambda: engine)
    try:
        assert health._select_one() is True
    finally:
        engine.dispose()
    texts = [statement for statement, _ in statements]
    timeout = next(i for i, text in enumerate(texts) if "statement_timeout" in text)
    assert statements[timeout][1] == {"ms": str(health.STATEMENT_TIMEOUT_MS)}
    assert texts.index("SELECT 1") > timeout


def test_a_healthy_check_is_not_logged_and_a_failing_one_is(client, monkeypatch):
    """The uptime check comes every 10 minutes; its 200s are noise, its 503s the signal."""
    with capture_logs() as healthy:
        client.get("/health")
    assert not [entry for entry in healthy if entry.get("path") == "/health"]

    engine = create_engine(UNREACHABLE, connect_args={"connect_timeout": 2})
    monkeypatch.setattr(health, "get_engine", lambda: engine)
    try:
        with capture_logs() as failing:
            client.get("/health")
    finally:
        engine.dispose()
    (line,) = [entry for entry in failing if entry.get("path") == "/health"]
    assert line["event"] == "request.server_error" and line["status"] == 503
