"""Test the measurement checker with synthetic timings, never runner wall time."""
import json

import pytest

from scripts.perf.check_request_budget import (
    DEFERRALS,
    check_window,
    parse_sample,
    read_budgets,
)

# A deferred cell has no limit, so a sample for it is written far past every
# budget in the table: a window must pass anyway, because the duration is the
# one thing a deferral waives.
PAST_EVERY_BUDGET = 99_999.0


def _sample(budget, *, cold=False):
    limit = budget.limit_ms(cold=cold)
    return {
        "method": budget.method, "route": budget.route, "status": 200,
        "duration_ms": PAST_EVERY_BUDGET if limit is None else limit,
        "db_queries": 5, "db_ms": 12.5,
    }


def _window(*, cold=False):
    return [json.dumps(_sample(b, cold=cold)) for b in read_budgets()]


def _enforced(*, cold=False):
    return next(b for b in read_budgets() if b.limit_ms(cold=cold) is not None)


def _deferred(*, cold=False):
    deferred = [b for b in read_budgets() if b.limit_ms(cold=cold) is None]
    assert deferred, (
        "no cell is deferred any more; these tests describe the deferral mechanism, "
        "so re-instating every budget should delete it rather than leave it untested"
    )
    return deferred


def _window_missing(route, *, cold=False):
    return [line for line in _window(cold=cold) if json.loads(line)["route"] != route]


def test_exact_limits_pass_but_a_single_slow_sample_fails():
    budgets = read_budgets()
    assert check_window(_window(), budgets, cold=False)[1]
    assert check_window(_window(cold=True), budgets, cold=True)[1]
    slow = _sample(_enforced(), cold=False)
    slow["duration_ms"] += 0.1
    assert not check_window(_window() + [json.dumps(slow)], budgets, cold=False)[1]
    assert not check_window(_window(cold=True), budgets, cold=False)[1]


@pytest.mark.parametrize("lines", [
    [], ["unrelated log"],
    _window_missing(_enforced().route),
    _window_missing(_deferred()[0].route),
])
def test_missing_measurements_never_pass(lines):
    assert not check_window(lines, read_budgets(), cold=False)[1]


@pytest.mark.parametrize("change", [
    {"status": 500}, {"status": 401}, {"duration_ms": -1},
    {"duration_ms": float("nan")}, {"db_ms": None}, {"db_queries": -1},
])
def test_failed_or_malformed_target_sample_cannot_hide_in_a_good_window(change):
    sample = _sample(_enforced()) | change
    report, passed = check_window(_window() + [json.dumps(sample)], read_budgets(), cold=False)
    assert not passed
    assert any("FAIL" in row for row in report)


def test_a_deferred_cell_reports_defer_and_never_pass():
    """An accepted cost must not read as a met budget, in the output or the exit code."""
    report, passed = check_window(_window(), read_budgets(), cold=False)
    assert passed  # samples far past every budget, and the window is still sound
    for budget in _deferred():
        row = next(r for r in report if f"{budget.method} {budget.route}:" in r)
        assert row.startswith("DEFER")
        assert "PASS" not in row
        assert "not met" in row
        assert DEFERRALS[(budget.method, budget.route, "warm")] in row


@pytest.mark.parametrize("change", [{"status": 503}, {"status": 404}])
def test_a_deferral_waives_the_duration_and_nothing_else(change):
    """Coverage and a 2xx status are not deferred — only the comparison is."""
    budgets = read_budgets()
    deferred = _deferred()[0]
    assert not check_window(_window_missing(deferred.route), budgets, cold=False)[1]
    broken = _sample(deferred) | change
    report, passed = check_window(_window() + [json.dumps(broken)], budgets, cold=False)
    assert not passed
    assert any(r.startswith("FAIL") and deferred.route in r for r in report)


def test_console_and_fly_envelope_match_json_measurements():
    line = (
        "2026-09-04T20:00:00Z app[abc] [info] request.ok method=GET route=/api/snapshot "
        "status=200 duration_ms=1000 db_ms=12.5 db_queries=5 client_ip=PRIVATE"
    )
    payload = json.dumps({
        "method": "GET", "route": "/api/snapshot", "status": 200,
        "duration_ms": 1000, "db_queries": 5, "db_ms": 12.5,
    })
    expected = parse_sample(payload)
    assert parse_sample(line) == expected
    assert parse_sample(json.dumps({"message": line})) == expected
    assert parse_sample(json.dumps({"message": payload})) == expected
    report, _ = check_window([line], read_budgets(), cold=False)
    assert "PRIVATE" not in "\n".join(report)


def test_requires_requested_sample_count():
    assert not check_window(_window(), read_budgets(), cold=False, min_samples=2)[1]
    assert check_window(_window() * 2, read_budgets(), cold=False, min_samples=2)[1]
    with pytest.raises(ValueError):
        check_window(_window(), read_budgets(), cold=False, min_samples=0)


