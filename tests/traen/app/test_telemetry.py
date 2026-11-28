"""Request telemetry: the one log line per request.

Covers what the middleware has to get right to be safe to leave switched on in
production: it must not change any response, must not swallow an exception, must
survive a streaming endpoint, and must not bury the
signal under health-check noise.
"""

from __future__ import annotations

import asyncio
import time

import pytest
import structlog
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from traen.app.telemetry import (
    REQUEST_ID_HEADER,
    RequestTelemetryMiddleware,
    request_phase,
)


def _app(**middleware_kwargs) -> FastAPI:
    app = FastAPI()

    @app.get("/ok")
    def ok() -> dict:
        return {"ok": True}

    @app.get("/me")
    def me() -> dict:
        return {"email": None}

    @app.get("/boom")
    def boom() -> dict:
        raise RuntimeError("the failure we could not previously see")

    @app.get("/missing-thing")
    def missing() -> dict:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="nope")

    @app.get("/stream")
    def stream() -> StreamingResponse:
        def gen():
            for i in range(3):
                yield f"data: {i}\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    app.add_middleware(RequestTelemetryMiddleware, **middleware_kwargs)
    return app


@pytest.fixture
def events():
    """Collect structlog events instead of printing them.

    merge_contextvars stays first so the request_id the middleware binds is
    visible on captured events, exactly as it is in the real default chain.
    """
    captured: list[dict] = []

    def processor(_logger, _name, event_dict):
        # `_name` is structlog's method name — info / warning / error. It was
        # discarded here, so NO test could tell the three apart and downgrading
        # `logger.error` to `logger.info` left the whole file green (TEST-R1-004).
        # That matters more since uvicorn's access log was silenced: this layer
        # is now the only place a failure surfaces.
        captured.append({**event_dict, "method_name": _name})
        raise structlog.DropEvent

    structlog.configure(processors=[structlog.contextvars.merge_contextvars, processor])
    try:
        yield captured
    finally:
        structlog.reset_defaults()


def test_successful_request_is_logged_once_with_timing(events):
    with TestClient(_app()) as client:
        assert client.get("/ok").json() == {"ok": True}

    logged = [e for e in events if e.get("event") == "request.ok"]
    assert len(logged) == 1
    entry = logged[0]
    assert entry["method"] == "GET"
    assert entry["path"] == "/ok"
    assert entry["status"] == 200
    # The route TEMPLATE is what makes many lines aggregate into one endpoint.
    assert entry["route"] == "/ok"
    assert entry["duration_ms"] >= 0
    assert entry["total_ms"] >= entry["duration_ms"]
    assert entry["slow"] is False


def test_response_carries_a_correlation_id_header():
    with TestClient(_app()) as client:
        response = client.get("/ok")
    request_id = response.headers[REQUEST_ID_HEADER]
    assert request_id and len(request_id) == 12


@pytest.mark.parametrize("phase", ["session_build", "activity_build"])
def test_server_timing_matches_request_attribution_and_counts_encoded_bytes(events, phase):
    from starlette.middleware.gzip import GZipMiddleware

    app = FastAPI()

    @app.get("/session")
    def session() -> dict:
        with request_phase(phase):
            return {"content": "x" * 5000}

    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_middleware(RequestTelemetryMiddleware)
    with TestClient(app) as client:
        response = client.get("/session", headers={"accept-encoding": "gzip"})
    entry = next(e for e in events if e.get("event") == "request.ok")
    assert response.json() == {"content": "x" * 5000}
    assert response.headers["content-encoding"] == "gzip"
    assert entry["response_bytes"] == int(response.headers["content-length"])
    assert entry["response_bytes"] < len(response.content)
    assert entry[f"{phase}_count"] == 1  # sync thread's context reaches ASGI
    timing = response.headers["server-timing"]
    assert f"app;dur={entry['duration_ms']:.1f}" in timing
    assert f"db;dur={entry['db_ms']:.1f}" in timing
    assert f"{phase};dur={entry[f'{phase}_ms']:.1f}" in timing
    assert "snapshot_build" not in timing


