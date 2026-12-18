"""The measure printers against the science reviewer's definitions (package 2, PR 4).

Every case under "Tests the science needs" in both science pre-reviews (``science-pre-review-p2.md``,
E-S84 to E-S93; ``science-pre-review-p2-formats.md``, E-S95 to E-S103), as given there, plus the
rest-day load case and the weight-window case of the specification (§5.1, notes 6 and 9). Made-up
numbers only. Each printer reads the stored rows through its pipeline function, so every case seeds
the rows that function reads and calls the printer for an explicit day: no case reads the clock,
except the best-effort stamp for a day 30 days before today, which is the case itself.
"""

from __future__ import annotations

import datetime as dt
import json
import textwrap
from typing import Any

import pytest

from tests.traen.analytics.threshold_state.evidence_fixtures import cp_battery, css_swim
from tests.traen.plan_items.measure_rows import (
    PLANNED_WEEK,
    run_session,
    seed_activity,
    seed_weights,
    seed_wellness,
    utc_at,
)
from traen.analytics import plan_measures as pm
from traen.db.models import (
    ATHLETE_FLAGGED,
    ActivityResult,
    ActivitySplit,
    ActivityStream,
    AnchorId,
    AnchorSport,
    PeakEffort,
    RawActivity,
    WellnessMetric,
)
from traen.enums import LoadBasis, SportType
from traen.schemas.plan_items import (
    BestEffortMeasure,
    BodyWeightMeasure,
    CheckinAnswersMeasure,
    DoneOfPlannedMeasure,
    EfficiencyFactorMeasure,
    Hrv7dMeasure,
    LoadModelMeasure,
    LongestSessionMeasure,
    RaceTimeMeasure,
    RestingHrMeasure,
    ReviewedTestMeasure,
    SessionRpeMeasure,
    ThresholdMeasure,
    WeekVolumeMeasure,
    WPerKgMeasure,
    measure_faults,
    parse_item,
)
from traen.schemas.streams import StreamPayload, encode_stream

_UTC = dt.UTC


def _dump(value) -> dict:
    return value.model_dump(mode="json")


def _keys_anywhere(payload: Any) -> set[str]:
    out: set[str] = set()
    if isinstance(payload, dict):
        for k, v in payload.items():
            out.add(k)
            out |= _keys_anywhere(v)
    elif isinstance(payload, list):
        for v in payload:
            out |= _keys_anywhere(v)
    return out


def _declare(s, anchor: AnchorId, value: float, day: dt.date, protocol: str | None,
             sport: AnchorSport = AnchorSport.CYCLING) -> None:
    from traen.analytics.threshold_state.declare import record_declared_candidate

    record_declared_candidate(s, sport, anchor, value, day, protocol_id=protocol, via="test_fixture")
    s.flush()


# ── W/kg and body weight (E-S85, E-S29, E-S89) ───────────────────────────────

_TEST_DAY = dt.date(2026, 10, 1)
_ON = dt.date(2026, 11, 20)


def test_w_per_kg_divides_by_the_measured_week_to_the_test_not_todays_weight(db_session):
    _declare(db_session, AnchorId.FTP, 280.0, _TEST_DAY, "ftp_20min")
    seed_weights(db_session, {
        dt.date(2026, 9, 27): 70.0, dt.date(2026, 9, 28): 70.6, dt.date(2026, 9, 29): 69.4,
        dt.date(2026, 11, 19): 75.0,
    })
    value = pm.print_w_per_kg(db_session, WPerKgMeasure(measure="w_per_kg", anchor="ftp"), on=_ON)
    assert value.available and value.w_per_kg == 4.00  # not 3.73 (today's 75 kg), not the declared figure
    assert value.weight.n == 3 and value.weight.mean_kg == 70.0
    assert (value.weight.first_reading, value.weight.last_reading) == (dt.date(2026, 9, 27), dt.date(2026, 9, 29))
    assert value.weight.source == "Garmin body composition (scale or manual entry)"
    assert value.threshold.value == 280.0 and value.threshold.source_date == _TEST_DAY
    assert value.threshold.protocol_id == "ftp_20min" and value.threshold.standing
    assert value.declared is None


def _declared_weight(s, item_id: str, kg: float, said_on: str) -> None:
    from tests.traen.plan_items.seed import seed_item

    seed_item(s, item_id, {"kind": "fact", "status": "standing", "said_on": said_on, "said_by": "athlete",
                           "quote": "made-up words", "declares": {"name": "weight_kg", "value": kg}})


@pytest.mark.parametrize(("said_on", "label"), [
    ("2026-06-01", "declared 2026-06-01"), ("not stated", "declared, date not stated"),
])
def test_w_per_kg_with_no_weight_in_the_week_to_the_test_prints_no_ratio(db_session, said_on, label):
    """The declared weight is the standing ``weight_kg`` fact (plan-store package 5), labelled with the
    day it was said, or that none was."""
    _declared_weight(db_session, "i_declweight01", 72, said_on)
    _declare(db_session, AnchorId.FTP, 280.0, _TEST_DAY, "ftp_20min")
    seed_weights(db_session, {dt.date(2026, 11, 19): 75.0})
    value = pm.print_w_per_kg(db_session, WPerKgMeasure(measure="w_per_kg", anchor="ftp"), on=_ON)
    assert not value.available and value.w_per_kg is None
    assert value.nearest_reading.value == 75.0 and value.nearest_reading.day == dt.date(2026, 11, 19)
    assert value.declared.kg == 72 and value.declared.label == label


def test_w_per_kg_has_no_declared_weight_without_the_fact(db_session):
    _declare(db_session, AnchorId.FTP, 280.0, _TEST_DAY, "ftp_20min")
    value = pm.print_w_per_kg(db_session, WPerKgMeasure(measure="w_per_kg", anchor="ftp"), on=_ON)
    assert value.w_per_kg is None and value.declared is None


def test_body_weight_is_the_measured_7_day_mean_and_a_reading_a_day_outside_is_left_out(db_session):
    on = dt.date(2026, 11, 20)
    seed_weights(db_session, {
        on - dt.timedelta(days=7): 90.0,  # one day before the window: never in the mean
        on - dt.timedelta(days=6): 70.0, on - dt.timedelta(days=2): 71.0,
    })
    value = pm.print_body_weight(db_session, BodyWeightMeasure(measure="body_weight"), on=on)
    assert value.available and value.window.mean_kg == 70.5 and value.window.n == 2
    assert value.window.first_reading == on - dt.timedelta(days=6)
    assert value.latest.value == 71.0 and value.latest.day == on - dt.timedelta(days=2)


