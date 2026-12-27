"""The status ladder: a matched session judged on what its plan asked for (WORKLOG WP16).

The rule is stated once, in ``traen.analytics.execution``'s module docstring; these cases hold
each rung and each edge, on synthetic sessions shaped like the ones the matching review found
misread (strength judged by its minutes, a typed entry, unrecorded warm-up walks, a planned
distance covered faster than estimated, a rep the comparator could not pair). The pure ladder
first, then the same through the per-session report, on real plan sessions, in both its modes.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

from traen.analytics.execution import _anchor_reads, _classify_completed, _comparable_load, _session_report
from traen.analytics.week import PlannedSessionEntry
from traen.db.models import ActivityResult
from traen.enums import LoadBasis, SportType
from traen.plan.schema import PlannedSession
from traen.schemas.execution import ExecutionStatus, SetView
from traen.schemas.interval_adherence import PlannedBout
from traen.schemas.strength import StrengthExecutionSummary

COMPLETED, PARTIAL, MODIFIED = ExecutionStatus.COMPLETED, ExecutionStatus.PARTIAL, ExecutionStatus.MODIFIED


def _bout(intent: str = "work", *, minutes: float | None = None, metres: float | None = None,
          set_id: int | None = None) -> PlannedBout:
    return PlannedBout(
        order=0, set_id=set_id, intent=intent, name=intent,
        duration_seconds=minutes * 60.0 if minutes is not None else None, distance_meters=metres,
        intensity_zone=None, intensity_percent=None, intensity_of=None, rpe_min=None, rpe_max=None,
        cadence_min=None, cadence_max=None, recovery_seconds_after=None, recovery_style=None,
    )


def _status(*, sport: str = "run", planned: float | None = 40.0, actual: float | None = 40.0,
            plan: list[PlannedBout] | None = None, km: float | None = None, tier: str = "full",
            sets: list[SetView] | None = None, reason: str | None = None,
            strength: StrengthExecutionSummary | None = None) -> ExecutionStatus:
    return _classify_completed(
        sport=sport, planned_min=planned, actual_min=actual, plan=plan or [], actual_distance_km=km,
        data_tier=tier, sets=sets or [], adherence_reason=reason, strength=strength,
    )


def _log(planned: int, done: int, skipped: int = 0) -> StrengthExecutionSummary:
    """A set log's counts: ``done`` is ``logged_set_count`` (performed or as prescribed), and the
    skipped sets are apart from it, as ``build_strength_execution`` counts them."""
    return StrengthExecutionSummary(planned_set_count=planned, logged_set_count=done, skipped_count=skipped,
                                    statement="synthetic")


#: An easy run behind a warm-up walk and a cool-down walk: 20 minutes of running, 35 in the estimate.
WALKED = [_bout("warmup", minutes=10), _bout("work", minutes=20), _bout("cooldown", minutes=5)]
#: 10 km prescribed by distance: its estimated minutes come from a pace, none from a step.
TEN_K = [_bout("work", metres=10_000)]
#: An easy block, four strides with jogs between, a cool-down: 35 1/3 minutes before the cool-down.
STRIDES = ([_bout("work", minutes=30)]
           + [b for _ in range(4) for b in (_bout("work", minutes=20 / 60, set_id=1),
                                            _bout("recovery", minutes=1, set_id=1))]
           + [_bout("cooldown", minutes=5)])


# ── rule 0: minutes or load within 20 % is done (D192) ─────────────────────────


def test_a_swim_that_skipped_a_set_but_swam_its_minutes_is_done():
    """The owner's swim: 1:40 against 1:30 (111 %), the 4 x 50 skipped and 300 m swum elsewhere.
    Rule 5 read the unpaired set as modified."""
    sets = [SetView(set_id=2, planned_count=4, actual_count=0, missed_count=4)]
    assert _status(sport="swim", planned=90, actual=100, tier="manual", sets=sets) is COMPLETED


@pytest.mark.parametrize(("actual", "status"), [(32, COMPLETED), (31.9, PARTIAL), (48, COMPLETED),
                                                (48.1, MODIFIED)])
def test_the_band_edges_are_80_and_120_percent(actual, status):
    """Outside the band the rest of the ladder judges: short is partial, unpaired is modified."""
    sets = [SetView(set_id=1, planned_count=4, actual_count=0)]
    assert _status(planned=40, actual=actual, plan=[_bout("work", minutes=40)], sets=sets) is status


def test_load_within_the_band_is_enough_on_its_own():
    """Minutes 30 % short, load at 90 %: one of the two suffices."""
    plan = [_bout("work", minutes=60)]
    assert _classify_completed(
        sport="run", planned_min=60, actual_min=42, plan=plan, actual_distance_km=None, data_tier="full",
        sets=[], adherence_reason=None, strength=None, planned_load=50, actual_load=45,
    ) is COMPLETED
    assert _classify_completed(
        sport="run", planned_min=60, actual_min=42, plan=plan, actual_distance_km=None, data_tier="full",
        sets=[], adherence_reason=None, strength=None, planned_load=50, actual_load=39,
    ) is PARTIAL


@pytest.mark.parametrize(("sport", "basis", "compared"), [
    ("run", LoadBasis.PACE, True), ("bike", LoadBasis.POWER, True), ("swim", LoadBasis.DURATION, True),
    ("run", LoadBasis.PLANNED, False), ("bike", LoadBasis.DURATION, False), ("run", None, False),
    ("swim", LoadBasis.CSS, False),
])
def test_rule_0_compares_only_a_load_on_the_plans_scale(sport, basis, compared):
    """A tick's load is the plan's own estimate, and a ride's flat per-hour fallback is not on its
    planned load's scale: neither judges. A swim's flat rate is its rule."""
    activity = ActivityResult(sport_type=SportType(sport), load_score=50.0, load_basis=basis)
    assert (_comparable_load(sport, activity) == 50.0) is compared


def test_a_ride_since_costed_on_its_settled_curve_is_judged_on_the_ftp_of_its_day():
    """The plan counted on that FTP (D311): an hour at 0.9 of it is 81, whatever hindsight made of the load."""
    ride = {"sport_type": SportType.BIKE, "duration_minutes": 60, "load_score": 50.0,
            "load_basis": LoadBasis.POWER_CURVE}
    on_np = ActivityResult(**ride, intensity_ratio=0.9, session_intent={"intensity_ratio_basis": "np/ftp"})
    assert _comparable_load("bike", on_np) == pytest.approx(81.0)
    on_hr = ActivityResult(**ride, intensity_ratio=0.9, session_intent={"intensity_ratio_basis": "avg_hr/lthr"})
    assert _comparable_load("bike", on_hr) is None and _comparable_load("bike", ActivityResult(**ride)) is None


def test_the_band_never_overrides_a_strength_set_log():
    """Strength minutes are typed with a tick and its load is its minutes: the set log judges."""
    assert _classify_completed(
        sport="strength", planned_min=22, actual_min=22, plan=[], actual_distance_km=None, data_tier="manual",
        sets=[], adherence_reason=None, strength=_log(10, 6), planned_load=11, actual_load=11,
    ) is PARTIAL


# ── rule 1: strength is judged by its set log ──────────────────────────────────


def test_strength_is_judged_by_its_set_log_never_its_minutes():
    """A rehab session logged at nearly twice its estimate, with 17 of 19 sets, is done; so is a
    three-set session done in two thirds of its estimate. The minutes rule read the one as
    modified and the other as cut short."""
    assert _status(sport="strength", planned=25, actual=45, strength=_log(19, 17)) is COMPLETED
    assert _status(sport="strength", planned=30, actual=20, strength=_log(3, 3)) is COMPLETED


def test_an_under_logged_strength_session_is_partial_whatever_its_minutes():
    assert _status(sport="strength", planned=40, actual=40, strength=_log(21, 14)) is PARTIAL


@pytest.mark.parametrize(("done", "status"), [(17, COMPLETED), (16, PARTIAL)])
def test_the_strength_edge_is_85_percent_of_the_planned_sets(done, status):
    assert _status(sport="strength", strength=_log(20, done)) is status


@pytest.mark.parametrize(("done", "skipped", "status"), [
    (0, 25, PARTIAL),  # every set skipped
    (20, 5, PARTIAL),  # 80 % done
    (22, 3, COMPLETED),  # 88 % done: a skip alone never makes a session partial
    (17, 0, PARTIAL),  # the rest never logged
])
def test_a_skipped_set_is_not_a_done_one(done, skipped, status):
    """WORKLOG D40: the share is of the sets done, of 25 planned here; a set the athlete marked
    skipped counts as one never logged does."""
    assert _status(sport="strength", strength=_log(25, done, skipped=skipped)) is status


@pytest.mark.parametrize(("required", "optional", "status"), [
    ((8, 8), (4, 0), COMPLETED),  # the optional block left out: 8 of 12 sets, and every one that counts
    ((8, 7), (4, 0), COMPLETED),  # 7 of 8 is over 85 %
    ((8, 6), (4, 4), PARTIAL),  # an optional set never makes up for a required one
    ((5, 4), (0, 0), PARTIAL),
    ((7, 6), (0, 0), COMPLETED),
    ((19, 16), (0, 0), PARTIAL),
    ((20, 17), (0, 0), COMPLETED),  # a known limit (E-S308): three missed sets can be a whole exercise
    ((0, 0), (4, 3), PARTIAL),  # a session of optional exercises alone is judged on them all
    ((0, 0), (4, 4), COMPLETED),
])
def test_strength_is_judged_on_its_required_sets(required, optional, status):
    """The UX review of 2026-12-27: a finished session read "Partial" for the bench block its plan marked optional
    (WORKLOG D319, E-S308)."""
    log = StrengthExecutionSummary(
        planned_set_count=required[0] + optional[0], logged_set_count=required[1] + optional[1],
        required_set_count=required[0], required_logged_count=required[1], statement="synthetic")
    assert _status(sport="strength", strength=log) is status


def test_strength_with_no_set_log_is_not_judged():
    assert _status(sport="strength", planned=60, actual=10, strength=None) is COMPLETED
    assert _status(sport="strength", planned=60, actual=10, strength=_log(0, 0)) is COMPLETED


# ── rule 2: a typed entry or a self-report has no minutes verdict ──────────────


def test_a_typed_garmin_entry_is_not_judged_by_its_minutes():
    """A club swim typed into Garmin Connect as an hour against a 90-minute estimate, or as
    three hours: what was typed is not what a recording covers."""
    assert _status(sport="swim", planned=90, actual=60, tier="volume_only") is COMPLETED
    assert _status(sport="swim", planned=90, actual=270, tier="volume_only") is COMPLETED


def test_a_self_report_is_not_judged_by_its_minutes():
    assert _status(planned=40, actual=20, tier="manual") is COMPLETED
    assert _status(planned=40, actual=90, tier="manual") is COMPLETED


def test_a_garmin_summary_with_heart_rate_is_a_recording():
    """Only the typed tiers are exempt: a summary-only row that carries heart rate was recorded."""
    assert _status(planned=40, actual=20, tier="partial") is PARTIAL


def test_a_typed_entry_with_a_set_unpaired_is_done_differently():
    """A logged swim whose parsed sets do not pair with the plan's, outside rule 0's band: done,
    but not as written."""
    sets = [SetView(set_id=1, planned_count=5, actual_count=0)]
    assert _status(sport="swim", planned=60, actual=73, tier="manual", sets=sets) is MODIFIED


# ── rule 3: minutes on the steps a recording covers ────────────────────────────


def test_warm_up_and_cool_down_leave_the_judged_minutes():
    """18 minutes recorded against 20 of running: the walks either side were never recorded.
    Against the 35-minute estimate it read as cut short."""
    assert _status(planned=35, actual=18, plan=WALKED) is COMPLETED
    assert _status(planned=35, actual=16, plan=WALKED) is PARTIAL


@pytest.mark.parametrize(("actual", "status"), [(34, COMPLETED), (33, PARTIAL)])
def test_the_minutes_edge_is_85_percent_of_the_judged_minutes(actual, status):
    plan = [_bout("warmup", minutes=10), _bout("work", minutes=40), _bout("cooldown", minutes=10)]
    assert _status(planned=60, actual=actual, plan=plan) is status


def test_recoveries_count_in_the_judged_minutes():
    plan = [b for _ in range(4) for b in (_bout("work", minutes=4, set_id=1), _bout("recovery", minutes=2, set_id=1))]
    assert _status(planned=24, actual=21, plan=plan) is COMPLETED  # 21 of 24
    assert _status(planned=24, actual=19, plan=plan) is PARTIAL  # 19 of 24, under rule 0's band too


def test_a_plan_timing_nothing_but_its_walks_judges_its_estimate_less_the_walks():
    """Its untimed run is the estimate less the timed walks either side: 70 of the 90 minutes.
    Judged on the whole 90, 60 minutes of running read as cut short."""
    plan = [_bout("warmup", minutes=10), _bout("work"), _bout("cooldown", minutes=10)]
    assert _status(planned=90, actual=60, plan=plan) is COMPLETED
    assert _status(planned=90, actual=59, plan=plan) is PARTIAL


def test_no_minutes_on_either_side_judges_nothing():
    assert _status(planned=None, actual=None) is COMPLETED
    assert _status(planned=None, actual=30) is COMPLETED


# ── rule 4: a planned distance, from the plan's structured steps ───────────────


def test_a_planned_distance_covered_faster_than_estimated_is_done():
    """10 km in 45 minutes against an hour the pace estimate gave it."""
    assert _status(planned=60, actual=45, plan=TEN_K, km=10.0) is COMPLETED


@pytest.mark.parametrize(("km", "status"), [(9.0, COMPLETED), (8.99, PARTIAL)])
def test_the_distance_edge_is_90_percent_covered(km, status):
    """At 90 % the distance is met; below it the minutes judge, here 45 of 60."""
    assert _status(planned=60, actual=45, plan=TEN_K, km=km) is status


def test_a_planned_distance_is_the_whole_plans():
    """A swim of 2,500 m, its 400 m warm-up and 700 m cool-down included: 2.4 km in 40 of the 55
    estimated minutes covers it; 1.5 km covers the main sets alone, and then 40 minutes is short."""
    swim = [_bout("warmup", metres=400), *(_bout("work", metres=200, set_id=1) for _ in range(5)),
            *(_bout("work", metres=50, set_id=2) for _ in range(8)), _bout("cooldown", metres=700)]
    assert _status(sport="swim", planned=55, actual=40, plan=swim, km=2.4) is COMPLETED
    assert _status(sport="swim", planned=55, actual=40, plan=swim, km=1.5) is PARTIAL


def test_a_recording_with_no_distance_is_judged_by_its_minutes():
    assert _status(planned=60, actual=45, plan=TEN_K, km=None) is PARTIAL
    assert _status(planned=60, actual=55, plan=TEN_K, km=None) is COMPLETED


# ── rule 5: a set with no rep paired ───────────────────────────────────────────


def test_a_set_with_no_rep_paired_reads_done_differently_when_the_minutes_are_met():
    """The strides run, its strides too short for the comparator to pair, 24 % longer than planned
    (outside rule 0's band, inside rule 6's)."""
    sets = [SetView(set_id=None, planned_count=1, actual_count=0), SetView(set_id=1, planned_count=4, actual_count=0)]
    assert _status(planned=40.3, actual=50, plan=STRIDES, sets=sets) is MODIFIED


def test_a_set_with_no_rep_paired_is_still_partial_on_a_shortfall():
    sets = [SetView(set_id=1, planned_count=4, actual_count=0)]
    assert _status(planned=40.3, actual=25, plan=STRIDES, sets=sets) is PARTIAL


def test_a_set_partly_paired_is_not_this_rule():
    sets = [SetView(set_id=1, planned_count=4, actual_count=2, missed_count=2)]
    assert _status(planned=40.3, actual=40, plan=STRIDES, sets=sets) is COMPLETED


def test_an_interval_plan_done_as_one_steady_effort_is_done_differently():
    """Three planned work bouts and none detected, outside rule 0's band; one bout is not an
    interval plan."""
    reps = [_bout("work", minutes=4, set_id=1) for _ in range(3)]
    assert _status(planned=40, actual=50, plan=reps, reason="no_work_bouts_detected") is MODIFIED
    assert _status(planned=40, actual=50, plan=reps[:1], reason="no_work_bouts_detected") is COMPLETED


# ── rule 6: modified by minutes only when longer and no distance is planned ────


@pytest.mark.parametrize(("actual", "status"), [(51, MODIFIED), (50, COMPLETED)])
def test_a_long_session_with_no_planned_distance_is_done_differently(actual, status):
    """More than 25 % over the 40-minute estimate."""
    assert _status(planned=40, actual=actual, plan=[_bout("work", minutes=40)]) is status


def test_longer_is_read_against_the_whole_estimate():
    """40 minutes is twice the 20 of running, but only 14 % over the 35 the plan estimated."""
    assert _status(planned=35, actual=40, plan=WALKED) is COMPLETED


def test_a_planned_distance_run_long_is_done():
    assert _status(planned=60, actual=80, plan=TEN_K, km=12.0) is COMPLETED


# ── the same through the per-session report ────────────────────────────────────

DAY = dt.date(2026, 7, 7)


def _run(steps: list[dict], *, minutes: float | None, title: str = "Easy run", description: str = "Steady and easy.",
         sport: str = "run", **general) -> PlannedSession:
    return PlannedSession.model_validate({
        "id": "s_ladder0001", "day": "tue", "sport": sport, "title": title, "purpose": "aerobic base",
        "prescription": {
            "description": description,
            "general_info": {"title": title, "purpose": "aerobic base", "workout_type": "easy",
                             "estimated_duration_minutes": minutes, "difficulty": 3, **general},
            "session_structure": steps,
        },
    })


def _step(name: str, intent: str, activity: str, *, targets: dict | None = None, recovery: str | None = None,
          **prescription) -> dict:
    step = {"type": "segment", "name": name, "intent": intent, "activity": activity, "prescription": prescription}
    if targets is not None:
        step["targets"] = targets
    if recovery is not None:
        step["recovery"] = {"style": recovery}
    return step


def _repeat(count: int, *children: dict) -> dict:
    return {"type": "repeat", "name": "Main set", "repeat": {"count": count}, "children": list(children)}


def _report(session: PlannedSession, *, minutes: float, km: float | None, tier: str = "full",
            summary_only: bool, intent: dict | None = None, profile: dict | None = None) -> ExecutionStatus:
    return _session(session, minutes=minutes, km=km, tier=tier, summary_only=summary_only, intent=intent,
                    profile=profile).status


def _session(session: PlannedSession, *, minutes: float, km: float | None, tier: str = "full",
             summary_only: bool, intent: dict | None = None, profile: dict | None = None):
    entry = PlannedSessionEntry(
        id=session.id, date=DAY, weekday="Tuesday",
        sport=session.sport, title=session.title, purpose=session.purpose,
        duration_minutes=session.prescription.general_info.estimated_duration_minutes, executed=True,
    )
    activity = ActivityResult(
        raw_activity_id=uuid.uuid4(), sport_type=SportType(session.sport),
        started_at=dt.datetime(2026, 7, 7, 7, 0, tzinfo=dt.UTC), duration_minutes=minutes, distance_km=km,
        load_score=30, generated_by="test", data_tier=tier, session_intent=intent,
    )
    report = _session_report(entry, session, activity, as_of=DAY + dt.timedelta(days=1), metrics=profile or {},
                             profile=profile or {}, zone_sets={}, summary_only=summary_only)
    return report


@pytest.mark.parametrize("summary_only", [False, True])
def test_a_distance_only_in_the_prose_is_never_read(summary_only):
    """The plan says 5 km in its title, its text and its estimate, and prescribes 30 minutes:
    5.1 km in 24 minutes is judged on the minutes, the measure the plan structured (D38). The
    same run written as a 5,000 m step is done. 23 minutes is under rule 0's band too."""
    prose = _run([_step("Easy run", "work", "run", mode="time", time_minutes=30.0)], minutes=30.0,
                 title="Easy 5 km", description="Easy 5 km on the flat, about 30 minutes.", estimated_distance_km=5.0)
    assert _report(prose, minutes=23, km=5.1, summary_only=summary_only) is PARTIAL
    structured = _run([_step("Easy run", "work", "run", mode="distance", distance_meters=5000.0)], minutes=30.0)
    assert _report(structured, minutes=23, km=5.1, summary_only=summary_only) is COMPLETED


