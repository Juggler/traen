"""The Cockpit log reader: complete windows, perf-ready lines, and no token left behind (m002).

`scripts/ops/scw_logs.py` replaces `fly logs` as the way to read production. These hold it
to three things:
- a Cockpit capture goes through `scripts/perf/` exactly as a Fly capture did, with the
  entry's own time as the retained timestamp;
- paging returns every entry once, oldest first, even when a page ends inside one
  nanosecond;
- a temporary token is deleted even when the read fails, and its secret is never printed.

Loki is a fake (`httpx.MockTransport`) with Loki's paging semantics, and the `scw` CLI is a
recorder.
"""

from __future__ import annotations

import argparse
import json
import time

import httpx
import pytest

from scripts.ops import scw_logs
from scripts.perf.check_request_budget import parse_sample
from scripts.perf.sanitize_capture import sanitize

CONTAINER = {"resource_type": "serverless_container", "resource_name": "traen1a2b3c4d-app", "resource_id": "c0ffee"}
# The app's own line, as it reaches stdout (structlog console renderer, values invented).
APP_LINE = (
    "2026-10-05 18:32:43 [warning  ] request.slow  client_ip=2001:db8:4380::6 "
    "db_ms=422.4 db_queries=74 duration_ms=2387.3 method=GET path=/api/snapshot "
    "request_id=080cc8f828bb route=/api/snapshot slow=True status=200 total_ms=2388.8"
)
# Cockpit's envelope for a container's stdout line, as the 2026-10-02 trial read it.
COCKPIT_LINE = json.dumps(
    {"stream": "stdout", "resource_instance": "traen1a2b3c4d-app-00001-deployment-57fdf9679nd7wg", "message": APP_LINE}
)
TS = 1_791_217_963_123_456_789  # 2026-10-05T16:32:43.123456789Z (18:32:43 in Copenhagen)


def test_a_cockpit_capture_sanitizes_and_parses_as_a_fly_capture_did() -> None:
    line = scw_logs.render((TS, CONTAINER, COCKPIT_LINE))
    sample = parse_sample(line)
    assert sample is not None and sample.route == "/api/snapshot" and sample.duration_ms == 2387.3
    kept, covered = sanitize([line])
    row = json.loads(kept[0])
    assert row["captured_timestamp"] == "2026-10-05T16:32:43.123456789Z"
    assert ("GET", "/api/snapshot") in covered
    for personal in ("2001:db8:4380", "080cc8f828bb", "traen1a2b3c4d"):
        assert personal not in kept[0]


def test_the_entry_time_leads_and_a_line_never_displaces_it() -> None:
    row = json.loads(scw_logs.render((TS, CONTAINER, json.dumps({"timestamp": "earlier", "message": "m"}))))
    assert list(row)[0] == "timestamp" and row["timestamp"] == "2026-10-05T16:32:43.123456789Z"
    assert row["line_timestamp"] == "earlier"
    assert row["resource_name"] == "traen1a2b3c4d-app" and "resource_id" not in row


def test_a_plain_line_is_wrapped_as_its_message() -> None:
    row = json.loads(scw_logs.render((TS, CONTAINER, "LOG:  checkpoint complete")))
    assert row["message"] == "LOG:  checkpoint complete"


def test_text_mode_is_one_readable_line() -> None:
    assert scw_logs.render((TS, CONTAINER, COCKPIT_LINE), text=True) == (
        f"2026-10-05T16:32:43.123456789Z traen1a2b3c4d-app {APP_LINE}"
    )


def test_text_mode_names_a_jobs_definition() -> None:
    job = {"resource_type": "serverless_job", "job_definition_name": "migrate"}
    assert scw_logs.render((TS, job, "schema is up to date"), text=True) == (
        "2026-10-05T16:32:43.123456789Z migrate schema is up to date"
    )


def test_the_shortcuts_build_their_queries() -> None:
    ns = argparse.Namespace(container=False, job='mirror-"sync', query=None)
    assert scw_logs.query_for(ns) == '{resource_type="serverless_job", job_definition_name="mirror-sync"}'
    ns = argparse.Namespace(container=True, job=None, query=None)
    assert scw_logs.query_for(ns) == '{resource_type="serverless_container"}'


def test_since_takes_minutes_hours_and_days_only() -> None:
    assert scw_logs.since_ns("30m", 10**13) == 10**13 - 1800 * 10**9
    assert scw_logs.since_ns("2d", 10**15) == 10**15 - 2 * 86400 * 10**9
    with pytest.raises(argparse.ArgumentTypeError):
        scw_logs.since_ns("1w", 10**13)


class FakeLoki:
    """Loki's query_range paging: entries with start <= ts <= end, oldest first, `limit` of them."""

    def __init__(self, entries: list[tuple[int, dict, str]], *, status: int = 200) -> None:
        self.entries, self.status, self.requests = entries, status, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, text="too many outstanding requests")
        q = request.url.params
        start, end, limit = int(q["start"]), int(q["end"]), int(q["limit"])
        page = sorted((e for e in self.entries if start <= e[0] <= end), key=scw_logs._identity)[:limit]
        streams: dict[str, dict] = {}
        for ts, labels, line in page:
            key = json.dumps(labels, sort_keys=True)
            streams.setdefault(key, {"stream": labels, "values": []})["values"].append([str(ts), line])
        return httpx.Response(200, json={"status": "success", "data": {"result": list(streams.values())}})


