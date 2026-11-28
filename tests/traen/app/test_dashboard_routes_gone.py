"""The dashboard routes that served only the dormant agents are not served (the final-design
cleanup, 2026-10-29; WP1).

Today's cards for the in-app coach went with their screens: the ranked inbox and the coverage
card's answer, the decision cards, the coach message's reply and dismiss, and the weekly health
screen (decision D5). So did the Profile's pages for it: the coach log, the standing
instructions and the routine pause, the wiki editor (D2), the owner's system report and the
illness form (D5). The dashboard's check-ins come from ``/api/state`` and are answered through
``POST /api/questions/{id}/answers``; the engagement beacon, ``POST /api/seen``, moved to the
dashboard router and stays. Every removed route answers as an unknown API path does: nothing
under its prefix is mounted, a read is the API's 404 and never the dashboard shell, and no
method reaches a handler.
"""

from __future__ import annotations

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from traen.app.server import build_app

#: The prefixes no route may sit under any more.
GONE_PREFIXES = (
    "/api/inbox", "/api/coverage", "/api/decisions", "/api/messages", "/api/health-screens",
    "/api/logs", "/api/directives", "/api/routines", "/api/wiki", "/api/system-report",
    "/api/illness-episodes",
)

#: Every route those served, with a method it took.
GONE_ROUTES = [
    ("GET", "/api/inbox"),
    ("POST", "/api/coverage/fueling/answer"),
    ("GET", "/api/decisions"),
    ("POST", "/api/decisions/dec_0123456789/answer"),
    ("POST", "/api/messages/em_0123456789/replies"),
    ("POST", "/api/messages/em_0123456789/dismiss"),
    ("GET", "/api/health-screens/2026-W40"),
    ("PUT", "/api/health-screens/2026-W40"),
    ("GET", "/api/logs"),
    ("GET", "/api/directives"),
    ("POST", "/api/directives"),
    ("DELETE", "/api/directives/dir_0123456789"),
    ("GET", "/api/routines/pause"),
    ("PUT", "/api/routines/pause"),
    ("GET", "/api/wiki"),
    ("GET", "/api/wiki/coverage"),
    ("POST", "/api/wiki"),
    ("PUT", "/api/wiki/physiology"),
    ("GET", "/api/wiki/physiology/history"),
    ("POST", "/api/wiki/physiology/revisions/3/restore"),
    ("GET", "/api/system-report"),
    ("GET", "/api/illness-episodes"),
    ("PUT", "/api/illness-episodes"),
]

#: Routes the removals must leave mounted: the check-ins' read and answer, and the beacon
#: that moved out of the deleted routine router.
KEPT_PATHS = {"/api/state", "/api/questions/{question_id}/answers", "/api/seen"}

SHELL = "<!doctype html><title>traen</title>"


def test_no_route_under_a_removed_prefix_is_mounted(tmp_path, monkeypatch):
    # `iter_route_contexts`, not `app.routes`: an included router is one opaque entry there.
    monkeypatch.setenv("WEB_DIST", str(tmp_path / "no-dist"))
    paths = {ctx.path for ctx in iter_route_contexts(build_app().routes) if ctx.path}
    assert KEPT_PATHS <= paths, (
        "the walk must reach the included routers' own routes, the check-ins' and the beacon among them")
    assert sorted(p for p in paths if p.startswith(GONE_PREFIXES)) == []


def test_the_beacon_is_still_a_post(tmp_path, monkeypatch):
    """It moved routers, not methods: the SPA's ``POST /api/seen`` still reaches it."""
    monkeypatch.setenv("WEB_DIST", str(tmp_path / "no-dist"))
    methods = {
        method for ctx in iter_route_contexts(build_app().routes) if ctx.path == "/api/seen"
        for method in (ctx.methods or ())
    }
    assert methods == {"POST"}


@pytest.mark.parametrize(("method", "path"), GONE_ROUTES)
def test_every_removed_route_is_a_404(tmp_path, monkeypatch, method, path):
    """Without the SPA (dev), no route matches the path, whatever the method."""
    monkeypatch.setenv("WEB_DIST", str(tmp_path / "no-dist"))
    with TestClient(build_app()) as client:
        response = client.request(method, path, json={})
    assert response.status_code == 404


@pytest.mark.parametrize(("method", "path"), GONE_ROUTES)
def test_with_the_spa_mounted_no_removed_route_reaches_a_handler(tmp_path, monkeypatch, method, path):
    """With the SPA mounted, as in production, a read is the API's 404 (never the shell), and a
    write meets only the shell's GET catch-all, which takes no other method."""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(SHELL, encoding="utf-8")
    monkeypatch.setenv("WEB_DIST", str(dist))
    with TestClient(build_app()) as client:
        response = client.request(method, path, json={})
    assert response.status_code == (404 if method == "GET" else 405)
    assert SHELL not in response.text
