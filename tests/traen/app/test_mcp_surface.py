"""/mcp — the traen plugin's server: every published tool (the core 32) for the
athlete's own Claude, behind the app's own OAuth sign-in (the owner's decision of 16 October 2026).

What Claude needs from it, and what the closed circle needs from it:

- without a valid token, 401 carrying ``WWW-Authenticate: Bearer resource_metadata=…``;
  the protected-resource document names exactly ``<APP_BASE_URL>/mcp`` and the app as
  its one authorization server, whose document offers registration, PKCE S256 and
  refresh;
- registration admits Claude's callback and loopback addresses, nothing else;
- the sign-in runs through the consent page (Google first when the browser has no traen
  session) to a code, a token pair and rotated refreshes, for provisioned accounts only;
- ``tools/list`` is the tool registry exactly — names, descriptions, schemas — with a
  title and the behaviour hints on every tool, and no prompt or resource capability;
- a call runs as the signed-in athlete under the ``mcp`` surface, which writes as ``mcp``.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import html
import json
import re
import socket
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import time_machine
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from scripts.harness import served_text
from tests.traen.app.oauth_sign_in import (
    ACCEPT,
    BASE,
    CLAUDE,
    SUBJECT,
    auth_code,
    consent_page,
    pkce_pair,
    register_claude,
    sign_in_env,
    signed_in_app,
    signed_in_tokens,
    token_response,
)
from traen.app import tools, web_login
from traen.app.mcp import oauth
from traen.app.mcp.server import published_tools
from traen.app.mcp.toolspec import description_for, schema_for
from traen.app.server import build_app
from traen.app.surface import use_tool_caller, write_author, write_channel
from traen.db.context import use_athlete
from traen.db.identity import User
from traen.db.models import RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject


@pytest.fixture
def client(monkeypatch):
    with signed_in_app(monkeypatch) as c:
        yield c


def _rpc(client, token: str | None, method: str, params: dict | None = None, rid: int = 1) -> httpx.Response:
    headers = dict(ACCEPT)
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if method != "initialize":
        headers["MCP-Protocol-Version"] = "2025-11-25"
    body = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, headers=headers)


def _initialize(client, token: str) -> dict:
    response = _rpc(client, token, "initialize", {
        "protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"},
    })
    assert response.status_code == 200, response.text
    return response.json()["result"]


# ── discovery ────────────────────────────────────────────────────────────────


def test_mcp_without_a_valid_token_is_401_naming_the_resource_metadata(client):
    for token in (None, "not-a-token"):
        response = _rpc(client, token, "initialize")
        assert response.status_code == 401
        challenge = response.headers["www-authenticate"]
        assert challenge.startswith("Bearer ")
        assert f'resource_metadata="{BASE}/.well-known/oauth-protected-resource/mcp"' in challenge


def test_the_discovery_documents_name_this_resource_and_this_server(client):
    resource = client.get("/.well-known/oauth-protected-resource/mcp").json()
    assert resource["resource"] == f"{BASE}/mcp"  # Claude compares it character for character
    assert resource["authorization_servers"] == [BASE]
    assert client.get("/.well-known/oauth-protected-resource").json() == resource
    server = client.get("/.well-known/oauth-authorization-server").json()
    assert server["issuer"] == BASE
    assert server["authorization_endpoint"] == f"{BASE}/oauth/authorize"
    assert server["token_endpoint"] == f"{BASE}/oauth/token"
    assert server["registration_endpoint"] == f"{BASE}/oauth/register"
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert set(server["grant_types_supported"]) == {"authorization_code", "refresh_token"}
    # Registration, not client-ID metadata documents; and no revocation promised that a
    # stateless server could not keep.
    assert "client_id_metadata_document_supported" not in server and "revocation_endpoint" not in server


def test_registration_admits_claudes_callback_and_loopback_and_nothing_else(client):
    claude = register_claude(client)
    assert claude["client_secret"] and claude["token_endpoint_auth_method"] == "client_secret_post"
    assert oauth.client_from_id(claude["client_id"]).redirect_uris[0].unicode_string() == CLAUDE
    public = register_claude(client, "http://localhost:33418/callback", method="none")
    assert "client_secret" not in public
    for redirect in ("https://evil.example/callback", "http://evil.example/callback",
                     "https://claude.ai.evil.example/api/mcp/auth_callback"):
        response = client.post("/oauth/register", json={"redirect_uris": [redirect], "client_name": "x"})
        assert response.status_code == 400 and response.json()["error"] == "invalid_redirect_uri", redirect
    # A client id is this server's own signature, not a guess.
    assert oauth.client_from_id(claude["client_id"] + "x") is None
    assert oauth.client_from_id("a-uuid-from-somewhere-else") is None


# ── the sign-in ──────────────────────────────────────────────────────────────


def test_the_sign_in_runs_through_consent_to_a_scoped_session_of_every_tool(client):
    _, token = signed_in_tokens(client)
    assert token["token_type"] == "Bearer" and token["expires_in"] == oauth.ACCESS_TTL_S and token["refresh_token"]

    init = _initialize(client, token["access_token"])
    assert init["serverInfo"]["name"] == "traen"
    assert set(init["capabilities"]) <= {"tools", "experimental"} and "tools" in init["capabilities"]

    listed = _rpc(client, token["access_token"], "tools/list").json()["result"]["tools"]
    assert [t["name"] for t in listed] == [name for name, _ in tools.iter_tools()]

    called = _rpc(client, token["access_token"], "tools/call", {"name": "log_activity", "arguments": {
        "sport": "run", "title": "From the athlete's own Claude", "date": dt.date.today().isoformat(),
        "duration_minutes": 30,
    }}).json()["result"]
    assert called["isError"] is False, called
    # Written as the signed-in athlete, and authored by the surface that wrote it.
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        row = s.execute(select(RawActivity).where(RawActivity.provider == "manual")).scalar_one()
        assert row.raw_data["title"] == "From the athlete's own Claude" and row.raw_data["source"] == "mcp"
    # The engagement stamp: the athlete's own Claude at work is the athlete here.
    with open_session() as s:
        assert s.execute(select(User.last_seen_at).where(User.subject == SUBJECT)).scalar_one() is not None


def test_a_tool_error_is_a_tool_result_and_an_unknown_tool_is_named(client):
    _, token = signed_in_tokens(client)
    bad = _rpc(client, token["access_token"], "tools/call", {"name": "recent_activities", "arguments": {"limit": 0}})
    result = bad.json()["result"]
    assert result["isError"] is True and "invalid arguments for recent_activities" in result["content"][0]["text"]
    unknown = _rpc(client, token["access_token"], "tools/call", {"name": "drop_tables", "arguments": {}})
    assert unknown.json()["result"]["isError"] is True
    assert "no tool named 'drop_tables'" in unknown.json()["result"]["content"][0]["text"]


def test_a_report_over_the_wire_keeps_the_patchs_three_states(client):
    """The toolkit evaluation's #4 through /mcp itself: ``record_session_report``'s report is a JSON
    object in the call's arguments (no longer JSON inside a string), and its three states reach
    the record as before: a field left out stays, an explicit null clears, an empty object writes
    nothing. JSON inside a string is refused before anything is written."""
    from traen.db.models import ActivityResult
    from traen.db.session_report_models import SessionReport
    from traen.enums import SportType

    _, token = signed_in_tokens(client)
    athlete = provision_user(SUBJECT)
    key = "21900009001"
    with use_athlete(athlete), open_session() as s:
        raw = RawActivity(provider="garmin", provider_activity_id=key, generated_by="sync", processed=True,
                          raw_data={"activityId": int(key), "activityName": "Morning Run",
                                    "startTimeGMT": "2026-10-13 05:00:00"})
        s.add(raw)
        s.flush()
        s.add(ActivityResult(raw_activity_id=raw.id, sport_type=SportType.RUN, title="Morning Run",
                             started_at=dt.datetime(2026, 10, 13, 5, 0), duration_minutes=45, load_score=40.0,
                             generated_by="sync", data_tier="full"))

    def call(report) -> dict:
        return _rpc(client, token["access_token"], "tools/call", {
            "name": "record_session_report", "arguments": {"activity_key": key, "report": report},
        }).json()["result"]

    def reported(report: dict) -> dict:
        result = call(report)
        assert result["isError"] is False, result
        return json.loads(result["content"][0]["text"])

    first = reported({"session_rpe": 7, "notes": "hot", "carbs_g": 60})
    assert (first["session_rpe"], first["notes"]) == (7, "hot")
    second = reported({"feel": 4})
    assert (second["session_rpe"], second["feel"], second["notes"]) == (7, 4, "hot")
    third = reported({"notes": None})
    assert "notes" not in third and (third["session_rpe"], third["feel"]) == (7, 4)
    assert reported({}) == {"recorded": False, "note": "nothing was supplied, so nothing was written"}
    refused = call('{"session_rpe": 2}')
    assert refused["isError"] is True and "invalid arguments for record_session_report" in refused["content"][0]["text"]
    with use_athlete(athlete), open_session() as s:
        record = s.query(SessionReport).one()
        assert (record.session_rpe, record.feel, record.notes, record.carbs_g, record.source) == (7, 4, None, 60, "mcp")


def test_a_refresh_rotates_the_pair_and_a_dead_refresh_token_is_invalid_grant(client):
    registered, first = signed_in_tokens(client)
    refreshed = client.post("/oauth/token", data={
        "grant_type": "refresh_token", "refresh_token": first["refresh_token"],
        "client_id": registered["client_id"], "client_secret": registered["client_secret"],
    })
    assert refreshed.status_code == 200, refreshed.text
    second = refreshed.json()
    assert second["refresh_token"] != first["refresh_token"] and second["access_token"] != first["access_token"]
    _initialize(client, second["access_token"])
    for dead in ("garbage", second["access_token"]):  # an access token is not a refresh token
        response = client.post("/oauth/token", data={
            "grant_type": "refresh_token", "refresh_token": dead,
            "client_id": registered["client_id"], "client_secret": registered["client_secret"],
        })
        assert response.status_code == 400 and response.json()["error"] == "invalid_grant"
    # A refresh token works only for the client it was issued to.
    other = register_claude(client)
    response = client.post("/oauth/token", data={
        "grant_type": "refresh_token", "refresh_token": second["refresh_token"],
        "client_id": other["client_id"], "client_secret": other["client_secret"],
    })
    assert response.status_code == 400 and response.json()["error"] == "invalid_grant"


def test_a_code_is_spent_once_and_holds_to_its_client_and_its_verifier(client):
    registered = register_claude(client)
    verifier, challenge = pkce_pair()
    code = auth_code(client, registered, challenge=challenge)
    assert token_response(client, registered, code, "the-wrong-verifier-" + "x" * 40).json()["error"] == "invalid_grant"
    other = register_claude(client)
    assert token_response(client, other, code, verifier).json()["error"] == "invalid_grant"
    assert token_response(client, registered, code, verifier).status_code == 200
    assert token_response(client, registered, code, verifier).json()["error"] == "invalid_grant"  # spent


def test_a_code_that_no_longer_opens_at_the_exchange_issues_nothing(client):
    """A code loaded while valid but expired (or unreadable) by the exchange is refused there
    and spends nothing, so the code itself still works once and only once."""
    registered = register_claude(client)
    verifier, challenge = pkce_pair()
    code = auth_code(client, registered, challenge=challenge)
    provider = oauth.TraenAuthProvider()
    registration = oauth.client_from_id(registered["client_id"])
    loaded = asyncio.run(provider.load_authorization_code(registration, code))
    assert loaded is not None
    later = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=oauth.CODE_TTL_S + 60)
    for authorization_code, when in ((loaded, later), (loaded.model_copy(update={"code": "not-a-code"}), None)):
        with time_machine.travel(when, tick=False) if when else contextlib.nullcontext():
            with pytest.raises(oauth.TokenError) as refused:
                asyncio.run(provider.exchange_authorization_code(registration, authorization_code))
        assert refused.value.error == "invalid_grant"
    assert token_response(client, registered, code, verifier).status_code == 200
    assert token_response(client, registered, code, verifier).json()["error"] == "invalid_grant"  # spent


def test_a_token_is_refused_when_it_is_for_another_resource_or_the_account_is_gone(client, monkeypatch):
    _, token = signed_in_tokens(client)
    _initialize(client, token["access_token"])
    # A token minted for another deployment's /mcp names another resource.
    monkeypatch.setenv("APP_BASE_URL", "https://elsewhere.example.com")
    assert _rpc(client, token["access_token"], "initialize").status_code == 401
    monkeypatch.setenv("APP_BASE_URL", BASE)
    # A different signing secret: every connection ends.
    monkeypatch.setenv("SESSION_SECRET", "a-rotated-session-secret")
    assert _rpc(client, token["access_token"], "initialize").status_code == 401
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret-for-the-plugin")
    _initialize(client, token["access_token"])
    # Deprovisioned: cut off at once, though the token has not expired.
    with open_session() as s:
        s.execute(update(User).where(User.subject == SUBJECT).values(subject="gone@example.com"))
    assert _rpc(client, token["access_token"], "initialize").status_code == 401


def test_an_expired_access_token_is_refused(client):
    _, token = signed_in_tokens(client)
    later = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=oauth.ACCESS_TTL_S + 120)
    with time_machine.travel(later, tick=False):
        assert _rpc(client, token["access_token"], "initialize").status_code == 401


# ── the consent page ─────────────────────────────────────────────────────────


def test_without_a_session_the_consent_page_signs_in_with_google_and_comes_back(monkeypatch):
    sign_in_env(monkeypatch, mode="oauth")
    provision_user(SUBJECT)

    async def _google(request):
        return {"userinfo": {"email": SUBJECT, "email_verified": True}}

    monkeypatch.setattr(web_login, "_google_userinfo", _google)
    with TestClient(build_app(), base_url=BASE) as c:
        registered = register_claude(c)
        _, challenge = pkce_pair()
        authorize = c.get("/oauth/authorize", params={
            "response_type": "code", "client_id": registered["client_id"], "redirect_uri": CLAUDE,
            "code_challenge": challenge, "code_challenge_method": "S256", "state": "st-1",
        }, follow_redirects=False)
        consent_url = authorize.headers["location"]
        first = c.get(consent_url, follow_redirects=False)
        assert first.status_code == 303 and first.headers["location"] == "/login"
        back = c.get("/auth/callback", follow_redirects=False)
        assert back.status_code == 303 and back.headers["location"] == consent_url.removeprefix(BASE)
        page = c.get(consent_url, follow_redirects=False)
        assert page.status_code == 200 and SUBJECT in page.text and "Allow" in page.text
        # It asks for what the published tools do, and promises no store the pivot left behind.
        for asked in ("training", "plan", "check-ins", "Garmin"):
            assert asked in page.text, asked
        for gone in ("wiki", "health records", "decisions", "messages"):
            assert gone not in page.text, gone
        # Nothing but the consent page is ever a stored destination.
        assert oauth.safe_login_next("https://evil.example/") is None
        assert oauth.safe_login_next("/api/snapshot") is None


def test_the_consent_page_refuses_an_unprovisioned_account(monkeypatch):
    sign_in_env(monkeypatch)  # dev mode signs the browser in as SUBJECT, who is not provisioned here
    with TestClient(build_app(), base_url=BASE) as c:
        registered = register_claude(c)
        _, challenge = pkce_pair()
        authorize = c.get("/oauth/authorize", params={
            "response_type": "code", "client_id": registered["client_id"], "redirect_uri": CLAUDE,
            "code_challenge": challenge, "code_challenge_method": "S256", "state": "st-1",
        }, follow_redirects=False)
        page = c.get(authorize.headers["location"], follow_redirects=False)
        assert page.status_code == 403 and "no traen account" in page.text


def test_a_denial_goes_back_to_claude_as_access_denied(client):
    registered = register_claude(client)
    _, challenge = pkce_pair()
    _, request, csrf = consent_page(client, registered, challenge=challenge)
    answer = client.post(oauth.CONSENT_PATH, data={"request": request, "csrf": csrf, "decision": "deny"},
                         follow_redirects=False)
    query = parse_qs(urlparse(answer.headers["location"]).query)
    assert query["error"] == ["access_denied"] and query["state"] == ["st-1"] and "code" not in query


def test_the_answer_needs_the_pages_own_csrf_token_and_a_live_request(client):
    registered = register_claude(client)
    _, challenge = pkce_pair()
    _, request, csrf = consent_page(client, registered, challenge=challenge)
    forged = client.post(oauth.CONSENT_PATH, data={"request": request, "csrf": "forged", "decision": "allow"},
                         follow_redirects=False)
    assert forged.status_code == 400 and "location" not in forged.headers
    expired = client.post(oauth.CONSENT_PATH, data={"request": request + "x", "csrf": csrf, "decision": "allow"},
                          follow_redirects=False)
    assert expired.status_code == 400 and "location" not in expired.headers
    assert client.get(f"{oauth.CONSENT_PATH}?request=nonsense").status_code == 400


def test_the_consent_page_is_never_framed_or_cached_and_escapes_what_it_shows(client):
    response = client.post("/oauth/register", json={
        "redirect_uris": [CLAUDE], "client_name": "<script>alert(1)</script>",
        "token_endpoint_auth_method": "client_secret_post",
    })
    _, challenge = pkce_pair()
    page, _, _ = consent_page(client, response.json(), challenge=challenge)
    assert "<script>" not in page and "&lt;script&gt;" in page
    headers = client.get(f"{oauth.CONSENT_PATH}?request=nonsense").headers
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-frame-options"] == "DENY" and headers["cache-control"] == "no-store"


# ── what is published ────────────────────────────────────────────────────────


def test_tools_list_is_the_registry_with_its_own_contract_a_title_and_both_hints():
    published = {t.name: t for t in published_tools()}
    assert list(published) == [name for name, _ in tools.iter_tools()]
    for name, fn in tools.iter_tools():
        tool = published[name]
        assert tool.description == description_for(fn) and tool.inputSchema == schema_for(fn), name
        assert tool.title and tool.annotations.title == tool.title, name
        hints = tool.annotations
        assert hints.readOnlyHint is (fn in tools._READ_ONLY), name
        # Only the Garmin pull reaches outside traen.
        assert hints.destructiveHint is not None and hints.openWorldHint is (name == "sync_now"), name
        assert len(name) <= 64, name  # Claude's limit on a tool name
    # A revert or a replacement asks first; a pure addition need not, and a read never does.
    for name in ("plan_revert", "record_session_report"):
        assert published[name].annotations.destructiveHint is True, name
    for name in ("log_activity", "declare_threshold", "week_review"):
        assert published[name].annotations.destructiveHint is False, name
    assert published["week_review"].annotations.readOnlyHint is True
    # An optional tool is not published, and is annotated ready for the day it is.
    assert "delete_logged_activity" not in published
    assert tools.tool_annotations(tools.delete_logged_activity)["destructiveHint"] is True


def test_the_server_offers_tools_and_no_prompts_or_resources(client):
    _, token = signed_in_tokens(client)
    for method in ("prompts/list", "resources/list"):
        response = _rpc(client, token["access_token"], method).json()
        assert "error" in response and "result" not in response, method


# ── the surface ──────────────────────────────────────────────────────────────


def test_a_call_through_mcp_writes_as_mcp():
    provision_user(SUBJECT)
    with use_subject(SUBJECT), use_tool_caller("mcp"):
        assert write_author() == "mcp" and write_channel() == "mcp"


# ── against a real server, driven by the MCP SDK's own OAuth client ──────────


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextlib.asynccontextmanager
async def _serving(app, port: int):
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    for _ in range(400):
        if server.started:
            break
        await asyncio.sleep(0.025)
    try:
        yield
    finally:
        server.should_exit = True
        await task


def test_the_sdks_own_client_discovers_registers_signs_in_and_calls_a_tool(monkeypatch):
    """What a client does from nothing but the URL in ``.mcp.json``: the 401, both
    documents, registration, the browser's consent, the token exchange, the session."""
    from mcp.client.auth import OAuthClientProvider
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared.auth import OAuthClientMetadata
    from pydantic import AnyUrl

    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    sign_in_env(monkeypatch, base=base)
    provision_user(SUBJECT)
    app = build_app()
    redirect = "http://localhost:33418/callback"

    class Memory:
        def __init__(self):
            self.tokens = self.client = None

        async def get_tokens(self):
            return self.tokens

        async def set_tokens(self, tokens):
            self.tokens = tokens

        async def get_client_info(self):
            return self.client

        async def set_client_info(self, info):
            self.client = info

    async def main():
        async with _serving(app, port), httpx.AsyncClient(base_url=base, follow_redirects=False) as browser:
            answered: dict[str, str] = {}

            async def redirect_handler(url: str) -> None:
                authorize = await browser.get(url)
                page = await browser.get(authorize.headers["location"])
                request = html.unescape(re.search(r'name="request" value="([^"]+)"', page.text).group(1))
                csrf = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)
                answer = await browser.post(oauth.CONSENT_PATH,
                                            data={"request": request, "csrf": csrf, "decision": "allow"})
                query = parse_qs(urlparse(answer.headers["location"]).query)
                answered.update(code=query["code"][0], state=query["state"][0])

            async def callback_handler() -> tuple[str, str | None]:
                return answered["code"], answered["state"]

            auth = OAuthClientProvider(
                server_url=f"{base}/mcp",
                client_metadata=OAuthClientMetadata(
                    client_name="Claude Code", redirect_uris=[AnyUrl(redirect)], token_endpoint_auth_method="none",
                    grant_types=["authorization_code", "refresh_token"], response_types=["code"],
                ),
                storage=Memory(), redirect_handler=redirect_handler, callback_handler=callback_handler,
            )
            async with httpx.AsyncClient(auth=auth, timeout=30) as http, \
                    streamable_http_client(f"{base}/mcp", http_client=http) as (read, write, _), \
                    ClientSession(read, write) as session:
                init = await session.initialize()
                listed = await session.list_tools()
                result = await session.call_tool("read_authoring_contract", {})
                return init, listed, result

    init, listed, result = asyncio.run(main())
    assert init.serverInfo.name == "traen" and init.capabilities.prompts is None and init.capabilities.resources is None
    assert [t.name for t in listed.tools] == [name for name, _ in tools.iter_tools()]
    assert result.isError is False and "STRUCTURE_IN_PROSE" in result.content[0].text