@pytest.mark.parametrize("summary_only", [False, True])
def test_the_report_judges_the_running_not_the_walks(summary_only):
    walked = _run([_step("Warm-up walk", "warmup", "walk", mode="time", time_minutes=10.0),
                   _step("Easy run", "work", "run", mode="time", time_minutes=20.0),
                   _step("Cool-down walk", "cooldown", "walk", mode="time", time_minutes=5.0)], minutes=35.0)
    assert _report(walked, minutes=18, km=3.4, summary_only=summary_only) is COMPLETED
    assert _report(walked, minutes=16, km=3.0, summary_only=summary_only) is PARTIAL


@pytest.mark.parametrize("summary_only", [False, True])
def test_the_report_leaves_a_typed_entrys_minutes_alone(summary_only):
    easy = _run([_step("Easy run", "work", "run", mode="time", time_minutes=40.0)], minutes=40.0)
    assert _report(easy, minutes=20, km=None, tier="volume_only", summary_only=summary_only) is COMPLETED
    assert _report(easy, minutes=20, km=None, tier="full", summary_only=summary_only) is PARTIAL


# ── rule 3 with an untimed step: the estimate less the timed warm-up and cool-down (T2) ────

_THRESHOLD = {"intensity": {"percent": 105, "of": "threshold_pace"}}