# ── efficiency factor (E-S87, E-S88) ─────────────────────────────────────────

_STEADY_RUN = {
    "primary": "endurance", "structure": "continuous",
    "upper_boundary_source": "threshold_speed", "work_intensity_basis": "avg_speed/threshold_speed",
}


def test_efficiency_factor_prints_both_grade_adjusted_counts_and_never_a_trend(db_session):
    week = "2026-W40"  # Mon 2026-09-28
    monday = dt.date(2026, 9, 28)
    for i in range(3):
        seed_activity(db_session, day=monday + dt.timedelta(days=i), distance_km=12.0, avg_hr=150,
                  session_intent=_STEADY_RUN, intensity_ratio=0.83, avg_grade_adjusted_speed_ms=3.5)
        seed_activity(db_session, day=monday - dt.timedelta(days=14 + i), distance_km=12.0, avg_hr=150,
                  session_intent=_STEADY_RUN, intensity_ratio=0.83)
    value = pm.print_efficiency_factor(
        db_session, EfficiencyFactorMeasure(measure="efficiency_factor", sport="run", iso_week=week), on=_ON,
    )
    assert value.available and value.week_gap_speed_n == 3 and value.baseline_gap_speed_n == 0
    assert value.n_week == 3 and value.n_baseline == 3
    assert value.name == "efficiency factor, steady aerobic sessions, week against the 8 weeks before"
    text = json.dumps(_dump(value))
    assert "trend" not in _keys_anywhere(_dump(value))
    for word in ("higher", "stable", "lower", "improving", "declining"):
        assert word not in text


# ── HRV 7-day (E-S84, E-S86) ─────────────────────────────────────────────────


def test_hrv_7d_is_the_geometric_mean_of_five_nights_never_garmins_figure(db_session):
    on = dt.date(2026, 10, 20)
    nights = {on - dt.timedelta(days=d): v for d, v in zip((0, 1, 2, 4, 6), (50, 55, 60, 52, 58), strict=True)}
    for day, ms in nights.items():
        seed_wellness(db_session, WellnessMetric.OVERNIGHT_HRV, day, ms)
        seed_wellness(db_session, WellnessMetric.HRV_7DAY_AVG, day, 70.0)
    value = pm.print_hrv_7d(db_session, Hrv7dMeasure(measure="hrv_7d"), on=on)
    assert value.available and value.trend_7d_geomean_ms == 54.9 and value.trend_7d_n == 5
    assert value.as_of == on
    payload = _dump(value)
    assert 70.0 not in payload.values() and "70.0" not in json.dumps(payload)
    assert not {"band", "state", "action", "low_streak_days", "delta_robust_sigma"} & _keys_anywhere(payload)


def test_hrv_7d_with_four_nights_is_absent(db_session):
    on = dt.date(2026, 10, 20)
    for d, ms in zip((0, 1, 2, 4), (50, 55, 60, 52), strict=True):
        seed_wellness(db_session, WellnessMetric.OVERNIGHT_HRV, on - dt.timedelta(days=d), ms)
    value = pm.print_hrv_7d(db_session, Hrv7dMeasure(measure="hrv_7d"), on=on)
    assert not value.available and value.trend_7d_geomean_ms is None and value.trend_7d_n == 4


# ── resting HR (E-S84, E-S98, E-S214) ────────────────────────────────────────


def test_resting_hr_reads_the_week_against_a_reference_that_never_overlaps_it(db_session):
    on = dt.date(2026, 10, 20)
    for back in range(7, 35):
        seed_wellness(db_session, WellnessMetric.RESTING_HR, on - dt.timedelta(days=back), 50.0)
    for back in range(0, 7):
        seed_wellness(db_session, WellnessMetric.RESTING_HR, on - dt.timedelta(days=back), 55.0)
    value = pm.print_resting_hr(db_session, RestingHrMeasure(measure="resting_hr"), on=on)
    assert value.mean_7d == 55.0 and value.n_7d == 7
    assert value.median_28d == 50 and value.n_28d == 28  # the D−6 reading is not in the reference
    assert (value.reference_from, value.reference_to) == (on - dt.timedelta(days=34), on - dt.timedelta(days=7))
    assert value.day_value == 55.0 and value.source == "Garmin daily resting HR (the device's own method)"
    assert not {"z", "z_chronic", "deviation", "deviation_chronic", "band"} & _keys_anywhere(_dump(value))


def test_resting_hr_with_thirteen_reference_readings_has_no_median_and_says_the_n(db_session):
    on = dt.date(2026, 10, 20)
    for back in range(7, 20):
        seed_wellness(db_session, WellnessMetric.RESTING_HR, on - dt.timedelta(days=back), 50.0)
    seed_wellness(db_session, WellnessMetric.RESTING_HR, on - dt.timedelta(days=2), 54.0)
    value = pm.print_resting_hr(db_session, RestingHrMeasure(measure="resting_hr"), on=on)
    assert value.median_28d is None and value.n_28d == 13
    assert value.no_reading == f"no reading on {on.isoformat()}"
    assert value.latest.value == 54.0 and value.latest.day == on - dt.timedelta(days=2)


# ── race time (E-S90, E-S99, E-S102) ─────────────────────────────────────────


class _Items:
    """A stand-in for the store: one goal by id."""

    def __init__(self, **goals) -> None:
        self._goals = goals

    def item(self, item_id):
        return self._goals.get(item_id)

    def due_between(self, start, end):
        return []


def _goal(*, official_time_s: int | None = None, activity_key: str | None = None):
    return parse_item({
        "id": "i_goal00000001", "kind": "goal", "status": "done" if official_time_s else "planned",
        "title": "A made-up 5 km", "on": "2026-10-04", "priority": "A", "target": "t", "role": "r",
        "official_time_s": official_time_s, "activity_key": activity_key,
    })


