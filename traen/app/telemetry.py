"""Request telemetry for the app host.

Why this module exists: the app served production with NO request-level
observability. No timing, no 5xx capture, no correlation handle — so "it froze",
"it lost my save" and "loading is slow" were all undiagnosable after the fact,
and there was no way to separate a slow query from a throttled machine from a
deploy window. Everything here exists to answer *which one it was*.

**``RequestTelemetryMiddleware`` — always on, no dependencies, no account.**
One structured log line per request carrying method, path, status, the
time-to-first-byte and the total. Emitted through structlog, so it lands in
Cockpit with no shipping pipeline and no third party.

**The middleware is pure ASGI on purpose.** Starlette's ``BaseHTTPMiddleware``
buffers the response and is a long-standing source of breakage for streaming
endpoints. A telemetry layer that broke a response would be worse than no
telemetry, so this wraps ``send`` instead and never touches the body.
"""

from __future__ import annotations

import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

import structlog

from traen.db.errors import error_fields, loggable_traceback
from traen.detach import register_request_scoped

logger = structlog.get_logger(__name__)

# ── per-request database attribution ─────────────────────────────────────────
#
# "The dashboard is slow" was detectable from `duration_ms` and still not
# DIAGNOSABLE: nothing said whether a 10-second snapshot was one slow query, four
# hundred fast ones, or a machine competing with itself. #154 established that the
# cost on this app is round-trip COUNT rather than slow SQL, but that was inferred
# from a local reproduction — a local count is a floor, not the production number
# (67 queries locally for a request doing 385 against production). These two fields
# make the real number readable straight out of the container's logs.
#
# A MUTABLE dict in the ContextVar, deliberately — not an int. FastAPI runs a
# `def` (non-async) endpoint in a threadpool, and `/api/snapshot` is one. anyio
# copies the context into that worker thread, so a counter that rebound the
# ContextVar with `.set()` would increment a COPY and report zero for exactly the
# endpoint this exists to explain. Mutating one shared dict is visible from either
# side of that boundary.
#
# SEC: numbers only. The listeners are handed `statement` and `parameters` and
# must keep neither — bind parameters are athlete data (a session report, a
# comment, a check-in answer), and this line goes to the logs. A count and a
# duration answer the question without carrying any of it.
_DB_STATS: ContextVar[dict | None] = ContextVar("request_db_stats", default=None)

# Declared request-scoped so anything spawned to OUTLIVE a request does not
# inherit its counter. `asyncio.create_task` copies the context, and a swim parse
# runs detached — without this, a whole parse's queries are billed to
# whichever HTTP request happened to spawn it, including the ones it
# makes before that request has even been logged. `traen/detach.py` carries the
# full reasoning and is a leaf module precisely so the core can use it
# without importing `traen/app`.
register_request_scoped(_DB_STATS)

# A closed vocabulary keeps athlete input out of metric names, logs and headers.
# These are inclusive builder wall times, NOT CPU time; database and waiting time
# are included. The REST adapter measures the core without reversing its imports.
REQUEST_PHASES = (
    "today_build", "session_build", "calendar_build", "snapshot_build", "activity_build", "plan_build",
    "grid_build",
    "effort_ask_build", "memory_build", "assessment_build", "strength_build",
)
_PHASE_STATS: ContextVar[dict | None] = ContextVar("request_phase_stats", default=None)
register_request_scoped(_PHASE_STATS)


@contextmanager
def request_phase(name: str):
    """Measure one known REST build phase; inert outside an observed request.

    Unknown labels are ignored, never emitted. As with the database listeners,
    a broken instrument must not affect the work or swallow its exception.
    """
    stats = _PHASE_STATS.get()
    if name not in REQUEST_PHASES or stats is None:
        yield
        return
    started = time.perf_counter()
    try:
        yield
    finally:
        try:
            if not stats.get("closed"):
                phase = stats.setdefault(name, {"seconds": 0.0, "count": 0})
                phase["seconds"] += time.perf_counter() - started
                phase["count"] += 1
        except Exception:  # pragma: no cover - defensive
            pass


def _phase_fields(stats: dict | None) -> dict:
    """Only fixed, numeric attribution fields; absent means not measured."""
    if not stats:
        return {}
    try:
        fields = {
            key: value
            for name in REQUEST_PHASES if name in stats
            for key, value in (
                (f"{name}_ms", round(float(stats[name]["seconds"]) * 1000, 1)),
                (f"{name}_count", int(stats[name]["count"])),
            )
        }
        if stats.get("cache") in PAGE_CACHE_OUTCOMES:
            fields["cache"] = stats["cache"]
        return fields
    except Exception:  # pragma: no cover - defensive
        return {}