def _reps_run(*, recovery: str = "jog", minutes: float | None = 55.0, ends: bool = True) -> PlannedSession:
    """WU 15 min, 6 x 800 m at threshold with 90 s jog between, CD 10 min, a 55-minute estimate;
    the main set alone without ``ends``."""
    main = _repeat(6, _step("800", "work", "run", mode="distance", distance_meters=800.0, targets=_THRESHOLD),
                   _step("Rest", "recovery", "jog" if recovery == "jog" else "rest", mode="time", time_minutes=1.5,
                         recovery=recovery))
    steps = [_step("Warm-up", "warmup", "jog", mode="time", time_minutes=15.0), main,
             _step("Cool-down", "cooldown", "jog", mode="time", time_minutes=10.0)] if ends else [main]
    return _run(steps, minutes=minutes, title="6 x 800", workout_type="threshold")


@pytest.mark.parametrize("summary_only", [False, True])
@pytest.mark.parametrize(("minutes", "km", "status"), [
    (25, 5.0, PARTIAL),  # 25 of the judged 30 (55 less 25): under 85 %, the 5 km no proof of the reps
    (26, 5.0, COMPLETED),
    (28, 6.3, COMPLETED),  # the main set alone recorded
    (25, None, PARTIAL),
])
def test_untimed_reps_judge_the_estimate_less_the_timed_warm_up_and_cool_down(minutes, km, status, summary_only):
    """Before: the judged minutes were the timed steps alone (the six 90 s jogs, 9 minutes), and the
    4.8 km of reps read as the plan's whole distance, so 25 minutes and 5 km was done."""
    assert _report(_reps_run(), minutes=minutes, km=km, summary_only=summary_only) is status