def test_a_self_reported_race_prints_no_measured_time_never_mm_00(db_session):
    seed_activity(db_session, day=dt.date(2026, 10, 4), minutes=20, distance_km=5.0, provider="manual", key="man_race")
    ref = RaceTimeMeasure(measure="race_time", activity_key="man_race")
    value = pm.print_race_time(db_session, ref, on=_ON)
    assert not value.available and value.missing == "no measured time: a self-report holds whole minutes"
    assert value.self_reported == "self-reported duration: 20 min (not a race time)"
    assert value.repair == "state the official time on the goal"
    assert "20:00" not in json.dumps(_dump(value))

    items = _Items(i_goal00000001=_goal(official_time_s=1203, activity_key="man_race"))
    stated = pm.print_race_time(db_session, RaceTimeMeasure(measure="race_time", goal="i_goal00000001"), on=_ON,
                                items=items)
    assert stated.available and stated.official.clock == "20:03"
    assert stated.official.label == "official (stated by the athlete)"
    assert "20:00" not in json.dumps(_dump(stated))


def test_a_watch_race_prints_timer_and_elapsed_to_the_second_and_neither_as_official(db_session):
    seed_activity(db_session, day=dt.date(2026, 10, 4), minutes=20, distance_km=5.0, key="gar_race",
              raw_data={"duration": 1199.6, "elapsedDuration": 1260.0}, moving_duration_s=1185.0)
    value = pm.print_race_time(db_session, RaceTimeMeasure(measure="race_time", activity_key="gar_race"), on=_ON)
    assert value.available and value.official is None
    assert (value.watch_timer.seconds, value.watch_timer.label) == (1199.6, "watch timer time (excludes pauses)")
    assert (value.watch_elapsed.seconds, value.watch_elapsed.label) == (1260.0, "watch elapsed time (includes pauses)")
    assert value.moving.label == "moving (excludes stops)" and value.moving.seconds == 1185.0
    labels = [line.label for line in (value.watch_timer, value.watch_elapsed, value.moving)]
    assert not any("official" in label for label in labels)
    assert "20 min" not in json.dumps(_dump(value))

    items = _Items(i_goal00000001=_goal(official_time_s=1203, activity_key="gar_race"))
    both = pm.print_race_time(db_session, RaceTimeMeasure(measure="race_time", goal="i_goal00000001"), on=_ON,
                              items=items)
    assert both.official.seconds == 1203 and both.watch_timer.seconds == 1199.6


def test_a_multisport_parent_prints_that_its_legs_are_not_split(db_session):
    seed_activity(db_session, day=dt.date(2026, 10, 4), minutes=70, key="gar_tri",
              raw_data={"duration": 4200.0, "activityType": {"typeKey": "multi_sport"}})
    value = pm.print_race_time(db_session, RaceTimeMeasure(measure="race_time", activity_key="gar_tri"), on=_ON)
    assert not value.available and value.missing == "no measured total: multisport legs are not split yet"
    assert value.watch_timer is None


# ── done of planned (E-S91) ──────────────────────────────────────────────────


def test_done_of_planned_prints_planned_and_done_side_by_side_with_no_percentage(db_session, seed_coach_db):
    from tests.traen.prediction_fixtures import issue_predictions

    week_yaml = f'iso_week: "{PLANNED_WEEK}"\nsessions:\n' + textwrap.indent(
        run_session("s_run0000001", "mon", 150.0) + run_session("s_run0000002", "wed", 150.0), "  ",
    )
    seed_coach_db(weeks={PLANNED_WEEK: week_yaml})
    issue_predictions(PLANNED_WEEK, {}, at=dt.datetime(2026, 6, 7, 12, 0, tzinfo=_UTC))
    monday = dt.date(2026, 6, 8)
    seed_activity(db_session, day=monday, minutes=120, planned_session_id="s_run0000001")
    seed_activity(db_session, day=monday + dt.timedelta(days=2), minutes=120, planned_session_id="s_run0000002")
    seed_activity(db_session, day=monday + dt.timedelta(days=4), minutes=60)  # unplanned
    db_session.commit()
    value = pm.print_done_of_planned(
        db_session, DoneOfPlannedMeasure(measure="done_of_planned", iso_week=PLANNED_WEEK),
        on=dt.date(2026, 6, 15),
    )
    run = value.by_sport["run"]
    assert (run.planned_minutes, run.done_minutes, run.unplanned_minutes) == (300, 240, 60)
    assert (run.planned_sessions, run.completed_sessions, run.missed_sessions, run.unplanned_sessions) == (2, 2, 0, 1)
    keys = _keys_anywhere(_dump(value))
    assert not {k for k in keys if "pct" in k or "percent" in k or "ratio" in k}
    assert value.planned_load_label == "forecast"


# ── check-in answers (E-S23, E-S93) ──────────────────────────────────────────


def _answer(s, qid: str, day: dt.date, value: str, today: dt.date) -> None:
    from traen.interactions.store import record_check_in_answer

    record_check_in_answer(s, qid, value, day.isoformat(), source="athlete", today=today)
    s.flush()


def test_a_checkin_stamp_holds_every_answer_in_the_span_as_at_the_write(db_session):
    from traen.interactions.store import create_question

    on = dt.date(2026, 10, 20)
    question = create_question(db_session, prompt="Made-up tendon morning score", kind="scale_0_10",
                               active_from=(on - dt.timedelta(days=10)).isoformat(),
                               active_to=on.isoformat(), cadence="daily")
    qid = question.id
    for back, score in ((5, "3"), (3, "5"), (1, "4")):
        _answer(db_session, qid, on - dt.timedelta(days=back), score, on)
    _answer(db_session, qid, on - dt.timedelta(days=3), "6", on)
    db_session.flush()
    ref = CheckinAnswersMeasure(measure="checkin_answers", question=qid, span_days=7)
    value = pm.print_checkin_answers(db_session, ref, on=on)
    assert [(a.answer_date, a.value, a.replaced) for a in value.answers] == [
        (on - dt.timedelta(days=5), "3", False), (on - dt.timedelta(days=3), "6", True),
        (on - dt.timedelta(days=1), "4", False),
    ]
    assert (value.first_day, value.last_day, value.days_without_answer) == (on - dt.timedelta(days=6), on, 4)
    assert value.prompt == "Made-up tendon morning score" and value.kind == "scale_0_10"
    stored = json.loads(json.dumps(_dump(value)))

    _answer(db_session, qid, on - dt.timedelta(days=1), "9", on)
    db_session.flush()
    later = pm.print_checkin_answers(db_session, ref, on=on)
    assert later.answers[-1].value == "9" and stored["answers"][-1]["value"] == "4"
    assert not {"score", "mean", "average"} & _keys_anywhere(stored)