def test_build_phase_accumulates_known_labels_without_swallowing_errors(monkeypatch):
    from types import SimpleNamespace

    from traen.app import telemetry

    stamps = iter([1.0, 1.125, 2.0, 2.5])
    monkeypatch.setattr(telemetry, "time", SimpleNamespace(perf_counter=lambda: next(stamps)))
    stats = {}
    token = telemetry._PHASE_STATS.set(stats)
    try:
        with request_phase("session_build"):
            pass
        with pytest.raises(RuntimeError, match="original failure"), request_phase("session_build"):
            raise RuntimeError("original failure")
        with request_phase("PRIVATE-athlete-label"):
            pass
    finally:
        telemetry._PHASE_STATS.reset(token)
    assert telemetry._phase_fields(stats) == {"session_build_ms": 625.0, "session_build_count": 2}
    assert "PRIVATE" not in repr(stats)


def test_phases_do_not_leak_between_requests_or_into_detached_work(events):
    from traen.app import telemetry
    from traen.detach import detached_context

    app = _app()

    @app.get("/timed")
    def timed() -> dict:
        with request_phase("session_build"):
            assert detached_context().run(telemetry._PHASE_STATS.get) is None
        return {}

    with TestClient(app) as client:
        first = client.get("/timed")
        second = client.get("/ok")
    assert "session_build;" in first.headers["server-timing"]
    assert "session_build;" not in second.headers["server-timing"]
    second_event = next(e for e in events if e.get("path") == "/ok")
    assert "session_build_ms" not in second_event


def test_failed_build_reports_its_phase_and_releases_the_context(events):
    app = _app()

    @app.get("/failed-build")
    def failed_build() -> dict:
        with request_phase("session_build"):
            raise RuntimeError("failed build")

    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/failed-build").status_code == 500
        assert client.get("/ok").status_code == 200
    failed = next(e for e in events if e.get("event") == "request.failed")
    assert failed["session_build_count"] == 1
    assert failed["session_build_ms"] >= 0
    assert "session_build_ms" not in next(e for e in events if e.get("path") == "/ok")


def test_request_id_is_bound_for_downstream_logs(events):
    """The id must reach the app's OWN log lines, or it cannot correlate anything."""
    app = _app()
    logger = structlog.get_logger("test")

    @app.get("/logs-something")
    def logs_something() -> dict:
        logger.info("inner.event")
        return {}

    with TestClient(app) as client:
        response = client.get("/logs-something")

    inner = next(e for e in events if e.get("event") == "inner.event")
    assert inner["request_id"] == response.headers[REQUEST_ID_HEADER]


def test_ids_differ_between_requests(events):
    """A leaked contextvar would stamp two requests with one id."""
    with TestClient(_app()) as client:
        first = client.get("/ok").headers[REQUEST_ID_HEADER]
        second = client.get("/ok").headers[REQUEST_ID_HEADER]
    assert first != second


def test_unhandled_exception_is_logged_with_traceback_and_re_raised(events):
    # raise_server_exceptions=False so the client returns the 500 the real
    # ServerErrorMiddleware would produce, rather than re-raising into the test.
    with TestClient(_app(), raise_server_exceptions=False) as client:
        assert client.get("/boom").status_code == 500

    failure = next(e for e in events if e.get("event") == "request.failed")
    assert failure["error"] == "RuntimeError"
    assert failure["path"] == "/boom"
    # exc_info is what carries the traceback to the log renderer.
    assert isinstance(failure["exc_info"], RuntimeError) and failure["sqlstate"] is None


def test_a_database_error_is_logged_by_its_type_and_sqlstate_never_its_traceback(events):
    """A database error's text can quote the connection string, password included, so the line
    keeps its type and SQLSTATE and drops the traceback at the call site (``loggable_traceback``),
    not only where the CLI's processor would (a process the CLI did not configure has none)."""
    import psycopg
    from sqlalchemy.exc import DataError

    app = _app()

    @app.get("/db-boom")
    def db_boom() -> dict:
        try:
            raise psycopg.errors.CharacterNotInRepertoire("text quoting a row it refused")
        except psycopg.Error as exc:
            raise DataError("SELECT ...", {}, exc) from exc

    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/db-boom").status_code == 500
    failure = next(e for e in events if e.get("event") == "request.failed")
    assert (failure["error"], failure["sqlstate"], failure["exc_info"]) == ("DataError", "22021", False)