def _distance_ends(*, warmup: dict, cooldown: dict) -> PlannedSession:
    """WU, 6 x 800 m at threshold with 90 s jogs, CD, a 50-minute estimate."""
    main = _repeat(6, _step("800", "work", "run", mode="distance", distance_meters=800.0, targets=_THRESHOLD),
                   _step("Jog", "recovery", "jog", mode="time", time_minutes=1.5, recovery="jog"))
    return _run([_step("Warm-up", "warmup", "jog", **warmup), main, _step("Cool-down", "cooldown", "jog", **cooldown)],
                minutes=50.0, title="6 x 800", workout_type="threshold")


@pytest.mark.parametrize("summary_only", [False, True])
@pytest.mark.parametrize("ends", [
    pytest.param(({"mode": "distance", "distance_meters": 2000.0}, {"mode": "distance", "distance_meters": 1000.0}),
                 id="by-distance"),
    pytest.param(({"mode": "time", "time_minutes": 12.0}, {"mode": "time", "time_minutes": 6.0}), id="by-time"),
])
def test_the_main_set_recorded_alone_is_judged_without_either_end(ends, summary_only):
    """WU 2 km and CD 1 km at the estimator's open reading (0.65 x 4.0 m/s: 12.8 and 6.4 min) come
    off the 50-minute estimate as the timed 12 and 6 minutes do, and the main set recorded alone
    in 32 minutes is done. Before, a warm-up and cool-down given by distance took nothing off, and
    it read partial against all 50."""
    warmup, cooldown = ends
    session = _distance_ends(warmup=warmup, cooldown=cooldown)
    assert _report(session, minutes=32, km=None, summary_only=summary_only,
                   profile={"threshold_speed": 4.0}) is COMPLETED


