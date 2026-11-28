"""The in-app coach chat is not served (the final-design cleanup, 2026-10-28; decision D5).

Its router went with the Coach tab and the "Ask coach" buttons, so nothing on the dashboard can
start a model run, or a plan write through the chat's tools, any more. Every route it served now
answers as an unknown API path does: nothing under ``/api/chat`` is mounted, a read is the API's
404 and never the dashboard shell, and no method reaches a handler.
"""

from __future__ import annotations

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from traen.app.server import build_app

#: Every route the chat router served, with a method it took.
CHAT_ROUTES = [
    ("GET", "/api/chat/threads"),
    ("POST", "/api/chat/threads"),
    ("GET", "/api/chat/threads/thr_1"),
    ("PATCH", "/api/chat/threads/thr_1"),
    ("POST", "/api/chat/threads/thr_1/messages"),
    ("GET", "/api/chat/threads/thr_1/stream"),
    ("POST", "/api/chat/threads/thr_1/stop"),
    ("GET", "/api/chat/settings"),
    ("PUT", "/api/chat/settings"),
]

SHELL = "<!doctype html><title>traen</title>"


def test_no_route_under_api_chat_is_mounted(tmp_path, monkeypatch):
    # `iter_route_contexts`, not `app.routes`: an included router is one opaque entry there,
    # with no path, so a scan of `app.routes` would pass with the chat's router back in.
    monkeypatch.setenv("WEB_DIST", str(tmp_path / "no-dist"))
    paths = {ctx.path for ctx in iter_route_contexts(build_app().routes) if ctx.path}
    assert "/api/today" in paths, "the walk must reach the included routers' own routes"
    assert sorted(p for p in paths if p.startswith("/api/chat")) == []


@pytest.mark.parametrize(("method", "path"), CHAT_ROUTES)
def test_every_chat_route_is_a_404(tmp_path, monkeypatch, method, path):
    """Without the SPA (dev), no route matches the path, whatever the method."""
    monkeypatch.setenv("WEB_DIST", str(tmp_path / "no-dist"))
    with TestClient(build_app()) as client:
        response = client.request(method, path, json={"content": "How is my week looking?"})
    assert response.status_code == 404


@pytest.mark.parametrize(("method", "path"), CHAT_ROUTES)
def test_with_the_spa_mounted_no_chat_route_reaches_a_handler(tmp_path, monkeypatch, method, path):
    """With the SPA mounted, as in production, a read is the API's 404 (never the shell), and a
    write meets only the shell's GET catch-all, which takes no other method."""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(SHELL, encoding="utf-8")
    monkeypatch.setenv("WEB_DIST", str(dist))
    with TestClient(build_app()) as client:
        response = client.request(method, path, json={"content": "How is my week looking?"})
    assert response.status_code == (404 if method == "GET" else 405)
    assert SHELL not in response.text
