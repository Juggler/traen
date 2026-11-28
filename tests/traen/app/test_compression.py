"""Responses are gzipped for a client that accepts it — except a live event stream.

Nothing in front of the app compresses (the host's proxy served the 2.6 MB snapshot and
the JS bundle identity-encoded, 2026-10-13), so the app does it.
"""

from __future__ import annotations

from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from traen.app.server import build_app
from traen.db.tenancy import provision_user


def test_the_app_gzips_at_level_six():
    gzip_layers = [m for m in build_app().user_middleware if m.cls is GZipMiddleware]
    assert len(gzip_layers) == 1
    assert gzip_layers[0].kwargs == {"minimum_size": 1000, "compresslevel": 6}


def test_the_snapshot_arrives_gzipped(monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    with TestClient(build_app()) as client:
        r = client.get("/api/snapshot", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200, r.text
    assert r.headers["content-encoding"] == "gzip"
    assert "views" in r.json()  # httpx decodes it


def _app() -> Starlette:
    async def big(_request):
        return JSONResponse({"rows": ["x" * 100] * 200})

    async def stream(_request):
        async def events():
            for n in range(3):
                yield f"data: {'y' * 600} {n}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    app = Starlette(routes=[Route("/big", big), Route("/stream", stream)])
    app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=6)
    return app


def test_json_is_compressed_and_the_event_stream_is_not():
    """Pins the Starlette behaviour a live stream would rely on: `text/event-stream` passes
    through uncompressed, chunk by chunk."""
    client = TestClient(_app())
    big = client.get("/big", headers={"Accept-Encoding": "gzip"})
    assert big.headers["content-encoding"] == "gzip"
    assert big.json()["rows"][0] == "x" * 100

    with client.stream("GET", "/stream", headers={"Accept-Encoding": "gzip"}) as r:
        assert "content-encoding" not in r.headers
        assert r.headers["content-type"].startswith("text/event-stream")
        assert sum(1 for line in r.iter_lines() if line.startswith("data:")) == 3