@pytest.mark.parametrize("summary_only", [False, True])
def test_an_end_that_cannot_be_timed_takes_nothing_off(summary_only):
    """No speed anchor on the day: the distance warm-up and cool-down cannot be timed, and the
    estimate judges whole, as before."""
    session = _distance_ends(warmup={"mode": "distance", "distance_meters": 2000.0},
                             cooldown={"mode": "distance", "distance_meters": 1000.0})
    assert _report(session, minutes=32, km=None, summary_only=summary_only) is PARTIAL


@pytest.mark.parametrize(("ends", "reads"), [
    pytest.param({"mode": "distance", "distance_meters": 2000.0}, True, id="ends-by-distance"),
    pytest.param({"mode": "time", "time_minutes": 12.0}, False, id="ends-by-time"),
])
def test_a_summary_reads_the_days_anchors_when_rule_3_must_time_an_end(ends, reads):
    """A tempo given by distance between a warm-up and cool-down given by distance: the summary
    report (``week_review``, the flags) must time the ends on the day's anchors, as the full one
    does, or the two would disagree on its status. Timed ends need none."""
    tempo = _run([_step("Warm-up", "warmup", "jog", **ends),
                  _step("Tempo", "work", "run", mode="distance", distance_meters=5000.0, targets=_THRESHOLD),
                  _step("Cool-down", "cooldown", "jog", **ends)], minutes=50.0, title="Tempo", workout_type="tempo")
    entry = PlannedSessionEntry(id=tempo.id, date=DAY, weekday="Tuesday", sport="run", title=tempo.title,
                                purpose=tempo.purpose, duration_minutes=50.0, executed=True)
    assert _anchor_reads(entry, tempo) == (False, reads)


@pytest.mark.parametrize("summary_only", [False, True])
def test_untimed_reps_with_no_estimate_have_no_minutes_verdict(summary_only):
    assert _report(_reps_run(minutes=None), minutes=10, km=None, summary_only=summary_only) is COMPLETED


def test_an_estimate_no_longer_than_its_warm_up_and_cool_down_judges_nothing():
    plan = [_bout("warmup", minutes=15), _bout("work", metres=800, set_id=1), _bout("cooldown", minutes=10)]
    assert _status(planned=25, actual=5, plan=plan) is COMPLETED


# ── rule 4: a distance only when every step covering ground states one (T2) ───────────────


@pytest.mark.parametrize("summary_only", [False, True])
def test_timed_jog_recoveries_leave_the_distance_to_the_minutes(summary_only):
    """The jogs cover ground and state no distance: the reps' 4.8 km is not the plan's distance."""
    assert _report(_reps_run(ends=False), minutes=20, km=4.9, summary_only=summary_only) is PARTIAL


@pytest.mark.parametrize("summary_only", [False, True])
def test_a_stationary_rest_needs_no_distance(summary_only):
    """WU 400, 8 x 200 with 20 s at the wall, CD 500: the plan's 2.5 km, 2.4 km covered in 40 of 55
    minutes is done. With an easy swim between the reps (ground, no distance) the minutes judge."""
    assert _report(_swim_with_rests("wall_rest", "rest"), minutes=40, km=2.4, summary_only=summary_only) is COMPLETED
    assert _report(_swim_with_rests("easy_swim", "swim"), minutes=40, km=2.4, summary_only=summary_only) is PARTIAL


def _swim_with_rests(recovery: str | None, activity: str) -> PlannedSession:
    """WU 400, 8 x 200 with 20 s rest, CD 500: 2.5 km, 55 minutes estimated."""
    return _run([
        _step("Warm-up", "warmup", "swim", mode="distance", distance_meters=400.0),
        _repeat(8, _step("200", "work", "swim", mode="distance", distance_meters=200.0),
                _step("Rest", "recovery", activity, mode="time", time_seconds=20.0, recovery=recovery)),
        _step("Cool-down", "cooldown", "swim", mode="distance", distance_meters=500.0),
    ], minutes=55.0, sport="swim", title="8 x 200", workout_type="aerobic_endurance")


