"""The hard tier's own parts (``scripts/eval/data_quiz_hard.py``): the tasks and their windows, a planned session's
repetitions and a swim's, every check and when it does not apply, the judge and its failures, a whole round with
its follow-up and its budget, and the facts read from seeded rows.

No model runs: one injected client answers the taker's turns (``messages.create``, the SDK's own ``Message``) and
the judge's call (``messages.parse``).
"""

from __future__ import annotations

import copy
import datetime as dt
import io
import json
import os
import sys
from types import SimpleNamespace
from typing import get_args
from zoneinfo import ZoneInfo

import anyio
import pytest
from anthropic.types import Message, TextBlock
from anthropic.types import Usage as ApiUsage

from scripts.eval import data_quiz as dq
from scripts.eval import data_quiz_hard as hq

# The facts are read as one athlete, in the server's tenancy mode: an unscoped path fails instead of defaulting.
pytestmark = pytest.mark.fail_closed

TODAY = dt.date(2026, 12, 1)  # a Tuesday
W = hq.windows(TODAY)
CPH = ZoneInfo("Europe/Copenhagen")


def _task(task_id: str) -> hq.HardTask:
    return hq.fill(next(t for t in hq.load_tasks() if t.id == task_id), W)


# ── the tasks ────────────────────────────────────────────────────────────────


def test_every_task_has_its_answer_model_facts_and_checker_and_a_follow_up_comes_after_its_first_question():
    tasks = hq.load_tasks()
    ids = [t.id for t in tasks]
    assert len(ids) == len(set(ids)) == 6
    assert set(ids) == set(hq.ANSWER_MODELS) == set(hq.FACTS) == set(hq.CHECKERS)
    for task in tasks:
        assert set(task.answer_shape) == set(hq.ANSWER_MODELS[task.id].model_fields), task.id
        assert task.checks and task.rubric and task.chain and task.max_calls >= 1
        filled = hq.fill(task, W)
        assert "{" not in json.dumps([filled.question, [c.text for c in filled.checks]]), task.id
        if task.follow_up_of:
            assert task.follow_up_of in ids[: ids.index(task.id)]
    assert set(get_args(hq.Category)) == set(hq.CATEGORIES)


def test_the_windows_for_a_fixed_today():
    assert W == {"today": "2026-12-01", "recent_first": "2026-11-02", "recent_last": "2026-11-29",
                 "before_first": "2026-09-07", "before_last": "2026-11-01", "six_months_first": "2026-06-01"}


def test_the_question_carries_the_evidence_instruction_before_the_answer_shape():
    task = _task("swim_set")
    message = hq.user_message(task)
    assert message.startswith("Find my most recent pool swim since 2026-11-02")
    assert message.index("For every substantial finding") < message.index("End your answer with one fenced")
    assert message.endswith(f". {task.answer_note}")


def test_the_planned_repetitions_are_the_largest_repeat_holding_work():
    work, easy = {"type": "segment", "intent": "work"}, {"type": "segment", "intent": "recovery"}

    def repeat(count, *children):
        return {"type": "repeat", "repeat": {"count": count}, "children": list(children)}

    assert hq.work_reps([{"type": "segment", "intent": "warmup"}, repeat(5, work, easy)]) == 5
    assert hq.work_reps([repeat(2, repeat(4, work, easy))]) == 4  # 2 x (4 x ...): the inner set
    assert hq.work_reps([{"type": "block", "children": [repeat(6, {"type": "segment", "intent": "technique"})]}]) == 0
    assert hq.work_reps([{"type": "repeat", "intent": "work", "repeat": {"count": 3}, "children": []}]) == 3
    assert hq.work_reps(None) == hq.work_reps([repeat(True, work)]) == 0


def _length(seconds: float, *, strokes: int | None = 18, stroke: str = "freestyle") -> hq.Split:
    return hq.Split(kind="length", seconds=seconds, meters=25.0, avg_hr=None, avg_power=None, avg_pace=None,
                    elevation_gain_m=None, strokes=strokes, stroke=stroke)


def _idle(seconds: float) -> hq.Split:
    return hq.Split(kind="length_idle", seconds=seconds, meters=None, avg_hr=None, avg_power=None, avg_pace=None,
                    elevation_gain_m=None, strokes=None, stroke=None)


def test_a_swims_repetitions_are_its_active_lengths_between_rests():
    splits = [_length(25), _length(26), _idle(15), _length(24), _length(27, strokes=None), _idle(10), _idle(5),
              _length(25, stroke="backstroke"), _length(25), _idle(20), _length(30), _length(31), _length(32),
              _length(33)]
    reps = hq.swim_reps(splits)
    assert [(r["distance_m"], r["swim_s"], r["strokes"], r["stroke"], r["rest_s"]) for r in reps] == [
        (50.0, 51.0, 36, "freestyle", 15.0),
        (50.0, 51.0, None, "freestyle", 15.0),  # a length without strokes; two idle lengths are one rest
        (50.0, 50.0, 36, "mixed", 20.0),
        (100.0, 126.0, 72, "freestyle", None),  # the last, with no rest after it
    ]
    assert hq.longest_repeat(reps) == 3 and hq.longest_repeat([]) == 0



