"""The retention step: what a saved capture may contain, and what it must not.

`operations.md` allows only sanitized measurements into a milestone. These
assert the two halves of that: the personal fields on a real production line
never reach the output, and the output is still exactly what the checker reads.
"""
import json

import pytest

from scripts.perf.check_request_budget import check_window, parse_sample, read_budgets
from scripts.perf.sanitize_capture import sanitize

ALLOWED = {"captured_timestamp", "method", "route", "status",
           "duration_ms", "db_queries", "db_ms"}

# A real deployed line's shape (values altered): the fly prefix, the structlog
# body, and the three fields that must not be retained.
LINE = (
    "2026-09-06T14:32:43Z app[0a1b2c3d4e5f60] fra [info]2026-09-06 16:32:43 "
    "[warning  ] request.slow  client_ip=2001:db8:4380::6 "
    "db_ms=422.4 db_queries=74 duration_ms=2387.3 method=GET path=/api/snapshot "
    "request_id=080cc8f828bb route=/api/snapshot slow=True status=200 total_ms=2388.8"
)
OTHER_ROUTE = (
    "2026-09-06T14:32:42Z app[0a1b2c3d4e5f60] fra [info] request.ok "
    "client_ip=2001:db8:4380::6 db_ms=18.3 db_queries=4 duration_ms=83.9 "
    "method=GET path=/api/chat/threads/th_8687b27e93/stream request_id=7299e68d5b0b "
    "route=/api/chat/threads/{thread_id}/stream status=200"
)


def test_only_the_measurement_fields_survive():
    kept, _ = sanitize([LINE])
    row = json.loads(kept[0])
    assert set(row) == ALLOWED
    assert row["captured_timestamp"] == "2026-09-06T14:32:43Z"
    assert row["route"] == "/api/snapshot"
    assert row["duration_ms"] == 2387.3


@pytest.mark.parametrize("secret", ["2001:db8:4380", "080cc8f828bb", "th_8687b27e93"])
def test_personal_and_identifying_values_never_reach_the_output(secret):
    kept, _ = sanitize([LINE, OTHER_ROUTE])
    assert secret not in "\n".join(kept)


def test_a_route_outside_the_budget_table_is_not_retained():
    kept, covered = sanitize([OTHER_ROUTE])
    assert kept == []
    assert covered == set()


def test_the_sanitized_line_measures_the_same_as_the_raw_one():
    kept, _ = sanitize([LINE])
    assert parse_sample(kept[0]) == parse_sample(LINE)


def test_the_window_reports_the_routes_it_does_not_cover():
    _, covered = sanitize([LINE])
    assert covered == {("GET", "/api/snapshot")}


def test_a_full_window_sanitizes_and_then_passes_its_own_budgets():
    budgets = read_budgets()
    # A deferred cell has no limit to sit on; any duration is inside it.
    window = [
        f"2026-09-06T14:32:4{n}Z app[m] fra [info] request.ok method={b.method} "
        f"route={b.route} status=200 duration_ms={b.warm_ms or 1.0} db_ms=12.5 "
        f"db_queries=5 client_ip=PRIVATE"
        for n, b in enumerate(budgets)
    ]
    kept, covered = sanitize(window)
    assert covered == {(b.method, b.route) for b in budgets}
    assert "PRIVATE" not in "\n".join(kept)
    assert check_window(kept, budgets, cold=False)[1]


def test_a_malformed_sample_for_a_budgeted_route_stops_the_retention():
    broken = LINE.replace("status=200", "status=twelve")
    with pytest.raises(ValueError):
        sanitize([broken])


@pytest.mark.parametrize(("route", "path", "phase"), [
    ("/api/plan/sessions/{session_id}", "/api/plan/sessions/s_PRIVATE", "session_build"),
    ("/api/activity/{key}", "/api/activity/a_PRIVATE", "activity_build"),
    ("/api/plan", "/api/plan", "plan_build"),
    ("/api/plan/grid", "/api/plan/grid", "grid_build"),
    ("/api/memory", "/api/memory", "memory_build"),
])
def test_detail_capture_retains_only_fixed_numeric_attribution_and_template(route, path, phase):
    line = (
        f"2026-10-23T12:00:00Z request.ok method=GET route={route} "
        f"path={path} status=200 duration_ms=123 db_ms=45 db_queries=12 "
        f"{phase}_ms=100 {phase}_count=1 response_bytes=2345 "
        "private_workout_ms=999 session_title=PRIVATE request_id=PRIVATE client_ip=PRIVATE"
    )
    kept, covered = sanitize([line])
    row = json.loads(kept[0])
    assert set(row) == ALLOWED | {f"{phase}_ms", f"{phase}_count", "response_bytes"}
    assert row[f"{phase}_ms"] == 100
    assert row[f"{phase}_count"] == 1
    assert row["response_bytes"] == 2345
    assert "PRIVATE" not in kept[0]
    assert "private_workout" not in kept[0]
    assert covered == {("GET", route)}
    assert parse_sample(kept[0]) == parse_sample(line)


@pytest.mark.parametrize("route", ["/api/plan/sessions/s_PRIVATE", "/api/activity/a_PRIVATE"])
def test_a_concrete_detail_path_cannot_be_retained_as_a_route(route):
    kept, covered = sanitize([
        f"request.ok method=GET route={route} "
        "status=200 duration_ms=123 db_ms=45 db_queries=12"
    ])
    assert kept == []
    assert covered == set()
