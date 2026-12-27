# tests/traen/pages/dashboard/test_plan_view.py
from __future__ import annotations

import datetime as dt
import textwrap
from datetime import date

import pytest

from tests.traen.activity_fixtures import add_activity, lifted_set
from tests.traen.pages.dashboard.week_fixtures import MIXED_WEEK_YAML, TUE_RUN_YAML, ZONE_TARGET_WEEK_YAML, run_week
from traen.analytics.strength_execution import LoggedSet
from traen.analytics.strength_history import StrengthLog
from traen.analytics.strength_progression import StrengthPast
from traen.db.session import open_session
from traen.pages.dashboard import plan_view as pv
from traen.plan.schema import PlannedSession
from traen.schemas.dashboard import (
    PlanPayload,
    SessionView,
    StepView,
    StructureView,
    WeekView,
)
from traen.schemas.strength import StrengthSetActual


def test_plan_payload_round_trips_and_nests():
    step = StepView(kind="group", name="Main", label="8 × 100", count=8, set_total="800 m",
                    children=[StepView(kind="work", name="100 swim", measure="100 m", rpe="RPE 3–4")])
    sess = SessionView(
        id="s_catch00001", date=date(2026, 7, 1), weekday="Wed", part="AM",
        sport="swim", title="Catch I", purpose="set the catch", workout_type="drill",
        difficulty=4, status="planned", key=False,
        duration_min=62.0, distance_label="2,400 m", pool_length="50m",
        equipment=["snorkel"], rpe_overall="RPE 1–4", description="prose",
        structure=StructureView(kind="endurance", steps=[step]),
    )
    week = WeekView(iso_week="2026-W27", start_date=date(2026, 6, 29),
                    end_date=date(2026, 7, 5), sessions=[sess])
    payload = PlanPayload(today=date(2026, 6, 17), current_week="2026-W27", weeks=[week])
    dumped = payload.model_dump()
    assert dumped["weeks"][0]["sessions"][0]["structure"]["steps"][0]["children"][0]["measure"] == "100 m"
    assert PlanPayload.model_validate(dumped).weeks[0].iso_week == "2026-W27"


def test_formatting_helpers():
    assert pv.fmt_distance_m(2300) == "2,300 m"
    assert pv.fmt_rest(120.0) == "rest 2 min"
    assert pv.fmt_rest(90.0) == "rest 1:30 min"
    assert pv.fmt_rest(45.0) == "rest 45 s"
    assert pv.fmt_count(1, "leg") == "1 leg"
    assert pv.fmt_count(2, "demand") == "2 demands"
    assert pv.fmt_distance_label("swim", {"estimated_distance_meters": 2300.0}) == "2,300 m"
    assert pv.fmt_distance_label("run", {"estimated_distance_km": 5.0}) == "5 km"
    assert pv.fmt_distance_label("run", {"estimated_distance_km": 4.5}) == "4.5 km"


def test_rpe_and_dose_load_effort_labels():
    assert pv.fmt_rpe({"min": 3, "max": 4}) == "RPE 3–4"
    assert pv.fmt_rpe({"min": 3, "max": 3}) == "RPE 3"
    assert pv.fmt_rpe(None) is None
    assert pv.fmt_dose({"mode": "reps", "sets": 3, "reps": {"min": 6, "max": 8}, "side": "bilateral"}) == "3 \xd7 6–8"
    assert pv.fmt_dose({"mode": "reps", "sets": 3, "reps": {"min": 5, "max": 5}, "side": "bilateral"}) == "3 \xd7 5"
    assert pv.fmt_dose({"mode": "time", "sets": 2, "seconds": 30.0, "side": "each_side"}) == "2 \xd7 30 s/side"
    assert pv.fmt_dose({"mode": "time", "sets": 3, "seconds": 90.0, "side": "bilateral"}) == "3 \xd7 1:30 min"
    assert pv.fmt_load({"mode": "kg", "min": 67.5, "max": 72.5}) == "67.5–72.5 kg"
    assert pv.fmt_load({"mode": "bodyweight"}) == "Bodyweight"
    assert pv.fmt_load({"mode": "assisted", "note": "Light band"}) == "Light band"
    assert pv.fmt_effort({"mode": "rir", "min": 3, "max": 3}) == "RIR 3"
    assert pv.fmt_format(
        {"kind": "superset", "rounds": 2, "rest_between_rounds_seconds": 60.0}
    ) == "Superset \xb7 2 rounds \xb7 1 min between"


