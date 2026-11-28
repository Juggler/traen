"""`traen serve` — run the FastAPI app (step 3).

Launches the ASGI host: the dashboard SPA, its REST ``/api`` and the Google login.
"""

from __future__ import annotations

from typing import Annotated

import typer

#: The filter every uvicorn handler carries, by dotted path (``dictConfig`` builds it).
_WITHHOLD_FILTER = {"()": "traen.cli.WithholdDatabaseText"}


def uvicorn_log_config() -> dict:
    """uvicorn's own logging config with ``traen.cli.WithholdDatabaseText`` on each of its handlers.

    uvicorn's loggers keep their own handlers and do not propagate, so the root's filtered handler
    (``traen.cli.configure_logging``) never sees their records: "Exception in ASGI application",
    logged again after the request middleware, would print a database error's text. The config
    is uvicorn's (formatters, handlers, levels) and only gains the filter; a ``--reload`` worker
    is configured from it too.
    """
    import copy

    from uvicorn.config import LOGGING_CONFIG

    config = copy.deepcopy(LOGGING_CONFIG)
    config.setdefault("filters", {})["withhold_database_text"] = _WITHHOLD_FILTER
    for handler in config["handlers"].values():
        handler["filters"] = [*handler.get("filters", []), "withhold_database_text"]
    return config


def serve(
    host: Annotated[str, typer.Option("--host", help="Bind address.")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="Bind port.")] = 8000,
    reload: Annotated[bool, typer.Option("--reload", help="Auto-reload on code changes (dev).")] = False,
) -> None:
    """Serve the traen app (the dashboard, its REST API and the Google login)."""
    import os

    import uvicorn

    # Fail-closed tenancy for the multi-tenant server: a request path that
    # forgot use_athlete() must error, never fall back to the CLI's default
    # tenant. Env (not the in-process flag) so --reload workers inherit it.
    os.environ["TRAEN_REQUIRE_EXPLICIT_ATHLETE"] = "1"
    # access_log=False: RequestTelemetryMiddleware is the single source of request
    # lines, and it already drops the SUCCESSFUL liveness probes that fire
    # every 30 s (2 880 a day). uvicorn logged all of them a second time, so the
    # retained log buffer was roughly three times shorter than it needed to be —
    # of the 100 lines retained in the 2026-09-01 diagnostic window, 68 were
    # uvicorn's. Silencing the duplicate does NOT silence failure: a 4xx, a 5xx, a
    # slow request and a failing probe are all still logged by the middleware, at
    # their own levels. See b5ff3d60:wiki/overall-project/app-performance.md, root cause D1.
    uvicorn.run(
        "traen.app.server:build_app",
        factory=True,
        host=host,
        port=port,
        reload=reload,
        access_log=False,
        log_config=uvicorn_log_config(),
    )
