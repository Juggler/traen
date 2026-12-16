"""Step 4c: single-origin SPA serving (web/dist) with client-route fallback.

The catch-all serves a file of the build only when the request path names one inside
web/dist (``traen.app.paths.contained_path``); any other path gets the shell. Until
3 October 2026 it joined the path straight onto dist, so a percent-encoded traversal
or an absolute path read any file the process could, before login. Every case below
plants a file just outside dist and asserts no response ever carries it.
"""

from __future__ import annotations

from urllib.parse import quote

import anyio
import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from traen.app.server import build_app
from traen.db.tenancy import provision_user

SHELL = "<!doctype html><title>traen</title>"
#: The content of ``secret.txt``, a file just outside web/dist.
CANARY = "outside-web-dist-canary"


@pytest.fixture
def spa_client(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "icons").mkdir()
    (dist / "index.html").write_text(SHELL, encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('traen')", encoding="utf-8")
    (dist / "robots.txt").write_text("User-agent: *", encoding="utf-8")
    (dist / "icons" / "icon.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text(CANARY, encoding="utf-8")
    monkeypatch.setenv("WEB_DIST", str(dist))
    with TestClient(build_app()) as c:
        yield c


def _raw_get(client: TestClient, path: str) -> tuple[int, str]:
    """GET ``path`` exactly as written. httpx removes dot segments before it sends; a
    raw client (``curl --path-as-is``) does not, and uvicorn hands the path to the
    app as it came.

    ``receive`` behaves as a server's: the request once, then it waits until the response
    has ended and reports the disconnect. Starlette's FileResponse reads ``receive`` while
    it sends the file (to stop on a disconnect), and a ``receive`` that answered the request
    again at once looped without yielding: the test hung (Starlette 1.10, D285)."""
    messages: list[dict] = []

    async def request() -> None:
        requested = False
        ended = anyio.Event()

        async def receive() -> dict:
            nonlocal requested
            if not requested:
                requested = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await ended.wait()
            return {"type": "http.disconnect"}

        async def send(message: dict) -> None:
            messages.append(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                ended.set()

        await client.app(scope, receive, send)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
        "scheme": "http", "server": ("testserver", 80), "client": ("127.0.0.1", 50000),
        "root_path": "", "path": path, "raw_path": path.encode(), "query_string": b"",
        "headers": [(b"host", b"testserver")], "state": {},
    }
    client.portal.call(request)
    status = next(m["status"] for m in messages if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return status, body.decode("utf-8", "replace")


def test_index_and_client_routes_serve_the_spa(spa_client):
    assert "traen" in spa_client.get("/").text
    # a client-side route (no matching file) falls back to index.html
    assert "<!doctype html>" in spa_client.get("/calendar").text


def test_static_asset_is_served(spa_client):
    r = spa_client.get("/assets/app.js")
    assert r.status_code == 200 and "traen" in r.text


def test_a_file_of_the_build_is_served(spa_client):
    """Containment keeps the build's own files: one at its root, one in a folder."""
    assert spa_client.get("/robots.txt").text == "User-agent: *"
    assert spa_client.get("/icons/icon.svg").text == "<svg/>"


def test_api_still_wins_over_spa_fallback(spa_client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    # /api/* is a real route, not swallowed by the SPA catch-all
    assert spa_client.get("/api/activities").json() == {"activities": []}


#: Request paths out of web/dist, as a client sends them. httpx sends a
#: percent-escape as written and the server decodes it, so each reached the catch-all
#: as a path out of dist: ``../secret.txt``, ``icons/../../secret.txt``, and
#: ``..\secret.txt``, whose backslash separates on Windows.
ENCODED_ESCAPES = [
    "/..%2Fsecret.txt",
    "/%2e%2e/secret.txt",
    "/%2e%2e%2fsecret.txt",
    "/icons/..%2F..%2Fsecret.txt",
    "/..%5Csecret.txt",
]


@pytest.mark.parametrize("path", ENCODED_ESCAPES)
def test_an_encoded_traversal_gets_the_shell_not_the_file(spa_client, path):
    response = spa_client.get(path)
    assert CANARY not in response.text
    assert (response.status_code, response.text) == (200, SHELL)


@pytest.mark.parametrize("path", ["/../secret.txt", "/icons/../../secret.txt", "/..\\secret.txt"])
def test_a_literal_traversal_gets_the_shell_not_the_file(spa_client, path):
    status, body = _raw_get(spa_client, path)
    assert CANARY not in body
    assert (status, body) == (200, SHELL)


def test_an_absolute_path_gets_the_shell_not_the_file(spa_client, tmp_path):
    """Joining an absolute path drops everything to its left (``dist / "/etc/passwd"``
    is ``/etc/passwd``), so no dot segment is needed: a case of its own."""
    secret = tmp_path / "secret.txt"
    for spelling in {str(secret), secret.as_posix()}:
        response = spa_client.get("/" + quote(spelling, safe=""))
        assert CANARY not in response.text
        assert (response.status_code, response.text) == (200, SHELL)
        status, body = _raw_get(spa_client, "/" + spelling)  # `//tmp/…` on POSIX
        assert CANARY not in body
        assert (status, body) == (200, SHELL)


def test_a_symlink_out_of_dist_gets_the_shell(spa_client, tmp_path):
    """A link inside the build to a file or a folder outside it names nothing."""
    dist = tmp_path / "dist"
    try:
        (dist / "leak.txt").symlink_to(tmp_path / "secret.txt")
        (dist / "outside").symlink_to(tmp_path, target_is_directory=True)
    except OSError as exc:  # Windows without the symlink privilege
        pytest.skip(f"cannot create a symlink here: {exc}")
    for path in ("/leak.txt", "/outside/secret.txt"):
        response = spa_client.get(path)
        assert CANARY not in response.text
        assert (response.status_code, response.text) == (200, SHELL)


@pytest.mark.parametrize("path", ["/%00", "/index.html%00.txt"])
def test_a_nul_in_the_path_gets_the_shell_not_an_error(spa_client, path):
    """No file name holds a NUL, and resolving one raises: the shell, not a 500."""
    response = spa_client.get(path)
    assert (response.status_code, response.text) == (200, SHELL)


@pytest.mark.parametrize("path", [
    "/api/nope",
    "/api/..%2F..%2Fsecret.txt",
    "/.well-known/..%2F..%2Fsecret.txt",
    "/assets/nope.js",
    "/assets/..%2F..%2Fsecret.txt",
])
def test_unknown_paths_under_the_api_and_assets_stay_404(spa_client, path):
    """The ``_NOT_SPA`` refusals, and the assets mount's own containment, are unchanged."""
    response = spa_client.get(path)
    assert CANARY not in response.text
    assert response.status_code == 404


#: The API prefixes no route may sit under any more (decision D5): the in-app coach chat's (2026-10-28),
#: and those of the dashboard routes that served only the dormant agents (2026-10-29): Today's coach
#: cards, the weekly health screen, and the Profile's coach log, standing instructions, routine pause,
#: wiki editor, system report and illness form.
REMOVED_PREFIXES = (
    "/api/chat", "/api/inbox", "/api/coverage", "/api/decisions", "/api/messages", "/api/health-screens",
    "/api/logs", "/api/directives", "/api/routines", "/api/wiki", "/api/system-report", "/api/illness-episodes",
)


def test_no_route_lies_under_a_removed_prefix(spa_client):
    """Each removed route answers as an unknown API path does: nothing under its prefix is mounted, a read
    is the API's 404 and never the shell, and a write meets only the shell's GET catch-all, which takes no
    other method."""
    # `iter_route_contexts`, not `app.routes`: an included router is one opaque entry there, with no path,
    # so a scan of `app.routes` would pass with a removed router back in.
    paths = {ctx.path for ctx in iter_route_contexts(spa_client.app.routes) if ctx.path}
    assert {"/api/today", "/api/questions/{question_id}/answers", "/api/seen"} <= paths, (
        "the walk must reach the included routers' own routes")
    assert sorted(p for p in paths if p.startswith(REMOVED_PREFIXES)) == []
    for prefix in REMOVED_PREFIXES:
        read, write = spa_client.get(f"{prefix}/x"), spa_client.post(f"{prefix}/x", json={})
        assert (read.status_code, write.status_code) == (404, 405), prefix
        assert SHELL not in read.text + write.text, prefix


# ── caching and media types (m003 ARCH-007, TEST-008) ─────────────────────────


def test_hashed_assets_are_cached_for_good(spa_client):
    """Vite content-hashes everything under assets/, so a phone may keep it for a year."""
    response = spa_client.get("/assets/app.js")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"


@pytest.mark.parametrize("path", ["/", "/today", "/robots.txt"])
def test_the_shell_and_public_files_are_not_cached_for_good(spa_client, path):
    """index.html names the hashed bundle, so it must never be cached for good: a deploy
    would otherwise reach nobody."""
    response = spa_client.get(path)
    assert response.status_code == 200
    assert "immutable" not in response.headers.get("cache-control", "")


def test_api_answers_are_kept_by_no_cache(spa_client, monkeypatch):
    """Issue 829: an ``/api`` answer is one athlete's data, so no intermediate cache, nor the
    browser, may store it, an unknown ``/api`` path (a 404) included.
    The shell and the hashed assets keep their own caching."""
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    for path in ("/api/activities", "/api/no-such-read"):
        assert spa_client.get(path).headers["cache-control"] == "private, no-store"
    assert spa_client.get("/").headers.get("cache-control") != "private, no-store"
    assert spa_client.get("/assets/app.js").headers["cache-control"] == "public, max-age=31536000, immutable"


@pytest.mark.parametrize(("name", "media_type"), [
    ("assets/photo-800.avif", "image/avif"),
    ("assets/photo-800.webp", "image/webp"),
    ("fonts/face.woff2", "font/woff2"),
])
def test_photos_and_fonts_are_served_as_what_they_are(spa_client, name, media_type):
    import os
    from pathlib import Path

    path = Path(os.environ["WEB_DIST"]) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00\x01")
    response = spa_client.get(f"/{name}")
    assert response.status_code == 200
    assert response.headers["content-type"] == media_type


@pytest.mark.parametrize("path", ["/", "/index.html", "/profile"])
def test_the_shell_is_checked_on_every_load(spa_client, path):
    """The shell names the build's entry script: with no header a browser kept it for hours
    after a deploy on its own guess, so a new screen did not show until a reload (D219's card,
    2026-12-09). The hashed assets stay cached for good."""
    response = spa_client.get(path)
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers.get("etag")