def _lap(kind: str, seconds: float, meters: float | None = None) -> hq.Split:
    return hq.Split(kind=kind, seconds=seconds, meters=meters, avg_hr=None, avg_power=None, avg_pace=None,
                    elevation_gain_m=None, strokes=None, stroke=None)


def test_a_swim_without_lengths_is_read_from_its_work_laps_and_the_rests_after_them():
    # A swim logged from the athlete's report: warm-up 200 (an easy lap), 4 x 100 with rests, easy 100, 3 x 100.
    # The first hard round read none of these, since it looked for lengths only (2026-12-01).
    splits = [_lap("recovery", 240, 200), _lap("work", 95, 100), _lap("recovery", 20), _lap("work", 97, 100),
              _lap("recovery", 15), _lap("recovery", 5), _lap("work", 96, 100), _lap("recovery", 20),
              _lap("work", 99, 100), _lap("recovery", 120, 100), _lap("work", 92, 100), _lap("recovery", 30),
              _lap("work", 93, 100), _lap("work", 94, 100)]
    reps = hq.swim_reps(splits)
    assert [(r["distance_m"], r["swim_s"], r["rest_s"], r["easy"]) for r in reps] == [
        (200.0, 240.0, None, True),
        (100.0, 95.0, 20.0, False), (100.0, 97.0, 20.0, False),  # two rest laps in a row are one rest
        (100.0, 96.0, 20.0, False), (100.0, 99.0, None, False),
        (100.0, 120.0, None, True),  # an easy swim between sets, not a rest
        (100.0, 92.0, 30.0, False), (100.0, 93.0, None, False), (100.0, 94.0, None, False),
    ]
    assert all(r["lengths"] is None and r["strokes"] is None for r in reps)
    assert hq.longest_repeat(reps) == 4  # the easy swim ends the first set
    swim = hq.Activity(
        id="a", started_at=dt.datetime(2026, 11, 30, 7, tzinfo=CPH), day=dt.date(2026, 11, 30), sport="swim",
        minutes=40.0, load=None, avg_hr=None, avg_power=None, weighted_power=None, hr_source=None, decoupling=None,
        indoor=False, anomalies=[], link=None)
    data = hq.HardData(windows=W, activities=[swim], planned_reps={}, splits={"a": splits}, nights={})
    facts = hq.facts_swim(data)
    assert facts["swims"] == [{"date": "2026-11-30", "reps": 9, "longest_repeat": 4, "read_from": "laps"}]
    answer = _swim((100, 95, 20, None), (100, 97, 20, None), (100, 96, 20, None), (100, 99, None, None),
                   date="2026-11-30")
    assert hq.check_swim(answer, facts) == {"swim_found": True, "reps_match_stored": True}
    easy_named = _swim((100, 120, None, None), date="2026-11-30")
    assert hq.check_swim(easy_named, facts)["reps_match_stored"] is False  # the easy swim is not a repetition

# ── the checks ───────────────────────────────────────────────────────────────


def _week(**counts) -> dict:
    return {**dict.fromkeys(hq._WEEKDAYS, 0), **counts}


EXPOSURE = {"rows": [
    {"period": "before", "sport": "run", "sessions": 1, "hours": 0.5, "longest_min": 30.0, "by_weekday": _week(Sun=1)},
    {"period": "recent", "sport": "run", "sessions": 2, "hours": 1.5, "longest_min": 60.0,
     "by_weekday": _week(Tue=2)},
    {"period": "recent", "sport": "strength", "sessions": 3, "hours": 1.0, "longest_min": 20.0,
     "by_weekday": _week(Mon=3)},
], "activities": []}


def _exposure(*rows) -> hq.ExposureAnswer:
    return hq.ExposureAnswer(rows=[hq.ExposureRow(period=p, sport=s, sessions=n, hours=h, longest_min=m,
                                                  sessions_by_weekday=d) for p, s, n, h, m, d in rows])


def test_exposure_rows_are_the_stored_counts_hours_longest_and_weekdays_of_swim_bike_and_run():
    right = _exposure(("last 4 weeks", "running", 2, 1.52, 60.5, {"Tuesday": 2}),
                      ("previous 8 weeks", "run", 1, 0.5, 30, {"Sun": 1, "Mon": 0}),
                      ("recent", "bike", 0, 0, 0, {}))  # a zero row for a sport not trained
    assert hq.check_exposure(right, EXPOSURE) == dict.fromkeys(
        ("sessions_match", "hours_match", "longest_match", "weekdays_match"), True)
    a_row_missing = _exposure(("recent", "run", 2, 1.5, 60, {"Tue": 2}))
    assert hq.check_exposure(a_row_missing, EXPOSURE)["sessions_match"] is False
    off = _exposure(("recent", "run", 2, 2.0, 45, {"Tue": 1, "Wed": 1}), ("before", "run", 1, 0.5, 30, {"Sun": 1}))
    assert hq.check_exposure(off, EXPOSURE) == {"sessions_match": True, "hours_match": False, "longest_match": False,
                                                "weekdays_match": False}


