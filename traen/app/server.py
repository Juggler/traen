"""The FastAPI host: the dashboard REST ``/api``, Google browser login, the SPA, and
``/mcp`` for the athlete's own Claude — single-origin over the one core and Postgres.

The athlete's own Claude reaches the tool registry (``traen.app.tools``) through the traen
plugin: ``/mcp`` (``traen.app.mcp``), behind the app's own OAuth sign-in, publishes every
tool and nothing else, and runs each call through ``traen.app.mcp.toolspec.build_specs`` as the
``mcp`` surface. The in-app coach chat (``traen.chat``, back on the owner's word of 2026-12-19, D298) runs
in this process: its routes are ``traen.app.coach_api`` and its runtime lives for the app's lifetime. The app
makes five server-side model calls: the swim parse, the shoe pick (``traen.shoes.pick_job``) and the second opinion
(``traen.opinion.runner``) as detached work, the coach chat's turns, and the check of its weekly review
(``traen.chat.check``).
"""

from __future__ import annotations

import structlog

from traen.config import DEV_SESSION_SECRET, MODEL_REF_SETTINGS, STREAMED_MODEL_SETTINGS, get_settings

#: Paths the SPA's client-side routing never owns: an unknown path under them is a
#: 404, not the dashboard shell — the MCP endpoint and its sign-in among them.
_NOT_SPA = ("api/", "assets/", "mcp", "oauth/", ".well-known/")

#: Vite content-hashes every file it writes under ``assets/``, so a URL there never
#: changes meaning. A year's caching, marked immutable, spares a phone re-fetching the
#: bundle and the photos on every visit (m003 ARCH-007).
ASSET_CACHE_CONTROL = "public, max-age=31536000, immutable"
#: Types the platform's table can miss (Python 3.12's has ``.avif`` but neither ``.webp``
#: nor ``.woff2``, so fonts went out as ``application/octet-stream``). Registered before
#: the SPA is mounted, so photos and fonts are served as what they are (m003 ARCH-007).
EXTRA_MEDIA_TYPES = {".avif": "image/avif", ".webp": "image/webp", ".woff2": "font/woff2"}
#: Every ``/api`` answer is one athlete's data behind their session cookie: no cache between
#: the app and the browser may keep it (issue 829), nor the browser itself. ``no-store``, not
#: ``no-cache``: nothing under ``/api`` answers a revalidation (no ETag, no 304), and the stored
#: pages (``traen.pages.cache``) are the app's own, kept in Postgres, not in HTTP caches.
API_CACHE_CONTROL = "private, no-store"
#: The shell (``index.html``) names the build's entry script, so a stale copy keeps a browser on
#: the last build after a deploy. Without a header a browser may keep it for hours on its own
#: guess (a tenth of its age, from ``Last-Modified``); ``no-cache`` asks every load to check its
#: ETag, a 304 when nothing changed. The app's own check on return (``web/src/lib/build.js``)
#: covers a page left open across a deploy.
SHELL_CACHE_CONTROL = "no-cache"


