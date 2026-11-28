"""`traen serve` must hand uvicorn the settings the deployed app depends on.

Two of them are load-bearing and neither is visible from the app itself, because
both are decided at the point the server is launched:

- ``TRAEN_REQUIRE_EXPLICIT_ATHLETE`` — fail-closed tenancy for the multi-tenant
  server. A request path that forgot ``use_athlete()`` must error rather than
  silently fall back to the seeded default tenant.
- ``access_log=False`` — the telemetry middleware is the single source of request
  lines, and uvicorn logging every request a second time is what made the
  retained log window roughly three times shorter than it needed to be (of the
  100 lines retained in the 2026-09-01 diagnostic window, 68 were uvicorn's, and
  the successful health probes the middleware deliberately drops were among them).

The second is asserted here rather than trusted to a comment because its failure
mode is silent: nothing breaks, the logs simply fill with noise and the buffer
that a production diagnosis depends on gets shorter. See
b5ff3d60:wiki/overall-project/app-performance.md, root cause D1.
"""

from __future__ import annotations

import os

import pytest
import uvicorn.config  # noqa: F401 - serve reads its LOGGING_CONFIG while the fixture fakes `uvicorn`

from traen.commands import serve as serve_module


@pytest.fixture
def captured(monkeypatch):
    """Run `serve()` without actually binding a port.

    The env var is snapshotted and restored by hand rather than through
    ``monkeypatch.delenv``: ``serve()`` writes ``os.environ`` itself, and
    ``delenv`` on an absent key registers no undo, so the value would leak into
    every later test in the session — where the conftest's per-test database
    reset runs outside an athlete scope and fails closed on exactly this flag.
    """
    calls: dict = {}

    class _FakeUvicorn:
        @staticmethod
        def run(app, **kwargs):
            calls["app"] = app
            calls["kwargs"] = kwargs

    monkeypatch.setitem(__import__("sys").modules, "uvicorn", _FakeUvicorn)
    sentinel = object()
    previous = os.environ.get("TRAEN_REQUIRE_EXPLICIT_ATHLETE", sentinel)
    try:
        serve_module.serve(host="127.0.0.1", port=8123, reload=False)
        calls["require_explicit_athlete"] = os.environ.get("TRAEN_REQUIRE_EXPLICIT_ATHLETE")
        yield calls
    finally:
        if previous is sentinel:
            os.environ.pop("TRAEN_REQUIRE_EXPLICIT_ATHLETE", None)
        else:
            os.environ["TRAEN_REQUIRE_EXPLICIT_ATHLETE"] = previous


def test_serve_disables_uvicorns_duplicate_access_log(captured):
    """The regression for root cause D1.

    Before this, `uvicorn.run` was called without `access_log`, so it defaulted
    to on and logged every request — including the 2 880 daily `/me` probes that
    `telemetry_quiet_paths` exists to drop.
    """
    assert captured["kwargs"]["access_log"] is False


def test_serve_keeps_failing_closed_on_tenancy(captured):
    """Silencing the access log must not disturb the other launch-time setting.

    Read from the fixture's snapshot rather than `os.environ`, because the
    fixture restores the variable on teardown — asserting on the live
    environment here would only work by leaving the leak in place.
    """
    assert captured["require_explicit_athlete"] == "1"


def test_serve_still_passes_the_host_port_and_factory(captured):
    """The rest of the call is unchanged — this is a logging change, not a
    re-plumbing of how the app is launched."""
    assert captured["app"] == "traen.app.server:build_app"
    assert captured["kwargs"]["factory"] is True
    assert captured["kwargs"]["host"] == "127.0.0.1"
    assert captured["kwargs"]["port"] == 8123
    assert captured["kwargs"]["reload"] is False


def test_serve_puts_the_database_text_filter_on_every_uvicorn_handler(captured):
    """uvicorn's loggers keep their own handlers and do not propagate, so the root's filtered
    handler never sees them (WP39): each of theirs carries the filter instead."""
    config = captured["kwargs"]["log_config"]
    assert config["filters"]["withhold_database_text"] == {"()": "traen.cli.WithholdDatabaseText"}
    assert config["handlers"] and all(
        "withhold_database_text" in handler["filters"] for handler in config["handlers"].values()
    )