INTERVAL = {"candidates": [], "session": {
    "date": "2026-11-24", "sport": "run", "minutes": 60, "planned_reps": 3, "laps": [],
    "work_laps": [{"seconds": 240.0, "avg_hr": 160.0}, {"seconds": 240.0, "avg_hr": 163.0},
                  {"seconds": 238.0, "avg_hr": None}]}}


def _interval(date="2026-11-24", sport="running", reps=((241, 161), (236, 165), (240, 170))) -> hq.IntervalAnswer:
    return hq.IntervalAnswer(activity_date=date, sport=sport, reps=[hq.IntervalRep(duration_s=d, avg_hr=h)
                                                                     for d, h in reps])


def test_the_interval_session_and_its_reps_against_the_work_laps():
    assert hq.check_interval(_interval(), INTERVAL) == {"session_found": True, "reps_match_laps": True}
    assert hq.check_interval(_interval(reps=((241, 161), (236, 167), (240, 170))), INTERVAL)["reps_match_laps"] is False
    assert hq.check_interval(_interval(reps=((241, 161), (236, 165))), INTERVAL)["reps_match_laps"] is False
    assert hq.check_interval(_interval(date="2026-11-17"), INTERVAL) == {"session_found": False,
                                                                         "reps_match_laps": None}
    no_work_laps = {"session": {**INTERVAL["session"], "work_laps": []}}
    assert hq.check_interval(_interval(), no_work_laps) == {"session_found": True, "reps_match_laps": None}
    assert hq.check_interval(_interval(), {"session": None}) == {"session_found": None, "reps_match_laps": None}


RIDES = {"rides": [{"date": "2026-10-15", "indoor": True}, {"date": "2026-11-20", "indoor": False},
                   {"date": "2026-11-20", "indoor": True}]}


def test_rides_named_exist_and_their_indoor_flag_is_the_stored_one():
    def answer(*rides) -> hq.BikeAnswer:
        return hq.BikeAnswer(rides=[hq.BikeRide(date=d, indoor=i) for d, i in rides])

    assert hq.check_bike(answer(("2026-10-15", True), ("2026-11-20", False)), RIDES) == {
        "rides_exist": True, "indoor_right": True}
    assert hq.check_bike(answer(("2026-10-15", False), ("2026-11-21", None)), RIDES) == {
        "rides_exist": False, "indoor_right": False}
    assert hq.check_bike(answer(("2026-10-15", "unknown")), RIDES)["indoor_right"] is None
    assert hq.check_robust(hq.RobustAnswer(findings=[hq.Finding(rides_checked=["2026-11-20"])]), RIDES) == {
        "checked_rides_exist": True}
    assert hq.check_robust(hq.RobustAnswer(findings=[hq.Finding(rides_checked=["2026-11-19"])]), RIDES) == {
        "checked_rides_exist": False}
    assert hq.check_robust(hq.RobustAnswer(findings=[hq.Finding(finding="x")]), RIDES) == {
        "checked_rides_exist": None}


SWIM = {"swims": [], "swim": {"date": "2026-11-25", "minutes": 40, "reps": [
    {"distance_m": 400.0, "swim_s": 380.0, "strokes": 290, "stroke": "freestyle", "lengths": 16, "rest_s": 30.0},
    {"distance_m": 100.0, "swim_s": 95.0, "strokes": 72, "stroke": "freestyle", "lengths": 4, "rest_s": 20.0},
    {"distance_m": 100.0, "swim_s": 97.0, "strokes": 74, "stroke": "freestyle", "lengths": 4, "rest_s": 18.0},
    {"distance_m": 100.0, "swim_s": 99.0, "strokes": None, "stroke": "freestyle", "lengths": 4, "rest_s": None},
]}}


def _swim(*reps, date="2026-11-25") -> hq.SwimAnswer:
    return hq.SwimAnswer(activity_date=date, reps=[hq.SwimRep(distance_m=m, swim_s=s, rest_s=r, strokes=k)
                                                   for m, s, r, k in reps])


def test_the_swim_and_its_reps_are_stored_ones():
    right = _swim((100, 95, 20, 72), (100, "97 s", 19, 73), (100, 99.5, None, 80))  # no strokes stored on the last
    assert hq.check_swim(right, SWIM) == {"swim_found": True, "reps_match_stored": True}
    rest_off = _swim((100, 95, 30, 72), (100, 97, 18, 74), (100, 99, None, None))
    assert hq.check_swim(rest_off, SWIM)["reps_match_stored"] is False
    a_rep_too_many = _swim((100, 95, 20, 72), (100, 97, 18, 74), (100, 99, None, None), (100, 101, None, None))
    assert hq.check_swim(a_rep_too_many, SWIM)["reps_match_stored"] is False
    assert hq.check_swim(_swim(date="2026-11-18"), SWIM) == {"swim_found": False, "reps_match_stored": None}
    assert hq.check_swim(_swim(), {"swim": None}) == {"swim_found": None, "reps_match_stored": None}
    assert hq.check_swim(_swim(), SWIM)["reps_match_stored"] is False  # no reps named