# ── longest session (E-S07, E-S92) ───────────────────────────────────────────


def test_the_longest_session_is_over_30_days_counting_the_day(db_session):
    on = dt.date(2026, 10, 20)
    seed_activity(db_session, day=on - dt.timedelta(days=3), sport=SportType.SWIM, minutes=45, distance_km=2.0)
    seed_activity(db_session, day=on - dt.timedelta(days=10), sport=SportType.SWIM, minutes=70, distance_km=3.2)
    value = pm.print_longest_session(db_session, LongestSessionMeasure(measure="longest_session", sport="swim"),
                                     on=on)
    assert value.by_distance.distance_km == 3.2 and value.by_distance.day == on - dt.timedelta(days=10)
    assert value.primary == "duration"

    seed_activity(db_session, day=on - dt.timedelta(days=30), minutes=150, distance_km=30.0)  # 31 days counting on
    seed_activity(db_session, day=on - dt.timedelta(days=29), minutes=100, distance_km=20.0)  # the 30th day
    run = pm.print_longest_session(db_session, LongestSessionMeasure(measure="longest_session", sport="run"), on=on)
    assert run.by_distance.distance_km == 20.0 and run.by_distance.day == on - dt.timedelta(days=29)
    assert run.primary == "distance"
    assert "continuous" not in json.dumps(_dump(run))


def test_the_longest_session_read_keeps_the_30th_day_and_drops_the_31st():
    """The read itself, over rows a wider fetch would hand it: the printer's own fetch window
    would otherwise hide a 31-day read."""
    from traen.analytics.audit.baselines import longest_session_30d

    on = dt.date(2026, 10, 20)
    rows = [
        ActivityResult(id=f"00000000-0000-0000-0000-00000000000{i}", sport_type=SportType.RUN,
                       started_at=utc_at(on - dt.timedelta(days=back)), duration_minutes=minutes, distance_km=km)
        for i, (back, minutes, km) in enumerate(((30, 150, 30.0), (29, 100, 20.0), (0, 40, 8.0)))
    ]
    longest = longest_session_30d(rows, end_date=on, sport="run", zone=_UTC)
    assert longest.by_distance.distance_km == 20.0 and longest.by_distance.day == on - dt.timedelta(days=29)
    assert longest.by_duration.minutes == 100


def test_a_stored_zero_distance_is_no_distance():
    """A recording that stores 0.0 km (a treadmill with no footpod) has no distance, as the spike's
    reference reads it (``baselines.recorded_km``): it never wins the longest by distance."""
    from traen.analytics.audit.baselines import longest_session_30d

    on = dt.date(2026, 10, 20)
    rows = [
        ActivityResult(id=f"00000000-0000-0000-0000-00000000001{i}", sport_type=SportType.RUN,
                       started_at=utc_at(on - dt.timedelta(days=back)), duration_minutes=minutes, distance_km=km)
        for i, (back, minutes, km) in enumerate(((10, 70, 0.0), (5, 40, 8.0)))
    ]
    longest = longest_session_30d(rows, end_date=on, sport="run", zone=_UTC)
    assert longest.by_distance.distance_km == 8.0 and longest.by_distance.day == on - dt.timedelta(days=5)
    assert longest.by_duration.minutes == 70 and longest.by_duration.distance_km is None
    assert longest_session_30d(rows[:1], end_date=on, sport="run", zone=_UTC).by_distance is None


def test_the_longest_session_counts_flagged_and_self_reported_sessions(db_session):
    on = dt.date(2026, 10, 20)
    seed_activity(db_session, day=on - dt.timedelta(days=2), minutes=90, distance_km=15.0, provider="manual")
    seed_activity(db_session, day=on - dt.timedelta(days=4), minutes=80, distance_km=16.0, anomalies=[ATHLETE_FLAGGED])
    run = pm.print_longest_session(db_session, LongestSessionMeasure(measure="longest_session", sport="run"), on=on)
    assert run.by_distance.distance_km == 16.0 and run.by_duration.minutes == 90


# ── load model (E-S95, E-S96, E-S97) ─────────────────────────────────────────


def test_the_load_model_from_zero_and_the_rest_day_after(db_session):
    first = dt.date(2026, 6, 1)
    for i in range(42):
        seed_activity(db_session, day=first + dt.timedelta(days=i), load=100.0, minutes=60)
    last = first + dt.timedelta(days=41)
    value = pm.print_load_model(db_session, LoadModelMeasure(measure="load_model"), on=last)
    assert (value.ctl, value.atl, value.tsb) == (63.7, 99.8, -36.1)
    assert value.day_load == 100.0
    assert value.name == "chronic training load, acute training load, training stress balance"
    assert value.tsb_rule == "TSB = CTL − ATL on the same day, that day's load included"
    from traen.analytics.estimate_labels import ATL_LABEL, CTL_LABEL, TSB_LABEL

    assert (value.ctl_label, value.atl_label, value.tsb_label) == (CTL_LABEL, ATL_LABEL, TSB_LABEL)
    assert value.load_basis_mix and value.through is None
    rest = pm.print_load_model(db_session, LoadModelMeasure(measure="load_model"), on=last + dt.timedelta(days=1))
    assert rest.available and rest.ctl is not None and rest.day_load == 0.0
    for name in ("fitness", "fatigue", "form"):
        assert name not in value.name