def _client(fake: FakeLoki) -> httpx.Client:
    return httpx.Client(base_url="https://logs.example", transport=httpx.MockTransport(fake))


def test_paging_returns_every_entry_once_oldest_first_across_a_shared_nanosecond(monkeypatch) -> None:
    monkeypatch.setattr(scw_logs, "PAGE", 3)
    job = {"resource_type": "serverless_job", "job_definition_name": "mirror-sync"}
    data = [(1, CONTAINER, "a"), (2, CONTAINER, "b"), (3, CONTAINER, "c"), (3, job, "d"), (4, job, "e"), (5, job, "f")]
    fake = FakeLoki(data)
    got = list(scw_logs.entries(_client(fake), "{}", 0, 10, limit=100))
    assert sorted(line for _, _, line in got) == ["a", "b", "c", "d", "e", "f"]  # each once
    assert [ts for ts, _, _ in got] == [1, 2, 3, 3, 4, 5]  # oldest first
    assert len(fake.requests) == 3  # it paged, and page 2 began inside nanosecond 3


def test_the_limit_caps_the_entries(monkeypatch) -> None:
    monkeypatch.setattr(scw_logs, "PAGE", 2)
    fake = FakeLoki([(n, CONTAINER, str(n)) for n in range(1, 8)])
    assert [line for _, _, line in scw_logs.entries(_client(fake), "{}", 0, 10, limit=3)] == ["1", "2", "3"]


@pytest.fixture
def scw_recorder(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    calls: list[tuple[str, ...]] = []

    def json_out(*args: str):
        calls.append(args)
        if args[:3] == ("cockpit", "data-source", "list"):
            return [{"type": "metrics", "origin": "scaleway", "url": "https://metrics.example"},
                    {"type": "logs", "origin": "scaleway", "url": "https://logs.example"}]
        if args[:3] == ("cockpit", "token", "create"):
            return {"id": "tok-1", "secret_key": "SECRET-TOKEN-VALUE"}
        return {}

    monkeypatch.setattr(scw_logs, "json_out", json_out)
    monkeypatch.delenv(scw_logs.TOKEN_ENV, raising=False)
    monkeypatch.delenv(scw_logs.LOGS_URL_ENV, raising=False)
    return calls


def _route_httpx_to(monkeypatch: pytest.MonkeyPatch, fake: FakeLoki) -> None:
    real = httpx.Client
    monkeypatch.setattr(scw_logs.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(fake), **kw))


def _a_minute_ago() -> int:
    """An entry inside the default one-hour window main() asks Loki for."""
    return time.time_ns() - 60 * 10**9


def test_a_temporary_token_reads_and_is_deleted(monkeypatch, scw_recorder, capsys) -> None:
    fake = FakeLoki([(_a_minute_ago(), CONTAINER, COCKPIT_LINE)])
    _route_httpx_to(monkeypatch, fake)
    assert scw_logs.main(["--container", "--since", "1h"]) == 0
    assert fake.requests[0].headers["Authorization"] == "Bearer SECRET-TOKEN-VALUE"
    assert ("cockpit", "token", "delete", "tok-1") in scw_recorder
    out, err = capsys.readouterr()
    assert json.loads(out.splitlines()[0])["message"] == APP_LINE
    assert "SECRET-TOKEN-VALUE" not in out + err


def test_a_failed_read_still_deletes_the_temporary_token(monkeypatch, scw_recorder, capsys) -> None:
    _route_httpx_to(monkeypatch, FakeLoki([], status=429))
    with pytest.raises(SystemExit, match="429"):
        scw_logs.main(["--job", "mirror-sync"])
    assert ("cockpit", "token", "delete", "tok-1") in scw_recorder
    out, err = capsys.readouterr()
    assert "SECRET-TOKEN-VALUE" not in out + err


def test_labels_name_a_label_with_no_values_in_the_window(monkeypatch, scw_recorder, capsys) -> None:
    # Seen 2026-11-21: Loki leaves `data` out for a label with no values in the window (no Job
    # ran in the last hour), and the reader crashed on it.
    monkeypatch.setenv(scw_logs.TOKEN_ENV, "STANDING")
    monkeypatch.setenv(scw_logs.LOGS_URL_ENV, "https://logs.example")

    def loki(request: httpx.Request) -> httpx.Response:
        if "job_definition_name" in request.url.path:
            return httpx.Response(200, json={"status": "success"})
        return httpx.Response(200, json={"status": "success", "data": ["serverless_container"]})

    real = httpx.Client
    monkeypatch.setattr(scw_logs.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(loki), **kw))
    assert scw_logs.main(["--labels"]) == 0
    assert "job_definition_name: (none in the window)" in capsys.readouterr().out


def test_a_standing_token_needs_no_scw_call(monkeypatch, scw_recorder, capsys) -> None:
    monkeypatch.setenv(scw_logs.TOKEN_ENV, "STANDING")
    monkeypatch.setenv(scw_logs.LOGS_URL_ENV, "https://logs.example")
    fake = FakeLoki([(_a_minute_ago(), CONTAINER, COCKPIT_LINE)])
    _route_httpx_to(monkeypatch, fake)
    assert scw_logs.main(['{resource_type="serverless_container"}', "--text"]) == 0
    assert scw_recorder == []
    assert fake.requests[0].headers["Authorization"] == "Bearer STANDING"
    assert capsys.readouterr().out.rstrip().endswith(APP_LINE)
