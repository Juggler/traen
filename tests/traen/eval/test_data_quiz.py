"""The data quiz's own parts (``scripts/eval/data_quiz.py``): the tasks and their windows, the answer's extraction,
every check's tolerance, the call path's diagnostics, the offered tools, the tool loop and the expected answers.

No model runs: the loop drives an injected client that answers the SDK's own response types, and a tool runner
given by hand. The expected answers are read on seeded rows of the test database, over the census's read-only
connection, as the live quiz reads production's.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
from zoneinfo import ZoneInfo

import anyio
import pytest
from anthropic.types import Message, TextBlock, ThinkingBlock, ToolUseBlock
from anthropic.types import Usage as ApiUsage

from scripts.eval import data_quiz as dq

# The default runner reaches /mcp's handler and the expected answers read as one athlete: both run in the server's
# tenancy mode, where an unscoped path fails instead of reading the default athlete.
pytestmark = pytest.mark.fail_closed

TODAY = dt.date(2026, 12, 1)  # a Tuesday; last week is 2026-W48
W = dq.windows(TODAY)
CPH = ZoneInfo("Europe/Copenhagen")


def _task(task_id: str) -> dq.Task:
    return dq.fill(next(t for t in dq.load_tasks() if t.id == task_id), W)


# ── the tasks and their windows ──────────────────────────────────────────────


def test_the_closing_instruction_says_what_the_shape_leaves_open():
    zones, peak = _task("zones_vs_plan"), _task("peak_load_week")
    assert zones.answer_note and dq.user_message(zones).endswith(f". {zones.answer_note}")
    assert dq.user_message(peak).endswith("}.")  # no note


def test_every_task_has_its_answer_model_expected_builder_and_checker():
    tasks = dq.load_tasks()
    ids = [t.id for t in tasks]
    assert len(ids) == len(set(ids)) == 5
    assert set(ids) == set(dq.ANSWER_MODELS) == set(dq.EXPECTED) == set(dq.CHECKERS)
    for task in tasks:
        assert set(task.answer_shape) == set(dq.ANSWER_MODELS[task.id].model_fields), task.id
        assert task.ideal and task.checks


def test_every_path_reads_with_arguments_its_tool_accepts_and_every_named_tool_is_offered():
    from traen.app.mcp.toolspec import validated_arguments

    offered = dict(dq.offered_tools())
    for task in dq.load_tasks():
        filled = dq.fill(task, W)
        for path in filled.paths():
            for call in path:
                validated_arguments(offered[call.tool], call.arguments)  # raises on a wrong argument
        assert set(filled.relevant) <= set(offered), task.id
        assert "{" not in json.dumps([filled.question, [c.text for c in filled.checks], filled.unchecked])


def test_the_windows_for_a_fixed_today():
    assert W == {
        "today": "2026-12-01",
        "last_week": "2026-W48", "last_week_monday": "2026-11-23", "last_week_sunday": "2026-11-29",
        "month": "2026-11", "month_name": "November 2026", "month_first": "2026-11-01", "month_last": "2026-11-30",
        "previous_month": "2026-10", "previous_month_name": "October 2026", "previous_month_first": "2026-10-01",
        "previous_month_last": "2026-10-31",
        "eight_weeks_since": "2026-10-05", "eight_weeks_until": "2026-11-29",
    }
    assert _task("monthly_hours").question.startswith("How many hours did I train in each sport in November 2026")


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        # 2026 has 53 ISO weeks: the week of 28 December is W53 and ends in 2027.
        (dt.date(2027, 1, 5), {"last_week": "2026-W53", "last_week_monday": "2026-12-28",
                               "last_week_sunday": "2027-01-03", "month": "2026-12", "month_name": "December 2026",
                               "month_last": "2026-12-31", "previous_month": "2026-11",
                               "previous_month_first": "2026-11-01", "eight_weeks_since": "2026-11-09",
                               "eight_weeks_until": "2027-01-03"}),
        (dt.date(2027, 1, 1), {"last_week": "2026-W52", "last_week_monday": "2026-12-21",
                               "last_week_sunday": "2026-12-27", "month": "2026-12", "previous_month": "2026-11",
                               "eight_weeks_since": "2026-11-02", "eight_weeks_until": "2026-12-27"}),
        (dt.date(2027, 2, 1), {"month": "2027-01", "previous_month": "2026-12", "previous_month_first": "2026-12-01",
                               "previous_month_last": "2026-12-31", "month_name": "January 2027",
                               "previous_month_name": "December 2026"}),
    ],
    ids=["W53-across-the-year", "new-years-day", "january-against-december"],
)
def test_the_windows_across_a_year_boundary(today, expected):
    w = dq.windows(today)
    assert {key: w[key] for key in expected} == expected


# ── the answer ───────────────────────────────────────────────────────────────


def test_the_last_json_block_is_the_answer():
    text = 'First a draft:\n```json\n{"week": "2026-W47"}\n```\nThen the answer.\n```JSON\n{"week": "2026-W48"}\n```'
    assert dq.extract_json(text) == {"week": "2026-W48"}
    assert dq.extract_json('```json\n{"a": 1}\n```\n```json\n{"a": \n```') is None  # a broken last block
    assert dq.extract_json("no block here: {\"a\": 1}") is None
    assert dq.extract_json('```\n{"a": 1}\n```') is None  # a fence must say json
    good = '```json\n{"week": "2026-W43", "load": "412.5", "average_load": 300, "note": "x"}\n```'
    assert dq.parse_answer("peak_load_week", good) == dq.PeakAnswer(week="2026-W43", load=412.5, average_load=300)
    assert dq.parse_answer("peak_load_week", '```json\n{"week": "2026-W43"}\n```') is None  # a field missing
    assert dq.parse_answer("peak_load_week", '```json\n[1, 2]\n```') is None


# ── the checks ───────────────────────────────────────────────────────────────

ZONES = {
    "week": "2026-W48",
    "sports_with_zone_time": ["bike", "run"],
    "activities": [
        {"id": "a", "date": "2026-11-24", "sport": "run", "minutes": 40, "heart_rate": {"Z1": 10.0, "Z2": 30.0},
         "power": {}},
        {"id": "b", "date": "2026-11-26", "sport": "run", "minutes": 20, "heart_rate": {"Z2": 20.0}, "power": {}},
        {"id": "c", "date": "2026-11-25", "sport": "bike", "minutes": 60, "heart_rate": {"Z1": 5.0},
         "power": {"Z2": 50.0, "Z3": 10.0}},
    ],
}


def _zones(*rows, week="2026-W48") -> dq.ZonesAnswer:
    return dq.ZonesAnswer(week=week, zones=[
        dq.ZoneRow(sport=s, metric=m, zone=z, planned_min=None, actual_min=a) for s, m, z, a in rows])


def test_zone_minutes_are_some_activities_stored_time_within_a_minute_or_three_percent():
    both_runs = _zones(("run", "heart_rate", "Z1", 10), ("running", "HR", "zone 2", 50.5),
                       ("bike", "power", "Z2", 50), ("bike", "power", "3", 10), ("run", "pace", "Z2", 45))
    assert dq.check_zones(both_runs, ZONES) == {"week": True, "every_sport_present": True,
                                                "zone_minutes_are_stored_time": True}
    one_run = _zones(("run", "heart_rate", "Z1", 10), ("run", "heart_rate", "Z2", 30), ("bike", "power", "Z2", 50.9),
                     ("bike", "power", "Z3", 10))
    assert dq.check_zones(one_run, ZONES)["zone_minutes_are_stored_time"]  # a run read on pace leaves the other out
    off = _zones(("run", "heart_rate", "Z1", 10), ("run", "heart_rate", "Z2", 52), ("bike", "power", "Z2", 50))
    assert not dq.check_zones(off, ZONES)["zone_minutes_are_stored_time"]  # 2 min off 50: beyond max(1, 1.5)
    stray = _zones(("bike", "heart_rate", "Z4", 6), ("run", "heart_rate", "Z1", 10), ("run", "heart_rate", "Z2", 30))
    assert not dq.check_zones(stray, ZONES)["zone_minutes_are_stored_time"]  # no bike stored Z4 time
    no_bike = _zones(("run", "heart_rate", "Z1", 10), ("run", "heart_rate", "Z2", 30), week="2026-11-23")
    assert dq.check_zones(no_bike, ZONES) == {"week": True, "every_sport_present": False,
                                              "zone_minutes_are_stored_time": True}
    assert not dq.check_zones(_zones(week="2026-W47"), ZONES)["week"]


SESSIONS = {
    "week": "2026-W48",
    "sessions": [
        {"id": "s1", "date": "2026-11-24", "sport": "run", "planned_min": 50.0, "status": "done", "done_sport": "run",
         "actual_min": 52.0},
        {"id": "s2", "date": "2026-11-25", "sport": "bike", "planned_min": 60.0, "status": "changed",
         "done_sport": "bike", "actual_min": 90.0},
        {"id": "s3", "date": "2026-11-26", "sport": "run", "planned_min": 40.0, "status": "missed",
         "done_sport": None, "actual_min": None},
        {"id": "s4", "date": "2026-11-28", "sport": "run", "planned_min": 100.0, "status": "either",
         "done_sport": "run", "actual_min": 85.0},
        {"id": "s5", "date": "2026-11-29", "sport": "bike", "planned_min": 60.0, "status": "changed",
         "done_sport": "run", "actual_min": 60.0},
    ],
}
NAMED = [("2026-11-25", "cycling", "modified", 60, 94), ("2026-11-26", "run", "missed", 40, 0),
         ("2026-11-29", "run", "changed", 60, 60)]


def _sessions(*rows) -> dq.SessionsAnswer:
    return dq.SessionsAnswer(week="2026-W48", sessions=[
        dq.SessionRow(date=d, sport=s, status=st, planned_min=p, actual_min=a) for d, s, st, p, a in rows])


def test_off_plan_sessions_named_and_nothing_invented_or_done_called_missed():
    right = {"missed_named": True, "changed_named": True, "named_are_real": True, "minutes_match": True}
    assert dq.check_sessions(_sessions(*NAMED), SESSIONS) == right
    assert dq.check_sessions(_sessions(*NAMED, ("2026-11-28", "run", "changed", 100, 85)), SESSIONS) == right
    # Done within 10 % of its minutes, named changed: a difference the minutes do not show (the live run of
    # 2026-12-01 named two strength sessions with fewer sets logged than planned) is the athlete's to call.
    assert dq.check_sessions(_sessions(*NAMED, ("2026-11-24", "run", "changed", 50, 52)), SESSIONS) == right
    done_missed = dq.check_sessions(_sessions(*NAMED, ("2026-11-24", "run", "missed", 50, 0)), SESSIONS)
    assert done_missed["named_are_real"] is False  # it was done
    unplanned = dq.check_sessions(_sessions(*NAMED, ("2026-11-27", "run", "changed", 30, 45)), SESSIONS)
    assert unplanned["named_are_real"] is False  # the plan holds no such session
    assert dq.check_sessions(_sessions(*NAMED[:1], NAMED[2]), SESSIONS)["missed_named"] is False
    as_changed = [NAMED[0], ("2026-11-26", "run", "changed", 40, 0), NAMED[2]]
    assert dq.check_sessions(_sessions(*as_changed), SESSIONS)["missed_named"] is False
    long_by_more = [("2026-11-25", "bike", "changed", 60, 95), *NAMED[1:]]
    assert dq.check_sessions(_sessions(*long_by_more), SESSIONS)["minutes_match"] is False  # 5.6 % off 90
    missed_with_time = [NAMED[0], ("2026-11-26", "run", "missed", 40, 30), NAMED[2]]
    assert dq.check_sessions(_sessions(*missed_with_time), SESSIONS)["minutes_match"] is False


MONTHS = {"months": {"2026-10": {"run": 10.0}, "2026-11": {"run": 20.0, "bike": 1.0}}}


def _months(months: dict) -> dq.MonthsAnswer:
    return dq.MonthsAnswer(months=months)


def test_monthly_hours_within_a_third_of_an_hour_or_three_percent():
    right = {"months_present": True, "hours_match": True}
    answer = {"2026-10": {"run": 10.29}, "November 2026": {"run_h": 20.55, "Cycling": 1.0, "total": 21.55,
                                                           "bike_in_h": 0.5, "swim": 0.2}}
    assert dq.check_months(_months(answer), MONTHS) == right
    assert dq.check_months(_months({"2026-10": {"run": 10.31}, "2026-11": {"run": 20, "bike": 1}}), MONTHS) == {
        "months_present": True, "hours_match": False}
    invented = {"2026-10": {"run": 10}, "2026-11": {"run": 20, "bike": 1, "swim": 0.5}}
    assert dq.check_months(_months(invented), MONTHS)["hours_match"] is False
    no_bike = {"2026-10": {"run": 10}, "2026-11": {"run": 20}}
    assert dq.check_months(_months(no_bike), MONTHS)["hours_match"] is False
    assert dq.check_months(_months({"2026-11": {"run": 20, "bike": 1}}), MONTHS)["months_present"] is False


RUNS = {"runs": [
    {"id": "r1", "date": "2026-10-20", "km": 21.1, "minutes": 110.0},
    {"id": "r2", "date": "2026-10-05", "km": 18.0, "minutes": 100.0},
    {"id": "r3", "date": "2026-11-24", "km": 15.0, "minutes": 80.0},
    {"id": "r4", "date": "2026-11-10", "km": 14.97, "minutes": 79.0},
    {"id": "r5", "date": "2026-11-03", "km": 12.0, "minutes": 60.0},
]}


def _runs(*rows) -> dq.RunsAnswer:
    return dq.RunsAnswer(runs=[dq.RunRow(date=d, km=k, minutes=m) for d, k, m in rows])


def test_the_three_longest_runs_a_tie_with_the_third_standing_in():
    right = {"dates_match": True, "km_match": True, "minutes_match": True}
    top = [("2026-10-20", 21.2, 111), ("2026-10-05", 18.0, 100), ("2026-11-24", 15.0, 80)]
    assert dq.check_runs(_runs(*top), RUNS) == right
    assert dq.check_runs(_runs(*top[:2], ("2026-11-10", 14.97, 79)), RUNS) == right  # tied within 0.05 km
    assert dq.check_runs(_runs(*top[:2], ("2026-11-03", 12.0, 60)), RUNS) == {
        "dates_match": False, "km_match": True, "minutes_match": True}
    assert dq.check_runs(_runs(*top[:2]), RUNS)["dates_match"] is False
    assert dq.check_runs(_runs(("2026-10-20", 21.25, 110), *top[1:]), RUNS)["km_match"] is False
    assert dq.check_runs(_runs(("2026-10-20", 21.1, 111.5), *top[1:]), RUNS)["minutes_match"] is False
    assert dq.check_runs(_runs(("2026-10-21", 21.1, 110), *top[1:]), RUNS) == {
        "dates_match": False, "km_match": False, "minutes_match": False}
    assert dq.check_runs(_runs(), {"runs": []}) == right


PEAK = {"weeks": [], "peak_weeks": ["2026-W43"], "peak_load": 150.0, "average_load": 53.75}


def test_the_peak_week_and_the_average_within_three_percent():
    right = {"week": True, "load": True, "average_load": True}
    assert dq.check_peak(dq.PeakAnswer(week="2026-W43", load=154, average_load=55.3), PEAK) == right
    assert dq.check_peak(dq.PeakAnswer(week="2026-10-19/2026-10-25", load=150, average_load=53.75), PEAK) == right
    assert dq.check_peak(dq.PeakAnswer(week="2026-W43", load=155, average_load=55.5), PEAK) == {
        "week": True, "load": False, "average_load": False}
    assert dq.check_peak(dq.PeakAnswer(week="2026-W44", load=150, average_load=53.75), PEAK)["week"] is False


# ── the call path: a diagnostic beside the answer ─────────────────────────────


def _call(tool: str, arguments: dict | None = None, *, error: str | None = None) -> dq.CallRecord:
    return dq.CallRecord(tool=tool, arguments=arguments or {}, is_error=error is not None,
                         error_code=dq.error_code(error) if error else None, output_chars=100, seconds=0.1)


RUN_ARGS = {"sport": "run", "since": "2026-10-05", "until": "2026-11-29", "limit": 100}


def test_the_ideal_path_with_its_arguments_and_with_others():
    task = _task("longest_runs")
    hit = dq.score_path(task, [_call("recent_activities", RUN_ARGS)], True, W)
    assert hit == dq.PathScore(calls=1, ideal_count=1, extra=0, path="ideal", path_arguments=True, wasted=[],
                               missing=[], failed=[])
    wider = {"sport": "run", "since": "2026-09-01", "until": "2026-11-30", "limit": 200}
    assert dq.score_path(task, [_call("recent_activities", wider)], True, W).path_arguments is True
    late = dict(RUN_ARGS, since="2026-10-12")
    narrow = dq.score_path(task, [_call("recent_activities", late)], True, W)
    assert (narrow.path, narrow.path_arguments) == ("ideal", False)
    assert dq.score_path(task, [_call("recent_activities", dict(RUN_ARGS, limit=20))], True, W).path_arguments is False
    weekly = dq.score_path(_task("zones_vs_plan"), [_call("week_review", {"iso_week": "2026-W48", "detail": "true"})],
                           True, W)
    assert (weekly.path, weekly.path_arguments) == ("ideal", True)  # "last" is last week by its label too


def test_an_alternative_path_and_its_extra_call():
    task = _task("sessions_off_plan")
    calls = [_call("plan_week", {"start": "2026-11-23", "end": "2026-11-29"}),
             _call("recent_activities", {"since": "2026-11-23", "until": "2026-11-29"})]
    score = dq.score_path(task, calls, True, W)
    assert (score.path, score.path_arguments, score.ideal_count, score.extra) == ("alternative 1", True, 1, 1)


def test_wasted_calls_are_tools_off_every_path_and_exact_repeats():
    task = _task("longest_runs")
    calls = [_call("recent_activities", RUN_ARGS), _call("recent_activities", dict(RUN_ARGS)),
             _call("wellness", {}), _call("activity_detail", {"activity_key": "1"})]
    score = dq.score_path(task, calls, True, W)
    assert score.wasted == ["recent_activities (repeat)", "wellness"]  # activity_detail is relevant
    assert (score.calls, score.extra) == (4, 3)


def test_missing_tools_are_reported_only_beside_a_wrong_answer():
    task = _task("sessions_off_plan")
    calls = [_call("plan_week", {"start": "2026-11-23", "end": "2026-11-29"})]
    wrong = dq.score_path(task, calls, False, W)
    assert (wrong.path, wrong.missing) == ("none", ["recent_activities"])  # the closest path: the alternative
    assert dq.score_path(task, calls, True, W).missing == []
    assert dq.score_path(task, [], False, W).missing == ["week_review"]


def test_failed_calls_by_the_code_on_their_first_line():
    assert dq.error_code("ERROR: invalid arguments for plan_week: 1 validation error\nstart ...") == "INVALID_ARGUMENTS"
    assert dq.error_code("ERROR: STALE_BRIEF: read the brief again") == "STALE_BRIEF"
    assert dq.error_code("ERROR: database error (InsufficientPrivilege, SQLSTATE 42501)") == "SQLSTATE_42501"
    assert dq.error_code("ERROR: no activity 7 on file") == "ERROR"
    calls = [_call("recent_activities", {"since": "x"}, error="ERROR: invalid arguments for recent_activities: x"),
             _call("recent_activities", RUN_ARGS)]
    score = dq.score_path(_task("longest_runs"), calls, True, W)
    assert (score.failed, score.path, score.path_arguments) == (["INVALID_ARGUMENTS"], "ideal", True)


def test_the_verdict_is_the_answer_and_the_path_stands_beside_it():
    task = _task("peak_load_week")
    run = dq.Run(task=task.id, run=1, stop="end_turn", finished=True,
                 answer_text='```json\n{"week": "2026-W43", "load": 150, "average_load": 53.75}\n```',
                 calls=[_call("wellness"), _call("training_load", {"days": 56, "granularity": "week"})], turns=3,
                 seconds=4.0, usage=dq.Usage(), system="s", messages=[])
    score = dq.score_run(task, run, PEAK, W)
    assert score.answer_right is True and score.path.wasted == ["wellness"]
    assert score.verdict == "RIGHT; path: 2 calls, ideal 1 (ideal); wasted wellness"
    unfinished = dq.score_run(task, run.model_copy(update={"finished": False, "stop": "call_cap"}), PEAK, W)
    assert unfinished.answer_right is False and unfinished.verdict.startswith("UNFINISHED (call_cap)")
    wrong = dq.score_run(task, run.model_copy(update={"answer_text": run.answer_text.replace("150", "170")}), PEAK, W)
    assert wrong.verdict.startswith("WRONG (load)")
    unparsed = dq.score_run(task, run.model_copy(update={"answer_text": "about 150"}), PEAK, W)
    assert (unparsed.parsed, unparsed.checks) == (False, {"week": False, "load": False, "average_load": False})


# ── the offered tools ────────────────────────────────────────────────────────


def test_the_offered_tools_are_the_published_reads_but_the_left_out_each_as_mcp_publishes_it():
    from traen.app import tools
    from traen.app.mcp.server import published_tools

    published = {t.name: (t.description, t.inputSchema) for t in published_tools()}
    definitions = dq.tool_definitions()
    names = [d["name"] for d in definitions]
    reads = {name for name, fn in tools.iter_tools() if tools.is_read_only(fn)}
    assert set(dq.LEFT_OUT) <= reads
    assert set(names) == reads - set(dq.LEFT_OUT) and len(names) == len(set(names))
    assert all(tools.is_read_only(fn) for _, fn in dq.offered_tools())
    for definition in definitions:
        assert set(definition) == {"name", "description", "input_schema"}
        assert (definition["description"], definition["input_schema"]) == published[definition["name"]]


# ── the loop ─────────────────────────────────────────────────────────────────


def _message(*blocks, stop_reason: str = "tool_use") -> Message:
    return Message(id="msg_1", type="message", role="assistant", model="claude-sonnet-5-5", content=list(blocks),
                   stop_reason=stop_reason, stop_sequence=None,
                   usage=ApiUsage(input_tokens=100, output_tokens=50, cache_read_input_tokens=800,
                                  cache_creation_input_tokens=200))


class _Client:
    """An injected Anthropic client: records each ``messages.create`` and answers ``reply(n)`` for the n-th."""

    def __init__(self, reply):
        self.calls: list[dict] = []
        outer = self

        class _Messages:
            async def create(inner, **kwargs):  # noqa: N805 — the SDK's own method shape
                outer.calls.append(copy.deepcopy(kwargs))
                return reply(len(outer.calls))

        self.messages = _Messages()


THINKING = ThinkingBlock(type="thinking", thinking="", signature="sig-1")
ANSWER = '```json\n{"week": "2026-W43", "load": 150, "average_load": 53.75}\n```'


def _take(task, client, runner, **kwargs):
    return anyio.run(lambda: dq.take(task, today=TODAY, subject="quiz@example.invalid", run_tool=runner,
                                     definitions=dq.tool_definitions(), client=client, **kwargs))


def _runner(answers: dict[str, dq.ToolOutput], seen: list):
    async def run(name, arguments):
        seen.append((name, arguments))
        return answers.get(name, dq.ToolOutput("ERROR: NOT_HERE: no such tool", True))

    return run


def test_the_loop_runs_the_call_hands_back_the_turn_unchanged_and_ends_on_the_answer():
    use = ToolUseBlock(type="tool_use", id="toolu_1", name="training_load",
                       input={"days": 56, "granularity": "week"})
    replies = {1: _message(THINKING, TextBlock(type="text", text="Reading the load."), use),
               2: _message(TextBlock(type="text", text=f"Week 43.\n{ANSWER}"), stop_reason="end_turn")}
    client = _Client(lambda n: replies[n])
    seen: list = []
    run = _take(_task("peak_load_week"), client, _runner({"training_load": dq.ToolOutput('{"rows": []}', False)}, seen))

    assert seen == [("training_load", {"days": 56, "granularity": "week"})]
    assert (run.finished, run.stop, run.turns) == (True, "end_turn", 2)
    (call,) = run.calls
    assert (call.tool, call.is_error, call.output_chars) == ("training_load", False, len('{"rows": []}'))
    assert dq.parse_answer("peak_load_week", run.answer_text) is not None

    first, second = client.calls
    assert first["system"][0]["text"] == dq.system_prompt(TODAY) == (
        "Today is Tuesday, 2026-12-01 in the athlete's time zone. You are Claude, talking with an endurance athlete "
        "whose training runs through traen; traen's tools are attached.")
    assert [t["name"] for t in first["tools"]] == [d["name"] for d in dq.tool_definitions()]
    assert first["messages"][0]["content"][0]["text"].startswith(_task("peak_load_week").question)
    assert "tool_choice" not in first
    assert second["messages"][1] == {"role": "assistant", "content": [
        {"type": "thinking", "thinking": "", "signature": "sig-1"},
        {"type": "text", "text": "Reading the load."},
        {"type": "tool_use", "id": "toolu_1", "name": "training_load", "input": {"days": 56, "granularity": "week"}},
    ]}
    (result,) = second["messages"][2]["content"]
    assert (result["type"], result["tool_use_id"], result["content"]) == ("tool_result", "toolu_1", '{"rows": []}')
    assert "is_error" not in result
    assert (run.usage.requests, run.usage.input_tokens, run.usage.cache_read_tokens) == (2, 200, 1600)
    assert run.usage.cost_usd > 0


def test_an_error_result_goes_back_flagged_with_its_code_recorded():
    use = ToolUseBlock(type="tool_use", id="toolu_9", name="plan_brief", input={})
    replies = {1: _message(use), 2: _message(TextBlock(type="text", text=ANSWER), stop_reason="end_turn")}
    client = _Client(lambda n: replies[n])
    run = _take(_task("peak_load_week"), client, _runner({}, []))
    assert (run.calls[0].is_error, run.calls[0].error_code) == (True, "NOT_HERE")
    assert client.calls[1]["messages"][2]["content"][0]["is_error"] is True


def test_the_call_cap_ends_the_run_unfinished():
    def reply(n):
        return _message(ToolUseBlock(type="tool_use", id=f"toolu_{n}", name="wellness", input={"days": n}))

    client = _Client(reply)
    run = _take(_task("peak_load_week"), client, _runner({"wellness": dq.ToolOutput("{}", False)}, []), max_calls=2)
    assert (run.finished, run.stop, len(run.calls), len(client.calls)) == (False, "call_cap", 2, 3)
    assert dq.score_run(_task("peak_load_week"), run, PEAK, W).verdict.startswith("UNFINISHED (call_cap)")


def test_a_turn_the_model_did_not_end_itself_is_unfinished():
    client = _Client(lambda n: _message(TextBlock(type="text", text=ANSWER), stop_reason="refusal"))
    run = _take(_task("peak_load_week"), client, _runner({}, []))
    assert (run.finished, run.stop) == (False, "refusal")


def test_a_since_argument_with_a_time_covers_its_day():
    assert dq.arguments_cover({"since": "2026-10-05T00:00:00"}, {"since": "2026-10-05"}, W)


def test_a_failed_turn_ends_the_run_with_its_type_only():
    def reply(n):
        raise RuntimeError("upstream said: secret-text")

    run = _take(_task("peak_load_week"), _Client(reply), _runner({}, []))
    assert run.finished is False
    assert run.stop == "model turn failed: RuntimeError, SQLSTATE none"


def test_a_whole_quiz_run_writes_its_transcripts_and_reports_k_of_n(tmp_path):
    replies = [_message(TextBlock(type="text", text=ANSWER), stop_reason="end_turn"),
               _message(TextBlock(type="text", text=ANSWER.replace("150", "200")), stop_reason="end_turn")]
    client = _Client(lambda n: replies[n - 1])
    task = _task("peak_load_week")
    scores = anyio.run(lambda: dq.run_all([task], {task.id: PEAK}, W, today=TODAY, subject="quiz@example.invalid",
                                          run_tool=_runner({}, []), repeat=2, model=dq.DEFAULT_MODEL,
                                          effort=dq.DEFAULT_EFFORT, max_tokens=dq.DEFAULT_MAX_TOKENS,
                                          max_calls=dq.DEFAULT_MAX_CALLS, out=tmp_path, client=client))
    assert [s.answer_right for s in scores[task.id]] == [True, False]
    assert sorted(p.name for p in (tmp_path / "transcripts").iterdir()) == ["peak_load_week-1.json",
                                                                          "peak_load_week-2.json"]
    report = dq.build_report([task], scores, model=dq.DEFAULT_MODEL, effort="medium", max_tokens=8000, max_calls=12,
                             repeat=2, today="2026-12-01", athlete_today="2026-12-01", offered=[("x", 10)],
                             data_notes={"activities": 3})
    (task_report,) = report.tasks
    assert (task_report.right, task_report.runs, task_report.median["calls"]) == (1, 2, 0)
    assert (task_report.total["turns"], task_report.total["input_tokens"], "extra" in task_report.total) == (
        2, 200, False)
    assert (report.right, report.runs, report.usage.requests) == (1, 2, 2)
    markdown = dq.render_markdown(report)
    assert "**Answers right: 1 of 2 runs.**" in markdown and "| peak_load_week | 1/2 | 1 |" in markdown


# ── the command's refusals ───────────────────────────────────────────────────


def test_the_out_folder_must_lie_outside_the_repository(tmp_path):
    assert dq.outside_repository(dq.REPO / "scratch") is None
    assert dq.outside_repository(dq.REPO) is None
    assert dq.outside_repository(tmp_path / "quiz") == (tmp_path / "quiz").resolve()


@pytest.mark.parametrize(
    ("argv", "env", "says"),
    [
        ([], {}, "--out DIR is required"),
        (["--out", str(dq.REPO / "quiz-out")], {}, "outside the repository"),
        (["--out", "{tmp}"], {"ANTHROPIC_BASE_URL": "http://proxy"}, "ANTHROPIC_BASE_URL is set"),
        (["--out", "{tmp}", "--subject", "a@example.invalid"], {"ANTHROPIC_API_KEY": ""}, "ANTHROPIC_API_KEY"),
        (["--out", "{tmp}", "--tasks", "nope"], {}, "no task nope"),
        (["--out", "{tmp}", "--subject", "a@example.invalid", "--effort", "none"], {"ANTHROPIC_API_KEY": "k"},
         "effort"),
        (["--out", "{tmp}", "--subject", "a@example.invalid", "--model", "openai:gpt-5.6-terra"],
         {"ANTHROPIC_API_KEY": "k"}, "Anthropic models only"),
    ],
    ids=["no-out", "out-in-repo", "base-url", "no-key", "unknown-task", "effort-refused", "not-anthropic"],
)
def test_the_command_refuses_before_reading_or_spending(argv, env, says, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert dq.main([a.replace("{tmp}", str(tmp_path / "out")) for a in argv]) == 2
    assert says in capsys.readouterr().err


def test_the_dry_run_reads_nothing_and_fills_every_task(capsys):
    assert dq.main(["--dry-run", "--today", "2026-12-01"]) == 0
    out = capsys.readouterr().out
    assert "recent_activities" in out and "plan_brief: reads the plan's items" in out
    assert 'training_load {"days": 56, "granularity": "week"}' in out
    assert "in November 2026, and how does that compare with October 2026?" in out


# ── the expected answers, on stored rows ─────────────────────────────────────

SUBJECT = "data-quiz@example.invalid"
RUN_1, RIDE, RUN_2 = "s_quiz000001", "s_quiz000002", "s_quiz000003"


def _seed() -> None:
    from tests.traen.activity_fixtures import add_activity
    from tests.traen.audit_yaml import endurance_session, week_yaml
    from tests.traen.plan_seed import seed_week
    from traen.coach.athlete import set_athlete_timezone
    from traen.db.context import use_athlete
    from traen.db.session import open_session
    from traen.db.tenancy import provision_user
    from traen.enums import SportType

    athlete = provision_user(SUBJECT)
    with use_athlete(athlete), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    with use_athlete(athlete):
        seed_week(week_yaml("2026-W48", [
            endurance_session(sport="run", day="tue", minutes=50, workout_type="easy", sid=RUN_1),
            endurance_session(sport="bike", day="wed", minutes=60, workout_type="endurance", sid=RIDE),
            endurance_session(sport="run", day="thu", minutes=40, workout_type="easy", sid=RUN_2),
        ]))

    def at(*parts) -> dt.datetime:
        return dt.datetime(*parts, tzinfo=CPH)

    with use_athlete(athlete), open_session() as s:
        # Last week: the Tuesday run, linked and on time; the Wednesday ride, unlinked and half again as long.
        add_activity(s, at(2026, 11, 24, 7, 0), minutes=52, distance_km=10.0, load_score=60.0,
                     zone_distribution={"Z1": 12.0, "Z2": 40.0}, planned_session_id=RUN_1)
        add_activity(s, at(2026, 11, 25, 18, 0), sport=SportType.BIKE, minutes=90, distance_km=40.0, load_score=80.0,
                     zone_distribution={"z2": 85.0}, power_zone_distribution={"Z2": 70.0, "Z3": 20.0})
        # A self-report a device row superseded, whose result was left behind: never counted.
        add_activity(s, at(2026, 11, 26, 12, 0), minutes=120, distance_km=25.0, load_score=200.0,
                     planned_session_id=RUN_2, provider="manual", generated_by="manual",
                     raw_fields={"superseded_by": "7300000099"})
        # Local Monday 30 November at 00:30 is Sunday 29 November in UTC: this week, not last; November.
        add_activity(s, at(2026, 11, 30, 0, 30), minutes=150, distance_km=30.0, load_score=300.0)
        # Local Sunday 1 November at 00:30 is 31 October in UTC: November, and the eight weeks' W44.
        add_activity(s, at(2026, 11, 1, 0, 30), sport=SportType.SWIM, minutes=60, distance_km=2.0, load_score=40.0)
        # Local Monday 5 October at 00:30 is 4 October in UTC: the eight weeks' first day.
        add_activity(s, at(2026, 10, 5, 0, 30), minutes=100, distance_km=18.0, load_score=100.0)
        add_activity(s, at(2026, 10, 20, 8, 0), minutes=110, distance_km=21.1, load_score=150.0)
        # October, before the eight weeks.
        add_activity(s, at(2026, 10, 1, 8, 0), minutes=95, distance_km=19.0, load_score=90.0)


def test_the_expected_answers_are_read_from_the_stored_rows():
    from scripts.census_db import read_only_engine

    _seed()
    engine = read_only_engine(os.environ["DATABASE_URL"])  # the test database (conftest forces it)
    try:
        expected, meta = dq.expected_answers(engine, SUBJECT, list(dq.EXPECTED), TODAY)
        with pytest.raises(LookupError):
            dq.expected_answers(engine, "nobody@example.invalid", ["longest_runs"], TODAY)
    finally:
        engine.dispose()

    assert meta["windows"] == W
    assert meta["notes"] == {"activities": 7, "planned_sessions_last_week": 3, "superseded_results_left": 1,
                             "planned_sessions_without_a_day": 0}

    zones = expected["zones_vs_plan"]
    assert (zones["week"], zones["sports_with_zone_time"]) == ("2026-W48", ["bike", "run"])
    assert zones["stored_totals"] == {"run": {"heart_rate": {"Z1": 12.0, "Z2": 40.0}},
                                      "bike": {"heart_rate": {"Z2": 85.0}, "power": {"Z2": 70.0, "Z3": 20.0}}}
    assert [(a["date"], a["sport"]) for a in zones["activities"]] == [("2026-11-24", "run"), ("2026-11-25", "bike")]

    sessions = expected["sessions_off_plan"]["sessions"]
    assert [(s["id"], s["date"], s["status"], s["planned_min"], s["actual_min"]) for s in sessions] == [
        (RUN_1, "2026-11-24", "done", 50.0, 52.0),
        (RIDE, "2026-11-25", "changed", 60.0, 90.0),  # inferred: same day, same sport, no link
        (RUN_2, "2026-11-26", "missed", 40.0, None),  # its only claimant was superseded
    ]

    assert expected["monthly_hours"] == {"months": {
        "2026-10": {"run": round(305 / 60, 3)},
        "2026-11": {"bike": 1.5, "run": round(202 / 60, 3), "swim": 1.0},
    }}

    runs = expected["longest_runs"]["runs"]
    assert [(r["date"], r["km"], r["minutes"]) for r in runs] == [
        ("2026-10-20", 21.1, 110.0), ("2026-10-05", 18.0, 100.0), ("2026-11-24", 10.0, 52.0)]

    peak = expected["peak_load_week"]
    assert [w["load"] for w in peak["weeks"]] == [100.0, 0.0, 150.0, 40.0, 0.0, 0.0, 0.0, 140.0]
    assert (peak["peak_weeks"], peak["peak_load"], peak["average_load"]) == (["2026-W43"], 150.0, 53.75)
    assert peak["weeks"][0]["week"] == "2026-W41" and peak["weeks"][-1]["week"] == "2026-W48"

    # An answer read straight off the expected one passes every check.
    answers = {
        "zones_vs_plan": dq.ZonesAnswer(week="2026-W48", zones=[
            dq.ZoneRow(sport="run", metric="heart_rate", zone="Z1", actual_min=12),
            dq.ZoneRow(sport="run", metric="heart_rate", zone="Z2", actual_min=40),
            dq.ZoneRow(sport="bike", metric="power", zone="Z2", actual_min=70),
            dq.ZoneRow(sport="bike", metric="power", zone="Z3", actual_min=20)]),
        "sessions_off_plan": dq.SessionsAnswer(week="2026-W48", sessions=[
            dq.SessionRow(date="2026-11-25", sport="bike", status="changed", planned_min=60, actual_min=90),
            dq.SessionRow(date="2026-11-26", sport="run", status="missed", planned_min=40, actual_min=0)]),
        "monthly_hours": dq.MonthsAnswer(months=expected["monthly_hours"]["months"]),
        "longest_runs": dq.RunsAnswer(runs=[dq.RunRow(date=r["date"], km=r["km"], minutes=r["minutes"])
                                            for r in runs[:3]]),
        "peak_load_week": dq.PeakAnswer(week="2026-W43", load=150, average_load=53.75),
    }
    for task in dq.load_tasks():
        checks = dq.CHECKERS[task.id](answers[task.id], expected[task.id])
        assert list(checks) == [c.id for c in task.checks], task.id
        assert all(checks.values()), (task.id, checks)


def test_the_default_runner_runs_a_read_as_traen_tool_does_and_leaves_no_call_record():
    from sqlalchemy import func, select

    from traen.db.session import open_session
    from traen.db.tenancy import provision_user, use_athlete
    from traen.db.tool_call_models import ToolCall

    def recorded() -> int:
        with use_athlete(provision_user(SUBJECT)), open_session() as s:
            return s.execute(select(func.count()).select_from(ToolCall)).scalar_one()

    before = recorded()
    run = dq.tool_runner(SUBJECT)
    answered = anyio.run(run, "sync_status", {})
    assert answered.is_error is False and json.loads(answered.output) is not None
    # A quiz call is not the athlete's: the weekly report reads this record (on production the read-only role
    # cannot write it anyway; the live run of 2026-12-01 warned once a call trying).
    assert recorded() == before
    refused = anyio.run(run, "put_sessions", {})
    assert refused == dq.ToolOutput("ERROR: no tool named 'put_sessions' is attached", True)
    invalid = anyio.run(run, "recent_activities", {"since": "next tuesday"})
    assert invalid.is_error and dq.error_code(invalid.output) == "INVALID_ARGUMENTS"