# ── the guard that keeps it the registry and nothing else ────────────────────


def _repo_root():
    from pathlib import Path

    return Path(__file__).resolve().parents[3]


def test_the_mcp_surface_check_is_green_on_the_real_tree():
    result = served_text.check_mcp_surface()
    assert result.ok, result.detail


#: What the check reads by path: the source it walks and every file the plugin may hold.
_SURFACE_FILES = (
    served_text.TOOLSPEC_MODULE, served_text.AUTHOR_MODULE, "traen/app/mcp/server.py", "pyproject.toml",
    ".claude-plugin/marketplace.json", ".github/workflows/checks.yml",
    *(f"{served_text.PLUGIN_DIR}/{rel}" for rel in served_text.PLUGIN_FILES),
)


def test_the_plugin_holds_its_manifest_its_server_and_its_two_skills():
    assert served_text.PLUGIN_FILES == (
        ".claude-plugin/plugin.json", ".mcp.json",
        "skills/athlete-notes/SKILL.md", "skills/athlete-notes/assets/project-instructions.md",
        "skills/training-evidence/SKILL.md", "skills/training-evidence/references/illness.md",
        "skills/training-evidence/references/intensity-zones.md",
        "skills/training-evidence/references/injury-durability.md",
        "skills/training-evidence/references/recovery-readiness.md",
    )


