"""The tool-call census (``scripts/perf/tool_call_census.py``): production's call timings per
tool, read from the call record over the censuses' read-only connection.

Rows are planted in the test database (conftest forces ``DATABASE_URL``) for two athletes, each
in their own scope as the call recorder writes them; the census reads each athlete inside that
athlete's RLS scope, numbers them in id order and prints structure only.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.db.tool_call_models import ToolCall

NOW = dt.datetime.now(dt.UTC)


def _calls(athlete_id, rows: list[tuple[str, int, str, int]]) -> None:
    """``(tool, duration_ms, outcome, days back)`` per call, under ``athlete_id``'s scope."""
    with use_athlete(athlete_id), open_session() as s:
        s.add_all([ToolCall(tool=tool, duration_ms=ms, outcome=outcome, caller="mcp",
                            called_at=NOW - dt.timedelta(days=back)) for tool, ms, outcome, back in rows])


def _census(monkeypatch, capsys, *argv: str) -> dict:
    import scripts.perf.tool_call_census as script

    monkeypatch.setenv("TRAEN_CENSUS_DSN", os.environ["DATABASE_URL"])  # the test database
    assert script.main(list(argv)) == 0
    return json.loads(capsys.readouterr().out)


def test_each_athletes_calls_are_read_in_their_own_scope_by_tool_and_window(monkeypatch, capsys):
    # Named: an athlete seeded without one is named "default", the CLI's own, which no census reads.
    first, second = sorted([provision_user("census-calls-a@example.invalid", name="A"),
                            provision_user("census-calls-b@example.invalid", name="B")])
    _calls(first, [("plan_brief", ms, "ok", 1) for ms in (100, 200, 300, 400)]
           + [("plan_brief", 5_000, "error", 2), ("plan_brief", 9_999, "ok", 40),  # outside 30 days
              ("thresholds", 50, "refused", 3)])
    _calls(second, [("athlete_overview", 800, "ok", 1)])

    out = _census(monkeypatch, capsys)

    assert out["days"] == 30
    athletes = {a["athlete"]: a["tools"] for a in out["athletes"]}
    assert list(athletes) == [1, 2]  # numbered in id order; never named
    by_tool = {row["tool"]: row for row in athletes[1]}
    assert by_tool["plan_brief"] == {
        "tool": "plan_brief", "caller": "mcp", "calls": 5, "ok": 4, "errors": 1,
        "p50_ms": 300, "p95_ms": 4080, "max_ms": 5000,
    }
    assert (by_tool["thresholds"]["calls"], by_tool["thresholds"]["ok"], by_tool["thresholds"]["errors"]) == (1, 0, 0)
    assert [row["tool"] for row in athletes[2]] == ["athlete_overview"]  # the other athlete's calls stay apart
    assert "census-calls" not in json.dumps(out)

    wider = _census(monkeypatch, capsys, "--days", "60")
    plan_brief = next(row for row in wider["athletes"][0]["tools"] if row["tool"] == "plan_brief")
    assert (plan_brief["calls"], plan_brief["max_ms"]) == (6, 9_999)


def test_a_failure_prints_the_type_and_sqlstate_never_the_text(monkeypatch, capsys):
    """libpq's message can quote the connection string with its password."""
    import scripts.perf.tool_call_census as script

    class InvalidPassword(Exception):
        sqlstate = "28P01"

    def failing(*_args, **_kwargs):
        raise InvalidPassword('connection to "postgresql://claude_readonly:s3cret-pw@db/traen" failed')

    monkeypatch.setattr(sys, "argv", ["tool_call_census.py"])
    monkeypatch.setenv("TRAEN_CENSUS_DSN", "postgresql+psycopg://claude_readonly:s3cret-pw@db/traen")
    monkeypatch.setattr(script, "read_only_engine", failing)
    assert script.main([]) == 2
    out = capsys.readouterr()
    assert "s3cret-pw" not in out.out + out.err
    assert out.err.strip() == "tool-call census failed: InvalidPassword, SQLSTATE 28P01"


@pytest.mark.parametrize("unset", ["TRAEN_CENSUS_DSN"])
def test_with_no_read_only_url_the_census_stops_and_names_the_role(monkeypatch, unset):
    import scripts.perf.tool_call_census as script

    monkeypatch.delenv(unset, raising=False)
    with pytest.raises(SystemExit, match="claude_readonly"):
        script.main([])


