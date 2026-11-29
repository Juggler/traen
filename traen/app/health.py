"""``GET /health``: whether the app can serve an athlete right now.

Two readers call it: the outside uptime check (``.github/workflows/uptime.yml``,
``scripts/ci/uptime_check.sh``) and the deploy's smoke test (``scripts/infra/deploy_scaleway.py``).
It needs no sign-in, as ``/me`` needs none. It answers 200 ``{"status": "ok", "commit": ...}`` when
a connection from the app's own pool (``traen.db.session.get_engine``, the one every request uses)
runs ``SELECT 1`` in time, else 503 ``{"status": "unavailable", "commit": ...}``. ``commit`` is the
running build (``traen.build_info.build_commit``), as public as the repository and the image tag.
Neither answer says why: a database error's text can quote the connection string
(``traen.db.errors``), so the reason goes to the log alone, as ``health.unavailable`` with the
error's type and SQLSTATE.

**Bounded.** The check runs on a thread of its own and the route waits for it at most
``CHECK_DEADLINE_S``. So a full pool (a checkout waits 30 s there), a database that never answers
a connect (the shared engine sets no connect timeout) or a half-open connection answers 503 within
seconds instead of holding the caller, and the statement runs under ``STATEMENT_TIMEOUT_MS``, so a
stalled server cancels it. One check runs at a time: while one has not come back, the next answers
503 at once rather than queueing another thread behind it.

**Not the container's probes.** Scaleway's startup and liveness probes stay on the database-free
``/me`` (``infra/scaleway/app.tf``): restarting the container does not mend a database outage, and
a probe that failed on a database blip would restart a healthy container. Nothing caches the answer
(``Cache-Control: no-store``), and a healthy check is not logged (``telemetry_quiet_paths`` in
``traen.config``).
"""

from __future__ import annotations

import threading
from typing import Literal

import structlog
from fastapi import APIRouter, Response
from pydantic import BaseModel

from traen.build_info import build_commit
from traen.db.errors import error_fields
from traen.db.session import get_engine

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["health"])

#: How long the route waits for the check, in seconds: the pool checkout, the transaction's
#: tenant stamp, the timeout and ``SELECT 1``. A healthy check takes milliseconds.
CHECK_DEADLINE_S = 5.0
#: The check's ``statement_timeout`` (``SET LOCAL``, so it ends with the check's transaction).
STATEMENT_TIMEOUT_MS = 2000
#: Held while a check runs: one at a time.
_CHECK_RUNNING = threading.Lock()


class Health(BaseModel):
    """``/health``'s answer, the same shape at 200 and at 503."""

    status: Literal["ok", "unavailable"]
    #: The running build's commit, or ``unknown`` (``traen.build_info.build_commit``).
    commit: str


def _select_one() -> bool:
    """Whether a connection from the app's pool runs ``SELECT 1`` under the statement timeout."""
    try:
        with get_engine().connect() as conn:
            conn.exec_driver_sql(
                "SELECT set_config('statement_timeout', %(ms)s, true)", {"ms": str(STATEMENT_TIMEOUT_MS)},
            )
            return conn.exec_driver_sql("SELECT 1").scalar() == 1
    except Exception as exc:  # noqa: BLE001 - any failure is "unavailable"; its type and SQLSTATE are logged
        error, sqlstate = error_fields(exc)
        logger.warning("health.unavailable", reason="the check failed", error=error, sqlstate=sqlstate)
        return False


def database_answers() -> bool:
    """Whether the check (``_select_one``) answered ok within ``CHECK_DEADLINE_S``; False at once
    while an earlier check is still out."""
    if not _CHECK_RUNNING.acquire(blocking=False):
        logger.warning("health.unavailable", reason="an earlier check has not come back")
        return False
    done = threading.Event()
    answer: list[bool] = []

    def check() -> None:
        try:
            answer.append(_select_one())
        finally:
            _CHECK_RUNNING.release()
            done.set()

    try:
        threading.Thread(target=check, name="health-check", daemon=True).start()
    except RuntimeError:  # no thread to be had: the lock must not stay held for good
        _CHECK_RUNNING.release()
        logger.warning("health.unavailable", reason="no thread for the check")
        return False
    if not done.wait(CHECK_DEADLINE_S):
        logger.warning("health.unavailable", reason="no answer within the deadline", deadline_s=CHECK_DEADLINE_S)
        return False
    return answer == [True]


@router.get("/health", response_model=Health)
def health(response: Response) -> Health:
    """200 when the app's own pool runs a query in time, else 503; never cached."""
    response.headers["Cache-Control"] = "no-store"
    ok = database_answers()
    if not ok:
        response.status_code = 503
    return Health(status="ok" if ok else "unavailable", commit=build_commit())