#: Whether a page came from the page cache (``traen.pages.cache``): a closed vocabulary, absent on
#: a request that serves no cached page or while the cache is off. ``wait``: the request missed
#: and waited for another thread's build of the same page (``traen.pages.flight``).
PAGE_CACHE_OUTCOMES = ("hit", "miss", "wait")


def record_page_cache(outcome: str | None) -> None:
    """Put ``cache=hit|miss|wait`` on this request's line; inert outside an observed request."""
    stats = _PHASE_STATS.get()
    try:
        if stats is not None and not stats.get("closed") and outcome in PAGE_CACHE_OUTCOMES:
            stats["cache"] = outcome
    except Exception:  # pragma: no cover - defensive
        pass


def _server_timing(duration_ms: float, db_stats: dict | None, phase_stats: dict | None) -> bytes:
    """Browser-visible timings, using the same measurements as the request log.

    ``app`` is ASGI entry to headers, not exclusive application CPU time. The
    browser's resource timing additionally includes network and ingress waiting.
    No descriptions, SQL, paths or caller-provided labels are published.
    """
    metrics = [f"app;dur={duration_ms:.1f}"]
    db = _db_fields(db_stats)
    if "db_ms" in db:
        metrics.append(f"db;dur={db['db_ms']:.1f}")
    phases = _phase_fields(phase_stats)
    metrics.extend(f"{name};dur={phases[f'{name}_ms']:.1f}"
                   for name in REQUEST_PHASES if f"{name}_ms" in phases)
    return ", ".join(metrics).encode("ascii")

_INSTRUMENTED = False


def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany) -> None:
    """Stamp the start time on the execution context, if a request is watching.

    Swallows its own failures. These listeners run INSIDE SQLAlchemy's execution
    path, on every statement the app issues: an exception raised here does not
    lose a metric, it fails the query and therefore the request. A counter must
    never be able to do that.
    """
    try:
        if _DB_STATS.get() is None:
            return
        context._traen_started = time.perf_counter()
    except Exception:  # pragma: no cover - defensive
        pass


def _after_cursor_execute(conn, cursor, statement, parameters, context, executemany) -> None:
    """Add one round trip and its duration. Never the statement, never the params.

    Exception-safe for the same reason as its sibling above.
    """
    try:
        stats = _DB_STATS.get()
        # `closed` is a SECOND line of defence, not the fix. The fix is that
        # anything spawned to outlive a request gets a context with this var
        # cleared (`traen/detach.py`, used by `traen/interactions/swim_jobs.py`), because a
        # flag checked here can only ignore writes made AFTER teardown — a
        # detached task querying while the request was still in flight would
        # still have been billed to it. This guard remains for any future
        # detached path that forgets to ask for a detached context.
        if stats is None or stats.get("closed"):
            return
        stats["queries"] += 1
        started = getattr(context, "_traen_started", None)
        if started is not None:
            stats["db_seconds"] += time.perf_counter() - started
    except Exception:  # pragma: no cover - defensive
        pass


def install_db_instrumentation() -> bool:
    """Attach the counters to the Engine CLASS, once per process.

    Returns whether the instrument is installed — the caller must not report a
    measurement it did not take. A failed installation that still emitted
    ``db_queries=0`` would say "this request touched no database", which is not
    a degraded mode but a false statement (ARCH-R1-002).

    The class rather than an instance: the app builds its own engine through
    ``get_engine()``, and a listener bound to some other handle would count
    nothing. This is the same seam
    ``tests/traen/app/test_read_round_trips.py`` counts on.

    Registration is ATOMIC. If the second listener fails to attach, the first is
    removed again — a half-installed pair would count start times with no
    completions, which is worse than not counting at all and would survive as a
    permanently wrong instrument because ``_INSTRUMENTED`` never flips.

    Outside an active request the listeners return on their first line, so the
    CLI, the Jobs and the test suite pay a null check per statement and
    nothing else.
    """
    global _INSTRUMENTED
    if _INSTRUMENTED:
        return True
    from sqlalchemy import Engine, event

    event.listen(Engine, "before_cursor_execute", _before_cursor_execute)
    try:
        event.listen(Engine, "after_cursor_execute", _after_cursor_execute)
    except Exception:
        event.remove(Engine, "before_cursor_execute", _before_cursor_execute)
        raise
    _INSTRUMENTED = True
    return True

# Header carrying the per-request correlation id back to the browser. An athlete
# reporting a failure can read it out of devtools, and it is bound into
# structlog's contextvars so EVERY log line the request emits downstream carries
# the same id (merge_contextvars is first in the processor chain
# cli.configure_logging sets).
REQUEST_ID_HEADER = "x-request-id"