def test_client_error_is_a_warning_not_an_error(events):
    with TestClient(_app()) as client:
        assert client.get("/missing-thing").status_code == 404
    assert any(e.get("event") == "request.client_error" for e in events)


def test_slow_request_is_flagged(events):
    # Threshold 0 makes every request slow — the flagging logic is what is
    # under test, not the clock.
    with TestClient(_app(slow_request_ms=0)) as client:
        client.get("/ok")
    slow = next(e for e in events if e.get("event") == "request.slow")
    assert slow["slow"] is True


def test_health_check_noise_is_dropped_but_failures_are_not(events):
    with TestClient(_app(quiet_paths=("/me",))) as client:
        client.get("/me")
        client.get("/ok")
    paths = [e.get("path") for e in events if str(e.get("event", "")).startswith("request.")]
    assert "/me" not in paths, "a healthy liveness probe must not be logged"
    assert "/ok" in paths

    # ... but a SLOW probe is exactly the signal that a machine is sick.
    events.clear()
    with TestClient(_app(quiet_paths=("/me",), slow_request_ms=0)) as client:
        client.get("/me")
    assert any(e.get("path") == "/me" for e in events)


def test_streaming_response_is_not_buffered_or_broken(events):
    """A live stream passes through; telemetry must not consume it."""
    with TestClient(_app()) as client:
        with client.stream("GET", "/stream") as response:
            assert response.status_code == 200
            body = "".join(response.iter_text())
    assert body == "data: 0\n\ndata: 1\n\ndata: 2\n\n"
    assert any(e.get("event") == "request.ok" for e in events)


# ── database attribution (root cause D2) ─────────────────────────────────────
#
# `duration_ms` made "the dashboard is slow" DETECTABLE and left it
# undiagnosable: nothing said whether ten seconds was one slow query, four
# hundred fast ones, or a machine competing with itself. These cover the two
# fields that answer it, and the three ways the instrument could do harm.


def _db_app(sqlite_url="sqlite://", **middleware_kwargs):
    """An app whose endpoints really talk to a database.

    SQLite in-memory on purpose: this is about the counting seam
    (`before_cursor_execute` on the Engine CLASS), which is dialect-independent,
    so the test needs no Postgres and stays fast.
    """
    from sqlalchemy import create_engine, text

    engine = create_engine(sqlite_url)
    app = FastAPI()

    @app.get("/three-queries")
    def three_queries() -> dict:
        """A SYNC endpoint — FastAPI runs it in a threadpool.

        This is the case that matters: `/api/snapshot` is a `def` endpoint too,
        so a counter that rebound a ContextVar with `.set()` would increment a
        copy in the worker thread and report zero for the very request this
        instrument exists to explain.
        """
        with engine.connect() as conn:
            for _ in range(3):
                conn.execute(text("SELECT 1"))
        return {"ok": True}

    @app.get("/no-queries")
    def no_queries() -> dict:
        return {"ok": True}

    app.add_middleware(RequestTelemetryMiddleware, **middleware_kwargs)
    return app


def test_request_line_carries_round_trip_count_and_db_time(events):
    with TestClient(_db_app()) as client:
        assert client.get("/three-queries").json() == {"ok": True}

    entry = next(e for e in events if e.get("event") == "request.ok")
    assert entry["db_queries"] == 3, "a sync endpoint's queries must be counted"
    assert entry["db_ms"] >= 0


def test_a_request_that_touches_no_database_reports_zero(events):
    """Zero is a real answer — it rules the database out as the cause."""
    with TestClient(_db_app()) as client:
        client.get("/no-queries")

    entry = next(e for e in events if e.get("event") == "request.ok")
    assert entry["db_queries"] == 0
    assert entry["db_ms"] == 0.0