def test_the_load_model_is_seeded_from_the_whole_history_never_a_window(db_session):
    from traen.analytics.activity_history import activities_between
    from traen.analytics.load import compute_load_curve, get_load_history
    from traen.timezone import utc_bounds_for_local_days

    on = dt.date(2026, 10, 20)
    for back in range(200):
        seed_activity(db_session, day=on - dt.timedelta(days=back), load=50.0 + (back % 7) * 5, minutes=60)
    value = pm.print_load_model(db_session, LoadModelMeasure(measure="load_model"), on=on)
    history = get_load_history(db_session, granularity="day", periods=1, end_date=on)
    assert len(history.rows) == 1
    assert value.ctl == history.rows[0]["ctl"] and value.ctl is not None
    windowed = compute_load_curve(
        activities_between(db_session, *utc_bounds_for_local_days(on - dt.timedelta(days=89), on)),
        as_of=on, lookback_days=1,
    )[-1]
    assert windowed.ctl != value.ctl  # a fetch seeded inside the history reads low (E-S97)
    assert "acwr" not in _keys_anywhere(_dump(value))


def test_the_load_model_says_through_today_when_the_day_is_today(db_session):
    from traen.timezone import athlete_today

    today = athlete_today()
    seed_activity(db_session, day=today - dt.timedelta(days=10), load=80.0, minutes=60)
    value = pm.print_load_model(db_session, LoadModelMeasure(measure="load_model"), on=today)
    assert value.through == f"through {today.isoformat()}, sessions so far"


# ── LT1 under threshold (science point c, E-S16) ─────────────────────────────


def test_lt1_with_no_candidate_is_unsupported_with_no_value_and_no_proxy(db_session):
    _declare(db_session, AnchorId.FTP, 280.0, _TEST_DAY, "ftp_20min")
    on = dt.date(2026, 10, 5)
    value = pm.print_threshold(db_session, ThresholdMeasure(measure="threshold", anchor="lt1_power"), on=on)
    assert not value.available and value.standing == "unsupported" and value.value is None
    assert "210" not in json.dumps(_dump(value))

    _declare(db_session, AnchorId.LT1_POWER, 200.0, _TEST_DAY, "lt1_power_talk")
    declared = pm.print_threshold(db_session, ThresholdMeasure(measure="threshold", anchor="lt1_power"), on=on)
    assert declared.available and declared.value == 200.0
    assert declared.protocol_id == "lt1_power_talk" and declared.standing in ("current", "provisional", "stale")


def test_lt1_proxy_and_an_unreviewable_protocol_are_refused_at_the_write():
    proxy = measure_faults({"kind": "goal", "measures": [{"measure": "lt1_proxy"}]})
    assert proxy and "excluded by design" in proxy[0].message
    for protocol in ("ftp_ramp", "lt1_power_talk"):
        faults = measure_faults({"kind": "hypothesis", "measures": [
            {"measure": "test_result", "protocol": protocol, "activity_key": "x"},
        ]})
        assert faults and "no review rule" in faults[0].message, protocol


# ── best effort (E-S101) ─────────────────────────────────────────────────────


def _ride_peak(s, *, day: dt.date, watts: float, flagged: bool = False) -> None:
    ride = seed_activity(s, day=day, sport=SportType.BIKE, minutes=60,
                     anomalies=[ATHLETE_FLAGGED] if flagged else None)
    s.add(PeakEffort(activity_result_id=ride.id, sport_type=SportType.BIKE, effort_type="power",
                     duration_seconds=1200, value=watts, recorded_at=utc_at(day, 8)))
    s.flush()


def test_best_effort_is_the_84_days_counting_the_day_and_counts_what_it_left_out(db_session):
    on = dt.date(2026, 10, 20)
    _ride_peak(db_session, day=on - dt.timedelta(days=83), watts=300.0)
    _ride_peak(db_session, day=on - dt.timedelta(days=84), watts=350.0)  # 85 days counting on: out
    _ride_peak(db_session, day=on - dt.timedelta(days=5), watts=400.0, flagged=True)
    ref = BestEffortMeasure(measure="best_effort", sport="bike", effort="20min")
    value = pm.print_best_effort(db_session, ref, on=on)
    assert value.available and value.best == "300 W" and value.activity_day == on - dt.timedelta(days=83)
    assert value.left_out.athlete_flagged == 1
    assert (value.starts_on, value.ends_on) == (on - dt.timedelta(days=83), on)
    assert "not a maximal test" in value.label


def test_a_best_effort_stamp_for_an_earlier_day_reads_that_days_window(db_session):
    from traen.timezone import athlete_today

    on = athlete_today() - dt.timedelta(days=30)
    _ride_peak(db_session, day=on - dt.timedelta(days=10), watts=280.0)
    _ride_peak(db_session, day=on + dt.timedelta(days=10), watts=330.0)  # after on: not yet recorded then
    value = pm.print_best_effort(db_session, BestEffortMeasure(measure="best_effort", sport="bike", effort="20min"),
                                 on=on)
    assert value.best == "280 W" and value.ends_on == on
    none = pm.print_best_effort(db_session, BestEffortMeasure(measure="best_effort", sport="bike", effort="60min"),
                                on=on)
    assert not none.available and none.missing == "no 60min effort in the 84 days"


# ── session RPE (E-S37, E-S40, E-S08) ────────────────────────────────────────


def _report(s, activity: ActivityResult, *, session_rpe: int | None, feel: int | None = None) -> None:
    from traen.db.session_report_models import SessionReport

    s.add(SessionReport(
        raw_activity_id=activity.raw_activity_id, session_rpe=session_rpe, feel=feel, source="dashboard",
    ))
    s.flush()


def test_session_rpe_resolves_the_report_before_the_watch(db_session):
    ride = seed_activity(db_session, day=dt.date(2026, 10, 4), key="rpe-ride", workout_rpe=60)
    _report(db_session, ride, session_rpe=7, feel=4)
    value = pm.print_session_rpe(db_session, SessionRpeMeasure(measure="session_rpe", activity_key="rpe-ride"),
                                 on=_ON)
    entry = value.entries[0]
    assert (entry.rpe, entry.rpe_source, entry.watch_rpe) == (7.0, "athlete", 6.0)
    assert (entry.feel, entry.feel_source, entry.feel_label) == (4, "athlete", "feel 1-5, wellbeing, not effort")
    assert entry.rpe_scale == "1-10, Foster's modified CR-10 without 0"
    assert entry.minutes == 60 and entry.day == dt.date(2026, 10, 4)
    assert not {k for k in _keys_anywhere(_dump(value)) if "planned" in k or "delta" in k}