def test_a_timed_step_reads_in_seconds_or_minutes_and_seconds_never_a_decimal_minute():
    """A run's step is timed in minutes only, so a 20 s stride is authored as 0.3333 min; the
    screen wrote "0.3333 min" (the owner, 2026-11-28)."""
    def step(minutes):
        return {"type": "segment", "name": "Stride", "activity": "run", "intent": "work",
                "prescription": {"mode": "time", "time_minutes": minutes}}

    out = pv.normalize_steps([step(0.3333), step(1.5), step(32.0), step(275.0)], sport="run")
    assert [s.measure for s in out] == ["20 s", "1:30 min", "32 min", "4:35 h"]


def test_endurance_structure_normalizer():
    steps = [
        {"type": "segment", "name": "Warm-up", "intent": "warmup", "activity": "easy_swim",
         "description": "300 + 4x50", "equipment": ["fins"],
         "prescription": {"mode": "distance", "distance_meters": 700.0},
         "targets": {"rpe": {"min": 2, "max": 3}}},
        {"type": "repeat", "name": "Main", "intent": "work",
         "repeat": {"count": 8, "label": "8 × 100"},
         "children": [
             {"type": "segment", "name": "100 swim", "activity": "swim", "intent": "work",
              "description": "set then press",
              "prescription": {"mode": "distance", "distance_meters": 100.0},
              "targets": {"rpe": {"min": 3, "max": 4}}},
             {"type": "segment", "name": "Rest", "activity": "rest", "intent": "recovery",
              "recovery": {"style": "wall_rest", "guidance": "20 s"},
              "prescription": {"mode": "time", "time_seconds": 20.0}},
         ]},
    ]
    out = pv.normalize_steps(steps, sport="swim")
    assert out[0].kind == "work"
    assert out[0].measure == "700 m"
    assert out[0].rpe == "RPE 2–3"
    assert out[0].equipment == ["fins"]
    grp = out[1]
    assert grp.kind == "group"
    assert grp.label == "8 × 100"
    assert grp.count == 8
    assert grp.set_total == "800 m"
    assert grp.children[0].kind == "work" and grp.children[0].measure == "100 m"
    assert grp.children[1].kind == "rest" and grp.children[1].measure == "20 s"


def test_compound_repeat_set_total():
    steps = [{"type": "repeat", "name": "Main", "repeat": {"count": 3, "label": "3 rounds"},
              "children": [
                  {"type": "repeat", "name": "Steady", "repeat": {"count": 4, "label": "4 × 100"},
                   "children": [
                       {"type": "segment", "name": "100", "activity": "swim", "intent": "work",
                        "prescription": {"mode": "distance", "distance_meters": 100.0}},
                       {"type": "segment", "name": "Rest", "activity": "rest", "intent": "recovery",
                        "prescription": {"mode": "time", "time_seconds": 20.0}},
                   ]},
                  {"type": "segment", "name": "200 smooth", "activity": "swim", "intent": "work",
                   "prescription": {"mode": "distance", "distance_meters": 200.0}},
              ]}]
    out = pv.normalize_steps(steps, sport="swim")
    # 3 × (4 × 100 + 200) = 3 × 600 = 1800 m
    assert out[0].set_total == "1,800 m"


def test_strength_block_normalizer():
    blocks = [{
        "block_type": "main", "title": "Main lifts", "summary": "RIR 3",
        "format": {"kind": "straight_sets"},
        "items": [
            {"type": "exercise", "title": "Back squat", "cue": "RIR 3",
             "dose": {"mode": "reps", "sets": 3, "reps": {"min": 6, "max": 8},
                      "rest_after_item_seconds": 120.0, "side": "bilateral"},
             "load_prescription": {"mode": "kg", "min": 67.5, "max": 72.5},
             "effort_target": {"mode": "rir", "min": 3, "max": 3},
             "priority": "must_do"},
        ],
    }]
    out = pv.normalize_blocks(blocks)
    ex = out[0].items[0]
    assert out[0].format_label == "Straight sets"
    assert ex.dose_label == "3 \xd7 6–8"
    assert ex.load_label == "67.5–72.5 kg"
    assert ex.effort_label == "RIR 3"
    assert ex.rest_label == "rest 2 min" and ex.rest_seconds == 120
    assert ex.priority == "must_do"
    assert ex.load_note is None and ex.last is None and ex.starts == []


@pytest.mark.parametrize(("load", "label", "note"), [
    ({"mode": "kg", "min": 28, "max": 28, "note": "the kettlebell in one hand"}, "28 kg", "the kettlebell in one hand"),
    ({"mode": "bodyweight", "note": "or a light band"}, "Bodyweight", "or a light band"),
    ({"mode": "kg", "note": "a light band"}, "a light band", None),
])
def test_the_plans_words_on_a_load_are_kept_beside_its_figures(load, label, note):
    """They were dropped wherever the plan gave figures too, so no screen said how to use them."""
    item = {"type": "exercise", "title": "Calf raise", "load_prescription": load}
    (block,) = pv.normalize_blocks([{"title": "Main", "items": [item]}])
    assert (block.items[0].load_label, block.items[0].load_note) == (label, note)