def test_counts_do_not_leak_between_requests(events):
    """One shared counter would attribute one endpoint's cost to the next line."""
    with TestClient(_db_app()) as client:
        client.get("/three-queries")
        client.get("/no-queries")
        client.get("/three-queries")

    counts = [e["db_queries"] for e in events if e.get("event") == "request.ok"]
    assert counts == [3, 0, 3], f"counter leaked across requests: {counts}"


def test_the_line_carries_no_sql_and_no_bind_parameters(events):
    """SEC: bind parameters are athlete data — a session report, a comment, an answer.

    This line goes to the logs. The count and the duration answer the
    diagnostic question without carrying any of it.
    """
    with TestClient(_db_app()) as client:
        client.get("/three-queries")

    entry = next(e for e in events if e.get("event") == "request.ok")
    assert isinstance(entry["db_queries"], int)
    assert isinstance(entry["db_ms"], float)
    rendered = repr(entry).lower()
    assert "select" not in rendered, f"statement text reached the log line: {entry}"


def test_a_broken_counter_costs_the_attribution_and_nothing_else(events):
    """Observability is never load-bearing.

    A telemetry layer that could 500 a request would be a worse bug than the
    blindness it was added to fix. A malformed stats dict must cost the two
    fields and leave the request, and its log line, intact.
    """
    from traen.app import telemetry as telemetry_module

    assert telemetry_module._db_fields(None) == {}
    assert telemetry_module._db_fields({}) == {}
    assert telemetry_module._db_fields({"wrong": "shape"}) == {}
    assert telemetry_module._db_fields({"queries": "not-a-number", "db_seconds": 0}) == {}


def test_a_malformed_counter_cannot_fail_a_query(events):
    """The listeners run INSIDE SQLAlchemy's execution path.

    An exception raised there does not lose a metric — it fails the statement,
    and therefore the request. This installs a stats dict of the wrong shape (a
    plausible product of a future refactor) and drives a real query through it:
    before the listeners were made exception-safe, `stats["queries"] += 1` would
    raise KeyError straight out of `cursor.execute`.
    """
    from sqlalchemy import create_engine, text

    from traen.app import telemetry as telemetry_module

    telemetry_module.install_db_instrumentation()
    engine = create_engine("sqlite://")
    token = telemetry_module._DB_STATS.set({"wrong": "shape"})
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT 1")).scalar() == 1
    finally:
        telemetry_module._DB_STATS.reset(token)


def test_a_failing_request_still_reports_what_it_cost(events):
    """A 500 after three hundred round trips is a different story from one after two.

    Driven through a real endpoint that queries and then raises — not asserted
    against the middleware's source text, which would pass while the behaviour
    was broken.
    """
    from sqlalchemy import create_engine, text

    engine = create_engine("sqlite://")
    app = FastAPI()

    @app.get("/query-then-boom")
    def query_then_boom() -> dict:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            conn.execute(text("SELECT 1"))
        raise RuntimeError("after two round trips")

    app.add_middleware(RequestTelemetryMiddleware)

    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/query-then-boom").status_code == 500

    failed = next(e for e in events if e.get("event") == "request.failed")
    assert failed["db_queries"] == 2, "the failure path dropped its attribution"
    assert failed["error"] == "RuntimeError"


def test_the_counter_is_released_after_a_failing_request(events):
    """A request that raised must not leave its counter installed.

    Without the `finally`, the next request served by the same task context
    would accumulate into the dead request's dict and report zero for itself.
    """
    from sqlalchemy import create_engine, text

    engine = create_engine("sqlite://")
    app = FastAPI()

    @app.get("/boom-now")
    def boom_now() -> dict:
        raise RuntimeError("no queries at all")

    @app.get("/one-query")
    def one_query() -> dict:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"ok": True}

    app.add_middleware(RequestTelemetryMiddleware)

    with TestClient(app, raise_server_exceptions=False) as client:
        client.get("/boom-now")
        client.get("/one-query")

    ok = next(e for e in events if e.get("event") == "request.ok")
    assert ok["db_queries"] == 1