@pytest.mark.parametrize("summary_only", [False, True])
@pytest.mark.parametrize(("km", "status"), [(2.4, COMPLETED), (1.5, PARTIAL)])
def test_a_swim_writing_its_rests_as_rest_steps_states_its_whole_distance(km, status, summary_only):
    """As the authoring contract asks a swim to write its rests: ``rest`` steps with no style (a swim
    has none). The rest is read off the rest step itself; before, only a stationary style on the
    step before it read so, and 2.4 of 2.5 km in 40 of 55 minutes was partial."""
    assert _report(_swim_with_rests(None, "rest"), minutes=40, km=km, summary_only=summary_only) is status


@pytest.mark.parametrize("summary_only", [False, True])
def test_a_rest_step_with_no_intent_still_rests_in_place(summary_only):
    """A ``rest`` step written with no ``intent`` flattens as work (``plan_flattener``: intent
    defaults to work), yet it is a rest all the same, as the write gates read it
    (``plan.validation``: ``activity == "rest"`` is no work). Before, only a recovery's rest
    counted, the whole distance was None, and 2.4 of 2.5 km in 40 of 55 minutes read partial."""
    rest = _step("Rest", "recovery", "rest", mode="time", time_seconds=20.0)
    del rest["intent"]
    swim = _run([
        _step("Warm-up", "warmup", "swim", mode="distance", distance_meters=400.0),
        _repeat(8, _step("200", "work", "swim", mode="distance", distance_meters=200.0), rest),
        _step("Cool-down", "cooldown", "swim", mode="distance", distance_meters=500.0),
    ], minutes=55.0, sport="swim", title="8 x 200", workout_type="aerobic_endurance")
    assert _report(swim, minutes=40, km=2.4, summary_only=summary_only) is COMPLETED


@pytest.mark.parametrize("summary_only", [False, True])
@pytest.mark.parametrize(("activity", "style"), [("rest", None), ("swim", "wall_rest")], ids=["rest-step", "wall-rest"])
def test_a_rest_step_between_two_repeats_keeps_the_whole_distance(activity, style, summary_only):
    """WU 400, 5 x 200 r20, a 60 s rest, 8 x 50 r15, CD 200: 2.0 km. The rest between the sets
    follows the first set's last rest, not a work step, so a style read off the step before it
    never saw it, and 2.0 km in 48 of 60 minutes read partial."""
    swim = _run([
        _step("Warm-up", "warmup", "swim", mode="distance", distance_meters=400.0),
        _repeat(5, _step("200", "work", "swim", mode="distance", distance_meters=200.0),
                _step("Rest", "recovery", "rest", mode="time", time_seconds=20.0)),
        _step("Set break", "recovery", activity, mode="time", time_seconds=60.0, recovery=style),
        _repeat(8, _step("50", "work", "swim", mode="distance", distance_meters=50.0),
                _step("Rest", "recovery", "swim", mode="time", time_seconds=15.0, recovery="wall_rest")),
        _step("Cool-down", "cooldown", "swim", mode="distance", distance_meters=200.0),
    ], minutes=60.0, sport="swim", title="Two sets", workout_type="aerobic_endurance")
    assert _report(swim, minutes=48, km=2.0, summary_only=summary_only) is COMPLETED


def test_the_planned_distance_row_is_the_plans_whole_distance():
    """The report's ``distance_km`` row states the distance rule 4 reads: the swim's 2.5 km beside
    the 2.4 done, and none for reps with jogs between (the jogs' ground is not in the 4.8 km).
    It was always None (survey A-13)."""
    row = next(d for d in _session(_swim_with_rests("wall_rest", "rest"), minutes=40, km=2.4,
                                   summary_only=False).deltas if d.metric == "distance_km")
    assert (row.planned, row.actual, row.delta) == (2.5, 2.4, -0.1)
    row = next(d for d in _session(_reps_run(), minutes=40, km=6.0, summary_only=False).deltas
               if d.metric == "distance_km")
    assert (row.planned, row.actual) == (None, 6.0)


@pytest.mark.parametrize("summary_only", [False, True])
def test_a_standing_rest_on_a_run_needs_no_distance(summary_only):
    session = _reps_run(recovery="standing", ends=False, minutes=30.0)
    assert _report(session, minutes=18, km=4.4, summary_only=summary_only) is COMPLETED


# ── rule 6b: an interval run recorded as one steady effort with no analysis (T1) ─────────


_STEADY_ON_SPEED = {"primary": "threshold", "structure": "continuous", "upper_boundary_source": "threshold_speed"}


@pytest.mark.parametrize("summary_only", [False, True])
def test_reps_recorded_as_one_steady_effort_without_an_analysis_are_done_differently(summary_only):
    """A 30-minute full recording the bout detector read as continuous on threshold speed, against
    6 x 800 m with jogs: no interval analysis was stored, so the comparator never said "no work
    bouts", and the run read completed."""
    status = _report(_reps_run(), minutes=30, km=6.0, summary_only=summary_only, intent=_STEADY_ON_SPEED)
    assert status is MODIFIED


@pytest.mark.parametrize("summary_only", [False, True])
@pytest.mark.parametrize(("session", "tier", "intent"), [
    pytest.param("reps", "full", _STEADY_ON_SPEED | {"upper_boundary_source": "lthr_run"}, id="hr-anchored"),
    pytest.param("reps", "partial", _STEADY_ON_SPEED, id="summary-row"),
    pytest.param("reps", "full", _STEADY_ON_SPEED | {"structure": "stochastic"}, id="stochastic"),
    pytest.param("reps", "full", _STEADY_ON_SPEED | {"structure": "sprint_repeats"}, id="sprint-repeats"),
    pytest.param("reps", "full", None, id="no-intent"),
    pytest.param("blocks", "full", _STEADY_ON_SPEED, id="no-recoveries"),
    pytest.param("run-walk", "full", _STEADY_ON_SPEED, id="run-walk"),
])
def test_rule_6b_without_an_analysis_reads_only_what_the_detector_saw_on_output(session, tier, intent, summary_only):
    """Only a full recording read as one continuous effort on power or speed can show reps were not
    run, and only against a plan of three or more reps, none easy, each with a recovery after."""
    zone = {"z2": {"intensity": {"zone": "Z2", "of": "threshold_pace"}},
            "z3": {"intensity": {"zone": "Z3", "of": "threshold_pace"}}}
    plans = {
        "reps": _reps_run(),
        "blocks": _run([_step("A", "work", "run", mode="time", time_minutes=20.0, targets=zone["z2"]),
                        _step("B", "work", "run", mode="time", time_minutes=20.0, targets=zone["z3"]),
                        _step("C", "work", "run", mode="time", time_minutes=20.0, targets=zone["z2"])],
                       minutes=60.0),
        "run-walk": _run([_repeat(3, _step("Run", "work", "run", mode="time", time_minutes=10.0, targets=zone["z2"]),
                                  _step("Walk", "recovery", "walk", mode="time", time_minutes=1.0, recovery="walk"))],
                         minutes=33.0),
    }
    minutes = {"reps": 30, "blocks": 60, "run-walk": 33}[session]
    assert _report(plans[session], minutes=minutes, km=None, tier=tier, intent=intent,
                   summary_only=summary_only) is COMPLETED