@pytest.mark.parametrize(("sets", "label"), [
    ([(80, 5), (80, 5), (80, 4)], "80 kg × 5, 5, 4"),
    ([(40, 5), (62.5, 3)], "40 kg × 5 · 62.5 kg × 3"),
    ([(None, 9), (None, 8)], "9, 8 reps"),
    ([(80, 5), (80, 0)], "80 kg × 5, 0"),
])
def test_last_times_sets_as_one_line(sets, label):
    assert pv._sets_label([StrengthSetActual.model_validate(lifted_set(n, load, reps))
                           for n, (load, reps) in enumerate(sets, 1)]) == label
    each = [StrengthSetActual.model_validate(lifted_set(1, 20.0, 8, side="each_side"))]
    assert pv._sets_label(each) == "20 kg × 8/side"
    ticked = each[0].model_copy(update={"status": "as_prescribed", "actual_reps": None, "actual_load": None})
    assert pv._sets_label([ticked]) == "as planned"


def test_a_session_carries_last_time_and_where_each_set_starts():
    item = {"type": "exercise", "title": "Back squat", "priority": "must_do", "program_exercise_id": "back-squat",
            "dose": {"mode": "reps", "sets": 2, "reps": {"min": 3, "max": 5}, "side": "bilateral"},
            "load_prescription": {"mode": "kg", "min": 70, "max": 90}}
    session = PlannedSession.model_validate({
        "id": "s_lower00001", "day": "wed", "sport": "strength", "title": "Lower", "purpose": "hold it",
        "prescription": {
            "description": "two sets",
            "general_info": {"title": "Lower", "purpose": "hold it", "workout_type": "lower", "difficulty": 4,
                             "estimated_duration_minutes": 20, "equipment_needed": []},
            "blocks": [{"block_type": "main", "title": "Main", "format": {"kind": "straight_sets"}, "items": [item]}],
        },
    })
    done = StrengthSetActual.model_validate(lifted_set(1, 80, 4))
    past = StrengthPast([StrengthLog(dt.date(2026, 6, 24), "k", "s_earlier", [LoggedSet(done, None, None, False)])], {})
    exercise = pv._structure_view(session, past=past, day=dt.date(2026, 7, 1)).blocks[0].items[0]
    assert (exercise.last.date, exercise.last.label) == (dt.date(2026, 6, 24), "80 kg × 4")
    assert [(start.set_index, start.load, start.reps) for start in exercise.starts] == [(1, 80, 4), (2, 80, 4)]


def _swim_session():
    return PlannedSession.model_validate({
        "id": "s_catch00002", "day": "wed", "sport": "swim", "title": "D02 AM — Catch I", "purpose": "set the catch",
        "prescription": {
            "description": "drill day",
            "general_info": {"title": "Catch I", "purpose": "catch", "workout_type": "drill",
                             "estimated_duration_minutes": 62.0, "estimated_distance_meters": 2400.0,
                             "pool_length": "50m", "difficulty": 4},
            "session_structure": [
                {"type": "segment", "name": "Warm-up", "intent": "warmup", "activity": "easy_swim",
                 "equipment": ["fins"],
                 "prescription": {"mode": "distance", "distance_meters": 400.0},
                 "targets": {"rpe": {"min": 2, "max": 3}}},
                {"type": "segment", "name": "Main", "intent": "work", "activity": "swim",
                 "equipment": ["snorkel"],
                 "prescription": {"mode": "distance", "distance_meters": 800.0},
                 "targets": {"rpe": {"min": 3, "max": 4}}},
            ],
        },
    })


def test_build_session_view_planned_swim():
    ps = _swim_session()
    sv = pv.build_session_view(dt.date(2026, 6, 29), ps,
                               report=None, today=dt.date(2026, 6, 17))
    assert sv.id == "s_catch00002"
    assert sv.date == dt.date(2026, 7, 1) and sv.weekday == "Wed" and sv.part == "AM"
    assert sv.status == "planned"
    assert sv.distance_label == "2,400 m" and sv.pool_length == "50m"
    assert sv.rpe_overall == "RPE 2–4"
    assert sv.equipment == ["fins", "snorkel"]
    assert sv.structure.kind == "endurance" and len(sv.structure.steps) == 2
    assert sv.execution is None