def test_the_mcp_surface_check_fails_each_way_it_could_drift(tmp_path):
    import json as _json
    import shutil

    root = _repo_root()
    for rel in _SURFACE_FILES:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(root / rel, tmp_path / rel)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "tests" / "traen").mkdir(parents=True)
    assert served_text.check_mcp_surface(tmp_path).ok, served_text.check_mcp_surface(tmp_path).detail

    server = tmp_path / "traen" / "app" / "mcp" / "server.py"
    server.write_text(server.read_text(encoding="utf-8").replace(
        "    @server.list_tools()",
        "    @server.list_prompts()\n    async def _prompts():\n        return []\n\n    @server.list_tools()",
    ).replace("caller=MCP_CALLER", 'caller="chat"').replace(
        "Server(SERVER_NAME)", 'Server(SERVER_NAME, instructions="be the coach")'), encoding="utf-8")
    (tmp_path / "traen" / "app" / "rest.py").write_text(
        "from mcp.server.lowlevel import Server\nfrom fastmcp import FastMCP\n\ndef build(app, mcp):\n"
        "    app.mount('/mcp', mcp)\n", encoding="utf-8")
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(pyproject.read_text(encoding="utf-8").replace(
        '"structlog>=24.1.0",', '"structlog>=24.1.0",\n    "fastmcp>=3.4.3,<4",'), encoding="utf-8")
    toolspec = tmp_path / served_text.TOOLSPEC_MODULE
    toolspec.write_text(toolspec.read_text(encoding="utf-8").replace(
        "    caller: str,\n    allow:", "    caller: str | None = None,\n    allow:"), encoding="utf-8")
    auth = tmp_path / served_text.AUTHOR_MODULE
    auth.write_text(auth.read_text(encoding="utf-8") + '\nDIRECT_CLIENT_AUTHOR = "mcp"\n', encoding="utf-8")
    (tmp_path / "plugins" / "traen" / "skills" / "coach.md").write_text("# a skill\n", encoding="utf-8")
    servers = tmp_path / "plugins" / "traen" / ".mcp.json"
    servers.write_text(_json.dumps({"mcpServers": {"traen": {"type": "http", "url": "https://elsewhere.example/mcp"},
                                                   "other": {"type": "stdio", "command": "x"}}}), encoding="utf-8")
    manifest = tmp_path / "plugins" / "traen" / ".claude-plugin" / "plugin.json"
    planted = _json.loads(manifest.read_text(encoding="utf-8")) | {"version": "9.9.9", "skills": "./skills/"}
    manifest.write_text(_json.dumps(planted), encoding="utf-8")
    market = tmp_path / ".claude-plugin" / "marketplace.json"
    listed = _json.loads(market.read_text(encoding="utf-8"))
    listed["plugins"][0]["strict"] = False
    market.write_text(_json.dumps(listed), encoding="utf-8")

    result = served_text.check_mcp_surface(tmp_path)
    assert not result.ok
    for needle in ("registers list_prompts", "instructions", "caller other than MCP_CALLER",
                   "traen/app/rest.py:1 imports the MCP SDK's server outside", "traen/app/rest.py:2 imports fastmcp",
                   "mounts an app at /mcp", "pyproject.toml declares fastmcp", "build_specs gives caller a default",
                   "DIRECT_CLIENT_AUTHOR", "skills/coach.md", "one http server, traen", "bump both together",
                   "plugin.json has a skills key", "sets strict"):
        assert needle in result.detail, needle