def test_a_cleared_report_rpe_reads_the_watch_not_the_carried_copy(db_session):
    ride = seed_activity(db_session, day=dt.date(2026, 10, 4), key="rpe-cleared", workout_rpe=60, rpe=8)
    _report(db_session, ride, session_rpe=None)
    value = pm.print_session_rpe(db_session, SessionRpeMeasure(measure="session_rpe", activity_key="rpe-cleared"),
                                 on=_ON)
    assert (value.entries[0].rpe, value.entries[0].rpe_source) == (6.0, "watch")


def test_a_planned_session_with_no_activity_prints_no_activity_matched(db_session, seed_coach_db):
    week_yaml = f'iso_week: "{PLANNED_WEEK}"\nsessions:\n' + textwrap.indent(
        run_session("s_run0000001", "mon", 60.0), "  ")
    seed_coach_db(weeks={PLANNED_WEEK: week_yaml})
    value = pm.print_session_rpe(db_session, SessionRpeMeasure(measure="session_rpe", session="s_run0000001"),
                                 on=_ON)
    assert not value.available and value.missing == "no activity matched"
    seed_activity(db_session, day=dt.date(2026, 6, 8), workout_rpe=50, planned_session_id="s_run0000001")
    matched = pm.print_session_rpe(db_session, SessionRpeMeasure(measure="session_rpe", session="s_run0000001"),
                                   on=_ON)
    assert matched.available and [e.rpe for e in matched.entries] == [5.0]


# ── week volume (E-S20, E-S100) ──────────────────────────────────────────────


def test_week_volume_counts_every_activity_and_puts_commitments_on_their_own_line(db_session):
    from traen.coach.commitments import put_commitment
    from traen.plan.commitments import StandingCommitment

    put_commitment(db_session, StandingCommitment.model_validate({
        "label": "Made-up commute", "sport": "bike", "active_from": dt.date(2026, 1, 1),
        "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 1},
        "expected": {"duration_minutes": 60.0, "estimated_load": 30.0}, "load_basis": "device",
        "consumes_availability": False, "match_rule": {"duration_minutes_min": 50, "duration_minutes_max": 70},
    }))
    monday = dt.date(2026, 10, 19)
    for i in range(5):
        seed_activity(db_session, day=monday + dt.timedelta(days=i), minutes=60, distance_km=10.0, load=50.0,
                  load_basis=LoadBasis.HR)
    seed_activity(db_session, day=monday + dt.timedelta(days=1), sport=SportType.BIKE, minutes=60, hour=17,
              distance_km=20.0, load=30.0, load_basis=LoadBasis.POWER)
    ref = WeekVolumeMeasure(measure="week_volume", iso_week="2026-W43", sport="all")
    value = pm.print_week_volume(db_session, ref, on=monday + dt.timedelta(days=6))
    assert value.total.minutes == 360 and value.commitments.minutes == 60 and value.commitments.sessions == 1
    assert value.by_sport["run"].minutes == 300 and value.by_sport["run"].distance_km == 50.0
    assert value.load_basis_mix and value.total.load == 280.0
    assert value.label.startswith("every recorded and self-reported activity")
    keys = _keys_anywhere(_dump(value))
    assert not {k for k in keys if "ratio" in k or "change" in k or "pct" in k}

    running = pm.print_week_volume(db_session, ref, on=monday + dt.timedelta(days=2))
    assert running.running == f"through {(monday + dt.timedelta(days=2)).isoformat()}"
    assert running.total.minutes == 60 * 3 + 60


# ── test result (science must 5) ─────────────────────────────────────────────

_STEP_S = 5