def _exec_report(**overrides):
    from traen.schemas.execution import (
        ComponentScores,
        ExecutionStatus,
        MetricDelta,
        Provenance,
        SessionExecutionReport,
    )
    base = dict(
        session_id="s_x", date=dt.date(2026, 7, 1), weekday="Wednesday",
        sport="swim", title="t", purpose="p",
        status=ExecutionStatus.COMPLETED, provenance=Provenance.GARMIN_MATCHED,
        matched_activity_id="act-1",
        deltas=[
            MetricDelta(metric="duration_min", planned=62.0, actual=58.0, delta=-4.0, delta_pct=-6.5),
            MetricDelta(metric="distance_km", planned=None, actual=2.35),
            MetricDelta(metric="load", planned=44.0, actual=40.0, delta=-4.0, delta_pct=-9.1),
        ],
        scores=ComponentScores(duration=100.0, intensity=88.0, structure=None,
                               composite=92.5, weights={"duration": 0.5, "intensity": 0.5}),
        adherence_score=88.0, adherence_verdict="mostly", adherence_applicable=True,
    )
    base.update(overrides)
    return SessionExecutionReport(**base)


def test_build_session_view_execution_join():
    ps = _swim_session()
    sv = pv.build_session_view(dt.date(2026, 6, 29), ps,
                               report=_exec_report(), today=dt.date(2026, 7, 2))
    assert sv.status == "completed"
    ex = sv.execution
    assert ex.executed and ex.provenance == "garmin_matched"
    assert ex.score == 92.5
    assert [(c.name, c.value, c.weight) for c in ex.components] == [
        ("duration", 100.0, 0.5), ("intensity", 88.0, 0.5),
    ]
    deltas = {d.metric: d for d in ex.deltas}
    assert deltas["duration"].planned_label == "1:02 h"  # the app's one duration format, as the screen writes it
    assert deltas["duration"].actual_label == "58 min"
    assert deltas["duration"].delta_label == "−4 min"
    assert deltas["distance"].planned_label is None
    assert deltas["distance"].actual_label == "2.4 km"
    assert deltas["load"].delta_label == "−4"
    # Each label's number beside it, in the metric's unit, so the screen never parses a label back.
    assert (deltas["duration"].planned, deltas["duration"].actual) == (62, 58)
    assert (deltas["distance"].planned, deltas["distance"].actual) == (None, 2.35)  # the label rounds it
    assert ex.adherence_score == 88.0


def test_a_set_names_where_its_reps_were_done_and_the_reps_beyond_the_plan_come_last():
    """A lap has no set of its own (the comparator stamps each with set 1, a graded test's stages among them),
    so its row names none; an extra is no rep of the sets planned outside a repeat, whose roll-up it shares."""
    from traen.schemas.execution import BoutView

    reps = [  # set, planned name, outcome, the actual bout
        (None, "extra lap", None, {"actual_set_order": 1, "start_sec": 0}),
        (1, "200 stage", "on_target", {"actual_set_order": 1, "start_sec": None}),
        (1, "200 stage", "not_reached", None),
        (None, "400 hard", "over", {"actual_set_order": 2, "start_sec": 900}),
    ]
    report = _exec_report(
        bouts=[BoutView(order=i, set_id=s, planned_name=name if outcome else None, outcome=outcome or "extra")
               for i, (s, name, outcome, _) in enumerate(reps, start=1)],
        comparison={"bout_comparisons": [{"actual": actual} for *_, actual in reps]})
    ex = pv._execution_view(report)
    assert [(s.label, s.actual_count, s.planned_count, s.outcomes, s.done_in) for s in ex.sets] == [
        ("2 × 200 stage", 1, 2, ["on_target", "not_reached"], [None, None]),
        ("400 hard", 1, 1, ["over"], [2]),
        (None, 0, 0, ["extra"], [1]),
    ]


def test_a_swim_with_a_planned_distance_reads_its_distance_row_in_metres():
    from traen.analytics.execution import _metric_delta

    # The row as the report's own producer makes it: the done distance in hundredths of a km
    # (execution.py), the delta `_metric_delta` rounds to a tenth.
    def distance(sport, planned_km, done_km):
        rep = _exec_report(sport=sport, deltas=[_metric_delta("distance_km", planned_km, round(done_km, 2))])
        ex = pv.build_session_view(dt.date(2026, 6, 29), _swim_session(), report=rep,
                                   today=dt.date(2026, 7, 2)).execution
        (row,) = ex.deltas
        return row

    swim = distance("swim", 1.8, 1.749)
    assert (swim.planned_label, swim.actual_label, swim.delta_label) == ("1,800 m", "1,750 m", "−50 m")
    assert (swim.planned, swim.actual) == (1.8, 1.75)  # the numbers stay in km, the metric's unit
    # Each difference to 10 m, as the done distance is: never the report's tenth of a km.
    assert distance("swim", 1.8, 1.76).delta_label == "−40 m"
    assert distance("swim", 0.4, 0.35).delta_label == "−50 m"
    assert distance("swim", 1.5, 2.71).delta_label == "+1,210 m"
    assert distance("swim", 1.8, 1.8).delta_label is None
    run = distance("run", 1.8, 1.749)
    assert (run.planned_label, run.actual_label, run.delta_label) == ("1.8 km", "1.8 km", "−0.1 km")