def test_a_write_counts_each_answered_tool_called_within_the_window_before_it():
    """The owner's third question of a plugin change: which tools Claude calls before it writes."""
    from scripts.perf.tool_call_census import write_contexts

    t0 = dt.datetime(2027, 3, 1, 9, 0, tzinfo=dt.UTC)

    def at(minutes: int) -> dt.datetime:
        return t0 + dt.timedelta(minutes=minutes)

    calls = [
        ("plan_brief", at(0), "ok"),
        ("plan_audit", at(5), "refused"),  # never read: precedes nothing
        ("plan_audit", at(6), "ok"),
        ("plan_session", at(7), "ok"),
        ("plan_session", at(8), "ok"),  # one write counts a tool once
        ("put_sessions", at(10), "ok"),
        ("put_sessions", at(12), "refused"),  # not a write
        ("training_load", at(100), "ok"),
        ("put_sessions", at(130), "ok"),  # 120 min after the brief: outside an hour
    ]

    out = write_contexts(calls, dt.timedelta(minutes=60))

    assert out == {"put_sessions": {"calls": 2, "preceded_by": {
        "plan_audit": 1, "plan_brief": 1, "plan_session": 1, "training_load": 1}}}
    assert write_contexts(calls, dt.timedelta(minutes=180))["put_sessions"]["preceded_by"] == {
        "plan_audit": 2, "plan_brief": 2, "plan_session": 2, "put_sessions": 1, "training_load": 1}


def test_the_census_reads_each_athletes_writes_in_their_own_scope(monkeypatch, capsys):
    first, second = sorted([provision_user("census-writes-a@example.invalid", name="A"),
                            provision_user("census-writes-b@example.invalid", name="B")])
    with use_athlete(first), open_session() as s:
        s.add_all([ToolCall(tool=tool, duration_ms=10, outcome="ok", caller=caller,
                            called_at=NOW - dt.timedelta(minutes=back))
                   for tool, caller, back in (("plan_brief", "mcp", 30), ("plan_audit", "cli", 20),
                                              ("put_sessions", "mcp", 10))])
    _calls(second, [("plan_audit", 10, "ok", 1)])

    out = _census(monkeypatch, capsys, "--before", "60")

    assert out["before_minutes"] == 60
    writes = {a["athlete"]: a["writes"] for a in out["athletes"]}
    # The command line's call is not the plugin's; the other athlete wrote nothing.
    assert writes == {1: {"put_sessions": {"calls": 1, "preceded_by": {"plan_brief": 1}}}, 2: {}}


def test_refusals_are_counted_by_tool_outcome_and_code_in_each_athletes_scope(monkeypatch, capsys):
    first, second = sorted([provision_user("census-refusals-a@example.invalid", name="A"),
                            provision_user("census-refusals-b@example.invalid", name="B")])
    rows = [("put_sessions", "refused", "STALE_BASE_REVISION", 1)] * 3 + [
        ("put_sessions", "refused", "STRUCTURE_IN_PROSE", 2),
        ("put_sessions", "refused_stale_brief", "STALE_BRIEF", 2),
        ("put_sessions", "refused", None, 3),  # stored before the code was kept
        ("put_sessions", "ok", None, 1),  # not a refusal
        ("plan_week", "refused", "INVALID_ARGUMENTS", 1),
        ("put_sessions", "refused", "BUSY", 40),  # outside 30 days
    ]
    with use_athlete(first), open_session() as s:
        s.add_all([ToolCall(tool=tool, duration_ms=10, outcome=outcome, caller="mcp", refusal_code=code,
                            called_at=NOW - dt.timedelta(days=back)) for tool, outcome, code, back in rows])
    with use_athlete(second), open_session() as s:
        s.add(ToolCall(tool="put_plan_items", duration_ms=10, outcome="refused", caller="cli", refusal_code="FORMAT"))

    out = _census(monkeypatch, capsys)

    refusals = {a["athlete"]: a["refusals"] for a in out["athletes"]}
    assert refusals[1] == [
        {"tool": "plan_week", "caller": "mcp", "outcome": "refused", "refusal_code": "INVALID_ARGUMENTS", "calls": 1},
        {"tool": "put_sessions", "caller": "mcp", "outcome": "refused", "refusal_code": "STALE_BASE_REVISION",
         "calls": 3},
        {"tool": "put_sessions", "caller": "mcp", "outcome": "refused", "refusal_code": None, "calls": 1},
        {"tool": "put_sessions", "caller": "mcp", "outcome": "refused", "refusal_code": "STRUCTURE_IN_PROSE",
         "calls": 1},
        {"tool": "put_sessions", "caller": "mcp", "outcome": "refused_stale_brief", "refusal_code": "STALE_BRIEF",
         "calls": 1},
    ]
    assert refusals[2] == [
        {"tool": "put_plan_items", "caller": "cli", "outcome": "refused", "refusal_code": "FORMAT", "calls": 1},
    ]
