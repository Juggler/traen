"""The segment map on a recording with the watch's own steps (WP15).

The comparator pairs such a recording on its steps, and a comparison's ``actual.order`` is then a
place among the watch's steps, not among the stored work bouts; the map must read the same list,
or ``rep:1`` (the easy block, which the watch recorded as its warm-up) would land on a stride.
The subject is built in memory: the map is a projection of the stored rows plus the plan.
"""

from __future__ import annotations

import datetime as dt

import pytest

from traen.analytics.adherence import adherence_to_dict, classify
from traen.analytics.session_analysis.segments import build_structure
from traen.analytics.session_analysis.subject import SessionSubject, no_stream_coverage
from traen.db.models import ActivityResult, RawActivity
from traen.enums import SportType
from traen.transformers.plan_flattener import flatten_plan


def _timed(name: str, intent: str, minutes: float) -> dict:
    return {"type": "segment", "name": name, "intent": intent,
            "prescription": {"mode": "time", "time_minutes": minutes}}


PLAN = [
    _timed("Easy", "work", 30),
    {"type": "repeat", "name": "Strides", "repeat": {"count": 4},
     "children": [_timed("Stride", "work", 0.3333), _timed("Jog", "recovery", 1)]},
    _timed("Easy finish", "cooldown", 5),
]

#: The watch's steps: warm-up, 4 strides with a jog between each, cool-down (the last jog skipped).
STEPS = [("warmup", 1800), ("active", 21), ("recovery", 60), ("active", 21), ("recovery", 60), ("active", 21),
         ("recovery", 60), ("active", 21), ("cooldown", 337)]


def _interval_analysis() -> dict:
    stored, clock = [], 0
    for order, (kind, seconds) in enumerate(STEPS, start=1):
        stored.append({"order": order, "kind": kind, "start_sec": clock, "end_sec": clock + seconds,
                       "duration_sec": seconds, "distance_m": None, "avg_speed": None, "avg_power": None,
                       "avg_hr": None})
        clock += seconds
    bouts = [dict(s) for s in stored if s["kind"] == "active"]
    recoveries = [{"order": i + 1, "start_sec": a["end_sec"], "end_sec": b["start_sec"],
                   "duration_sec": b["start_sec"] - a["end_sec"]} for i, (a, b) in enumerate(zip(bouts, bouts[1:]))]
    return {"sets": [{"set_order": 1, "bouts": bouts, "recoveries": recoveries}], "watch_steps": stored}


def _subject() -> SessionSubject:
    analysis = _interval_analysis()
    total_min = sum(seconds for _, seconds in STEPS) // 60 + 1
    activity = ActivityResult(sport_type=SportType.RUN, duration_minutes=total_min, interval_analysis=analysis)
    adherence = adherence_to_dict(classify(SportType.RUN, PLAN, analysis))
    return SessionSubject(
        activity=activity, raw=RawActivity(provider="garmin", provider_activity_id="steps-run"),
        activity_key="steps-run", day=dt.date(2026, 10, 14), iso_week="2026-W42", stream=None,
        coverage=no_stream_coverage(None), laps=[], lengths=[], summary=None, entry=None, planned=None,
        session_revision=None, general_info={}, all_planned=flatten_plan(SportType.RUN, PLAN),
        adherence=adherence, adherence_failed=None, profile={}, zone_sets={},
    )


def test_each_rep_is_the_watch_step_the_comparator_paired_it_with():
    structure = build_structure(_subject())
    reps = {s.id: (s.start_s, s.end_s) for s in structure.segments if s.kind == "rep"}
    assert reps == {"rep:1": (0, 1800), "rep:2": (1800, 1821), "rep:3": (1881, 1902), "rep:4": (1962, 1983),
                    "rep:5": (2043, 2064)}
    assert structure.missing == []


def test_the_rest_after_a_stride_is_the_watch_recovery_step_and_the_last_has_none():
    structure = build_structure(_subject())
    rests = {s.id: (s.start_s, s.end_s) for s in structure.segments if s.kind == "rest"}
    assert rests == {"rest:2": (1821, 1881), "rest:3": (1902, 1962), "rest:4": (1983, 2043)}
    cooldown = next(s for s in structure.segments if s.kind == "cooldown")
    assert (cooldown.start_s, cooldown.end_s) == (2064, structure.total_s)