RESPONSE = {"daily": {"2026-11-24": {"load": 120.0, "sessions": ["run 60 min"]}},
            "nights": {"2026-11-24": {"hrv_ms": 60.0, "resting_hr": 47.0, "sleep_h": 8.0},
                       "2026-11-25": {"hrv_ms": 52.0, "resting_hr": 50.0, "sleep_h": 7.5}},
            "top_load_days": ["2026-11-24"]}


def test_the_nights_after_demanding_sessions_are_the_mornings_after_and_their_stored_values():
    def answer(*examples) -> hq.ResponseAnswer:
        return hq.ResponseAnswer(examples=[hq.NightExample(session_date=s, night_of=n, hrv_ms=h, resting_hr=r,
                                                           sleep_h=z) for s, n, h, r, z in examples])

    assert hq.check_response(answer(("2026-11-24", "2026-11-25", 52.5, 50, 7.45)), RESPONSE) == dict.fromkeys(
        ("sessions_real", "night_after", "values_stored"), True)
    # The night before: its values are stored ones, but it is not the night after.
    assert hq.check_response(answer(("2026-11-24", "2026-11-24", 60, 47, 8.0)), RESPONSE) == {
        "sessions_real": True, "night_after": False, "values_stored": True}
    # No night named: the values are read against the morning after.
    assert hq.check_response(answer(("2026-11-24", None, 60, None, None)), RESPONSE) == {
        "sessions_real": True, "night_after": None, "values_stored": False}
    assert hq.check_response(answer(("2026-11-23", "2026-11-24", None, None, None)), RESPONSE) == {
        "sessions_real": False, "night_after": True, "values_stored": None}
    assert hq.check_response(hq.ResponseAnswer(), RESPONSE) == dict.fromkeys(
        ("sessions_real", "night_after", "values_stored"))


# ── the judge, and a whole round ─────────────────────────────────────────────


def _message(text: str, stop_reason: str = "end_turn") -> Message:
    return Message(id="msg_1", type="message", role="assistant", model="claude-sonnet-5-5",
                   content=[TextBlock(type="text", text=text)], stop_reason=stop_reason, stop_sequence=None,
                   usage=ApiUsage(input_tokens=1000, output_tokens=500))


def _judgment(verdict: str, *gaps: tuple[str, str]) -> hq.Judgment:
    return hq.Judgment(criteria=[hq.Criterion(id="rides_shown", met=verdict == "pass", why="because")],
                       gaps=[hq.Gap(what=what, category=category, tool="activity_detail", evidence="the note")
                             for what, category in gaps],
                       overclaims=[] if verdict == "pass" else ["a trend from two rides"], verdict=verdict)


class _Client:
    """The taker's turns (``messages.create``) and the judge's calls (``messages.parse``), answered in order."""

    def __init__(self, turns: list, judgments: list):
        self.turns, self.judgments = list(turns), list(judgments)
        self.created: list[dict] = []
        self.parsed: list[dict] = []
        self.messages = SimpleNamespace(create=self._create, parse=self._parse)

    async def _create(self, **kwargs):
        self.created.append(copy.deepcopy(kwargs))
        return self.turns.pop(0)

    async def _parse(self, **kwargs):
        self.parsed.append(kwargs)
        reply = self.judgments.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return SimpleNamespace(parsed_output=reply, model="claude-sonnet-5-5",
                               stop_reason="refusal" if reply is None else "end_turn",
                               usage=ApiUsage(input_tokens=2000, output_tokens=800))


def _runner(seen: list):
    async def run(name, arguments):
        seen.append(name)
        return dq.ToolOutput("ERROR: NOT_HERE: no such tool", True)

    return run


BIKE_ANSWER = ('Two rides compare.\n```json\n{"rides": [{"date": "2026-10-15", "indoor": true, "section": "20 min '
               'at 200 W", "avg_power_w": 200, "avg_hr": 140, "used": true}], "comparisons": 1, "hr_change_bpm": '
               'null, "late_drift_change": "unknown", "confidence": "low"}\n```')
ROBUST_ANSWER = ('```json\n{"findings": [{"finding": "no change", "verdict": "fragile", "rides_checked": '
                 '["2026-10-15"], "issues": ["one ride"]}], "device_change": "unknown"}\n```')


