"""The browser smoke's app server, run as its OWN PROCESS.

The first version ran ``uvicorn.Server`` on a thread of the pytest process. That
worked, and it is still the wrong shape: this suite has now paid once for an
event loop living longer than the module that started it (the session-scoped
``sync_playwright()`` that took 104 unrelated tests down — see
``conftest._no_loop_left_running``), and a server on a thread is a second loop in
the same process with the same failure surface. A subprocess cannot have that
coupling at all, and it is the more faithful arrangement anyway: the browser
talks to a separate `traen serve`, exactly as it does in production.

Two things this module does that the parent cannot do for it, because settings
are read in THIS process:

1. **Disables the on-disk ``.env``**, the way ``tests/traen/conftest.py`` does for
   the suite. The repo's ``.env`` points at PRODUCTION; the forced
   ``DATABASE_URL``/``APP_DATABASE_URL`` in the inherited environment already win
   over a dotenv, but ``AUTH_MODE`` and the Google credentials would not, and a
   child that booted in oauth mode would fail in a way that reads as a broken
   dashboard. Hermetic here means the same thing it means for the suite.
2. **Refuses a database whose name does not say "test"** — the same guard
   ``conftest._pg_schema`` applies before it truncates. A browser test must never
   be pointed at production, and the check belongs where the connection is made.

The Google token exchange is stubbed here rather than in the parent for the same
reason: it is this process that serves ``/auth/callback``. Everything downstream
of the stub is real.

The parent's per-test reset cannot hear this process's statements, so each transaction
that changes a row appends a byte to ``SMOKE_WRITE_LOG`` (``conftest.db_write_log``).
"""

from __future__ import annotations

import os
import sys

from traen.config import TraenSettings

TraenSettings.model_config["env_file"] = None  # before the first get_settings()


def _log_writes(path: str) -> None:
    """Append a byte to ``path`` for each transaction that commits a change: one Postgres gave a
    transaction id, which a read never takes. An autocommit connection cannot tell, so each of its
    commits counts, as does a check that fails."""
    from sqlalchemy import Engine, event

    def _commit(conn) -> None:
        driver = conn.connection.driver_connection
        try:
            wrote = driver.autocommit or (
                driver.execute("SELECT pg_current_xact_id_if_assigned()").fetchone()[0] is not None)
        except Exception:  # noqa: BLE001 - an aborted transaction: count it, and let the commit report it
            wrote = True
        if wrote:
            with open(path, "ab") as log:
                log.write(b".")

    event.listen(Engine, "commit", _commit)


def main() -> int:
    dsn = os.environ.get("DATABASE_URL", "")
    if "test" not in dsn:
        print(f"refusing to serve the browser smoke against a non-test database: {dsn!r}", file=sys.stderr)
        return 2

    import uvicorn

    from traen.app import web_login
    from traen.app.server import build_app

    email = os.environ["SMOKE_EMAIL"]
    port = int(os.environ["SMOKE_PORT"])

    async def _stub_userinfo(request):  # noqa: ARG001 - the seam's signature
        return {"userinfo": {"email": email, "email_verified": True}}

    web_login._google_userinfo = _stub_userinfo
    _log_writes(os.environ["SMOKE_WRITE_LOG"])
    uvicorn.run(build_app(), host="127.0.0.1", port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