class ApiNoStoreMiddleware:
    """Mark every ``/api`` response :data:`API_CACHE_CONTROL` unless the route set its own.

    Pure ASGI, as :class:`traen.app.telemetry.RequestTelemetryMiddleware` is, so a streamed
    answer passes through untouched. The SPA, its assets and ``/mcp`` are left alone."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if not (path == "/api" or path.startswith("/api/")):
            await self.app(scope, receive, send)
            return

        async def send_marked(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                if not any(name.lower() == b"cache-control" for name, _ in headers):
                    headers.append((b"cache-control", API_CACHE_CONTROL.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_marked)


def _mount_spa(app) -> None:
    """Serve the built SPA (web/dist) single-origin, with SPA-route fallback.

    The request path names a file of the build only through ``contained_path``. A path
    reaches the catch-all percent-decoded and with its dot segments intact, so
    ``/..%2F..%2Fpyproject.toml``, ``/%2e%2e/x`` and ``/%2Fetc%2Fpasswd`` arrive as
    ``../../pyproject.toml``, ``../x`` and ``/etc/passwd``. Until 3 October 2026 each was
    served from wherever it pointed, before login. A path that is not a file inside dist
    (a traversal, an absolute path, a symlink out of the build) now gets the shell, as an
    unknown client route does. The answer then says nothing about what exists outside
    dist, and a URL with a doubled slash, which arrives as an absolute path, still opens
    the app.

    Files under ``/assets`` carry :data:`ASSET_CACHE_CONTROL`, the shell
    :data:`SHELL_CACHE_CONTROL`, and photos and fonts their own media types
    (:data:`EXTRA_MEDIA_TYPES`). None of it adds a route that serves files.

    No-op when the SPA isn't built (dev): the API + login surface still work.
    """
    import mimetypes

    from fastapi import HTTPException
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    from traen.app.paths import contained_path

    dist = get_settings().web_dist
    if not dist.is_dir():
        return
    for suffix, media_type in EXTRA_MEDIA_TYPES.items():
        mimetypes.add_type(media_type, suffix)

    class HashedAssets(StaticFiles):
        """The build's ``assets/``: content-hashed, so cacheable for good."""

        async def get_response(self, path, scope):
            response = await super().get_response(path, scope)
            if response.status_code in (200, 304):
                response.headers["Cache-Control"] = ASSET_CACHE_CONTROL
            return response

    if (dist / "assets").is_dir():
        app.mount("/assets", HashedAssets(directory=dist / "assets"), name="assets")

    index = dist / "index.html"

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        # Never shadow the API / auth / MCP surface (those routes match first; this
        # guard covers unknown sub-paths under them).
        if full_path.startswith(_NOT_SPA):
            raise HTTPException(status_code=404)
        shell = FileResponse(index, headers={"Cache-Control": SHELL_CACHE_CONTROL})
        if full_path == "index.html":
            return shell
        candidate = contained_path(dist, full_path) if full_path else None
        if candidate is not None and candidate.is_file():
            return FileResponse(candidate)
        return shell  # SPA client-side routing


def model_ref_fields() -> tuple[str, ...]:
    """Every ``TraenSettings`` field naming a model ref for a server-side surface, read from
    ``traen.config.MODEL_REF_SETTINGS`` and ``STREAMED_MODEL_SETTINGS``, the lists the settings resolve too.

    ``tests/traen/app/test_model_runtime_preflight.py`` fails when a ``*_model`` setting is
    not one of these fields, so a surface added later cannot go missing from the preflight.
    """
    return (*(model_field for model_field, *_resolved_under in MODEL_REF_SETTINGS), *STREAMED_MODEL_SETTINGS)


def configured_providers(settings) -> set[str]:
    """Which providers this deployment's server-side surfaces actually need.

    Derived from the configured model refs rather than from a separate switch — the
    ref is the single source of truth for who serves a surface, so the preflight reads
    the same thing the runtime does.
    """
    from traen.llm.models import resolve

    return {str(resolve(getattr(settings, field)).provider) for field in model_ref_fields()}


def _assert_model_runtime() -> None:
    """Fail fast when a configured server-side model surface cannot work.

    Provider-aware: only what the CONFIGURED models actually need is required, so an
    Anthropic-only deployment is not asked for an OpenAI key, and a mixed one is asked for
    both. Checking at boot turns a missing secret into a visible deploy failure instead
    of an error on the first swim report an athlete logs.
    """
    import os

    from traen.config import get_settings

    providers = configured_providers(get_settings())

    if "anthropic" in providers:
        auth_vars = (
            "ANTHROPIC_API_KEY",
            "CLAUDE_CODE_OAUTH_TOKEN",
            "CLAUDE_CODE_USE_BEDROCK",
            "CLAUDE_CODE_USE_VERTEX",
        )
        if not any(os.environ.get(v) for v in auth_vars):
            raise RuntimeError(
                "an Anthropic model is configured but there is no Claude API auth in the "
                "environment. Set ANTHROPIC_API_KEY (or a CLAUDE_CODE_OAUTH_TOKEN / Bedrock / "
                "Vertex equivalent) — or point the swim parse at another provider."
            )

    if "openai" in providers and not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError("an OpenAI model is configured but OPENAI_API_KEY is not set.")

    # Unpriced, every coach turn's ledger row would carry no cost, and the monthly cap and the Coach cost card
    # would read nothing spent (D300, D304).
    from traen.llm.pricing import CARDS

    coach_model = get_settings().coach_model
    if coach_model not in CARDS:
        raise RuntimeError(f"the coach chat's model {coach_model} has no rate card, so its cap could not count it.")