def test_session_view_sets_activity_key_from_map():
    ps = _swim_session()
    rep = _exec_report(matched_activity_id="uuid-123")
    sv = pv.build_session_view(dt.date(2026, 6, 29), ps, report=rep,
                               today=dt.date(2026, 7, 2),
                               activity_key_by_uuid={"uuid-123": "1955"})
    assert sv.activity_key == "1955"


def test_session_view_activity_key_none_when_unmatched():
    ps = _swim_session()
    sv = pv.build_session_view(dt.date(2026, 6, 29), ps, report=None,
                               today=dt.date(2026, 7, 2), activity_key_by_uuid={})
    assert sv.activity_key is None


def test_build_session_view_partial_status_and_manual_flag():
    from traen.schemas.execution import ExecutionStatus, Provenance
    ps = _swim_session()
    sv = pv.build_session_view(dt.date(2026, 6, 29), ps,
        report=_exec_report(status=ExecutionStatus.PARTIAL), today=dt.date(2026, 7, 2),
    )
    assert sv.status == "partial"

    manual = _exec_report(
        status=ExecutionStatus.COMPLETED, provenance=Provenance.MANUAL_LOGGED,
        matched_activity_id=None, scores=None, deltas=[], adherence_score=None,
        adherence_verdict=None, adherence_applicable=False, flags=["no_device_data"],
    )
    sv2 = pv.build_session_view(dt.date(2026, 6, 29), ps,
                                report=manual, today=dt.date(2026, 7, 2))
    assert sv2.execution.no_device_data is True
    assert sv2.execution.provenance == "manual_logged"
    assert sv2.execution.score is None


def _write_week(plan_dir, iso, body):
    (plan_dir / "weeks").mkdir(parents=True, exist_ok=True)
    (plan_dir / "weeks" / f"{iso}.yaml").write_text(textwrap.dedent(body), encoding="utf-8")


def test_build_plan_payload_end_to_end(tmp_path):
    plan_dir = tmp_path / "plan"
    _write_week(plan_dir, "2026-W27", """
        iso_week: "2026-W27"
        sessions:
          - id: s_pv00000001
            day: tue
            sport: run
            title: "D01 PM — Shakeout"
            purpose: easy
            prescription:
              description: easy 5k
              general_info: {title: x, purpose: y, workout_type: easy,
                estimated_duration_minutes: 32.0, estimated_distance_km: 5.0, difficulty: 2}
              session_structure:
                - {type: segment, name: Easy run, intent: work, activity: run,
                   prescription: {mode: time, time_minutes: 32.0},
                   targets: {rpe: {min: 2, max: 3}}}
    """)
    from tests.traen.plan_import import import_files
    from traen.db.coach import seed_athlete
    from traen.db.session import get_engine

    coach_engine = get_engine()
    try:
        seed_athlete(coach_engine)  # the default athlete; the schema is at head
        import_files(coach_engine, plan_dir, allow_empty=True)
    finally:
        coach_engine.dispose()
    with open_session() as s:
        payload = pv.build_plan_payload(s, as_of=dt.date(2026, 6, 30), requested_weeks=["2026-W27"])
    assert payload.current_week == "2026-W27"
    assert len(payload.weeks) == 1
    wk = payload.weeks[0]
    assert wk.iso_week == "2026-W27" and len(wk.sessions) == 1
    assert wk.sessions[0].sport == "run" and wk.sessions[0].status == "today"