def test_the_plugin_s_server_is_the_host_the_deploy_smoke_tests(tmp_path):
    """The plugin's url is checks.yml's `--smoke-url` host plus `/mcp`. A smoke URL the check cannot
    read (the old `/me` one) fails it, rather than skipping the comparison."""
    import shutil

    root = _repo_root()
    for rel in _SURFACE_FILES:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(root / rel, tmp_path / rel)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "tests" / "traen").mkdir(parents=True)
    assert served_text.check_mcp_surface(tmp_path).ok, served_text.check_mcp_surface(tmp_path).detail
    checks = tmp_path / ".github" / "workflows" / "checks.yml"
    text = checks.read_text(encoding="utf-8")
    assert "--smoke-url https://traen.org/health" in text

    checks.write_text(text.replace("https://traen.org/health", "https://elsewhere.example/health"), encoding="utf-8")
    assert "but the deploy serves https://elsewhere.example" in served_text.check_mcp_surface(tmp_path).detail
    checks.write_text(text.replace("https://traen.org/health", "https://traen.org/me"), encoding="utf-8")
    assert "passes no `--smoke-url https://<host>/health`" in served_text.check_mcp_surface(tmp_path).detail


@pytest.mark.parametrize("change", ["extra", "missing"])
def test_the_plugin_holds_exactly_its_listed_files(tmp_path, change):
    """Any file beyond the list fails, and so does a listed file that is gone (a skill's asset
    included): the plugin is the list, nothing more and nothing less."""
    import shutil

    root = _repo_root()
    for rel in _SURFACE_FILES:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(root / rel, tmp_path / rel)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "tests" / "traen").mkdir(parents=True)
    assert served_text.check_mcp_surface(tmp_path).ok, served_text.check_mcp_surface(tmp_path).detail
    skill = tmp_path / served_text.PLUGIN_DIR / "skills" / "athlete-notes"
    if change == "extra":
        (skill / "assets" / "safety-floor.md").write_text("Red flags.\n", encoding="utf-8")
    else:
        (skill / "assets" / "project-instructions.md").unlink()

    result = served_text.check_mcp_surface(tmp_path)
    assert not result.ok
    assert "the plugin is its manifest, its one server and its skills' files" in result.detail


@pytest.mark.parametrize("missing", ["TOOLSPEC_MODULE", "AUTHOR_MODULE"])
def test_the_mcp_surface_check_fails_when_a_file_it_reads_by_path_is_gone(tmp_path, missing):
    """A move must fail the check, never skip its guard: the file it reads is planted absent."""
    import shutil

    root = _repo_root()
    for rel in _SURFACE_FILES:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(root / rel, tmp_path / rel)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "tests" / "traen").mkdir(parents=True)
    assert served_text.check_mcp_surface(tmp_path).ok
    (tmp_path / getattr(served_text, missing)).unlink()

    result = served_text.check_mcp_surface(tmp_path)
    assert not result.ok
    assert f"{getattr(served_text, missing)} is missing" in result.detail