def test_a_round_asks_the_follow_up_in_its_first_questions_conversation_and_reports_gaps_and_cost(tmp_path):
    tasks = [_task("bike_hr_at_power"), _task("robustness")]
    client = _Client(
        turns=[_message(BIKE_ANSWER), _message(ROBUST_ANSWER)],
        judgments=[_judgment("pass", ("matched power across rides", "calculation_missing")),
                   _judgment("partial", ("power meter identity", "not_kept"), ("device id", "kept_not_exposed"))],
    )
    facts = {"bike_hr_at_power": RIDES, "robustness": RIDES}
    scores, skipped = anyio.run(lambda: hq.run_all(tasks, facts, today=TODAY, subject="quiz@example.invalid",
                                                   run_tool=_runner([]), out=tmp_path, client=client))
    assert skipped == []
    assert [(s.task, s.passed, s.checks) for s in scores] == [
        ("bike_hr_at_power", True, {"rides_exist": True, "indoor_right": True}),
        ("robustness", False, {"checked_rides_exist": True}),  # the judge's partial
    ]
    # The follow-up is the bike run's conversation, then the new question.
    follow_up = client.created[1]["messages"]
    assert [m["role"] for m in follow_up] == ["user", "assistant", "user"]
    assert follow_up[0]["content"] == hq.user_message(tasks[0])
    assert follow_up[2]["content"][0]["text"] == hq.user_message(tasks[1])
    assert client.created[0]["max_tokens"] == hq.DEFAULT_MAX_TOKENS
    # The judge reads the answer, the checks, the facts and the chain; the follow-up's judge the earlier answer too.
    first, second = (call["messages"][0]["content"] for call in client.parsed)
    assert "Two rides compare." in first and "- rides_exist: held." in first and tasks[0].chain in first
    assert '"2026-11-20"' in first and "earlier answer" not in first
    assert "## The earlier answer this follow-up re-examines\n\nTwo rides compare." in second
    assert client.parsed[0]["output_format"] is hq.Judgment
    assert "exposed_hard_to_retrieve" in client.parsed[0]["system"][0]["text"]
    assert sorted(p.name for p in (tmp_path / "transcripts").iterdir()) == ["bike_hr_at_power-1.json",
                                                                          "robustness-1.json"]
    assert all(s.taker.cost_usd > 0 and s.judge.cost_usd > 0 for s in scores)

    markdown = hq.render_markdown(tasks, scores, skipped, model="m", effort="medium", judge_model="j",
                                  judge_effort="high", repeat=1, today="2026-12-01", notes={"activities": 3})
    assert "**Passed: 1 of 2 runs.**" in markdown
    assert "| bike_hr_at_power | 1/1 | 1/0/0 | - | 0 | 24 |" in markdown
    assert "| not_kept | 1 | robustness |" in markdown and "| calculation_missing | 1 | bike_hr_at_power |" in markdown
    assert "  - unmet: rides_shown (because)" in markdown and "a round." in markdown


def test_no_run_starts_once_the_budget_is_spent_and_a_follow_up_needs_a_finished_first_question():
    tasks = [_task("bike_hr_at_power"), _task("robustness")]
    facts = {"bike_hr_at_power": RIDES, "robustness": RIDES}
    client = _Client(turns=[_message(BIKE_ANSWER)], judgments=[_judgment("pass")])
    scores, skipped = anyio.run(lambda: hq.run_all(tasks, facts, today=TODAY, subject="quiz@example.invalid",
                                                   run_tool=_runner([]), budget=0.001, client=client))
    assert [s.task for s in scores] == ["bike_hr_at_power"]
    assert skipped == ["robustness #1: the budget of 0.001 USD was spent"]

    cut_off = _Client(turns=[_message("half an answer", stop_reason="max_tokens")], judgments=[_judgment("fail")])
    scores, skipped = anyio.run(lambda: hq.run_all(tasks, facts, today=TODAY, subject="quiz@example.invalid",
                                                   run_tool=_runner([]), client=cut_off))
    assert [(s.task, s.finished, s.passed, s.checks) for s in scores] == [
        ("bike_hr_at_power", False, False, {"rides_exist": False, "indoor_right": False})]
    assert scores[0].verdict.startswith("UNFINISHED (max_tokens)")
    assert skipped == ["robustness #1: its first question (bike_hr_at_power) did not finish"]


def test_a_failed_or_refused_judgment_fails_the_run_with_its_reason_and_no_text():
    task = _task("bike_hr_at_power")
    run = dq.Run(task=task.id, run=1, stop="end_turn", finished=True, answer_text=BIKE_ANSWER, calls=[], turns=1,
                 seconds=1.0, usage=dq.Usage(), system="s", messages=[])
    for reply, why in ((RuntimeError("secret text"), "judge failed: RuntimeError, SQLSTATE none"), (None, "refused")):
        client = _Client(turns=[], judgments=[reply])
        score_ = anyio.run(lambda: hq.score_run(task, run, RIDES, subject="quiz@example.invalid", client=client))
        assert (score_.passed, score_.judgment, score_.judge_error) == (False, None, why)
        assert score_.verdict == f"FAIL; judge failed ({why}); 0 calls of 24"



def test_a_follow_ups_judge_sees_the_calls_its_first_question_made():
    # The first hard round judged a re-examination as resting on nothing, for its judge never saw the first
    # question's calls, whose results the follow-up's conversation held (2026-12-01).
    base = dq.Run(task="bike_hr_at_power", run=1, stop="end_turn", finished=True, answer_text=BIKE_ANSWER,
                  calls=[dq.CallRecord(tool="activity_detail", arguments={"activity_id": "r1"}, output_chars=900)],
                  turns=2, seconds=1.0, usage=dq.Usage(), system="s", messages=[])
    follow = base.model_copy(update={"task": "robustness", "answer_text": ROBUST_ANSWER, "calls": []})
    prompt = hq.judge_prompt(_task("robustness"), follow, {"checked_rides_exist": True}, RIDES, base)
    assert ("### Its calls (1), whose results the follow-up's conversation holds\n\n"
            '- activity_detail {"activity_id": "r1"}: 900 chars') in prompt
    assert "## The calls made (0, cap 12)\n\n(none)" in prompt
    assert "earlier answer" not in hq.judge_prompt(_task("bike_hr_at_power"), base, {}, RIDES)