def test_payload_carries_commitments_and_unplanned(seed_coach_db):
    """Gap 22 calendar surfaces: EXPECTED commitment occurrences render for
    today and future days only, collapsed to one row per (date, commitment);
    executed-but-unmatched activities ride along as unplanned rows, labelled
    when commitment-attributed. The adherence rollup counts neither."""
    from datetime import UTC, datetime

    from traen.coach.commitments import put_commitment
    from traen.enums import SportType
    from traen.plan.commitments import StandingCommitment
    from traen.timezone import use_athlete_zone

    seed_coach_db(weeks={"2026-W27": TUE_RUN_YAML})

    def _seed_act(s, *, sport, started_at, minutes, km, pid, title=None):
        return add_activity(s, started_at, sport=sport, minutes=minutes, key=pid,
                            distance_km=km, load_score=20.0, title=title)

    # The two activities are planted at UTC instants that are Monday morning and evening in
    # Copenhagen; no athlete zone is stored, so the process TZ would date them otherwise
    # (Monday's evening run is Tuesday in Auckland, the morning leg Sunday west of UTC-5).
    with use_athlete_zone("Europe/Copenhagen"), open_session() as s:
        put_commitment(s, StandingCommitment.model_validate({
            "label": "Bike commute",
            "sport": "bike",
            "active_from": dt.date(2026, 1, 1),
            "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
            "expected": {"duration_minutes": 31.0, "distance_km": 13.3, "estimated_load": 19.0},
            "load_basis": "device",
            "consumes_availability": False,
            "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45,
                           "distance_km_min": 10.0, "distance_km_max": 17.0},
        }))
        # Monday (past, relative to as_of=Tuesday): one commute-shaped bike leg
        # and one plain evening run, neither linked to any plan session.
        _seed_act(s, sport=SportType.BIKE,
                  started_at=datetime(2026, 6, 29, 5, 30, tzinfo=UTC),
                  minutes=31, km=13.2, pid="leg-mon-am")
        _seed_act(s, sport=SportType.RUN,
                  started_at=datetime(2026, 6, 29, 16, 0, tzinfo=UTC),
                  minutes=45, km=8.0, pid="run-mon-pm", title="Evening run")
        payload = pv.build_plan_payload(s, as_of=dt.date(2026, 6, 30), requested_weeks=["2026-W27"])

    wk = payload.weeks[0]

    # Expected occurrences: today (Tue 06-30) through Friday — never the past.
    days = sorted({c.date for c in wk.commitments})
    assert days == [dt.date(2026, 6, 30), dt.date(2026, 7, 1),
                    dt.date(2026, 7, 2), dt.date(2026, 7, 3)]
    first = wk.commitments[0]
    assert first.label == "Bike commute" and first.sport == "bike"
    assert first.count == 2 and first.duration_min == 62.0
    assert first.distance_label == "26.6 km"
    assert first.load_basis == "device"

    # Executed-but-unmatched rows: the leg is labelled, the run is not.
    assert {u.date for u in wk.unplanned} == {dt.date(2026, 6, 29)}
    bike = next(u for u in wk.unplanned if u.sport == "bike")
    assert bike.commitment_label == "Bike commute"
    assert bike.activity_key == "leg-mon-am"
    run = next(u for u in wk.unplanned if u.sport == "run")
    assert run.commitment_label is None
    assert run.title == "Evening run"
    assert run.duration_min == 45.0

    # The adherence rollup is about the PLAN: neither surface moves it.
    assert wk.rollup.session_count == 1
    assert wk.rollup.done_count == 0


def test_recovery_intent_swim_is_work_not_rest():
    steps = [
        {"type": "segment", "name": "Easy recovery", "intent": "recovery", "activity": "easy_swim",
         "prescription": {"mode": "distance", "distance_meters": 600.0}, "targets": {"rpe": {"min": 1, "max": 2}}},
        {"type": "segment", "name": "Rest", "intent": "recovery", "activity": "rest",
         "prescription": {"mode": "time", "time_seconds": 20.0}},
    ]
    out = pv.normalize_steps(steps, sport="swim")
    assert out[0].kind == "work" and out[0].measure == "600 m"
    assert out[1].kind == "rest" and out[1].measure == "20 s"


def test_equipment_humanized():
    steps = [
        {"type": "segment", "name": "Main", "intent": "work", "activity": "swim",
         "equipment": ["tempo_trainer", "pull_buoy"],
         "prescription": {"mode": "distance", "distance_meters": 400.0},
         "targets": {"rpe": {"min": 3, "max": 4}}},
    ]
    out = pv.normalize_steps(steps, sport="swim")
    assert out[0].equipment == ["tempo trainer", "pull buoy"]


def test_zone_target_chip_names_the_zone_once(seed_coach_db):
    """A zone is stored as its band is named, so the chip shows that name once.

    The contract's ``intensity: {zone: Z2, of: ftp}`` reads "Z2", never "ZZ2",
    and swim's named CSS bands read as authored.
    """
    seed_coach_db(weeks={"2026-W27": ZONE_TARGET_WEEK_YAML})
    with open_session() as s:
        payload = pv.build_plan_payload(s, as_of=dt.date(2026, 6, 30), requested_weeks=["2026-W27"])
    chips = {sv.sport: sv.structure.steps[0].targets for sv in payload.weeks[0].sessions}
    assert chips == {"bike": ["Z2"], "swim": ["Endurance"]}


