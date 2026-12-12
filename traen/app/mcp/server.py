"""``/mcp`` — the traen plugin's MCP server: every published tool for the athlete's own
Claude, and nothing else.

The surface is the registry (``traen.app.tools.iter_tools``: ``ALL_TOOLS``, the core 32;
the optional tools are never served) and only the registry: no prompts, no resources, no
instructions. Each tool is published with its name, its whole-docstring description and
the JSON Schema its signature renders (``traen.app.mcp.toolspec``), plus a title and the
behaviour hints Claude decides on (``traen.app.tools.tool_annotations``). A call is
executed by the handler ``build_specs(subject, caller=MCP_CALLER)`` builds: it validates
the arguments against the tool's own contract and runs it as the athlete the access token
names, so RLS scopes it and every write names ``mcp`` as its author (full authority, on the
owner's decision of 16 October 2026). The handler records the call (``traen.app.mcp.calls``)
with the token's client reference and the client's family from its User-Agent.

Transport: Streamable HTTP, stateless, answering in JSON — each request stands alone,
so a redeploy or a restart drops nothing a client holds. In front of it, the SDK's
bearer authentication over :class:`traen.app.mcp.oauth.TraenTokenVerifier`: no valid
token, a 401 that carries the protected-resource metadata's URL.
"""

from __future__ import annotations

from functools import lru_cache

import anyio
import mcp.types as types
import structlog
from mcp.server.auth.middleware.auth_context import AuthContextMiddleware, get_access_token
from mcp.server.auth.middleware.bearer_auth import BearerAuthBackend, RequireAuthMiddleware
from mcp.server.auth.provider import AccessToken
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from pydantic import AnyHttpUrl
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from traen.app import tools
from traen.app.mcp import oauth
from traen.app.mcp.calls import CallClient, ClientFingerprint, client_fingerprint, mcp_client
from traen.app.mcp.sdk_logging import withhold_sdk_text
from traen.app.mcp.toolspec import build_specs, description_for, schema_for
from traen.db.tenancy import NoSubjectError, record_seen

logger = structlog.get_logger(__name__)

#: The name the server introduces itself with, and Claude shows the connector under.
SERVER_NAME = "traen"

#: The calling surface every /mcp tool call names: the author its writes carry.
MCP_CALLER = "mcp"


def tool_title(name: str) -> str:
    """The human title a tool is listed under: its name, in words."""
    return name.replace("_", " ").capitalize()


@lru_cache(maxsize=1)
def published_tools() -> tuple[types.Tool, ...]:
    """Every registered tool as ``tools/list`` publishes it — built once per process,
    since the registry is fixed at import."""
    out: list[types.Tool] = []
    for name, fn in tools.iter_tools():
        title = tool_title(name)
        out.append(types.Tool(
            name=name, title=title, description=description_for(fn), inputSchema=schema_for(fn),
            annotations=types.ToolAnnotations(title=title, **tools.tool_annotations(fn)),
        ))
    return tuple(out)


def _caller_token() -> AccessToken:
    """The access token the bearer authentication validated: its subject is the athlete this
    request is for, its ``client_id`` the client reference traen signed into it (``c``)."""
    token = get_access_token()
    if token is None or not token.subject:
        raise NoSubjectError("no authenticated subject on this /mcp request")
    return token


#: The fingerprints this process has logged (:func:`_log_new_fingerprint`), and how many it keeps.
_SEEN_FINGERPRINTS: set[ClientFingerprint] = set()
_SEEN_MAX = 32


def _log_new_fingerprint(fingerprint: ClientFingerprint) -> None:
    """Log a client fingerprint once per process, at its first call (names only; WORKLOG D271)."""
    if fingerprint in _SEEN_FINGERPRINTS or len(_SEEN_FINGERPRINTS) >= _SEEN_MAX:
        return
    _SEEN_FINGERPRINTS.add(fingerprint)
    logger.info("mcp.client_seen", family=fingerprint.family, ua_products=list(fingerprint.ua_products),
                header_names=list(fingerprint.header_names), meta_keys=list(fingerprint.meta_keys))