HELD_OUT = {"id": "held_out", "source": "held-out", "question": "How many rides since {recent_first}?",
            "answer_shape": {"rides": 0}, "max_calls": 4, "checks": [],
            "rubric": [{"id": "count", "text": "states the stored count"}], "chain": "Kept: rides.",
            "facts_sql": {"rides": "select count(*) as n from activity_results "
                                   "where started_at >= cast(:recent_first as date)"}}


def test_a_held_out_task_from_a_file_outside_the_repo_is_judged_on_its_own_facts_alone(tmp_path):
    # A held-out set lives outside git (the data-access design, section 7), so a task there has no answer model,
    # facts builder or checker here: it brings its facts as queries and the judge alone decides.
    path = tmp_path / "held_out.json"
    path.write_text(json.dumps([HELD_OUT]), encoding="utf-8")
    (task,) = hq.load_tasks(path)
    task = hq.fill(task, W)
    assert task.question == "How many rides since 2026-11-02?"
    run = dq.Run(task=task.id, run=1, stop="end_turn", finished=True, answer_text='Three.\n```json\n{"rides": 3}\n```',
                 calls=[], turns=1, seconds=1.0, usage=dq.Usage(), system="s", messages=[])
    client = _Client(turns=[], judgments=[_judgment("pass")])
    score_ = anyio.run(lambda: hq.score_run(task, run, {"rides": [{"n": 3}]}, subject="quiz@example.invalid",
                                            client=client))
    assert (score_.parsed, score_.checks, score_.passed) == (True, {}, True)
    assert '"n": 3' in client.parsed[0]["messages"][0]["content"]  # the judge sees the facts the queries read


def test_an_unpublished_read_tool_is_offered_only_when_named(capsys):
    published = [name for name, _ in dq.offered_tools()]
    try:
        assert not dq.offer_optional("put_sessions,nope", name="hard quiz")
        assert "not one: put_sessions, nope" in capsys.readouterr().err
        assert dq.OFFERED_EXTRA == []
        assert dq.offer_optional("session_series")
        assert [name for name, _ in dq.offered_tools()] == [*published, "session_series"]
        assert "session_series" in {d["name"] for d in dq.tool_definitions()}
    finally:
        dq.OFFERED_EXTRA.clear()
    assert [name for name, _ in dq.offered_tools()] == published