def _assert_rls_enforcing_role() -> None:
    """Refuse to serve as a role that bypasses RLS (superuser/BYPASSRLS).

    The connection is bounded and retried within a deadline
    (``traen.app.db_probe.connect_within``): the database may be seconds from accepting
    connections when the container boots, and a new instance on a Private Network may not
    reach it for a while. An un-timed one-shot connect here would either hang the boot or
    crash-loop the container on a transient blip.
    A *persistent* failure still refuses to serve — this is a security gate,
    and the app is useless without its database anyway. The refusal names the error's
    type and SQLSTATE only, and chains nothing, so no traceback carries a driver message.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.exc import DBAPIError

    from traen.app import db_probe
    from traen.config import get_settings as _get_settings
    from traen.db.coach import refuse_rls_bypass
    from traen.db.errors import error_fields

    s = _get_settings()
    url = s.app_database_url or s.database_url
    engine = create_engine(url, connect_args={"connect_timeout": db_probe.CONNECT_TIMEOUT_S})
    try:
        try:
            conn, _attempts = db_probe.connect_within(engine, db_probe.BOOT_CONNECT_DEADLINE_S)
            with conn:
                refuse_rls_bypass(conn, "tenant isolation is NOT enforced")
        except db_probe.DatabaseUnreachable as exc:
            raise RuntimeError(f"could not verify the runtime DB role (database unreachable): {exc}") from None
        except DBAPIError as exc:
            error, sqlstate = error_fields(exc)
            raise RuntimeError(
                f"could not verify the runtime DB role (error {error}, sqlstate {sqlstate})"
            ) from None
    finally:
        engine.dispose()


def build_app():
    """The single-origin app: dashboard REST at ``/api``, Google browser login, ``/mcp``
    with its sign-in, ``/health`` and the SPA — all over the one core + Postgres."""
    from fastapi import FastAPI
    from fastapi.exceptions import RequestValidationError
    from starlette.middleware.gzip import GZipMiddleware
    from starlette.middleware.sessions import SessionMiddleware

    from traen.app.coach_api import router as coach_router
    from traen.app.feedback_api import router as feedback_router
    from traen.app.garmin_api import router as garmin_router
    from traen.app.goals_api import router as goals_router
    from traen.app.health import router as health_router
    from traen.app.interactions_api import router as interactions_router
    from traen.app.notifications_api import router as notifications_router
    from traen.app.profile_api import router as profile_router
    from traen.app.refusals import RefusalAnswer, invalid_request_response, refusal_answer_response
    from traen.app.rest import router as rest_router
    from traen.app.schedule_api import router as schedule_router
    from traen.app.shoes_api import router as shoes_router
    from traen.app.strength_api import router as strength_router
    from traen.app.telemetry import RequestTelemetryMiddleware
    from traen.app.web_login import router as login_router

    settings = get_settings()
    # The browser auth boundary rides on this signed session cookie, and the /mcp OAuth
    # and brief tokens on keys derived from the same secret, so in oauth (production)
    # mode, or whenever the app is served over HTTPS (a public deploy, even one that lost
    # its AUTH_MODE), refuse a blank secret or the public dev default — otherwise a forged
    # session for any provisioned email would bypass Google login. Neither message prints
    # the secret. And mark the cookie Secure whenever the app is served over HTTPS.
    https_only = settings.app_base_url.lower().startswith("https://")
    if settings.auth_mode == "oauth" or https_only:
        secret = settings.session_secret.strip()
        if not secret:
            raise RuntimeError("SESSION_SECRET is empty — set a real secret before running in oauth mode or over https")
        if secret == DEV_SESSION_SECRET:
            raise RuntimeError(
                "SESSION_SECRET is the insecure dev default — set a real secret before running in oauth mode "
                "or over https"
            )
    # Every configured model surface (the swim parse's two refs, the shoe pick's) — verify its runtime up
    # front.
    if settings.auth_mode == "oauth":
        _assert_model_runtime()
    # Tenant isolation rides entirely on row-level security (see db/context.py). A
    # superuser/BYPASSRLS role silently defeats every policy, so in oauth (production)
    # mode refuse to serve if the runtime role can bypass RLS — set APP_DATABASE_URL
    # to a NOBYPASSRLS role (database_url stays the owner role for migrations only).
    if settings.auth_mode == "oauth":
        _assert_rls_enforcing_role()

    # The detached-work lifecycle. Swim parse jobs: at boot, adopt every job the
    # previous process handed back (or died holding) and start the sweeper that
    # keeps doing so; at shutdown, hand in-flight parses back as `queued` rows for
    # the next boot to pick up. The shoe pick's sweep: started at boot (it sweeps at once,
    # then every few minutes), stopped at shutdown, handing a job it held back as queued.
    # The second opinions' runner: likewise, and told of each new one as a tool asks for it.
    import asyncio
    from contextlib import asynccontextmanager

    from traen.app.db_probe import start_db_probe
    from traen.app.mcp.server import McpSurface
    from traen.app.page_rebuilder import start_page_rebuilder
    from traen.chat.runtime import ChatRuntime
    from traen.interactions import swim_jobs as _swim_jobs
    from traen.opinion.runner import OpinionRunner
    from traen.shoes.pick_job import SHOE_PICKS

    # /mcp's stateless sessions run in a task group for the app's lifetime.
    mcp_surface = McpSurface()

    @asynccontextmanager
    async def _lifespan(app_):
        start_db_probe()  # off the request path; a no-op unless DB_PROBE_URL is set
        try:
            await _swim_jobs.JOBS.adopt_orphans()
        except Exception as exc:  # noqa: BLE001 — the sweeper retries in a minute; never boot-blocking
            # Its type alone: a database error's text can quote a connection string.
            structlog.get_logger(__name__).warning(
                "swim job adoption failed at boot; the sweeper retries", error_type=type(exc).__name__,
            )
        _swim_jobs.JOBS.start_sweeper()
        SHOE_PICKS.start_sweeper()
        # Pages rebuilt when their data arrives, off the request threads; None while the page
        # cache is off (traen.app.page_rebuilder).
        rebuilder = start_page_rebuilder()
        chat = ChatRuntime()
        app_.state.chat = chat
        await chat.start()
        opinions = OpinionRunner()
        opinions.start()
        try:
            async with mcp_surface.run():
                yield
        finally:
            opinions.stop_waiting()  # first: a turn that waits for one holds the chat's close
            await chat.close()
            if rebuilder is not None:
                rebuilder.stop()
            # The queues interrupted at once, then all waited for: each may wait out its timeout
            # for a call in flight, and one after the other the second began only when the first ended.
            await asyncio.gather(SHOE_PICKS.shutdown(), _swim_jobs.JOBS.shutdown(), opinions.shutdown())

    app = FastAPI(title="traen", lifespan=_lifespan)
    app.add_exception_handler(RequestValidationError, invalid_request_response)
    app.add_exception_handler(RefusalAnswer, refusal_answer_response)
    app.add_middleware(SessionMiddleware, secret_key=settings.session_secret, https_only=https_only)
    # Nothing in front of the app compresses: the host's proxy served the 2.6 MB snapshot
    # and the JS bundle identity-encoded (2026-10-13). Level 6, not Starlette's 9: the
    # snapshot gzips 12x either way, and the one vCPU pays for every level above. A live
    # stream is left alone — Starlette never compresses `text/event-stream`, which
    # tests/traen/app/test_compression.py pins.
    app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=6)
    app.add_middleware(ApiNoStoreMiddleware)
    # Added LAST so it sits OUTERMOST: Starlette builds the stack with
    # user_middleware[0] outermost and add_middleware inserts at 0, so the final
    # add wraps every other layer. That is what we want — the timing must include
    # session decoding and the auth work, which is where a slow request can hide,
    # and an exception escaping any inner layer must still be logged.
    app.add_middleware(
        RequestTelemetryMiddleware,
        slow_request_ms=settings.slow_request_ms,
        quiet_paths=tuple(settings.telemetry_quiet_paths),
    )
    app.include_router(rest_router)
    app.include_router(interactions_router)
    app.include_router(notifications_router)
    app.include_router(feedback_router)
    app.include_router(shoes_router)
    app.include_router(goals_router)
    app.include_router(schedule_router)
    app.include_router(profile_router)
    app.include_router(strength_router)
    app.include_router(coach_router)
    app.include_router(garmin_router)
    app.include_router(login_router)
    app.include_router(health_router)  # /health, for the uptime check and the deploy (traen.app.health)
    mcp_surface.install(app)  # /mcp and its sign-in (traen.app.mcp)
    _mount_spa(app)  # last: the SPA catch-all must not shadow the routes above
    return app