def _call_client(server: Server, token: AccessToken) -> CallClient:
    """Who called, as the call record keeps it. A stateless call carries no ``initialize``
    (the session's ``client_params`` is None), so the family comes from the request's
    User-Agent, mapped through a closed list and never kept raw (``traen.app.mcp.calls``).
    The request's fingerprint, names only, is logged the first time this process sees it."""
    context = server.request_context
    request = context.request
    user_agent = request.headers.get("user-agent") if request is not None else None
    meta = context.meta
    meta_keys = [*(meta.model_extra or {})] if meta is not None else []
    if meta is not None and meta.progressToken is not None:
        meta_keys.append("progressToken")
    header_names = list(request.headers.keys()) if request is not None else []
    _log_new_fingerprint(client_fingerprint(user_agent, header_names, meta_keys))
    return mcp_client(token.client_id, user_agent)


def _error(text: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], isError=True)


def build_server() -> Server:
    """The MCP server: ``tools/list`` and ``tools/call``, and no other capability."""
    server: Server = Server(SERVER_NAME)

    @server.list_tools()
    async def _list_tools() -> list[types.Tool]:
        return list(published_tools())

    # The tool's own Pydantic contract validates the arguments inside its handler, so the
    # SDK's second (jsonschema) pass is off: one validator, one set of refusals.
    @server.call_tool(validate_input=False)
    async def _call_tool(name: str, arguments: dict) -> types.CallToolResult:
        token = _caller_token()
        subject = token.subject
        # A name traen does not have builds no spec, so it is answered and never recorded.
        specs = build_specs(subject, caller=MCP_CALLER, allow={name}, client=_call_client(server, token))
        if not specs:
            return _error(f"ERROR: traen has no tool named {name!r}")
        # The athlete's own Claude at work is the athlete engaging (telemetry only;
        # throttled and fail-open).
        await anyio.to_thread.run_sync(record_seen, subject)
        result = await specs[0].handler(arguments or {})
        return types.CallToolResult(content=[types.TextContent(type="text", text=result.output)],
                                    isError=result.is_error)

    return server


class _Transport:
    """The ASGI endpoint the session manager serves ``/mcp`` through."""

    def __init__(self, sessions: StreamableHTTPSessionManager) -> None:
        self.sessions = sessions

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.sessions.handle_request(scope, receive, send)


class McpSurface:
    """``/mcp`` and its sign-in, ready to add to the app (:meth:`install`) and to run
    for the app's lifetime (:meth:`run`, from the app's lifespan)."""

    def __init__(self) -> None:
        withhold_sdk_text()  # before the SDK can log what a client sent
        self.provider = oauth.TraenAuthProvider()
        self.sessions = StreamableHTTPSessionManager(app=build_server(), stateless=True, json_response=True)

    def endpoint(self) -> ASGIApp:
        """The transport behind bearer authentication: no valid token, a 401 that names
        the protected-resource metadata (Claude ignores that header on any other status)."""
        guarded = RequireAuthMiddleware(
            _Transport(self.sessions), required_scopes=[],
            resource_metadata_url=AnyHttpUrl(oauth.resource_metadata_url()),
        )
        return AuthenticationMiddleware(
            AuthContextMiddleware(guarded), backend=BearerAuthBackend(oauth.TraenTokenVerifier(self.provider)),
        )

    def install(self, app) -> None:
        """Add the sign-in's routes and ``/mcp`` to ``app`` — before the SPA's catch-all."""
        app.router.routes.extend(oauth.routes(self.provider))
        app.router.routes.append(Route(oauth.MCP_PATH, endpoint=self.endpoint(), methods=["GET", "POST", "DELETE"]))

    def run(self):
        """The session manager's task group, for the app's lifespan."""
        return self.sessions.run()