def test_bare_zone_number_gets_its_one_z():
    # The schema keeps a zone string verbatim, so a quoted "2" can be stored.
    steps = [
        {"type": "segment", "name": "Steady", "intent": "work", "activity": "ride",
         "prescription": {"mode": "time", "time_minutes": 60.0},
         "targets": {"intensity": {"zone": "2", "of": "ftp"}}},
    ]
    assert pv.normalize_steps(steps, sport="bike")[0].targets == ["Z2"]


def test_an_rpe_distance_step_profiles_as_the_derived_duration_times_it():
    """#460's profile segment times an untargeted step "exactly as the plan's derived
    duration times it" (the merge of main's m003 into the session-stimulus phase 4). Since
    W2a an RPE reads in its sport's own zone system, so the segment must hand the sport to
    the estimator's fallback, as ``session_duration_minutes`` does."""
    from traen.analytics.forecast.estimator import session_duration_minutes

    profile = {"css": 1.25, "threshold_speed": 1000.0 / 240.0}
    for sport, metres, workout_type in (("swim", 400.0, "aerobic_endurance"), ("run", 3000.0, "easy")):
        step = {"type": "segment", "name": "Steady", "intent": "work", "activity": sport,
                "prescription": {"mode": "distance", "distance_meters": metres},
                "targets": {"rpe": {"min": 3, "max": 3}}}
        session = PlannedSession.model_validate({
            "day": "tue", "sport": sport, "title": "T", "purpose": "test",
            "prescription": {
                "description": "test", "session_structure": [step],
                "general_info": {"title": "T", "purpose": "test", "workout_type": workout_type,
                                 "estimated_duration_minutes": 30, "difficulty": 3},
            },
        })
        derived = session_duration_minutes(session, profile, {})
        assert derived.resolved
        segment = pv.normalize_steps([step], sport=sport, metrics=profile)[0].profile
        assert segment.intensity is None  # an RPE is never shown as the target's fraction
        assert segment.duration_s == pytest.approx(derived.minutes * 60.0, abs=0.6), sport


def test_mixed_week_payload_from_seeded_store(tmp_path, seed_coach_db):
    """A week with nested swim repeats and strength blocks builds a full payload.

    Successor of the pre-Postgres-cutover smoke test that read the real athlete
    coach.db file — the store lives in Postgres now, so the same structural
    shapes (decomposed repeat groups, strength blocks) are seeded instead.
    """
    seed_coach_db(weeks={"2026-W27": MIXED_WEEK_YAML})
    with open_session() as s:
        payload = pv.build_plan_payload(s, as_of=dt.date(2026, 6, 30), requested_weeks=["2026-W27"])
    assert payload is not None and payload.weeks
    kinds = set()
    has_group = False
    for wk in payload.weeks:
        for sv in wk.sessions:
            assert sv.structure.kind in {"endurance", "strength", "simple"}
            kinds.add(sv.structure.kind)
            if sv.structure.kind == "endurance":
                has_group = has_group or any(st.kind == "group" for st in sv.structure.steps)
    assert "strength" in kinds
    assert has_group  # the 8 × 100 repeat decomposes into a group step
    strength = next(
        session
        for week in payload.weeks
        for session in week.sessions
        if session.structure.kind == "strength"
    )
    exercise = strength.structure.blocks[0].items[0]
    assert [strength_set.set_index for strength_set in exercise.sets] == [1, 2, 3]
    assert exercise.sets[0].target_reps_min == 6
    assert exercise.sets[0].target_load_max == 72.5
    assert exercise.program_exercise_id == "back-squat"


def test_week_rollup_hours_sessions_key_by_sport():
    def sv(sport, dur, key=False):
        return SessionView(
            id=f"{sport}-{dur}", date=date(2026, 6, 18), weekday="Thu",
            sport=sport, title="t", purpose="p", status="planned", key=key,
            duration_min=dur, description="",
            structure=StructureView(kind="endurance"),
        )
    r = pv._week_rollup([sv("swim", 60.0), sv("run", 30.0, key=True), sv("strength", None)], None)
    assert r.total_hours == 1.5
    assert r.session_count == 3
    assert r.key_count == 1
    assert [(h.sport, h.hours) for h in r.by_sport] == [("swim", 1.0), ("run", 0.5), ("strength", 0.0)]
    assert r.done_count == 0 and r.executed_hours is None


# ─── Stable session id (Task 5) ──────────────────────────────────────────────


def _ps(sid=None):
    d = {"day": "tue", "sport": "run", "title": "Easy Run", "purpose": "aerobic",
         "prescription": {"description": "easy",
            "general_info": {"title": "Easy Run", "purpose": "aerobic", "workout_type": "easy",
                             "estimated_duration_minutes": 30.0, "difficulty": 3},
            "session_structure": [{"type": "segment", "name": "R", "intent": "work",
                "activity": "run", "description": "z2",
                "prescription": {"mode": "time", "time_minutes": 30.0}}]}}
    if sid:
        d["id"] = sid
    return PlannedSession.model_validate(d)