def test_budget_table_must_cover_exactly_the_known_routes(tmp_path):
    path = tmp_path / "budget.md"
    path.write_text("| `GET /api/snapshot` | 1000 | 3000 |", encoding="utf-8")
    with pytest.raises(ValueError):
        read_budgets(path)


def test_a_deferral_no_ruling_records_is_refused(tmp_path):
    """Deferring a cell is an owner decision; the table alone cannot authorize one."""
    path = tmp_path / "budget.md"
    ruled = (
        "| `GET /api/today` | 4000 | 8000 |\n"
        "| `GET /api/snapshot` | deferred | 3000 |\n"
        "| `GET /api/state` | 300 | 1000 |\n"
        "| `GET /api/plan/sessions/{session_id}` | 1500 | 3000 |\n"
        "| `GET /api/plan/weeks` | 10000 | 12000 |\n"
        "| `GET /api/plan/grid` | 10000 | 12000 |\n"
        "| `GET /api/activity/{key}` | 1500 | 3000 |\n"
        "| `GET /api/plan` | 1500 | 3000 |\n"
        "| `GET /api/memory` | 1500 | 3000 |\n"
    )
    path.write_text(ruled + "| `POST /api/seen` | 300 | 500 |\n", encoding="utf-8")
    assert len(read_budgets(path)) == 10
    path.write_text(ruled + "| `POST /api/seen` | deferred | 500 |\n", encoding="utf-8")
    with pytest.raises(ValueError):
        read_budgets(path)


@pytest.mark.parametrize(
    "route", ["/api/plan/sessions/{session_id}", "/api/plan/weeks", "/api/plan/grid", "/api/activity/{key}"],
)
def test_navigation_routes_are_budgeted_and_required_in_a_full_capture(route):
    budgets = read_budgets()
    budget = next(b for b in budgets if b.route == route)
    line = json.dumps(_sample(budget))
    assert parse_sample(line).route == route
    assert not check_window(_window_missing(route), budgets, cold=False)[1]
    assert check_window([line], [budget], cold=False)[1]
    slow = _sample(budget) | {"duration_ms": budget.warm_ms + 1}
    assert not check_window([json.dumps(slow)], [budget], cold=False)[1]


@pytest.mark.parametrize(("route", "phase"), [
    ("/api/plan/sessions/{session_id}", "session_build"), ("/api/activity/{key}", "activity_build"),
    ("/api/plan", "plan_build"), ("/api/plan/grid", "grid_build"), ("/api/memory", "memory_build"),
])
def test_build_measurements_parse_equally_from_console_and_json(route, phase):
    payload = {
        "method": "GET", "route": route, "status": 200,
        "duration_ms": 302, "db_queries": 12, "db_ms": 123.5,
        f"{phase}_ms": 200, f"{phase}_count": 1, "response_bytes": 3820,
    }
    console = "request.ok " + " ".join(f"{key}={value}" for key, value in payload.items())
    assert parse_sample(console) == parse_sample(json.dumps(payload))
    parsed = parse_sample(console)
    assert getattr(parsed, f"{phase}_ms") == 200
    assert getattr(parsed, f"{phase}_count") == 1
    assert parsed.response_bytes == 3820
    assert parsed.snapshot_build_ms is None  # not measured, not a zero


@pytest.mark.parametrize("change", [
    {"session_build_ms": -1}, {"session_build_ms": float("nan")},
    {"session_build_count": -1}, {"response_bytes": -1},
    {"activity_build_ms": -1}, {"activity_build_ms": float("nan")},
    {"activity_build_count": -1}, {"plan_build_ms": -1}, {"plan_build_count": -1},
])
def test_malformed_navigation_attribution_cannot_hide(change):
    route = (
        "/api/activity/{key}" if any(key.startswith("activity_") for key in change)
        else "/api/plan" if any(key.startswith("plan_") for key in change)
        else "/api/plan/sessions/{session_id}"
    )
    budget = next(b for b in read_budgets() if b.route == route)
    with pytest.raises(ValueError, match="Malformed telemetry"):
        parse_sample(json.dumps(_sample(budget) | change))


@pytest.mark.parametrize("route", ["/api/plan/sessions/{session_id}", "/api/activity/{key}"])
def test_scoped_cli_reports_its_scope_without_requiring_other_pages(tmp_path, monkeypatch, capsys, route):
    from scripts.perf.check_request_budget import main

    budget = next(b for b in read_budgets() if b.route == route)
    cold = tmp_path / "cold.jsonl"
    warm = tmp_path / "warm.jsonl"
    cold.write_text(json.dumps(_sample(budget, cold=True)), encoding="utf-8")
    warm.write_text(json.dumps(_sample(budget)), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["check_request_budget", "--cold", str(cold), "--warm", str(warm),
                                   "--route", route])
    assert main() == 0
    output = capsys.readouterr().out
    assert "SCOPED CHECK: " + route in output
    assert "/api/snapshot" not in output