def _hills(targets: dict) -> PlannedSession:
    """WU 15 min, 8 x 60 s hill reps with a walk down, CD 10 min."""
    return _run([_step("Warm-up", "warmup", "jog", mode="time", time_minutes=15.0),
                 _repeat(8, _step("Hill", "work", "hill_rep", mode="time", time_minutes=1.0, targets=targets),
                         _step("Walk down", "recovery", "walk", mode="time", time_minutes=1.5, recovery="walk")),
                 _step("Cool-down", "cooldown", "jog", mode="time", time_minutes=10.0)],
                minutes=45.0, title="Hills", workout_type="hills")


def _eight_hundreds(targets: dict | None) -> PlannedSession:
    main = _repeat(6, _step("800", "work", "run", mode="distance", distance_meters=800.0, targets=targets),
                   _step("Jog", "recovery", "jog", mode="time", time_minutes=1.5, recovery="jog"))
    return _run([_step("Warm-up", "warmup", "jog", mode="time", time_minutes=15.0), main,
                 _step("Cool-down", "cooldown", "jog", mode="time", time_minutes=10.0)],
                minutes=55.0, title="6 x 800", workout_type="threshold")


@pytest.mark.parametrize("summary_only", [False, True])
@pytest.mark.parametrize(("session", "minutes"), [
    pytest.param(lambda: _hills({"rpe": {"min": 8, "max": 8}}), 45, id="hills-rpe-8"),
    pytest.param(lambda: _hills({"intensity": {"zone": "Z4", "of": "lthr_run"}}), 45, id="hills-hr-z4"),
    pytest.param(lambda: _eight_hundreds({"rpe": {"min": 7, "max": 8}}), 50, id="800s-rpe-7-8"),
    pytest.param(lambda: _run([_repeat(4, _step("Run", "work", "run", mode="time", time_minutes=8.0),
                                       _step("Walk", "recovery", "walk", mode="time", time_minutes=1.0,
                                             recovery="walk"))], minutes=36.0), 36, id="run-walk-untargeted"),
])
def test_rule_6b_without_an_analysis_needs_run_reps_on_threshold_pace(session, minutes, summary_only):
    """The detector reads raw speed: a hill rep at the same effort runs at about 0.77 of level speed
    at +5 % and 0.60 at +10 %, under the low line (E-S163), and an RPE, HR or untargeted rep may be
    run at any speed. Done exactly as planned and read as one continuous effort on threshold speed,
    each read modified before."""
    assert _report(session(), minutes=minutes, km=None, intent=_STEADY_ON_SPEED,
                   summary_only=summary_only) is COMPLETED


@pytest.mark.parametrize("summary_only", [False, True])
def test_rule_6b_reads_800s_on_threshold_pace_as_one_effort(summary_only):
    session = _eight_hundreds({"intensity": {"percent": 105, "of": "threshold_pace"}})
    assert _report(session, minutes=67, km=None, intent=_STEADY_ON_SPEED, summary_only=summary_only) is MODIFIED


@pytest.mark.parametrize("summary_only", [False, True])
def test_the_last_rep_needs_no_recovery_after_it(summary_only):
    """Five 800s with a jog after each, then a sixth straight into the cool-down: a recovery sits
    between every rep and the next (E-S120), so the plan is reps. Before, the last rep's want of a
    recovery after it kept rule 6b away."""
    rep = _step("800", "work", "run", mode="distance", distance_meters=800.0, targets=_THRESHOLD)
    session = _run([_step("Warm-up", "warmup", "jog", mode="time", time_minutes=15.0),
                    _repeat(5, rep, _step("Jog", "recovery", "jog", mode="time", time_minutes=1.5, recovery="jog")),
                    rep, _step("Cool-down", "cooldown", "jog", mode="time", time_minutes=10.0)],
                   minutes=55.0, title="6 x 800", workout_type="threshold")
    assert _report(session, minutes=67, km=None, intent=_STEADY_ON_SPEED, summary_only=summary_only) is MODIFIED


_STEADY_ON_POWER = _STEADY_ON_SPEED | {"upper_boundary_source": "ftp"}


@pytest.mark.parametrize("summary_only", [False, True])
@pytest.mark.parametrize(("targets", "status"), [
    pytest.param({"rpe": {"min": 8, "max": 8}}, MODIFIED, id="rpe-8"),
    pytest.param({"intensity": {"zone": "Z4", "of": "lthr_bike"}}, MODIFIED, id="hr-z4"),
    pytest.param(None, COMPLETED, id="untargeted"),
])
def test_rule_6b_on_a_ride_reads_any_stated_target(targets, status, summary_only):
    """Power reads effort on any gradient, so a ride's reps at any stated target above low are reps
    the detector could see; untargeted ones are not."""
    ride = _run([_step("Warm-up", "warmup", "ride", mode="time", time_minutes=15.0),
                 _repeat(5, _step("Rep", "work", "ride", mode="time", time_minutes=4.0, targets=targets),
                         _step("Spin", "recovery", "easy_spin", mode="time", time_minutes=2.0, recovery="easy_spin")),
                 _step("Cool-down", "cooldown", "ride", mode="time", time_minutes=10.0)],
                minutes=55.0, sport="bike", title="5 x 4 min", workout_type="vo2max")
    assert _report(ride, minutes=67, km=None, intent=_STEADY_ON_POWER, summary_only=summary_only) is status


