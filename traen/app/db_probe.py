"""Reaching the database from a fresh instance: the boot retry and the endpoint probe (WP20).

The app reaches Postgres either through the database's public load-balancer endpoint or
through its private endpoint on a Scaleway Private Network (`infra/scaleway/network.tf`).
Two things here serve that move:

- ``connect_within`` opens a connection, retrying while the database cannot be reached, up
  to a deadline. Scaleway documents that in fr-par a container instance on a Private
  Network can fail to reach a resource on it for its first seconds, at worst minutes, and
  advises retrying for up to three minutes (serverless-containers troubleshooting,
  "container-private-network-connectivity"). The boot gate
  (``traen.app.server._assert_rls_enforcing_role``) connects through it, inside the
  container's startup-probe allowance (300 s, `infra/scaleway/app.tf`).
- ``start_db_probe``: when ``DB_PROBE_URL`` is set, a background thread compares that URL
  with the app's own runtime URL once per boot. For each it logs one ``db_probe`` line:
  whether a connection opened, after how many attempts and how long, whether it runs over
  TLS, and the median and slowest of 20 ``select 1`` round trips. It reads nothing else,
  serves nothing and never fails the app. Production sets ``DB_PROBE_URL`` to the runtime
  role's URL on the endpoint the app is not using (`infra/scaleway/secrets.tf`), so every
  boot's log compares the two paths from inside the running container: the proof a switch
  of endpoint needs before it is made (operations.md, "Data").

A database error is logged and raised as its type and SQLSTATE only, never its text or a
URL: a driver's message can carry connection details. A connection that never opened has
no SQLSTATE, and psycopg's type then says what happened (``ConnectionTimeout``,
``OperationalError``).
"""

from __future__ import annotations

import ipaddress
import statistics
import threading
import time
from collections.abc import Callable
from typing import Literal

import structlog
from pydantic import BaseModel
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from traen.config import get_settings
from traen.db.errors import error_fields

logger = structlog.get_logger(__name__)

#: How long a boot keeps retrying a database it cannot reach: Scaleway's three minutes for
#: a new container instance on a Private Network, inside the 300 s startup probe.
BOOT_CONNECT_DEADLINE_S = 180.0
#: Each attempt's own limit (libpq's ``connect_timeout``).
CONNECT_TIMEOUT_S = 10
#: The round trips the probe times on each endpoint.
PROBE_ROUNDS = 20


class DatabaseUnreachable(RuntimeError):
    """No connection opened within the deadline; the message names the last error's type and SQLSTATE."""

    def __init__(self, error: str, sqlstate: str | None, attempts: int, waited_s: float) -> None:
        self.error = error
        self.sqlstate = sqlstate
        self.attempts = attempts
        super().__init__(
            f"no connection after {attempts} attempt(s) in {waited_s:.0f} s "
            f"(last error {error}, sqlstate {sqlstate})"
        )