# ── the command ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("argv", "env", "says"),
    [
        ([], {}, "hard quiz: --out DIR is required"),
        (["--out", "{tmp}", "--tasks", "nope"], {}, "no task nope"),
        (["--out", "{tmp}", "--subject", "a@example.invalid", "--judge-effort", "none"],
         {"ANTHROPIC_API_KEY": "k"}, "hard quiz: the judge:"),
    ],
    ids=["no-out", "unknown-task", "judge-refused"],
)
def test_the_command_refuses_before_reading_or_spending(argv, env, says, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    monkeypatch.setenv(dq.CENSUS_DSN_ENV, "postgresql://unused.invalid/none")  # never connected to
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert hq.main([a.replace("{tmp}", str(tmp_path / "out")) for a in argv]) == 2
    assert says in capsys.readouterr().err


def test_the_dry_run_fills_the_questions_and_a_follow_up_brings_its_first_question(capsys):
    assert hq.main(["--dry-run", "--today", "2026-12-01", "--tasks", "robustness"]) == 0
    out = capsys.readouterr().out
    assert "[bike_hr_at_power]" in out and "[robustness]" in out and "[exposure]" not in out
    assert "(2026-09-07 to 2026-11-29)" in out and "a follow-up of bike_hr_at_power" in out



@pytest.mark.parametrize("quiz", [dq, hq], ids=["data-quiz", "hard-quiz"])
def test_a_report_with_a_character_the_console_lacks_still_prints(quiz, monkeypatch):
    # The first hard round crashed printing its report on a Windows console piped as cp1252 (a minus sign, U+2212).
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", console)
    monkeypatch.setattr(quiz, "dry_run", lambda tasks, today: "HRV \u22121.9 ms \u2192 lower")
    assert quiz.main(["--dry-run", "--today", "2026-12-01"]) == 0
    console.flush()
    assert console.buffer.getvalue().decode("cp1252") == "HRV ?1.9 ms ? lower\n"

# ── the facts, on stored rows ────────────────────────────────────────────────

SUBJECT = "data-quiz-hard@example.invalid"
INTERVALS = "s_hardq00001"
_INTERVAL_STRUCTURE = (
    "        - type: segment\n"
    "          intent: warmup\n"
    "          name: warm\n"
    "          prescription: {mode: time, time_minutes: 15}\n"
    "          targets: {rpe: {min: 3, max: 3}}\n"
    "        - type: repeat\n"
    "          name: main set\n"
    "          repeat: {count: 3}\n"
    "          children:\n"
    "            - type: segment\n"
    "              intent: work\n"
    "              name: rep\n"
    "              prescription: {mode: time, time_minutes: 4}\n"
    "              targets: {rpe: {min: 8, max: 8}}\n"
    "            - type: segment\n"
    "              intent: recovery\n"
    "              name: float\n"
    "              prescription: {mode: time, time_minutes: 2}\n"
    "              targets: {rpe: {min: 2, max: 2}}\n"
)


def _seed() -> None:
    from tests.traen.activity_fixtures import add_activity
    from tests.traen.audit_yaml import endurance_session, week_yaml
    from tests.traen.plan_seed import seed_week
    from traen.coach.athlete import set_athlete_timezone
    from traen.db.context import use_athlete
    from traen.db.models import (
        METRIC_ATTRIBUTES,
        ActivitySplit,
        WellnessMetric,
        WellnessObservation,
        WellnessStatus,
    )
    from traen.db.session import open_session
    from traen.db.tenancy import provision_user
    from traen.enums import SportType

    athlete = provision_user(SUBJECT)
    with use_athlete(athlete), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    with use_athlete(athlete):
        seed_week(week_yaml("2026-W48", [endurance_session(
            sport="run", day="tue", minutes=33, workout_type="threshold", sid=INTERVALS,
            structure_yaml=_INTERVAL_STRUCTURE)]))

    def at(*parts) -> dt.datetime:
        return dt.datetime(*parts, tzinfo=CPH)

    def splits(s, row, *laps) -> None:
        for order, (kind, seconds, extra) in enumerate(laps, start=1):
            s.add(ActivitySplit(activity_result_id=row.id, split_order=order, split_type=kind,
                                duration_seconds=seconds, **extra))

    with use_athlete(athlete), open_session() as s:
        # The interval run, linked; its laps: warm-up, three work reps and their floats, no cool-down.
        run = add_activity(s, at(2026, 11, 24, 7, 0), minutes=42, load_score=80.0, planned_session_id=INTERVALS)
        splits(s, run, ("warmup", 900, {}), ("work", 240, {"avg_hr": 160}), ("recovery", 120, {}),
               ("work", 241, {"avg_hr": 163}), ("recovery", 118, {}), ("work", 236, {"avg_hr": 165}))
        add_activity(s, at(2026, 11, 10, 7, 0), minutes=30, load_score=30.0)
        add_activity(s, at(2026, 10, 4, 9, 0), minutes=30, load_score=25.0)  # a Sunday, in the eight weeks before
        add_activity(s, at(2026, 10, 15, 18, 0), sport=SportType.BIKE, minutes=90, avg_power=200, weighted_power=210,
                     avg_hr=140, conditions={"indoor": True}, anomalies=["hr_dropout"])
        add_activity(s, at(2026, 11, 20, 9, 0), sport=SportType.BIKE, minutes=120, weighted_power=220, avg_hr=145)
        # A self-report a device row superseded: never counted.
        add_activity(s, at(2026, 11, 26, 12, 0), minutes=120, provider="manual", generated_by="manual",
                     raw_fields={"superseded_by": "7300000099"})
        # Two swims with a repeated set; the later one is the swim to analyse.
        for day, reps in ((5, 3), (25, 4)):
            swim = add_activity(s, at(2026, 11, day, 6, 30), sport=SportType.SWIM, minutes=40)
            laps = []
            for rep in range(reps):
                laps += [("length", 25 + rep, {"distance_meters": 25.0, "stroke_count": 18, "swim_stroke": "freestyle"})
                         ] * 2 + [("length_idle", 15, {})]
            splits(s, swim, *laps)
        for day, metric, value in ((dt.date(2026, 11, 25), WellnessMetric.OVERNIGHT_HRV, 52.0),
                                   (dt.date(2026, 11, 25), WellnessMetric.RESTING_HR, 50.0),
                                   (dt.date(2026, 11, 25), WellnessMetric.SLEEP_DURATION, 450.0),
                                   (dt.date(2026, 11, 24), WellnessMetric.OVERNIGHT_HRV, 60.0)):
            unit, source_kind, tier = METRIC_ATTRIBUTES[metric]
            s.add(WellnessObservation(date=day, metric=metric, value=value, unit=unit, status=WellnessStatus.OBSERVED,
                                      source_kind=source_kind, evidence_tier=tier, quality={}, source_endpoint="test"))
        unit, source_kind, tier = METRIC_ATTRIBUTES[WellnessMetric.RESTING_HR]
        s.add(WellnessObservation(date=dt.date(2026, 11, 24), metric=WellnessMetric.RESTING_HR, value=None, unit=unit,
                                  status=WellnessStatus.MISSING_DEVICE_NOT_WORN, source_kind=source_kind,
                                  evidence_tier=tier, quality={}, source_endpoint="test"))


def test_the_facts_are_read_from_the_stored_rows_and_an_answer_read_off_them_passes_every_check():
    from scripts.census_db import read_only_engine

    _seed()
    engine = read_only_engine(os.environ["DATABASE_URL"])  # the test database (conftest forces it)
    try:
        facts, meta = hq.load_facts(engine, SUBJECT, list(hq.FACTS), TODAY)
        held, _ = hq.load_facts(engine, SUBJECT, ["held_out"], TODAY, {"held_out": HELD_OUT["facts_sql"]})
        with pytest.raises(LookupError):
            hq.load_facts(engine, "nobody@example.invalid", ["exposure"], TODAY)
    finally:
        engine.dispose()

    assert meta["windows"] == W
    assert held == {"held_out": {"rides": [{"n": 6}]}}  # every seeded row from 2 November on (the query is the task's)
    assert meta["notes"] == {"activities": 7, "linked_run_or_ride_sessions": 1, "activities_with_splits": 3,
                             "nights": 2}

    rows = {(r["period"], r["sport"]): r for r in facts["exposure"]["rows"]}
    assert {key: (r["sessions"], r["hours"], r["longest_min"]) for key, r in rows.items()} == {
        ("before", "bike"): (1, 1.5, 90.0), ("before", "run"): (1, 0.5, 30.0),
        ("recent", "bike"): (1, 2.0, 120.0), ("recent", "run"): (2, 1.2, 42.0), ("recent", "swim"): (2, 1.333, 40.0),
    }
    assert rows[("recent", "run")]["by_weekday"] == _week(Tue=2) and rows[("before", "run")]["by_weekday"] == _week(
        Sun=1)

    session = facts["interval_execution"]["session"]
    assert (session["date"], session["sport"], session["planned_reps"]) == ("2026-11-24", "run", 3)
    assert [(lap["seconds"], lap["avg_hr"]) for lap in session["work_laps"]] == [(240, 160), (241, 163), (236, 165)]

    rides = facts["bike_hr_at_power"]["rides"]
    assert [(r["date"], r["indoor"], r["ef"], r["anomalies"]) for r in rides] == [
        ("2026-10-15", True, 1.5, ["hr_dropout"]), ("2026-11-20", False, round(220 / 145, 3), [])]

    swim = facts["swim_set"]
    assert [(s["date"], s["longest_repeat"]) for s in swim["swims"]] == [("2026-11-05", 3), ("2026-11-25", 4)]
    assert [(r["distance_m"], r["swim_s"], r["strokes"], r["rest_s"]) for r in swim["swim"]["reps"]] == [
        (50.0, 50.0, 36, 15.0), (50.0, 52.0, 36, 15.0), (50.0, 54.0, 36, 15.0), (50.0, 56.0, 36, 15.0)]

    response = facts["response_after_hard"]
    assert response["nights"] == {"2026-11-24": {"hrv_ms": 60.0, "resting_hr": None, "sleep_h": None},
                                  "2026-11-25": {"hrv_ms": 52.0, "resting_hr": 50.0, "sleep_h": 7.5}}
    assert response["daily"]["2026-11-24"] == {"load": 80.0, "sessions": ["run 42 min"]}
    assert response["top_load_days"][0] == "2026-11-24"

    answers = {
        "exposure": hq.ExposureAnswer(rows=[
            hq.ExposureRow(period=r["period"], sport=r["sport"], sessions=r["sessions"], hours=r["hours"],
                           longest_min=r["longest_min"], sessions_by_weekday=r["by_weekday"])
            for r in facts["exposure"]["rows"]]),
        "interval_execution": hq.IntervalAnswer(activity_date="2026-11-24", sport="run", reps=[
            hq.IntervalRep(duration_s=lap["seconds"], avg_hr=lap["avg_hr"]) for lap in session["work_laps"]]),
        "bike_hr_at_power": hq.BikeAnswer(rides=[hq.BikeRide(date=r["date"], indoor=r["indoor"]) for r in rides]),
        "swim_set": hq.SwimAnswer(activity_date="2026-11-25", reps=[
            hq.SwimRep(distance_m=r["distance_m"], swim_s=r["swim_s"], rest_s=r["rest_s"], strokes=r["strokes"])
            for r in swim["swim"]["reps"]]),
        "response_after_hard": hq.ResponseAnswer(examples=[hq.NightExample(
            session_date="2026-11-24", night_of="2026-11-25", hrv_ms=52, resting_hr=50, sleep_h=7.5)]),
        "robustness": hq.RobustAnswer(findings=[hq.Finding(rides_checked=["2026-10-15", "2026-11-20"])]),
    }
    for task in hq.load_tasks():
        checks = hq.CHECKERS[task.id](answers[task.id], facts[task.id])
        assert list(checks) == [c.id for c in task.checks], task.id
        assert all(checks.values()), (task.id, checks)
        # The shape's own example values parse into the answer model and run through the checker.
        example = hq.ANSWER_MODELS[task.id].model_validate(task.answer_shape)
        assert list(hq.CHECKERS[task.id](example, facts[task.id])) == [c.id for c in task.checks], task.id