#: Headers an edge proxy sets ITSELF with the caller's address, in preference order:
#: Scaleway's (m002 — captured 2026-10-03: one value, the client). ``X-Forwarded-For`` is
#: deliberately absent: a client can prepend to it, and the proxy only appends. Absent too
#: is every header that no proxy of ours sets: a client can send it.
_CLIENT_IP_HEADERS = (b"x-envoy-external-address",)


def _client_ip(scope) -> str | None:
    """The caller's address, preferring the edge proxy's own header.

    Behind a proxy every connection appears to come from the edge, so
    ``scope["client"]`` is useless for telling one athlete's session from
    another's. Scaleway's edge sets ``x-envoy-external-address``, which is the proxy's
    own statement, not the caller's.
    """
    headers = dict(scope.get("headers", []))
    for name in _CLIENT_IP_HEADERS:
        if name in headers:
            return headers[name].decode("latin-1")
    client = scope.get("client")
    return client[0] if client else None


def _db_fields(db_stats: dict | None) -> dict:
    """The two attribution fields, or nothing at all.

    Wrapped because this is the one place the instrument touches the log line
    that every request depends on. If the counter is missing or malformed, the
    request still gets its line — just without the attribution. Observability is
    never load-bearing; a telemetry layer that could 500 a request would be a
    worse bug than the blindness it was added to fix.
    """
    if not db_stats:
        return {}
    try:
        return {
            "db_queries": int(db_stats["queries"]),
            "db_ms": round(float(db_stats["db_seconds"]) * 1000, 1),
        }
    except Exception:  # pragma: no cover - defensive
        return {}


def _route_template(scope) -> str | None:
    """The matched route pattern (``/api/sessions/{session_id}/completion``).

    The concrete path is what actually failed, but the TEMPLATE is what makes a
    thousand log lines aggregate into "this endpoint is slow". Starlette sets
    ``scope["route"]`` during routing, so this is only readable after the call.
    """
    route = scope.get("route")
    return getattr(route, "path", None)