def test_the_map_numbers_laps_as_the_graded_comparator_does():
    """A graded ladder's ``actual.order`` is a place among the laps with a duration
    (``adherence._lap_bouts``); ``segments._lap_bounds`` is indexed by it, so it must keep every
    such lap. Two laps clamped to stream offset 0 (the transform clamps laps before the stream's
    start) left the first with no extent, and dropping it moved every later stage onto its
    neighbour's lap (survey C-14)."""
    from types import SimpleNamespace

    from traen.analytics.adherence import _lap_bouts
    from traen.analytics.session_analysis.segments import _lap_bounds

    laps = [SimpleNamespace(split_order=n, duration_seconds=seconds, stream_offset_s=offset)
            for n, seconds, offset in [(1, 60, 0), (2, 300, 0), (3, 300, 300), (4, 0, 600), (5, 300, 600)]]
    bounds = _lap_bounds(laps)
    bouts = _lap_bouts([{"duration_seconds": lap.duration_seconds} for lap in laps])
    assert len(bounds) == len(bouts) == 4
    assert [order for order, _, _ in bounds] == [1, 2, 3, 5]
    assert bounds[0] == (1, 0, 1) and bounds[1] == (2, 0, 300) and bounds[3] == (5, 600, 900)


# ── a graded ladder judged on its laps ──────────────────────────────────────

#: An invented talk-test ride: a warm-up, five ascending stages at % of FTP and a long cool-down.
_GRADED_INFO = {"workout_type": "test", "test_protocol_id": "lt1_power_talk"}
_GRADED_FTP = 250.0


def _graded_step(name: str, intent: str, seconds: int, percent: int | None = None) -> dict:
    step = {"type": "segment", "name": name, "intent": intent,
            "prescription": {"mode": "time", "time_minutes": seconds / 60}}
    if percent is not None:
        step["targets"] = {"intensity": {"percent": percent, "of": "ftp"}}
    return step


GRADED_PLAN = [
    _graded_step("Warm-up", "warmup", 480),
    *(_graded_step(f"Stage {n}", "work", 180, pct) for n, pct in enumerate((50, 60, 70, 80, 90), start=1)),
    _graded_step("Cool-down", "cooldown", 1200),
]

#: The laps (seconds, watts): the warm-up, three stages, two short laps of an abandoned fourth
#: stage, the cool-down, and the short lap a stop press leaves at the end.
GRADED_LAPS = [(480, 100), (180, 125), (180, 150), (180, 175), (15, 195), (5, 200), (1100, 110), (20, 0)]