# ── round-1 review repairs ───────────────────────────────────────────────────
#
# Four findings from the Sol test review of candidate de8842f5. Each of the
# tests below was written because an existing assertion could not distinguish a
# working implementation from a broken one.


def test_db_ms_reflects_real_database_time(events):
    """TEST-R1-001: `db_ms >= 0` is satisfied by an implementation that always
    reports 0.0, which would silently remove the ability to tell database time
    from application or machine time — the entire point of the second field.

    A real sleep inside the statement gives a known lower bound without a
    wall-clock threshold on the request as a whole.
    """
    from sqlalchemy import create_engine, event, text

    engine = create_engine("sqlite://")

    def _slow(conn, cursor, statement, parameters, context, executemany):
        time.sleep(0.05)

    event.listen(engine, "before_cursor_execute", _slow)
    app = FastAPI()

    @app.get("/slow-query")
    def slow_query() -> dict:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"ok": True}

    app.add_middleware(RequestTelemetryMiddleware)
    try:
        with TestClient(app) as client:
            client.get("/slow-query")
    finally:
        event.remove(engine, "before_cursor_execute", _slow)

    entry = next(e for e in events if e.get("event") == "request.ok")
    assert entry["db_queries"] == 1
    assert entry["db_ms"] >= 40, f"db_ms did not reflect a ~50 ms statement: {entry['db_ms']}"


def test_a_broken_instrument_omits_the_fields_and_still_serves(events):
    """TEST-R1-002 (High) + ARCH-R1-002: the two halves were tested separately,
    so a regression that bypassed `_db_fields` during event construction could
    break the request line while both tests stayed green.

    End to end: force installation to fail, serve a REAL request that queries,
    and assert the response is served, exactly one line is emitted, and the two
    fields are ABSENT — not present as a zero nobody measured.
    """
    from sqlalchemy import create_engine, text

    from traen.app import telemetry as telemetry_module

    engine = create_engine("sqlite://")
    app = FastAPI()

    @app.get("/queries")
    def queries() -> dict:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"ok": True}

    original = telemetry_module.install_db_instrumentation
    telemetry_module.install_db_instrumentation = lambda: (_ for _ in ()).throw(
        RuntimeError("listener registration failed")
    )
    try:
        app.add_middleware(RequestTelemetryMiddleware)
        with TestClient(app) as client:
            assert client.get("/queries").status_code == 200
    finally:
        telemetry_module.install_db_instrumentation = original

    lines = [e for e in events if str(e.get("event", "")).startswith("request.")]
    assert len(lines) == 1, f"expected exactly one request line, got {len(lines)}"
    entry = lines[0]
    assert "db_queries" not in entry, "a failed instrument reported a measurement it never took"
    assert "db_ms" not in entry


def test_a_detached_task_inherits_no_counter_at_all(events):
    """ARCH-R1-001, round 2. The round-1 repair was NOT sufficient.

    Closing the dict at teardown only ignores writes made AFTER the request
    finished. The re-review probed the case that actually matters — a detached
    child querying while the request was still in flight — and it was still
    billed to that request (`queries_after_detached_preclose_query 1`,
    `logged_db_queries 1`).

    The real fix is that anything spawned to outlive a request is given a
    context with the counter CLEARED (`traen/detach.py`), so there is nothing to
    bill to in the first place. `traen/interactions/swim_jobs.py` spawns its pump that way.
    """
    from traen.app import telemetry as telemetry_module
    from traen.detach import detached_context

    inherited: dict = {}

    async def _drive():
        stats = {"queries": 0, "db_seconds": 0.0}
        token = telemetry_module._DB_STATS.set(stats)

        async def _pump():
            inherited["counter"] = telemetry_module._DB_STATS.get()
            # A query made while the ORIGINATING REQUEST IS STILL IN FLIGHT.
            telemetry_module._after_cursor_execute(
                None, None, "SELECT 1", (), _FakeContext(), False
            )

        task = asyncio.create_task(_pump(), context=detached_context())
        await task
        telemetry_module._DB_STATS.reset(token)
        return stats

    stats = asyncio.run(_drive())

    assert inherited["counter"] is None, "the detached task still inherited the request counter"
    assert stats["queries"] == 0, "a detached task's in-flight query was billed to the request"