def connect_within(
    engine: Engine,
    deadline_s: float,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[Connection, int]:
    """A connection from ``engine`` and the attempts it took, retried until ``deadline_s`` has passed.

    Only a driver error is retried (an unreachable host, a timeout, a server still starting);
    anything else is a bug and propagates. The pause between attempts grows by 2 s up to
    10 s, and no attempt starts once the next pause would end past the deadline. Raises
    ``DatabaseUnreachable`` from None, so no traceback carries the driver's message.
    """
    start = clock()
    attempt = 0
    while True:
        attempt += 1
        try:
            return engine.connect(), attempt
        except DBAPIError as exc:
            error, sqlstate = error_fields(exc)
        pause = min(2.0 * attempt, 10.0)
        waited = clock() - start
        if waited + pause > deadline_s:
            raise DatabaseUnreachable(error, sqlstate, attempt, waited) from None
        sleep(pause)


class ProbeReading(BaseModel):
    """One endpoint's ``db_probe`` log line: numbers and kinds, never a host or a message."""

    #: ``serving`` is APP_DATABASE_URL, the URL the app queries; ``probe`` is DB_PROBE_URL.
    role: Literal["serving", "probe"]
    #: The URL's host: an RFC 1918 or other private address, a public one, or a name.
    network: Literal["private", "public", "name"]
    ok: bool
    attempts: int = 0
    #: From the first attempt until a connection was open, retries included.
    connect_ms: float | None = None
    median_ms: float | None = None
    max_ms: float | None = None
    tls: bool | None = None
    error: str | None = None
    sqlstate: str | None = None


def network_of(url: str) -> Literal["private", "public", "name"]:
    """Whether ``url``'s host is a private address, a public one, or a name (not resolved)."""
    host = make_url(url).host or ""
    try:
        return "private" if ipaddress.ip_address(host).is_private else "public"
    except ValueError:
        return "name"


def measure(
    role: Literal["serving", "probe"],
    url: str,
    *,
    rounds: int = PROBE_ROUNDS,
    deadline_s: float = BOOT_CONNECT_DEADLINE_S,
    sleep: Callable[[float], None] = time.sleep,
) -> ProbeReading:
    """Open one connection to ``url`` and time ``rounds`` round trips on it. Never raises.

    Autocommit, so each ``select 1`` is exactly one round trip (no ``BEGIN``). Its own
    engine without a pool, disposed at the end: the app's pool is never touched.
    """
    network: Literal["private", "public", "name"] = "name"
    engine: Engine | None = None
    try:
        network = network_of(url)
        engine = create_engine(
            url,
            poolclass=NullPool,
            isolation_level="AUTOCOMMIT",
            connect_args={"connect_timeout": CONNECT_TIMEOUT_S},
        )
        started = time.perf_counter()
        try:
            conn, attempts = connect_within(engine, deadline_s, sleep=sleep)
        except DatabaseUnreachable as exc:
            return ProbeReading(
                role=role, network=network, ok=False, attempts=exc.attempts, error=exc.error, sqlstate=exc.sqlstate
            )
        connect_ms = (time.perf_counter() - started) * 1000
        with conn:
            tls = bool(conn.connection.dbapi_connection.pgconn.ssl_in_use)
            samples = []
            for _ in range(rounds):
                tick = time.perf_counter()
                conn.exec_driver_sql("select 1").scalar_one()
                samples.append((time.perf_counter() - tick) * 1000)
        return ProbeReading(
            role=role,
            network=network,
            ok=True,
            attempts=attempts,
            connect_ms=round(connect_ms, 2),
            median_ms=round(statistics.median(samples), 3),
            max_ms=round(max(samples), 3),
            tls=tls,
        )
    except Exception as exc:  # noqa: BLE001 - a probe never fails the app; type and SQLSTATE only
        error, sqlstate = error_fields(exc)
        return ProbeReading(role=role, network=network, ok=False, error=error, sqlstate=sqlstate)
    finally:
        if engine is not None:
            engine.dispose()


def run_db_probe(
    serving_url: str, probe_url: str, *, deadline_s: float = BOOT_CONNECT_DEADLINE_S
) -> list[ProbeReading]:
    """Measure the serving URL, then the probe URL, logging one ``db_probe`` line for each."""
    readings = []
    for role, url in (("serving", serving_url), ("probe", probe_url)):
        reading = measure(role, url, deadline_s=deadline_s)
        (logger.info if reading.ok else logger.warning)("db_probe", **reading.model_dump())
        readings.append(reading)
    return readings


def start_db_probe() -> threading.Thread | None:
    """Run the probe once in a daemon thread when ``DB_PROBE_URL`` is set; None when it is not."""
    settings = get_settings()
    if not settings.db_probe_url:
        return None
    thread = threading.Thread(
        target=run_db_probe,
        args=(settings.app_database_url or settings.database_url, settings.db_probe_url),
        name="db-probe",
        daemon=True,
    )
    thread.start()
    return thread