def _graded_subject() -> SessionSubject:
    from traen.analytics.adherence import stage_evidence
    from traen.db.models import ActivitySplit

    laps, clock = [], 0
    for order, (seconds, watts) in enumerate(GRADED_LAPS):
        laps.append(ActivitySplit(split_order=order, duration_seconds=seconds, stream_offset_s=clock,
                                  avg_power=watts, split_type="unclassified"))
        clock += seconds
    activity = ActivityResult(sport_type=SportType.BIKE, duration_minutes=clock // 60, interval_analysis=None)
    adherence = adherence_to_dict(classify(
        SportType.BIKE, GRADED_PLAN, None, athlete_metrics={"ftp": _GRADED_FTP}, general_info=_GRADED_INFO,
        laps=stage_evidence(laps),
    ))
    return SessionSubject(
        activity=activity, raw=RawActivity(provider="garmin", provider_activity_id="graded-ride"),
        activity_key="graded-ride", day=dt.date(2026, 10, 14), iso_week="2026-W42", stream=None,
        coverage=no_stream_coverage(None), laps=laps, lengths=[], summary=None, entry=None, planned=None,
        session_revision=None, general_info=_GRADED_INFO, all_planned=flatten_plan(SportType.BIKE, GRADED_PLAN),
        adherence=adherence, adherence_failed=None, profile={"ftp": _GRADED_FTP}, zone_sets={},
    )


def test_a_graded_ladders_cooldown_is_the_lap_the_comparator_paired_with_it():
    """The graded comparator aligns the whole plan to the laps and keeps only the stages and the
    unpaired laps, so the lap it paired with the plan's cool-down reaches the map in no comparison.
    The cool-down is that lap: the last lap after the last stage that no comparison names. Placed
    after the last segment instead, it landed on the stop press's lap behind it, or on nothing, and
    the cool-down lap had no segment at all."""
    structure = build_structure(_graded_subject())
    assert structure.alignment.basis == "comparator_laps"
    by_id = {s.id: s for s in structure.segments}
    assert [by_id[f"rep:{n}"].lap for n in (1, 2, 3)] == [1, 2, 3]
    cooldown = by_id["cooldown"]
    assert (cooldown.start_s, cooldown.end_s, cooldown.lap) == (1040, 2140, 6)
    assert cooldown.target is not None and cooldown.target.duration_s == 1200
    unmatched = sorted((s.start_s, s.end_s) for s in structure.segments if s.kind == "unmatched")
    assert unmatched == [(1020, 1035), (1035, 1040), (2140, 2160)]
    assert [s.id for s in structure.segments].count("cooldown") == 1
    assert [m.outcome for m in structure.missing] == ["not_reached", "not_reached"]


# ── the rest between two detector sets ─────────────────────────────────────

#: An invented ride the detector stored as two sets of two 5-min bouts at FTP, 3 min easy inside
#: each set, and a 7-min easy spell between the sets, which no set holds.
_SETS = [((300, 600), (780, 1080)), ((1500, 1800), (1980, 2280))]
_SETS_TOTAL_S = 2580


def _two_set_analysis() -> dict:
    sets, order = [], 0
    for set_order, bouts in enumerate(_SETS, start=1):
        stored = []
        for start, end in bouts:
            order += 1
            stored.append({"order": order, "start_sec": start, "end_sec": end, "duration_sec": end - start,
                           "avg_power": 250.0})
        recoveries = [{"order": i + 1, "start_sec": a["end_sec"], "end_sec": b["start_sec"],
                       "duration_sec": b["start_sec"] - a["end_sec"], "avg_power": 120.0}
                      for i, (a, b) in enumerate(zip(stored, stored[1:]))]
        sets.append({"set_order": set_order, "bouts": stored, "recoveries": recoveries})
    return {"sets": sets}


def _two_set_subject(*, planned: bool, before: tuple[dict, ...] = ()) -> SessionSubject:
    from tests.traen.adherence_fixtures import rep_structure

    analysis = _two_set_analysis()
    plan = [*before, *rep_structure((0.0, 0.0), (0.0, 0.0))] if planned else []
    adherence = (
        adherence_to_dict(classify(SportType.BIKE, plan, analysis, athlete_metrics={"ftp": 250.0}))
        if planned else None
    )
    activity = ActivityResult(
        sport_type=SportType.BIKE, duration_minutes=_SETS_TOTAL_S // 60, interval_analysis=analysis,
    )
    return SessionSubject(
        activity=activity, raw=RawActivity(provider="garmin", provider_activity_id="two-sets"),
        activity_key="two-sets", day=dt.date(2026, 10, 14), iso_week="2026-W42", stream=None,
        coverage=no_stream_coverage(None), laps=[], lengths=[], summary=None, entry=None, planned=None,
        session_revision=None, general_info={}, all_planned=flatten_plan(SportType.BIKE, plan) if planned else [],
        adherence=adherence, adherence_failed=None, profile={"ftp": 250.0}, zone_sets={},
    )


def test_the_rest_between_two_detector_sets_is_the_rest_after_the_sets_last_rep():
    """The detector stores a recovery only inside its set, so the easy spell between two sets was in
    no segment, and no read could address it. Aligned to the plan, it is ``rest:N`` after the
    set's last rep N, with the plan's recovery after that rep as its target."""
    structure = build_structure(_two_set_subject(planned=True))
    assert structure.alignment.basis == "comparator"
    rests = {s.id: (s.start_s, s.end_s, s.source) for s in structure.segments if s.kind == "rest"}
    assert rests == {"rest:1": (600, 780, "recovery"), "rest:2": (1080, 1500, "bout_bounds"),
                     "rest:3": (1800, 1980, "recovery")}
    set_rest = next(s for s in structure.segments if s.id == "rest:2")
    assert set_rest.bout is None and set_rest.target is not None


def test_the_rest_between_two_detector_sets_is_a_recovery_without_a_plan():
    structure = build_structure(_two_set_subject(planned=False))
    assert structure.alignment.basis == "bouts_only"
    recoveries = {s.id: (s.start_s, s.end_s) for s in structure.segments if s.kind == "recovery"}
    assert recoveries == {"recovery:1": (600, 780), "recovery:2": (1080, 1500), "recovery:3": (1800, 1980)}


@pytest.mark.parametrize(("steps", "target_s"), [((180, 120), None), ((300,), 300)])
def test_a_warm_up_of_several_steps_is_held_to_no_single_one(steps, target_s):
    """The warm-up segment is everything before the first rep. Held to the plan's first warm-up step
    alone, 3 min easy and 2 min steady done exactly read as five minutes against a target of three."""
    before = tuple(_graded_step(f"Warm-up {i}", "warmup", seconds, 60) for i, seconds in enumerate(steps))
    structure = build_structure(_two_set_subject(planned=True, before=before))
    warm = next(s for s in structure.segments if s.kind == "warmup")
    assert (warm.start_s, warm.end_s) == (0, 300)
    assert (warm.target.duration_s if warm.target else None) == target_s