def test_the_detached_context_keeps_everything_that_is_not_request_scoped():
    """The job still needs its athlete scope — only observability is dropped.

    A fix that cleared the whole context would break a detached job far worse
    than the misattribution it set out to fix.
    """
    import contextvars

    from traen.detach import detached_context

    unrelated = contextvars.ContextVar("unrelated_for_test", default=None)
    token = unrelated.set("athlete-scope-stand-in")
    try:
        ctx = detached_context()
        assert ctx.run(unrelated.get) == "athlete-scope-stand-in"
    finally:
        unrelated.reset(token)


class _FakeContext:
    """Minimal stand-in for SQLAlchemy's execution context."""


def test_middleware_forwards_each_body_chunk_immediately():
    """TEST-R1-003 / ARCH-007: the old assertion compared the CONCATENATED body,
    which a fully-buffering middleware also satisfies — the reviewer proved it by
    swapping in one that collected every message before forwarding, and the
    assertion still passed. Content integrity is not streaming.

    Driven at the ASGI level rather than through TestClient, which does not
    deliver incrementally and turns a blocked producer into a timeout rather
    than a failure. Here the inner app refuses to produce its second chunk until
    the test has observed the first one arriving at the OUTER `send`. A
    middleware that buffered would never let that happen, and the wait below
    would time out.
    """
    delivered_first = asyncio.Event()
    sent: list[dict] = []

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"chunk-0", "more_body": True})
        # Only proceeds once chunk-0 actually reached the outer send.
        await asyncio.wait_for(delivered_first.wait(), timeout=5)
        await send({"type": "http.response.body", "body": b"chunk-1", "more_body": False})

    async def outer_send(message):
        sent.append(message)
        if message.get("body") == b"chunk-0":
            delivered_first.set()

    async def receive():  # pragma: no cover - never used by this app
        return {"type": "http.request"}

    middleware = RequestTelemetryMiddleware(inner)
    scope = {"type": "http", "method": "GET", "path": "/paced", "headers": []}
    asyncio.run(asyncio.wait_for(middleware(scope, receive, outer_send), timeout=10))

    bodies = [m.get("body") for m in sent if m["type"] == "http.response.body"]
    assert bodies == [b"chunk-0", b"chunk-1"], f"chunks did not stream through: {bodies}"
    assert delivered_first.is_set()


def _quiet_app(**kw):
    """An app whose quiet path can also fail and be slow.

    The existing `_app` gives `/me` only a healthy variant, so the quiet-path
    suppression could only ever be tested in the direction that drops a line.
    """
    app = FastAPI()

    @app.get("/me")
    def me() -> dict:
        return {"email": None}

    @app.get("/me-broken")
    def me_broken() -> dict:
        from fastapi import HTTPException

        raise HTTPException(status_code=503, detail="unhealthy")

    app.add_middleware(RequestTelemetryMiddleware, **kw)
    return app


def test_log_levels_carry_the_triage(events):
    """TEST-R1-004 (High): nothing asserted the LEVEL.

    The capture processor discarded structlog's method name, so downgrading
    `logger.error` to `logger.info` left every test in this file green. That was
    survivable while uvicorn also logged every request; since TASK-001 silenced
    the duplicate access log, this layer is the ONLY place a failure surfaces,
    and a silent downgrade would make a sick machine look healthy.
    """
    with TestClient(_app(), raise_server_exceptions=False) as client:
        client.get("/boom")            # unhandled -> 500
        client.get("/missing-thing")   # 404
        client.get("/ok")              # 200

    by_event = {e["event"]: e for e in events if str(e.get("event", "")).startswith("request.")}

    assert by_event["request.failed"]["method_name"] == "error", "an unhandled 500 must log at error"
    assert by_event["request.client_error"]["method_name"] == "warning", "a 4xx must log at warning"
    assert by_event["request.ok"]["method_name"] == "info"

    # A slow 2xx is a warning, not an info.
    events.clear()
    with TestClient(_app(slow_request_ms=0)) as client:
        client.get("/ok")
    slow = next(e for e in events if e.get("event") == "request.slow")
    assert slow["method_name"] == "warning", "a slow request must log at warning"