@pytest.mark.parametrize("summary_only", [False, True])
@pytest.mark.parametrize(("rep", "rest", "status"), [
    pytest.param((15.0, 90), (1.0, 50), COMPLETED, id="a-minute-in-half-an-hour"),
    pytest.param((15.0, 90), (1.5, 50), MODIFIED, id="a-tenth-of-the-rep"),
    pytest.param((4.0, 90), (4.0, 80), COMPLETED, id="4-4-at-90-80"),
    pytest.param((4.0, 90), (4.0, 78), MODIFIED, id="13-percent-under-the-rep"),
    pytest.param((0.25, 100), (0.25, 70), COMPLETED, id="15-15-at-100-70"),
    pytest.param((0.5, 100), (0.5, 50), MODIFIED, id="30-30-at-100-50"),
])
def test_rule_6b_needs_a_recovery_the_detector_would_show(rep, rest, status, summary_only):
    """Done exactly as planned, reps with a shorter or harder recovery read as one effort: that is
    no evidence they were left out."""
    step = [_step(name, intent, "ride", mode="time", time_minutes=minutes,
                  targets={"intensity": {"percent": percent, "of": "ftp"}}, **extra)
            for name, intent, (minutes, percent), extra in (
                ("Rep", "work", rep, {}), ("Float", "recovery", rest, {"recovery": "easy_spin"}))]
    ride = _run([_repeat(round(62 / (rep[0] + rest[0])), *step)], minutes=60.0, sport="bike", title="Reps",
                workout_type="threshold")
    assert _report(ride, minutes=74, km=None, intent=_STEADY_ON_POWER, summary_only=summary_only) is status


def _tempo_4x10() -> PlannedSession:
    """WU 15 min, 4 x 10 min at 85 % of FTP with a 3 min spin, CD 10 min: a 77-minute estimate."""
    return _run([_step("Warm-up", "warmup", "ride", mode="time", time_minutes=15.0),
                 _repeat(4, _step("Tempo", "work", "ride", mode="time", time_minutes=10.0,
                                  targets={"intensity": {"percent": 85, "of": "ftp"}}),
                         _step("Spin", "recovery", "easy_spin", mode="time", time_minutes=3.0, recovery="easy_spin")),
                 _step("Cool-down", "cooldown", "ride", mode="time", time_minutes=10.0)],
                minutes=77.0, sport="bike", title="4 x 10 min tempo", workout_type="tempo")


_EASY_ON_POWER = _STEADY_ON_POWER | {"primary": "endurance"}


@pytest.mark.parametrize("summary_only", [False, True])
@pytest.mark.parametrize(("minutes", "intent", "status", "reps"), [
    pytest.param(77, _EASY_ON_POWER, COMPLETED, 4, id="done-in-its-minutes"),
    pytest.param(100, _EASY_ON_POWER, MODIFIED, 4, id="long"),
    pytest.param(77, _EASY_ON_POWER | {"structure": "long_intervals"}, COMPLETED, 0, id="reps-detected"),
    # Run together at tempo or above (recoveries above the detector's line): the reps were done.
    pytest.param(77, _STEADY_ON_POWER, COMPLETED, 0, id="one-effort-at-threshold"),
    pytest.param(77, _EASY_ON_POWER | {"primary": "tempo"}, COMPLETED, 0, id="one-effort-at-tempo"),
])
def test_reps_ridden_as_one_effort_carry_rule_6bs_verdict_whatever_rung_decides(minutes, intent, status, reps,
                                                                                 summary_only):
    """4 x 10 min at tempo ridden wholly at endurance power: D239's merge reads it one continuous
    effort with no interval analysis, so it has no target delta. Rule 0 reads it done in its
    planned minutes, yet the report carries the four reps done as one effort, which the execution
    flags count as a session under its targets (``SessionExecutionReport.reps_as_one_effort``)."""
    report = _session(_tempo_4x10(), minutes=minutes, km=None, intent=intent, summary_only=summary_only)
    assert (report.status, report.reps_as_one_effort) == (status, reps)
    assert "reps_as_one_effort" not in report.model_dump()


@pytest.mark.parametrize("summary_only", [False, True])
def test_a_pool_swim_without_an_analysis_is_never_rule_6b(summary_only):
    swim = _run([_repeat(8, _step("100", "work", "swim", mode="distance", distance_meters=100.0),
                         _step("Rest", "recovery", "rest", mode="time", time_seconds=15.0, recovery="wall_rest"))],
                minutes=20.0, sport="swim", title="8 x 100", workout_type="aerobic_endurance")
    intent = _STEADY_ON_SPEED | {"upper_boundary_source": "css"}
    assert _report(swim, minutes=20, km=0.8, intent=intent, summary_only=summary_only) is COMPLETED


def test_rule_6b_on_no_work_bouts_counts_the_comparators_reps():
    """An easy block before four strides is the run the strides sit in, never a rep
    (``adherence.rep_plan``): with two strides it is two reps, not three, and stays done."""
    easy = PlannedBout(order=1, set_id=None, intent="work", name="Easy", duration_seconds=1800.0,
                       distance_meters=None, intensity_zone="Z2", intensity_percent=None, intensity_of="threshold_pace",
                       rpe_min=None, rpe_max=None, cadence_min=None, cadence_max=None, recovery_seconds_after=None,
                       recovery_style=None)
    strides = [_bout("work", minutes=20 / 60, set_id=1) for _ in range(2)]
    assert _status(planned=31, actual=31, plan=[easy, *strides], reason="no_work_bouts_detected") is COMPLETED