def _ftp_test(s, *, key: str, watts: float = 300.0, workout_rpe: int | None = 90) -> ActivityResult:
    """A warm-up lap, then one 20-minute work lap at ``watts`` (the review's fixture shape)."""
    activity = seed_activity(s, day=dt.date(2026, 8, 19), sport=SportType.BIKE, minutes=30, key=key,
                         workout_rpe=workout_rpe)
    s.add_all([
        ActivitySplit(activity_result_id=activity.id, split_order=0, duration_seconds=600, split_type="warmup",
                      stream_offset_s=0),
        ActivitySplit(activity_result_id=activity.id, split_order=1, duration_seconds=1200, split_type="work",
                      stream_offset_s=600, elevation_gain_m=0, elevation_loss_m=0),
    ])
    series = [150.0] * (600 // _STEP_S) + [watts] * (1200 // _STEP_S)
    s.add(ActivityStream(activity_result_id=activity.id, step_s=_STEP_S, start_ts=activity.started_at,
                         payload=encode_stream(StreamPayload(step_s=_STEP_S, channels={"power": series}))))
    s.flush()
    return activity


def test_a_reviewed_ftp_test_prints_the_observed_mean_beside_the_value_and_its_formula(db_session):
    _ftp_test(db_session, key="ftp-test")
    ref = ReviewedTestMeasure(measure="test_result", protocol="ftp_20min", activity_key="ftp-test")
    value = pm.print_test_result(db_session, ref, on=_ON)
    ftp = next(a for a in value.anchors if a.anchor == "ftp")
    window = next(w for w in value.windows if w.anchor == "ftp")
    assert window.observed_mean == 300.0 and ftp.value == 285.0 and ftp.formula == "0.95 × 20-min mean power"
    assert ftp.usable and ftp.refusals == [] and window.window_seconds == 1200 and ftp.unit == "W"
    assert window.resolved_rpe == 9.0 and window.resolved_rpe_source == "watch"
    assert value.css is None and value.battery is None
    assert value.activities[0].day == dt.date(2026, 8, 19) and value.activities[0].athlete_flagged is False
    assert value.label.startswith("the review of this activity")


def test_an_unusable_test_review_prints_its_refusals_beside_the_value(db_session):
    _ftp_test(db_session, key="ftp-unrated", workout_rpe=None)
    ref = ReviewedTestMeasure(measure="test_result", protocol="ftp_20min", activity_key="ftp-unrated")
    ftp = next(a for a in pm.print_test_result(db_session, ref, on=_ON).anchors if a.anchor == "ftp")
    assert not ftp.usable and ftp.refusals and ftp.value == 285.0


def test_resting_hr_and_weight_printed_for_today_read_todays_morning(db_session):
    """Every real stamp is printed for the athlete's today: a morning reading of today is final.
    Unverified for resting HR: Garmin's daily figure may fall later in that day (E-S214)."""
    from traen.timezone import athlete_today

    today = athlete_today()
    seed_wellness(db_session, WellnessMetric.RESTING_HR, today, 48.0)
    seed_wellness(db_session, WellnessMetric.WEIGHT, today, 71.0)
    rhr = pm.print_resting_hr(db_session, RestingHrMeasure(measure="resting_hr"), on=today)
    assert rhr.day_value == 48.0 and rhr.no_reading is None and rhr.n_7d == 1
    weight = pm.print_body_weight(db_session, BodyWeightMeasure(measure="body_weight"), on=today)
    assert weight.window.n == 1 and weight.window.mean_kg == 71.0 and weight.latest.day == today


# ── the post review's cases (science-post-review-p2-printers.md) and the code review's ────


def test_a_css_review_prints_both_efforts_and_the_pool_beside_the_value(db_session):
    from traen.analytics.activity_view import activity_key_for

    swim = css_swim(db_session, t400=320, t200=150, pool_length_m=25.0)
    key = activity_key_for(db_session, swim)
    value = pm.print_test_result(
        db_session, ReviewedTestMeasure(measure="test_result", protocol="css_400_200", activity_key=key), on=_ON,
    )
    css = next(a for a in value.anchors if a.anchor == "css")
    assert css.value == pytest.approx(200 / 170, abs=1e-4)
    assert [(e.distance_m, e.seconds, e.clock) for e in value.css.efforts] == [
        (400.0, 320, "5:20"), (200.0, 150, "2:30")]
    assert value.css.pool_length_m == 25.0 and value.css.efforts[0].pace_s_per_100m == 80.0
    assert value.windows == [] and "observed_mean" not in _keys_anywhere(_dump(value))


def test_a_cp_battery_prints_each_trial_and_the_fit(db_session):
    from traen.analytics.activity_view import activity_key_for

    rides = cp_battery(db_session, rpes=(9, 9, 10))
    keys = [activity_key_for(db_session, r) for r in rides]
    value = pm.print_test_result(
        db_session, ReviewedTestMeasure(measure="test_result", protocol="cp_multi_trial", activity_keys=keys), on=_ON,
    )
    trials = value.battery.trials
    assert [(t.duration_seconds, t.mean_power_w, t.resolved_rpe) for t in trials] == [
        (180, 380.0, 9.0), (300, 350.0, 9.0), (720, 310.0, 10.0)]
    assert [t.activity_key for t in trials] == keys and all(t.resolved_rpe_source == "watch" for t in trials)
    assert value.battery.r_squared > 0.99 and value.battery.separations_hours == [72.0, 72.0]
    assert value.windows == [] and "resolved_rpe" not in _dump(value)


def test_week_volume_commitments_equal_done_of_planneds_when_a_link_dangles(db_session, seed_coach_db):
    from traen.coach.commitments import put_commitment
    from traen.plan.commitments import StandingCommitment

    week_yaml = f'iso_week: "{PLANNED_WEEK}"\nsessions:\n' + textwrap.indent(
        run_session("s_run0000001", "mon", 60.0), "  ")
    seed_coach_db(weeks={PLANNED_WEEK: week_yaml})
    put_commitment(db_session, StandingCommitment.model_validate({
        "label": "Made-up commute", "sport": "bike", "active_from": dt.date(2026, 1, 1),
        "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 1},
        "expected": {"duration_minutes": 60.0, "estimated_load": 30.0}, "load_basis": "device",
        "consumes_availability": False, "match_rule": {"duration_minutes_min": 50, "duration_minutes_max": 70},
    }))
    # A ride the sync linked to a session since removed: the link dangles.
    seed_activity(db_session, day=dt.date(2026, 6, 9), sport=SportType.BIKE, minutes=60, hour=17,
              planned_session_id="s_goneride01")
    db_session.commit()
    on = dt.date(2026, 6, 15)
    volume = pm.print_week_volume(
        db_session, WeekVolumeMeasure(measure="week_volume", iso_week=PLANNED_WEEK, sport="all"), on=on)
    done = pm.print_done_of_planned(
        db_session, DoneOfPlannedMeasure(measure="done_of_planned", iso_week=PLANNED_WEEK), on=on)
    assert volume.commitments.minutes == 60
    assert volume.commitments.minutes == sum(s.commitment_minutes for s in done.by_sport.values())


def test_resting_hr_prints_a_median_at_exactly_fourteen_reference_readings(db_session):
    on = dt.date(2026, 10, 20)
    for back in range(7, 21):
        seed_wellness(db_session, WellnessMetric.RESTING_HR, on - dt.timedelta(days=back), 50.0)
    value = pm.print_resting_hr(db_session, RestingHrMeasure(measure="resting_hr"), on=on)
    assert value.n_28d == 14 and value.median_28d == 50


def test_w_per_kg_prints_the_reading_nearest_the_test_day(db_session):
    _declare(db_session, AnchorId.FTP, 280.0, _TEST_DAY, "ftp_20min")
    seed_weights(db_session, {_TEST_DAY + dt.timedelta(days=10): 71.0, _TEST_DAY - dt.timedelta(days=20): 69.0})
    value = pm.print_w_per_kg(db_session, WPerKgMeasure(measure="w_per_kg", anchor="ftp"), on=_ON)
    assert value.w_per_kg is None
    assert (value.nearest_reading.value, value.nearest_reading.day) == (71.0, _TEST_DAY + dt.timedelta(days=10))


def test_w_per_kg_divides_by_the_unrounded_mean(db_session):
    _declare(db_session, AnchorId.FTP, 300.0, _TEST_DAY, "ftp_20min")
    # A mean of 70.012 kg: 300 / 70.012 is 4.28498 (4.28), while the printed 70.01 would give 4.2851 (4.29).
    seed_weights(db_session, {_TEST_DAY - dt.timedelta(days=2): 70.010, _TEST_DAY - dt.timedelta(days=1): 70.012,
                          _TEST_DAY: 70.014})
    value = pm.print_w_per_kg(db_session, WPerKgMeasure(measure="w_per_kg", anchor="ftp"), on=_ON)
    assert value.w_per_kg == 4.28 and value.weight.mean_kg == 70.01


def test_body_weight_with_none_in_the_week_prints_the_last_reading_and_its_day(db_session):
    on = dt.date(2026, 11, 20)
    seed_weights(db_session, {on - dt.timedelta(days=20): 72.5})
    value = pm.print_body_weight(db_session, BodyWeightMeasure(measure="body_weight"), on=on)
    assert not value.available and value.window.n == 0
    assert (value.latest.value, value.latest.day) == (72.5, on - dt.timedelta(days=20))


def test_two_activities_linked_to_one_session_print_the_matchers_one_claimant(db_session, seed_coach_db):
    week_yaml = f'iso_week: "{PLANNED_WEEK}"\nsessions:\n' + textwrap.indent(
        run_session("s_run0000001", "mon", 60.0), "  ")
    seed_coach_db(weeks={PLANNED_WEEK: week_yaml})
    seed_activity(db_session, day=dt.date(2026, 6, 8), minutes=60, workout_rpe=50, planned_session_id="s_run0000001")
    seed_activity(db_session, day=dt.date(2026, 6, 8), minutes=20, hour=18, workout_rpe=30,
              planned_session_id="s_run0000001")
    value = pm.print_session_rpe(db_session, SessionRpeMeasure(measure="session_rpe", session="s_run0000001"),
                                 on=_ON)
    assert [(e.minutes, e.rpe) for e in value.entries] == [(60, 5.0)]


def test_a_race_logged_by_hand_then_recorded_by_the_watch_reads_the_recording(db_session):
    seed_activity(db_session, day=dt.date(2026, 10, 4), minutes=20, key="gar_after",
              raw_data={"duration": 1199.6, "elapsedDuration": 1260.0})
    manual = seed_activity(db_session, day=dt.date(2026, 10, 4), minutes=20, provider="manual", key="man_before")
    db_session.get(RawActivity, manual.raw_activity_id).superseded_by = "gar_after"
    db_session.flush()
    value = pm.print_race_time(db_session, RaceTimeMeasure(measure="race_time", activity_key="man_before"), on=_ON)
    assert value.available and value.activity_key == "gar_after" and value.watch_timer.seconds == 1199.6
    assert value.self_reported is None


def _run_peak(s, ride, *, metres: float, seconds: float, day: dt.date) -> None:
    s.add(PeakEffort(activity_result_id=ride.id, sport_type=SportType.RUN, effort_type="pace",
                     distance_meters=metres, value=seconds, recorded_at=utc_at(day, 8)))
    s.flush()


def test_world_record_drops_are_counted_by_run_not_by_effort(db_session):
    on = dt.date(2026, 10, 20)
    day = on - dt.timedelta(days=3)
    glitch = seed_activity(db_session, day=day, minutes=30, distance_km=6.0)
    for metres, seconds in ((400.0, 30.0), (800.0, 70.0), (1000.0, 90.0)):  # each faster than the world record
        _run_peak(db_session, glitch, metres=metres, seconds=seconds, day=day)
    honest = seed_activity(db_session, day=day - dt.timedelta(days=1), minutes=30, distance_km=6.0)
    _run_peak(db_session, honest, metres=5000.0, seconds=1500.0, day=day - dt.timedelta(days=1))
    value = pm.print_best_effort(db_session, BestEffortMeasure(measure="best_effort", sport="run", effort="5km"),
                                 on=on)
    assert value.best == "25:00" and value.left_out.faster_than_world_record == 1


def test_an_hrv_window_ending_days_before_the_day_says_how_old_it_is(db_session):
    on = dt.date(2026, 10, 20)
    last = on - dt.timedelta(days=5)
    for d, ms in zip((0, 1, 2, 3, 4), (50, 55, 60, 52, 58), strict=True):
        seed_wellness(db_session, WellnessMetric.OVERNIGHT_HRV, last - dt.timedelta(days=d), ms)
    value = pm.print_hrv_7d(db_session, Hrv7dMeasure(measure="hrv_7d"), on=on)
    assert value.as_of == last and value.window_note == f"as of {last.isoformat()}, 5 days before {on.isoformat()}"
    fresh = pm.print_hrv_7d(db_session, Hrv7dMeasure(measure="hrv_7d"), on=last + dt.timedelta(days=1))
    assert fresh.window_note is None


def test_a_prescribed_ride_stays_out_of_commitments_when_the_weeks_plan_cannot_load(
    db_session, seed_coach_db, monkeypatch,
):
    """With no loadable plan no link can be told dangling, so any stored link wins: a ride linked
    to its prescribed session is never filed as the commute its shape matches."""
    from traen.analytics import week as week_module
    from traen.analytics.execution import build_week_execution_report
    from traen.coach.commitments import put_commitment
    from traen.plan.commitments import StandingCommitment
    from traen.plan.loader import PlanLoadError

    seed_coach_db(weeks={PLANNED_WEEK: f'iso_week: "{PLANNED_WEEK}"\nsessions:\n' + textwrap.indent(
        run_session("s_run0000001", "mon", 60.0), "  ")})
    put_commitment(db_session, StandingCommitment.model_validate({
        "label": "Made-up commute", "sport": "bike", "active_from": dt.date(2026, 1, 1),
        "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 1},
        "expected": {"duration_minutes": 60.0, "estimated_load": 30.0}, "load_basis": "device",
        "consumes_availability": False, "match_rule": {"duration_minutes_min": 50, "duration_minutes_max": 70},
    }))
    seed_activity(db_session, day=dt.date(2026, 6, 9), sport=SportType.BIKE, minutes=60, hour=17,
              planned_session_id="s_bike000001")
    db_session.commit()

    def _unloadable(_session, _monday):
        raise PlanLoadError("made-up load failure")

    monkeypatch.setattr(week_module, "prescribed_sessions_for_date", _unloadable)
    on = dt.date(2026, 6, 15)
    volume = pm.print_week_volume(
        db_session, WeekVolumeMeasure(measure="week_volume", iso_week=PLANNED_WEEK, sport="all"), on=on)
    assert volume.total.minutes == 60 and volume.commitments.minutes == 0
    report = build_week_execution_report(db_session, PLANNED_WEEK, as_of=on, analyst_reads=False)
    # The report stops at the failed load with its note, before any attribution: no commitment either.
    assert report.commitment_count == 0 and all(u.commitment_id is None for u in report.unplanned)