def test_a_returned_5xx_logs_at_error(events):
    """Distinct from an unhandled exception: a handler that RETURNS 503 never
    raises, so it travels the `_log_completed` path rather than the failure path.
    Both must reach error level, and only one of them was covered."""
    with TestClient(_quiet_app()) as client:
        assert client.get("/me-broken").status_code == 503

    entry = next(e for e in events if e.get("event") == "request.server_error")
    assert entry["status"] == 503
    assert entry["method_name"] == "error", "a returned 5xx must log at error"


def test_a_failing_health_probe_is_never_dropped(events):
    """The quiet path exists to drop 2 880 successful probes a day. A FAILING
    probe is the exact signal that a machine is sick — dropping it would be the
    worst possible trade, and with uvicorn's access log now off there is no
    second copy to fall back on."""
    with TestClient(_quiet_app(quiet_paths=("/me", "/me-broken"))) as client:
        client.get("/me")          # healthy quiet path -> dropped
        client.get("/me-broken")   # failing quiet path -> MUST be logged

    logged = [e for e in events if str(e.get("event", "")).startswith("request.")]
    paths = [e.get("path") for e in logged]
    assert "/me" not in paths, "a healthy liveness probe must not be logged"
    assert "/me-broken" in paths, "a FAILING liveness probe must never be dropped"
    entry = next(e for e in logged if e["path"] == "/me-broken")
    assert entry["method_name"] == "error"


def test_a_slow_health_probe_is_logged_at_warning(events):
    """The other half of the same rule: slow, but not failing."""
    with TestClient(_quiet_app(quiet_paths=("/me",), slow_request_ms=0)) as client:
        client.get("/me")

    entry = next(e for e in events if e.get("path") == "/me")
    assert entry["method_name"] == "warning"
    assert entry["slow"] is True


def test_an_active_counter_failing_mid_request_still_serves_and_still_logs(events):
    """TEST-R1-002, round 2. The round-1 repair tested the WRONG failure.

    It forced `install_db_instrumentation()` to fail — a failure BEFORE any
    counter exists. The assigned case is a counter that breaks while a real
    request is in flight, and the re-review proved the gap with a mutation that
    dereferenced the active counter before `_db_fields`: it survived all 28
    tests, and a real request then returned 200 while emitting **zero** request
    lines. With uvicorn's access log silenced, that is a request that vanishes.

    Here the route corrupts its own live counter and then executes a real
    statement. The contract (TEST-008) requires: response served, exactly one
    line, and the two fields absent rather than wrong.
    """
    from sqlalchemy import create_engine, text

    from traen.app import telemetry as telemetry_module

    engine = create_engine("sqlite://")
    app = FastAPI()

    @app.get("/corrupts-its-counter")
    def corrupts_its_counter() -> dict:
        stats = telemetry_module._DB_STATS.get()
        assert stats is not None, "precondition: the counter must be active here"
        # Emptied, not re-keyed: any dereference of `stats["queries"]` now
        # RAISES. Re-populating it with a junk value would leave the dereference
        # succeeding, and the test would not kill a regression that reads the
        # counter outside `_db_fields` — which is precisely the mutation the
        # re-review used to show the round-1 test was insufficient.
        stats.clear()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"ok": True}

    app.add_middleware(RequestTelemetryMiddleware)

    with TestClient(app) as client:
        assert client.get("/corrupts-its-counter").status_code == 200

    lines = [e for e in events if str(e.get("event", "")).startswith("request.")]
    assert len(lines) == 1, f"the request line was lost: {len(lines)} emitted"
    entry = lines[0]
    assert entry["status"] == 200
    assert "db_queries" not in entry, "a corrupted counter reported a measurement anyway"
    assert "db_ms" not in entry
