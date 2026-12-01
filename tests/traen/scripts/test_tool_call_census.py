"""The tool-call census (``scripts/perf/tool_call_census.py``): production's call timings per
tool, read from the call record over the censuses' read-only connection.

Rows are planted in the test database (conftest forces ``DATABASE_URL``) for two athletes, each
in their own scope as the call recorder writes them; the census reads each athlete inside that
athlete's RLS scope, numbers them in id order and prints structure only. The ``confusion`` parts
are pure functions over made-up calls; one test reads them through the query and the Markdown.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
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


# ── confusion: where the athlete's Claude visibly struggles ──────────────────────────────────────

T0 = dt.datetime(2027, 3, 1, 9, 0, tzinfo=dt.UTC)
#: A date, or a clock time: what the Markdown report must never print.
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
CLOCK_TIME = re.compile(r"\d{1,2}:\d{2}")


def _call(tool: str, minutes: float, outcome: str = "ok", code: str | None = None, family: str = "claude-ai"):
    from scripts.perf.tool_call_census import Call

    return Call(tool, T0 + dt.timedelta(minutes=minutes), outcome, code, family)


def _split(calls, gap: int = 30):
    from scripts.perf.tool_call_census import visits

    return visits(calls, dt.timedelta(minutes=gap))


def test_visits_split_on_a_gap_over_the_limit_and_on_the_client_family():
    calls = [
        _call("plan_brief", 0),
        _call("plan_week", 10, family="claude-code"),  # another family, interleaved: its own visit
        _call("plan_session", 20, family="claude-code"),
        _call("athlete_overview", 30),  # exactly the gap after plan_brief: the same visit
        _call("plan_audit", 61),  # 31 minutes after: a new visit
        _call("plan_items", 70),
    ]

    assert [[c.tool for c in visit] for visit in _split(calls)] == [
        ["plan_brief", "athlete_overview"], ["plan_week", "plan_session"], ["plan_audit", "plan_items"]]
    assert [[c.tool for c in visit] for visit in _split(calls, gap=40)] == [
        ["plan_brief", "athlete_overview", "plan_audit", "plan_items"], ["plan_week", "plan_session"]]


def test_failures_count_each_tools_refusals_by_code_or_outcome_and_its_errors():
    from scripts.perf.tool_call_census import failures

    calls = [
        _call("put_sessions", 0, "refused_stale_brief", "STALE_BRIEF"),
        _call("put_sessions", 1, "refused_stale_brief", "STALE_BRIEF"),
        _call("put_sessions", 2, "refused"),  # stored before the code was kept: its outcome
        _call("put_sessions", 3),
        _call("plan_week", 4, "error"),
        _call("plan_week", 5),
        _call("put_plan_items", 6, "refused_no_brief", "NO_BRIEF"),
    ]

    assert failures(calls) == [
        {"tool": "put_sessions", "code": "STALE_BRIEF", "failed": 2, "of_calls": 4},
        {"tool": "plan_week", "code": "error", "failed": 1, "of_calls": 2},
        {"tool": "put_plan_items", "code": "NO_BRIEF", "failed": 1, "of_calls": 1},
        {"tool": "put_sessions", "code": "refused", "failed": 1, "of_calls": 4},
    ]


def test_a_failure_recovers_after_one_or_two_attempts_or_is_abandoned():
    from scripts.perf.tool_call_census import retries

    calls = [
        _call("put_sessions", 0, "refused_stale_brief", "STALE_BRIEF"),
        _call("plan_brief", 1),
        _call("put_sessions", 2),  # recovered after one attempt
        _call("put_plan_items", 3, "refused", "STALE_ITEM"),
        _call("put_plan_items", 5, "refused", "STRUCTURE_IN_PROSE"),  # failed again: the chain goes on
        _call("put_plan_items", 14),  # 9 minutes after the last failure: recovered after two attempts
        _call("plan_week", 15, "error"),
        _call("plan_week", 26),  # 11 minutes after: no retry, so abandoned
        _call("log_activity", 27, "refused", "FORMAT"),  # never called again: abandoned
        _call("put_sessions", 40, "refused_stale_brief", "STALE_BRIEF"),
        _call("put_sessions", 75),  # 35 minutes after: the next visit, so abandoned
    ]

    assert retries(_split(calls)) == [
        {"tool": "put_sessions", "code": "STALE_BRIEF", "failures": 2, "recovered": 1, "abandoned": 1,
         "failed_again": 0, "median_attempts": 1},
        {"tool": "log_activity", "code": "FORMAT", "failures": 1, "recovered": 0, "abandoned": 1,
         "failed_again": 0, "median_attempts": None},
        {"tool": "plan_week", "code": "error", "failures": 1, "recovered": 0, "abandoned": 1,
         "failed_again": 0, "median_attempts": None},
        # The failed retry is part of its chain, never a chain of its own.
        {"tool": "put_plan_items", "code": "STALE_ITEM", "failures": 1, "recovered": 1, "abandoned": 0,
         "failed_again": 1, "median_attempts": 2},
    ]


def test_a_plan_write_lacks_each_expected_read_not_answered_before_it_in_its_visit():
    from scripts.perf.tool_call_census import skipped_reads

    calls = [
        # Every read the tool text asks for, then the write.
        *[_call(read, n) for n, read in enumerate(
            ("plan_brief", "athlete_overview", "list_interactions", "read_authoring_contract", "plan_audit"))],
        _call("put_sessions", 5),
        # A new visit: the brief alone; a refused audit was no read; the contract only after the first write.
        _call("plan_brief", 60),
        _call("plan_audit", 61, "refused", "INVALID_ARGUMENTS"),
        _call("put_sessions", 62, "refused_stale_brief", "STALE_BRIEF"),  # an attempt counts
        _call("read_authoring_contract", 63),
        _call("put_sessions", 64),
        _call("plan_items", 65),
        _call("put_plan_items", 66),
        # A third visit: the opening reads were read, but in the visit before.
        _call("plan_revert", 120),
    ]

    assert skipped_reads(_split(calls)) == {
        "put_sessions": {"visits": 2, "lacking": {"plan_brief": 0, "athlete_overview": 1, "list_interactions": 1,
                                                  "plan_audit": 1, "read_authoring_contract": 1}},
        "put_plan_items": {"visits": 1, "lacking": {"plan_brief": 0, "athlete_overview": 1, "list_interactions": 1,
                                                    "plan_items": 0, "read_authoring_contract": 0}},
        "plan_revert": {"visits": 1, "lacking": {"plan_brief": 1, "athlete_overview": 1, "list_interactions": 1}},
    }
    assert skipped_reads(_split([_call("plan_week", 0)])) == {}  # no write, nothing to lack


def test_a_tool_called_three_times_in_one_visit_is_a_repeat_and_twice_is_not():
    from scripts.perf.tool_call_census import repeats

    calls = [
        *[_call("plan_session", n) for n in range(3)],
        *[_call("activity_detail", 3 + n) for n in range(2)],
        *[_call("plan_session", 60 + n) for n in range(4)],
        *[_call("put_sessions", 70 + n, "refused", "STALE_BASE_REVISION") for n in range(3)],
    ]

    assert repeats(_split(calls)) == [
        {"tool": "plan_session", "visits": 2, "most_calls": 4},
        {"tool": "put_sessions", "visits": 1, "most_calls": 3},
    ]


def test_unused_names_each_published_tool_with_no_call_and_every_expected_read_is_published():
    from scripts.perf.tool_call_census import EXPECTED_READS, WRITE_TOOLS, published_tools, unused

    published = set(published_tools())
    assert {read for read, _ in EXPECTED_READS} | set(WRITE_TOOLS) <= published
    assert all(set(writes) <= set(WRITE_TOOLS) for _, writes in EXPECTED_READS)

    calls = [_call("plan_brief", 0), _call("put_sessions", 1, "refused", "STALE_BRIEF"), _call("benchmarks", 2)]
    # A refused call is a call; an unpublished tool is never listed.
    assert unused(calls, ["plan_brief", "put_sessions", "wellness", "sync_now"]) == ["sync_now", "wellness"]


def test_the_family_filter_limits_every_part_and_says_per_family_what_it_counted():
    from scripts.perf.tool_call_census import confusion

    calls = [
        _call("plan_brief", 0),
        _call("plan_week", 1, "error"),
        _call("plan_brief", 2, family="claude-code"),
        _call("put_sessions", 3, "refused", "STALE_BRIEF", family="claude-code"),
        _call("put_sessions", 4, family="claude-code"),
        _call("wellness", 50),
    ]
    gap = dt.timedelta(minutes=30)

    every = confusion(calls, gap=gap, families=None, published=["plan_brief", "wellness", "sync_now"])
    assert every["families"] == {
        "claude-ai": {"calls": 3, "visits": 2, "median_calls_per_visit": 1.5},
        "claude-code": {"calls": 3, "visits": 1, "median_calls_per_visit": 3},
    }
    assert every["visits"] == {"count": 3, "median_calls": 2}
    assert {(r["tool"], r["code"]) for r in every["failures"]} == {
        ("plan_week", "error"), ("put_sessions", "STALE_BRIEF")}
    assert every["unused"] == ["sync_now"]

    code = confusion(calls, gap=gap, families={"claude-code"}, published=["plan_brief", "wellness"])
    assert code["families"] == {"claude-code": {"calls": 3, "visits": 1, "median_calls_per_visit": 3}}
    assert [r["tool"] for r in code["failures"]] == ["put_sessions"]
    assert code["retries"][0]["recovered"] == 1
    assert code["unused"] == ["wellness"]  # called, but by another family

    none = confusion(calls, gap=gap, families={"chatgpt"}, published=["plan_brief"])
    assert none["families"] == {"chatgpt": {"calls": 0, "visits": 0, "median_calls_per_visit": None}}
    assert none["visits"] == {"count": 0, "median_calls": None}


def _report(athletes: list[list], families: list[str] | None = None) -> dict:
    """The census's output over made-up calls, one list per athlete; ``since`` is set, as the
    census sets it, so a report that printed it would fail the time checks."""
    from scripts.perf.tool_call_census import confusion

    published = ["plan_brief", "put_sessions", "sync_now"]
    return {"days": 7, "since": "2027-03-01T09:00:00+00:00", "before_minutes": 60, "gap_minutes": 30,
            "families": families, "athletes": [
                {"athlete": n, "confusion": confusion(calls, gap=dt.timedelta(minutes=30), families=families,
                                                      published=published)}
                for n, calls in enumerate(athletes, start=1)]}


def test_the_markdown_report_prints_structure_and_counts_never_a_time():
    from scripts.perf.tool_call_census import markdown_report

    calls = [
        _call("plan_brief", 0),
        _call("put_sessions", 1, "refused_stale_brief", "STALE_BRIEF"),
        _call("put_sessions", 2),
        *[_call("plan_session", 3 + n) for n in range(3)],
        _call("put_sessions", 600, "error", family="claude-code"),
    ]

    text = markdown_report(_report([calls]))

    assert "the last 7 days" in text and "### Athlete 1" in text
    assert "| claude-ai | 6 | 1 | 6 |" in text and "| claude-code | 1 | 1 | 1 |" in text
    assert "| `put_sessions` | `STALE_BRIEF` | 1 | 3 |" in text  # failures: one of its three calls
    assert "| `put_sessions` | `error` | 1 | 1 | 0 | 0 | n/a |" in text  # retries: the abandoned first
    assert "| `put_sessions` | `athlete_overview` | 2 | 2 |" in text  # skipped reads
    assert "| `plan_session` | 1 | 3 |" in text  # repeats
    assert "`sync_now`" in text  # unused
    assert not ISO_DATE.search(text) and not CLOCK_TIME.search(text)


def test_the_markdown_report_renders_an_empty_window():
    from scripts.perf.tool_call_census import markdown_report

    assert "No plugin calls in the window." in markdown_report(_report([[]]))
    assert "No plugin calls from chatgpt in the window." in markdown_report(_report([[]], families=["chatgpt"]))
    assert "No athletes." in markdown_report(_report([]))
    for text in (markdown_report(_report([[]])), markdown_report(_report([]))):
        assert not ISO_DATE.search(text) and not CLOCK_TIME.search(text)


def test_the_census_reads_each_athletes_confusion_and_prints_it_as_markdown(monkeypatch, capsys):
    import scripts.perf.tool_call_census as script

    first, second = sorted([provision_user("census-confusion-a@example.invalid", name="A"),
                            provision_user("census-confusion-b@example.invalid", name="B")])
    rows = [  # (tool, outcome, code, caller, family, minutes back)
        ("plan_brief", "ok", None, "mcp", "claude-ai", 50),
        ("put_sessions", "refused_stale_brief", "STALE_BRIEF", "mcp", "claude-ai", 45),
        ("put_sessions", "ok", None, "mcp", "claude-ai", 44),
        ("put_plan_items", "refused", "STALE_ITEM", "mcp", "claude-code", 40),
        ("plan_items", "ok", None, "cli", None, 39),  # the command line's: never counted
        ("plan_week", "ok", None, "mcp", "claude-ai", 60 * 24 * 8),  # outside 7 days
    ]
    with use_athlete(first), open_session() as s:
        s.add_all([ToolCall(tool=tool, duration_ms=10, outcome=outcome, caller=caller, client_family=family,
                            refusal_code=code, called_at=NOW - dt.timedelta(minutes=back))
                   for tool, outcome, code, caller, family, back in rows])
    _calls(second, [("plan_audit", 10, "ok", 1)])  # no family stored: it reads "unknown"

    out = _census(monkeypatch, capsys, "--days", "7", "--gap", "20")

    assert (out["gap_minutes"], out["families"]) == (20, None)
    mine = out["athletes"][0]["confusion"]
    assert mine["families"] == {"claude-ai": {"calls": 3, "visits": 1, "median_calls_per_visit": 3},
                                "claude-code": {"calls": 1, "visits": 1, "median_calls_per_visit": 1}}
    assert [(r["tool"], r["code"], r["recovered"], r["abandoned"]) for r in mine["retries"]] == [
        ("put_plan_items", "STALE_ITEM", 0, 1), ("put_sessions", "STALE_BRIEF", 1, 0)]
    assert "plan_items" in mine["unused"] and "plan_week" in mine["unused"]
    assert out["athletes"][1]["confusion"]["families"] == {
        "unknown": {"calls": 1, "visits": 1, "median_calls_per_visit": 1}}

    only = _census(monkeypatch, capsys, "--days", "7", "--family", "claude-code")
    assert only["families"] == ["claude-code"]
    assert list(only["athletes"][0]["confusion"]["families"]) == ["claude-code"]
    assert only["athletes"][1]["confusion"]["visits"]["count"] == 0
    assert only["athletes"][0]["writes"] == out["athletes"][0]["writes"]  # writes stay every family's

    assert script.main(["--days", "7", "--markdown"]) == 0
    text = capsys.readouterr().out
    assert "### Athlete 1" in text and "### Athlete 2" in text and "`STALE_BRIEF`" in text
    assert not ISO_DATE.search(text) and not CLOCK_TIME.search(text)
    assert "@" not in text and str(first) not in text and str(second) not in text