def test_session_view_is_named_by_its_session_id():
    monday = dt.date(2026, 6, 15)
    sv = pv.build_session_view(monday, _ps("s_stable0001"), None, monday)
    assert sv.id == "s_stable0001"


def test_week_reports_share_one_revisions_read(seed_coach_db, monkeypatch):
    """Every stored week's execution report reads its sessions' revisions from the one
    read the payload makes — not one round trip per week."""
    seed_coach_db(weeks={
        "2026-W26": TUE_RUN_YAML.replace("2026-W27", "2026-W26").replace("s_pv00000002", "s_pv00000003"),
        "2026-W27": TUE_RUN_YAML,
    })
    from traen.analytics import execution
    from traen.analytics.prediction import scoring

    reads = []
    real = scoring.session_revisions

    def counted(db, ids):
        reads.append(sorted(set(ids)))
        return real(db, ids)

    monkeypatch.setattr(pv, "session_revisions", counted)
    monkeypatch.setattr(execution, "session_revisions", counted)
    with open_session() as s:
        payload = pv.build_plan_payload(s, as_of=dt.date(2026, 6, 30), requested_weeks=["2026-W26", "2026-W27"])
    assert [w.iso_week for w in payload.weeks] == ["2026-W26", "2026-W27"]
    assert reads == [["s_pv00000002", "s_pv00000003"]]


def _in_window(start: date, today: date, current: str | None = None) -> bool:
    year, week, _ = start.isocalendar()
    return pv.in_plan_window(start, f"{year}-W{week:02d}", today=today, current_week=current)


def test_the_window_is_this_week_the_two_before_and_every_later_one():
    today = date(2026, 10, 14)  # a Wednesday of W42
    assert _in_window(date(2026, 9, 28), today)       # W40, two weeks back
    assert not _in_window(date(2026, 9, 21), today)   # W39, three weeks back
    assert _in_window(date(2026, 10, 12), today) and _in_window(date(2027, 3, 1), today)


def test_the_window_always_holds_an_ended_plans_current_week():
    """A plan that ended months ago: Today still reads its last week."""
    assert _in_window(date(2026, 8, 31), date(2026, 10, 13), current="2026-W36")
    assert not _in_window(date(2026, 8, 31), date(2026, 10, 13), current="2026-W42")


def test_a_scoped_payload_builds_only_its_weeks(seed_coach_db):
    """Requested weeks load alone, and a week reads the same in a wider window."""
    seed_coach_db(weeks={
        "2026-W24": run_week("2026-W24", "s_pv00000024"),
        "2026-W25": run_week("2026-W25", "s_pv00000025"),
        "2026-W27": run_week("2026-W27", "s_pv00000027"),
        "2026-W29": run_week("2026-W29", "s_pv00000029"),
    })
    as_of = dt.date(2026, 6, 30)  # W27: the window starts at W25
    with open_session() as s:
        window = pv.build_plan_payload(s, as_of=as_of, requested_weeks=["2026-W27", "2026-W29"])
        history = pv.build_plan_payload(s, as_of=as_of, requested_weeks=["2026-W24"])
        everything = pv.build_plan_payload(
            s, as_of=as_of, requested_weeks=["2026-W24", "2026-W25", "2026-W27", "2026-W29"],
        )
    assert [w.iso_week for w in window.weeks] == ["2026-W27", "2026-W29"]
    assert window.current_week == "2026-W27"
    assert [w.iso_week for w in history.weeks] == ["2026-W24"]
    assert history.current_week == "2026-W27"
    assert [w.iso_week for w in everything.weeks] == ["2026-W24", "2026-W25", "2026-W27", "2026-W29"]
    # The same week reads the same whichever payload carries it.
    assert window.weeks[0] == everything.weeks[2]


def test_a_requested_missing_week_is_an_empty_plan_week(seed_coach_db):
    """A requested week with no stored row is built as an empty plan week (plan-store package 3):
    no sessions and no note, and what was recorded in it would show as unplanned."""
    seed_coach_db(weeks={"2026-W27": TUE_RUN_YAML})
    with open_session() as s:
        history = pv.build_plan_payload(s, as_of=dt.date(2026, 6, 30), requested_weeks=["2026-W20"])
    assert history is not None and history.current_week == "2026-W27"
    assert [(w.iso_week, w.sessions, w.notes, w.unplanned) for w in history.weeks] == [("2026-W20", [], None, [])]