class RequestTelemetryMiddleware:
    """Time every HTTP request, stamp it with an id, and log how it ended.

    Records two durations because for a stream they are different questions:
    ``duration_ms`` is time-to-first-byte — the server's actual work, and the
    number to look at for a slow dashboard — while ``total_ms`` runs to the last
    body chunk, which for a streamed reply is the length of the whole stream. A
    normal JSON endpoint has the two within a millisecond of each other.

    An unhandled exception is logged with its traceback and re-raised untouched:
    Starlette's ``ServerErrorMiddleware`` still owns turning it into a 500. This
    layer observes, it never swallows.
    """

    def __init__(self, app, *, slow_request_ms: int = 2000, quiet_paths: tuple[str, ...] = ()):
        self.app = app
        self.slow_request_ms = slow_request_ms
        self.quiet_paths = frozenset(quiet_paths)
        # Wired here rather than at import: the middleware being constructed is
        # what makes this an app process, and it is idempotent, so a test that
        # builds several apps still installs one pair of listeners.
        #
        # The RESULT is kept, and it gates the fields entirely. A failed install
        # that still emitted `db_queries=0` would report "this request touched no
        # database" — a false measurement rather than a missing one.
        try:
            self.db_instrumented = install_db_instrumentation()
        except Exception:  # pragma: no cover - defensive
            # An observability layer that refuses to boot the app would be a
            # worse bug than the blindness it set out to fix.
            self.db_instrumented = False
            logger.warning("telemetry.db_instrumentation_failed", exc_info=True)

    async def __call__(self, scope, receive, send) -> None:
        # Lifespan and websocket scopes carry no status or path to report on.
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid.uuid4().hex[:12]
        started = time.perf_counter()
        first_byte: float | None = None
        status: int | None = None
        response_bytes = 0

        async def send_wrapper(message) -> None:
            nonlocal first_byte, status, response_bytes
            if message["type"] == "http.response.start":
                first_byte = time.perf_counter()
                status = message["status"]
                # Surface the id to the browser so a screenshot of a failure is
                # enough to find the log line. Headers are a list of byte pairs;
                # append rather than replace so nothing set upstream is lost.
                message.setdefault("headers", [])
                message["headers"] = [
                    *message["headers"],
                    (REQUEST_ID_HEADER.encode("latin-1"), request_id.encode("latin-1")),
                    (b"server-timing", _server_timing(_elapsed_ms(first_byte), db_stats, phase_stats)),
                ]
            elif message["type"] == "http.response.body":
                # Count bytes without retaining or buffering any body. The
                # middleware is outside gzip, so this is encoded body size.
                response_bytes += len(message.get("body", b""))
            await send(message)

        def _elapsed_ms(mark: float | None) -> float:
            end = time.perf_counter() if mark is None else mark
            return round((end - started) * 1000, 1)

        # A fresh dict per request, for the same reason the id is bound rather
        # than set: one task context serves many requests, and a shared counter
        # would attribute one endpoint's round trips to the next one's line.
        #
        # None when the instrument is not installed: no counter, and `_db_fields`
        # then omits both fields rather than reporting a zero nobody measured.
        db_stats = {"queries": 0, "db_seconds": 0.0} if self.db_instrumented else None
        db_token = _DB_STATS.set(db_stats)
        phase_stats: dict = {}
        phase_token = _PHASE_STATS.set(phase_stats)

        # bound_contextvars, not bind: an ASGI app can serve many requests in one
        # task context and a bare bind would leak this id into the next one.
        with structlog.contextvars.bound_contextvars(request_id=request_id):
            try:
                await self.app(scope, receive, send_wrapper)
            except Exception as exc:
                # The traceback goes to structlog unless it would carry a database error's
                # text (``loggable_traceback``); the type and SQLSTATE stay either way. Re-raise
                # immediately: the 500 response is ServerErrorMiddleware's job.
                logger.error(
                    "request.failed",
                    request_id=request_id,
                    method=scope.get("method"),
                    path=scope.get("path"),
                    route=_route_template(scope),
                    client_ip=_client_ip(scope),
                    duration_ms=_elapsed_ms(first_byte),
                    error=type(exc).__name__,
                    sqlstate=error_fields(exc)[1],
                    # A failure's cost is worth knowing too: a 500 after 300
                    # round trips is a different story from one after two.
                    **_db_fields(db_stats),
                    **_phase_fields(phase_stats),
                    response_bytes=response_bytes,
                    exc_info=loggable_traceback(exc),
                )
                raise
            finally:
                # Always: a request that raised must not leave its counter
                # installed for whatever this task serves next.
                #
                # Close BEFORE resetting. A task spawned inside this request
                # (`asyncio.create_task` copies the context) still holds this dict and is
                # unaffected by the reset; closing it makes its late writes
                # no-ops, so a whole task's queries cannot be added to a
                # request that has already been logged. The dict object itself
                # stays reachable from that task's context copy until the task
                # ends — three keys, deliberately accepted, and inert.
                try:
                    if db_stats is not None:
                        db_stats["closed"] = True
                except Exception:  # pragma: no cover - defensive
                    # A corrupted ACTIVE counter must not take the request's log
                    # line down with it. Raising here would escape the `finally`
                    # and lose the line entirely — and with uvicorn's access log
                    # silenced there is no second copy.
                    pass
                _DB_STATS.reset(db_token)
                phase_stats["closed"] = True
                _PHASE_STATS.reset(phase_token)
            self._log_completed(
                scope, request_id, status, _elapsed_ms(first_byte), _elapsed_ms(None),
                db_stats, phase_stats, response_bytes,
            )

    def _log_completed(
        self,
        scope,
        request_id: str,
        status: int | None,
        duration_ms: float,
        total_ms: float,
        db_stats: dict | None = None,
        phase_stats: dict | None = None,
        response_bytes: int = 0,
    ) -> None:
        """Emit the one line for a request that produced a response.

        Level carries the triage: 5xx is an error, a 4xx or a slow request is a
        warning, everything else is info. ``status is None`` means the client
        disconnected before the response started — common and benign for a
        stream the athlete navigated away from, so it stays at info.
        """
        path = scope.get("path", "")
        slow = duration_ms >= self.slow_request_ms
        server_error = status is not None and status >= 500
        client_error = status is not None and 400 <= status < 500

        # Health checks are 2,880 successful probes a day (the liveness probe's 30s
        # interval). Drop the successful ones; a slow or failing probe is
        # exactly the signal that a machine is sick, so it is never dropped.
        if path in self.quiet_paths and not (slow or server_error or client_error):
            return

        event = {
            "request_id": request_id,
            "method": scope.get("method"),
            "path": path,
            "route": _route_template(scope),
            "status": status,
            "duration_ms": duration_ms,
            "total_ms": total_ms,
            "client_ip": _client_ip(scope),
            "slow": slow,
            **_db_fields(db_stats),
            **_phase_fields(phase_stats),
            "response_bytes": response_bytes,
        }
        if server_error:
            logger.error("request.server_error", **event)
        elif client_error or slow:
            logger.warning("request.slow" if slow and not client_error else "request.client_error", **event)
        else:
            logger.info("request.ok", **event)
