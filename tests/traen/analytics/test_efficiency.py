"""Efficiency signals: EF, RPE-vs-output inversion, and the weekly summary."""

import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from traen.analytics.efficiency import (
    _AEROBIC_IR_WINDOW,
    _EF_MIN_STEADY_MINUTES,
    _EF_STABLE_BAND,
    _EF_STABLE_BAND_BIKE,
    _EF_STABLE_BAND_RUN,
    ResolvedEffort,
    decoupling_basis,
    decoupling_pct,
    efficiency_factor,
    internal_load,
    reported_rpe,
    resolve_effort,
    session_efficiency,
    steady_aerobic_session,
    trend_efficiency_factor,
    weekly_efficiency_from_rows,
)
from traen.db.models import ActivityResult
from traen.db.session_report_models import SessionReport
from traen.enums import SportType
from traen.rpe import session_if
from traen.schemas.session_report import InternalLoad
from traen.zone_defaults import BIKE_POWER_DEFAULTS, RUN_HR_DEFAULTS, RUN_PACE_DEFAULTS


def _act(sport: SportType, **kw) -> ActivityResult:
    defaults = dict(
        sport_type=sport,
        started_at=datetime(2026, 7, 20, 7, 0, tzinfo=UTC),
        duration_minutes=60,
        generated_by="test",
    )
    defaults.update(kw)
    return ActivityResult(**defaults)


# The shape the transformer stores for one continuous effort the bout detector
# read on the sport's output anchor — `work_intensity_basis` is written only
# when that anchor's metric was observed on the stream — at an aerobic
# whole-session intensity.
_STEADY_BIKE = {
    "primary": "endurance", "structure": "continuous",
    "upper_boundary_source": "ftp", "work_intensity_basis": "avg_power/ftp",
}
_STEADY_RUN = {
    "primary": "endurance", "structure": "continuous",
    "upper_boundary_source": "threshold_speed", "work_intensity_basis": "avg_speed/threshold_speed",
}
_INTERVALS_BIKE = {
    "primary": "vo2max", "structure": "short_intervals",
    "upper_boundary_source": "ftp", "work_intensity_basis": "avg_power/ftp",
}


def _steady_bike(**kw) -> ActivityResult:
    defaults = dict(session_intent=_STEADY_BIKE, intensity_ratio=0.68, weighted_power=200, avg_hr=140)
    defaults.update(kw)
    return _act(SportType.BIKE, **defaults)


def _steady_run(**kw) -> ActivityResult:
    defaults = dict(session_intent=_STEADY_RUN, intensity_ratio=0.83, distance_km=12.0, avg_hr=150)
    defaults.update(kw)
    return _act(SportType.RUN, **defaults)


# --- efficiency_factor ------------------------------------------------------


def test_ef_bike_is_weighted_power_per_hr():
    a = _act(SportType.BIKE, weighted_power=210, avg_hr=140)
    assert efficiency_factor(a) == 1.5


def test_ef_run_is_speed_per_hr():
    # 12 km in 60 min = 3.3333 m/s at HR 150 -> 0.02222
    a = _act(SportType.RUN, distance_km=12.0, duration_minutes=60, avg_hr=150)
    assert round(efficiency_factor(a), 5) == 0.02222


def test_ef_none_without_hr_or_for_other_sports():
    assert efficiency_factor(_act(SportType.BIKE, weighted_power=210)) is None
    assert efficiency_factor(_act(SportType.BIKE, weighted_power=210, avg_hr=0)) is None
    assert efficiency_factor(_act(SportType.SWIM, distance_km=2.0, avg_hr=120)) is None
    assert efficiency_factor(_act(SportType.STRENGTH, avg_hr=110)) is None


# --- the expected RPE is the one RPE module's session table read the other way ---
# (session stimulus W2a: Friel's RPE -> TSS per hour; tested in tests/traen/test_rpe.py)

#: The IF Friel's session table implies at each RPE, so a delta below is a whole number.
_IF_RPE = {rpe: session_if(rpe) for rpe in range(1, 11)}
#: A ratio read on power or speed: the only basis an expected RPE is read from (E-S142).
_ON_POWER = {"work_intensity_basis": "avg_power/ftp"}
_ON_SPEED = {"work_intensity_basis": "avg_speed/threshold_speed"}


# --- session_efficiency: source chain + confidence --------------------------


def test_session_efficiency_rpe_delta_and_confidence_chain():
    # A self-reported row: its own `rpe` is the athlete's log (the manual transformer's tier).
    high = session_efficiency(_act(SportType.BIKE, rpe=8, data_tier="manual", intensity_ratio=_IF_RPE[5],
                                   session_intent=_ON_POWER))
    assert high.rpe_source == "athlete_log" and high.confidence == "high"
    assert high.rpe_expected == 5.0 and high.rpe_delta == 3.0  # far costlier than output

    med = session_efficiency(_act(SportType.BIKE, workout_rpe=50, intensity_ratio=_IF_RPE[5], session_intent=_ON_POWER))
    assert med.rpe_source == "watch" and med.confidence == "medium"
    assert med.rpe_reported == 5.0 and med.rpe_delta == 0.0

    # Garmin `feel` is a 0-100 wellbeing scale, not effort — never an RPE source.
    felt = session_efficiency(_act(SportType.BIKE, feel=50, intensity_ratio=0.78))
    assert felt.rpe_reported is None and felt.rpe_delta is None
    assert felt.confidence == "insufficient_data"


def test_the_post_session_record_is_the_FIRST_rung_of_the_chain():
    """Gap 9, and OD-1 of the 2026-10 bug hunt. The record outranks both columns and
    shares the top confidence tier with a self-report's own log, because they are the
    same authored number — only the watch's prompt is demoted."""
    report = SessionReport(session_rpe=9)
    manual = _act(SportType.BIKE, rpe=4, data_tier="manual", intensity_ratio=_IF_RPE[5], session_intent=_ON_POWER)
    block = session_efficiency(manual, report)
    assert block.rpe_source == "athlete" and block.confidence == "high"
    assert block.rpe_reported == 9.0 and block.rpe_delta == 4.0
    device = session_efficiency(_act(SportType.BIKE, workout_rpe=20, intensity_ratio=_IF_RPE[5],
                                     session_intent=_ON_POWER), report)
    assert (device.rpe_source, device.rpe_reported) == ("athlete", 9.0)


def test_a_DEVICE_session_gets_an_rpe_delta_only_from_the_record():
    """The hole gap 9 closes. `ActivityResult.rpe` is re-derived from the raw
    payload and a Garmin raw has no place for the athlete's rating, so before
    the record this activity could not produce an rpe_delta at all."""
    device = _act(SportType.BIKE, intensity_ratio=_IF_RPE[7], session_intent=_ON_POWER)  # no rpe, no workout_rpe
    assert session_efficiency(device).rpe_delta is None
    with_record = session_efficiency(device, SessionReport(session_rpe=8))
    assert with_record.rpe_delta == 1.0 and with_record.rpe_source == "athlete"


def test_a_record_without_an_rpe_does_not_shadow_the_columns():
    """A record holding only notes is a valid record; it must not blank the
    chain below it."""
    report = SessionReport(notes="felt fine")
    block = session_efficiency(_act(SportType.BIKE, rpe=7, data_tier="manual", intensity_ratio=_IF_RPE[5]), report)
    assert block.rpe_source == "athlete_log" and block.rpe_reported == 7.0
    watch = session_efficiency(_act(SportType.BIKE, workout_rpe=60, intensity_ratio=_IF_RPE[5]), report)
    assert (watch.rpe_source, watch.rpe_reported) == ("watch", 6.0)


def test_a_device_rows_carried_rating_is_the_athletes_log_only_while_its_raw_holds_no_record():
    """BH-11's read side, as the orchestrator refined OD-1's rung 2. On a device row
    `ActivityResult.rpe` is a rating carried from a self-report the sync superseded (the
    Garmin transformer never writes the column). With no record anywhere — an import, a
    log written without one — that copy is the only home of the athlete's rating, and the
    supersession must not swap it for the watch's. Once a record exists the record is the
    athlete's account, and a cleared one must not let the stale copy re-assert itself."""
    carried = _act(SportType.RUN, rpe=6, workout_rpe=40, data_tier="full", intensity_ratio=_IF_RPE[5])
    no_record = resolve_effort(carried)
    assert (no_record.rpe, no_record.rpe_source, no_record.watch_rpe) == (6.0, "athlete_log", 4.0)
    assert internal_load(carried).session_rpe == 6.0
    assert session_efficiency(carried).rpe_source == "athlete_log"

    cleared = SessionReport(session_rpe=None, notes="cleared")
    assert reported_rpe(carried, cleared) == (4.0, "watch")
    assert resolve_effort(carried, cleared).watch_rpe is None  # the watch's IS the rating now
    corrected = resolve_effort(carried, SessionReport(session_rpe=8))
    assert (corrected.rpe, corrected.rpe_source, corrected.watch_rpe) == (8.0, "athlete", 4.0)

    unrated = _act(SportType.RUN, rpe=5, data_tier="full", intensity_ratio=_IF_RPE[5])
    assert reported_rpe(unrated, cleared) == (None, None)
    assert internal_load(unrated, cleared) is None
    assert session_efficiency(unrated, cleared).rpe_reported is None
    # A self-report's own log stands beside a cleared record: its column IS the log.
    logged = _act(SportType.RUN, rpe=5, data_tier="manual")
    assert reported_rpe(logged, cleared) == (5.0, "athlete_log")


def test_the_resolution_names_every_source_and_the_watch_beside_a_correction():
    """OD-1: the record, then a self-report's own log, then the watch ÷ 10 — and the
    watch's figure beside the number whenever the athlete's differs from it."""
    device = _act(SportType.RUN, workout_rpe=30, feel=50, data_tier="full")
    assert resolve_effort(device) == ResolvedEffort(rpe=3.0, rpe_source="watch", feel=3, feel_source="watch")
    corrected = resolve_effort(device, SessionReport(session_rpe=6, feel=4))
    assert corrected == ResolvedEffort(rpe=6.0, rpe_source="athlete", watch_rpe=3.0, feel=4, feel_source="athlete")
    agreed = resolve_effort(device, SessionReport(session_rpe=3))
    assert agreed.watch_rpe is None and agreed.feel_source == "watch"
    logged = _act(SportType.RUN, rpe=6, feel=75, data_tier="manual")
    assert resolve_effort(logged) == ResolvedEffort(
        rpe=6.0, rpe_source="athlete_log", feel=4, feel_source="athlete_log"
    )
    # A feel off the 25-point grid is not guessed onto 1-5.
    assert resolve_effort(_act(SportType.RUN, feel=60, data_tier="full")).feel is None
    assert resolve_effort(_act(SportType.RUN)) == ResolvedEffort()


# --- BH-43: no expected RPE on an HR intensity ratio --------------------------


@pytest.mark.parametrize(("intent", "expected"), [
    pytest.param(None, False, id="no-intent"),
    pytest.param({"primary": "endurance", "structure": "continuous"}, False, id="no-basis"),
    pytest.param({"work_intensity_basis": "avg_hr/lthr_bike"}, False, id="heart-rate"),
    pytest.param({"work_intensity_basis": "avg_power/ftp"}, True, id="power"),
    pytest.param({"work_intensity_basis": "avg_speed/threshold_speed"}, False, id="speed"),
])
def test_an_expected_rpe_needs_a_ratio_known_to_be_output_over_threshold(intent, expected):
    """T4 (A-5, E-S142): below threshold an HR fraction of LTHR sits 8-14 points above the output
    fraction of the same effort, so Friel's IF-keyed table reads an expected RPE only off a power or
    speed ratio. A ratio of unknown basis (a summary row, an intent with no work portion) is often
    HR-based: it read RPE 6.2 expected at a ratio of 0.85, and a delta that fed the flags."""
    row = _act(SportType.BIKE, rpe=4, data_tier="manual", intensity_ratio=0.85, session_intent=intent)
    block = session_efficiency(row)
    assert (block.rpe_expected is not None) is expected
    assert (block.rpe_delta is not None) is expected


def test_a_run_gets_no_expected_rpe_on_an_hr_ratio_nor_on_its_pace_twin():
    """`expected_session_rpe` reads Friel's table by an OUTPUT IF. With only an LTHR on
    file the stored ratio is avg HR / LTHR, which sits above the matching output fraction
    at easy intensity (the resting offset), so read as an IF it leaned every delta to the
    headroom side — by 0.9 RPE on an easy hour, beyond the flags' ±0.75 band. A run's speed
    ratio has no sourced reading as a session RPE either (E-S168), so its pace twin gets none."""
    report = SessionReport(session_rpe=3)

    def run(basis: str, ratio: float) -> ActivityResult:
        return _act(SportType.RUN, raw_activity_id=uuid.uuid4(), intensity_ratio=ratio, distance_km=12.0,
                    avg_hr=145, session_intent={"primary": "endurance", "structure": "continuous",
                                                "work_intensity_basis": basis})

    hr_basis, pace_basis = run("avg_hr/lthr_run", 0.853), run("avg_speed/threshold_speed", 0.80)
    on_hr = session_efficiency(hr_basis, report)
    assert on_hr.rpe_reported == 3.0 and on_hr.rpe_source == "athlete"
    assert on_hr.rpe_expected is None and on_hr.rpe_delta is None
    on_pace = session_efficiency(pace_basis, report)
    assert on_pace.rpe_reported == 3.0 and on_pace.rpe_expected is None and on_pace.rpe_delta is None
    # So the week's RPE-vs-output trend reads no run at all.
    window = [run("avg_hr/lthr_run", 0.853) for _ in range(3)] + [run("avg_speed/threshold_speed", 0.80)
                                                                 for _ in range(3)]
    summary = weekly_efficiency_from_rows([], [], window, reports={a.raw_activity_id: report for a in window})
    assert summary is None or "run" not in summary.rpe_vs_output


# --- E-S168: a run has no expected RPE -------------------------------------------


def test_a_continuous_run_on_its_pace_gets_no_expected_rpe_and_a_ride_on_np_keeps_its_own():
    """A run's speed over threshold speed is an IF in rTSS's sense, but no sourced mapping reads it
    as a session RPE on the athlete's scale (E-S168): read directly, Friel's table expected an easy
    run about two points above the rating. The steadiest run read on its own speed gets neither an expected RPE nor a
    delta; a ride on NP reads the table as before."""
    steady_run = _act(SportType.RUN, rpe=2, data_tier="manual", intensity_ratio=0.81,
                      session_intent={**_STEADY_RUN, "intensity_ratio_basis": "avg_speed/threshold_speed"})
    block = session_efficiency(steady_run)
    assert block.rpe_reported == 2.0 and block.rpe_source == "athlete_log"
    assert block.rpe_expected is None and block.rpe_delta is None and block.confidence == "insufficient_data"
    ride = session_efficiency(_act(SportType.BIKE, rpe=6, data_tier="manual", intensity_ratio=_IF_RPE[5],
                                   session_intent={**_STEADY_BIKE, "intensity_ratio_basis": "np/ftp"}))
    assert (ride.rpe_expected, ride.rpe_delta, ride.confidence) == (5.0, 1.0, "high")


def test_the_weeks_rpe_vs_output_reads_no_run():
    """week_review's RPE trend medians the deltas: three rated steady runs used to give the run a
    direction, and now give it none, while three rides on NP still do."""
    runs = [_act(SportType.RUN, rpe=2, data_tier="manual", intensity_ratio=0.81, session_intent=_STEADY_RUN)
            for _ in range(3)]
    rides = [_act(SportType.BIKE, rpe=4, data_tier="manual", intensity_ratio=_IF_RPE[6], session_intent=_ON_POWER)
             for _ in range(3)]
    summary = weekly_efficiency_from_rows([], [], runs + rides)
    assert "run" not in summary.rpe_vs_output
    assert summary.rpe_vs_output["bike"].n == 3 and summary.rpe_vs_output["bike"].direction == "below_expected"


# --- BH-75: the run EF's clock and basis ---------------------------------------


def test_a_runs_ef_reads_the_moving_seconds_not_the_whole_minute_timer():
    """A 30:29 run is stored as 30 timer minutes (``round(1829 / 60)``): 1.6 % of the
    speed, against the EF trend's stable band (±2 % when this was found). Garmin's moving time is seconds."""
    run = _act(SportType.RUN, duration_minutes=30, moving_duration_s=1829.0, distance_km=6.0, avg_hr=150)
    assert efficiency_factor(run) == pytest.approx(6000.0 / 1829.0 / 150)
    block = session_efficiency(run)
    assert block.efficiency_factor == round(6000.0 / 1829.0 / 150, 4) and block.ef_basis == "raw_speed"
    timer_only = _act(SportType.RUN, duration_minutes=30, distance_km=6.0, avg_hr=150)
    assert efficiency_factor(timer_only) == pytest.approx(6000.0 / 1800.0 / 150)


def test_a_sessions_ef_is_on_the_basis_the_week_trend_uses_and_says_so():
    """The week trend reads Garmin's grade-adjusted speed when stored; the session's own
    EF used to be raw speed regardless, so the two differed with nothing saying why."""
    hilly = _act(SportType.RUN, duration_minutes=60, moving_duration_s=3600.0, distance_km=11.0, avg_hr=150,
                 avg_grade_adjusted_speed_ms=3.4)
    block = session_efficiency(hilly)
    assert block.ef_basis == "grade_adjusted_speed" and block.efficiency_factor == round(3.4 / 150, 4)
    assert trend_efficiency_factor(hilly) == (3.4 / 150, True)
    ride = session_efficiency(_act(SportType.BIKE, weighted_power=210, avg_hr=140))
    assert (ride.efficiency_factor, ride.ef_basis) == (1.5, "weighted_power")
    assert session_efficiency(_act(SportType.SWIM, distance_km=2.0, avg_hr=120)).ef_basis is None


# --- internal load ----------------------------------------------------------


def test_internal_load_is_rpe_times_minutes_and_says_what_it_is_not():
    load = internal_load(_act(SportType.RUN, duration_minutes=75), SessionReport(session_rpe=6))
    assert load.session_rpe_load == 450.0
    assert load.rpe_source == "athlete"
    assert "source athlete" in load.statement
    # gap 4's lesson: the string is asserted, not just the type. A bare number
    # beside load_score reads as comparable with it.
    assert "not comparable with load_score" in load.statement
    assert "arbitrary units" in load.statement


def test_internal_load_is_none_without_an_effort_rating():
    assert internal_load(_act(SportType.RUN, duration_minutes=75)) is None


def test_internal_load_refuses_an_inconsistent_triple():
    """The model cannot hold a load that is not its own two inputs multiplied."""
    with pytest.raises(ValidationError):
        InternalLoad(session_rpe=6, rpe_source="rpe", duration_minutes=75, session_rpe_load=999.0)


def test_a_long_easy_and_a_short_hard_session_can_share_a_load():
    """A known property of the measure, not a defect — and the reason the number
    is never reported without both of its inputs."""
    long_easy = internal_load(_act(SportType.RUN, duration_minutes=180), SessionReport(session_rpe=3))
    short_hard = internal_load(_act(SportType.RUN, duration_minutes=60), SessionReport(session_rpe=9))
    assert long_easy.session_rpe_load == short_hard.session_rpe_load == 540.0
    assert long_easy.duration_minutes != short_hard.duration_minutes


def test_session_efficiency_without_rpe_or_intensity_is_insufficient():
    none_at_all = session_efficiency(_act(SportType.BIKE))
    assert none_at_all.confidence == "insufficient_data"
    assert none_at_all.agent_view() == {}  # nothing derivable -> empty MCP block

    rpe_only = session_efficiency(_act(SportType.BIKE, rpe=6, data_tier="manual"))
    assert rpe_only.rpe_delta is None and rpe_only.confidence == "insufficient_data"
    assert rpe_only.agent_view()["confidence"] == "insufficient_data"  # reported, not comparable


# --- weekly summary ---------------------------------------------------------


def test_weekly_summary_directions_and_trend():
    week = [_steady_bike(weighted_power=220) for _ in range(3)]
    baseline = [_steady_bike(weighted_power=200) for _ in range(4)]
    # 4 bike sessions reporting well under expected effort -> headroom side.
    rpe_window = [
        _act(SportType.BIKE, rpe=4, data_tier="manual", intensity_ratio=_IF_RPE[6], session_intent=_ON_POWER)
        for _ in range(4)
    ]
    summary = weekly_efficiency_from_rows(week, baseline, rpe_window)
    bike = summary.by_sport["bike"]
    assert bike.trend == "higher" and bike.n_week == 3 and bike.n_baseline == 4
    assert bike.week_not_steady_n == 0 and bike.baseline_not_steady_n == 0
    trend = summary.rpe_vs_output["bike"]
    assert trend.direction == "below_expected" and trend.n == 4 and trend.median_delta == -2.0


# --- audit 2.9: the EF trend is intensity-matched ---------------------------


def test_a_week_of_intervals_no_longer_reads_higher_against_an_easy_base():
    """EF rises with intensity: interval sessions read artificially high (HR
    lags the work). Before the steady-only cohort this week read higher
    on the strength of its session mix alone."""
    week = [
        _act(SportType.BIKE, session_intent=_INTERVALS_BIKE, intensity_ratio=0.95, weighted_power=260, avg_hr=150)
        for _ in range(3)
    ]
    baseline = [_steady_bike(weighted_power=200) for _ in range(4)]
    bike = weekly_efficiency_from_rows(week, baseline, []).by_sport["bike"]
    assert bike.trend == "insufficient_steady_sessions"
    assert bike.n_week == 0 and bike.week_not_steady_n == 3
    assert bike.week_ef_median is None
    assert bike.n_baseline == 4 and bike.baseline_ef_median == round(200 / 140, 3)


def test_steady_aerobic_session_gates():
    assert steady_aerobic_session(_steady_bike())
    assert steady_aerobic_session(_steady_run())
    # Too short for the mean to be representative.
    assert not steady_aerobic_session(_steady_bike(duration_minutes=_EF_MIN_STEADY_MINUTES - 1))
    assert steady_aerobic_session(_steady_bike(duration_minutes=_EF_MIN_STEADY_MINUTES))
    # The detector read structure.
    assert not steady_aerobic_session(_steady_bike(session_intent=_INTERVALS_BIKE))
    # "continuous" with no anchor source is the placeholder the summary-only
    # and no-anchor paths emit, not a verdict.
    assert not steady_aerobic_session(_steady_bike(session_intent={"structure": "continuous"}))
    assert not steady_aerobic_session(_steady_bike(session_intent=None))
    # Outside the aerobic band for the basis: a tempo ride, a recovery spin.
    assert not steady_aerobic_session(_steady_bike(intensity_ratio=0.80))
    assert not steady_aerobic_session(_steady_bike(intensity_ratio=0.50))
    assert not steady_aerobic_session(_steady_bike(intensity_ratio=None))
    # HR basis: the band is read off LTHR, not FTP.
    hr_bike = {
        "structure": "continuous", "upper_boundary_source": "lthr_bike", "work_intensity_basis": "avg_hr/lthr_bike",
    }
    assert steady_aerobic_session(_steady_bike(session_intent=hr_bike, intensity_ratio=0.85))
    assert not steady_aerobic_session(_steady_bike(session_intent=hr_bike, intensity_ratio=0.92))
    assert not steady_aerobic_session(_steady_bike(session_intent=hr_bike, intensity_ratio=0.70))


def test_the_basis_is_the_metric_the_detector_observed_not_the_anchor_on_file():
    """An FTP athlete on a bike without a meter: the detector resolved `ftp`
    but never saw power, so `work_intensity_basis` is absent and the stored
    ratio is avg HR / LTHR. Judged in the power window, 0.85 would read as a
    tempo ride and be excluded for the wrong reason — or, at 0.70, be admitted
    as Z2 power when it is a recovery-zone heart rate."""
    no_meter = {"structure": "continuous", "upper_boundary_source": "ftp"}
    assert not steady_aerobic_session(_steady_bike(session_intent=no_meter, intensity_ratio=0.85))
    assert not steady_aerobic_session(_steady_bike(session_intent=no_meter, intensity_ratio=0.70))
    # The same session with the HR metric named is judged in the HR window.
    hr_seen = {**no_meter, "work_intensity_basis": "avg_hr/lthr_bike"}
    assert steady_aerobic_session(_steady_bike(session_intent=hr_seen, intensity_ratio=0.85))
    assert not steady_aerobic_session(_steady_bike(session_intent=hr_seen, intensity_ratio=0.70))
    # A malformed or unknown basis never qualifies.
    assert not steady_aerobic_session(_steady_bike(session_intent={**no_meter, "work_intensity_basis": "ftp"}))
    assert not steady_aerobic_session(_steady_bike(session_intent={**no_meter, "work_intensity_basis": 3}))


def test_the_aerobic_window_follows_the_zone_tables():
    """The bands are the dashboard's own zone tables, so they cannot drift apart."""
    z2_power = next(z for z in BIKE_POWER_DEFAULTS if z["name"] == "Z2")
    z2_pace = next(z for z in RUN_PACE_DEFAULTS if z["name"] == "Z2")
    z3_hr = next(z for z in RUN_HR_DEFAULTS if z["name"] == "Z3")
    assert _AEROBIC_IR_WINDOW["np/ftp"] == (z2_power["lower"], z2_power["upper"])
    assert _AEROBIC_IR_WINDOW["avg_speed/threshold_speed"] == (z2_pace["lower"], z2_pace["upper"])
    assert _AEROBIC_IR_WINDOW["avg_hr/lthr_run"][1] == _AEROBIC_IR_WINDOW["avg_hr/lthr_bike"][1] == z3_hr["lower"]
    # A summary ride's average power over FTP has no window.
    assert "avg_power/ftp" not in _AEROBIC_IR_WINDOW


def test_fewer_than_three_steady_sessions_on_a_side_is_insufficient_not_a_trend():
    week = [_steady_bike(weighted_power=220) for _ in range(2)]
    baseline = [_steady_bike(weighted_power=200) for _ in range(4)]
    bike = weekly_efficiency_from_rows(week, baseline, []).by_sport["bike"]
    assert bike.trend == "insufficient_steady_sessions" and bike.n_week == 2
    # The medians are still descriptive and still reported.
    assert bike.week_ef_median == round(220 / 140, 3)


def test_the_run_trend_uses_grade_adjusted_speed_when_the_row_stores_one():
    # 12 km in 60 min is 3.333 m/s raw; Garmin's GAP says 3.5 m/s.
    gap_run = _steady_run(avg_grade_adjusted_speed_ms=3.5)
    assert trend_efficiency_factor(gap_run) == (3.5 / 150, True)
    assert trend_efficiency_factor(_steady_run()) == (efficiency_factor(_steady_run()), False)
    # The per-session figure is unchanged — raw speed, with the grade caveat.
    assert efficiency_factor(gap_run) == efficiency_factor(_steady_run())

    week = [_steady_run(avg_grade_adjusted_speed_ms=3.5) for _ in range(3)]
    baseline = [_steady_run() for _ in range(3)]
    run = weekly_efficiency_from_rows(week, baseline, []).by_sport["run"]
    assert run.week_gap_speed_n == 3 and run.baseline_gap_speed_n == 0
    assert run.week_ef_median == round(3.5 / 150, 4)


def test_the_definitions_state_the_steady_only_rule():
    summary = weekly_efficiency_from_rows([_steady_bike() for _ in range(3)], [], [])
    definition = summary.agent_view()["definitions"]["efficiency_factor"]
    assert "STEADY AEROBIC sessions only" in definition
    assert "insufficient_steady_sessions" in definition
    assert f">= {_EF_MIN_STEADY_MINUTES} min" in definition
    # ...and what the standard asks for that is NOT done (§6 item 3).
    assert "NOT implemented" in definition
    assert "whole-session" in definition and "warm-up and cool-down are not excluded" in definition
    assert "not matched on duration, pace or temperature" in definition


def test_the_trend_reads_higher_lower_or_stable_and_says_both_ways_what_each_can_be():
    """The trend names a direction and not its meaning (D235, E-S219): a higher EF can be fitness or overload, a
    lower one heat, illness, a break or a block not absorbed, both said in the definition, with each sport's band."""
    baseline = [_steady_bike(weighted_power=200) for _ in range(4)]
    words = {power: weekly_efficiency_from_rows([_steady_bike(weighted_power=power) for _ in range(3)], baseline,
                                                []).by_sport["bike"].trend
             for power in (217, 200, 183, 215, 185)}
    assert words == {217: "higher", 200: "stable", 183: "lower", 215: "stable", 185: "stable"}
    definition = weekly_efficiency_from_rows(baseline, baseline, []).agent_view()["definitions"]["efficiency_factor"]
    assert ("trend: higher, lower or stable (within 5% of the baseline median for a run, 8% for a ride)"
            in definition)
    assert ("Higher can be fitness, or overload in trained athletes; lower can be heat, illness, a break, or a "
            "block not absorbed") in definition
    assert "improving" not in definition and "declining" not in definition


def test_the_stable_band_is_each_sports_measured_noise():
    """A heuristic on one athlete's sessions (E-S88): the 95th percentile of |ratio - 1| between medians of 3 and of
    10 steady sessions drawn from the same pool, 4.9 % for runs and 8.3 % for rides, rounded. A 3-run week 4.6 %
    faster reads stable, 5.4 % faster higher; a ride 7.5 % up stable, 8.5 % up higher; each the same way down."""
    assert (_EF_STABLE_BAND_RUN, _EF_STABLE_BAND_BIKE) == (0.05, 0.08)
    assert _EF_STABLE_BAND == {"run": 0.05, "bike": 0.08}
    runs = [_steady_run() for _ in range(4)]
    run_words = {km: weekly_efficiency_from_rows([_steady_run(distance_km=km) for _ in range(3)], runs,
                                                 []).by_sport["run"].trend
                 for km in (12.65, 12.55, 11.35, 11.45)}
    assert run_words == {12.65: "higher", 12.55: "stable", 11.35: "lower", 11.45: "stable"}
    rides = [_steady_bike(weighted_power=200) for _ in range(4)]
    ride_words = {power: weekly_efficiency_from_rows([_steady_bike(weighted_power=power) for _ in range(3)], rides,
                                                     []).by_sport["bike"].trend
                  for power in (217, 215, 183, 185)}
    assert ride_words == {217: "higher", 215: "stable", 183: "lower", 185: "stable"}


def test_each_side_carries_the_medians_of_what_else_moves_ef():
    """Each side's RPE and feel (``resolve_effort``: the record over the watch), its output ratio over the sessions
    on the sport's output basis alone (an HR-ratio session is in the EF median, not this one), and its minutes."""
    hr_run = {"structure": "continuous", "upper_boundary_source": "lthr_run", "work_intensity_basis": "avg_hr/lthr_run",
              "intensity_ratio_basis": "avg_hr/lthr_run"}
    week = [_steady_run(intensity_ratio=0.80, duration_minutes=40, workout_rpe=30, feel=50,
                        raw_activity_id=uuid.uuid4()),
            _steady_run(intensity_ratio=0.84, duration_minutes=50, workout_rpe=40, feel=75,
                        raw_activity_id=uuid.uuid4()),
            _steady_run(intensity_ratio=0.86, duration_minutes=45, workout_rpe=20, raw_activity_id=uuid.uuid4()),
            _steady_run(session_intent=hr_run, intensity_ratio=0.80, duration_minutes=90, raw_activity_id=uuid.uuid4())]
    record = SessionReport(session_rpe=6, feel=2)
    baseline = [_steady_run(intensity_ratio=0.82, duration_minutes=60) for _ in range(3)]
    run = weekly_efficiency_from_rows(week, baseline, [], reports={week[2].raw_activity_id: record}).by_sport["run"]
    assert run.n_week == 4 and run.n_baseline == 3
    # RPE 3, 4, 6 (the record over the watch's 2); feel 3, 4, 2: medians 4 and 3.
    assert (run.week_rpe_median, run.week_feel_median) == (4.0, 3.0)
    # The speed ratios of the three on speed: 0.80, 0.84, 0.86; the HR-ratio run is not one.
    assert run.week_ratio_median == 0.84
    assert run.week_minutes_median == 47.5
    assert (run.baseline_rpe_median, run.baseline_feel_median) == (None, None)
    assert (run.baseline_ratio_median, run.baseline_minutes_median) == (0.82, 60.0)
    shown = weekly_efficiency_from_rows(week, baseline, []).agent_view()["by_sport"]["run"]
    assert shown["week_ratio_median"] == 0.84 and "baseline_rpe_median" not in shown


# --- audit 2.10: the decoupling basis travels with the number ---------------


def test_the_session_view_names_the_decoupling_basis_and_the_trend_eligibility():
    run = session_efficiency(
        _steady_run(hr_pace_decoupling=4.0, session_intent={**_STEADY_RUN, "decoupling_basis": "speed_hr"})
    ).agent_view()
    assert run["hr_pace_decoupling"] == 4.0 and run["decoupling_basis"] == "speed_hr"
    assert run["ef_trend_eligible"] is True
    assert "ef_trend_rule" not in run  # the rule lives in the tool docstring, not in every payload

    written_by_this_writer = {**_INTERVALS_BIKE, "decoupling_basis": "power_hr"}
    bike = session_efficiency(_steady_bike(hr_pace_decoupling=3.0, session_intent=written_by_this_writer)).agent_view()
    assert bike["decoupling_basis"] == "power_hr"
    assert bike["ef_trend_eligible"] is False  # an interval session: EF served, trend excluded

    # No decoupling -> no basis; no EF -> no eligibility.
    bare = session_efficiency(_act(SportType.BIKE, rpe=6, data_tier="manual")).agent_view()
    assert "decoupling_basis" not in bare and "ef_trend_eligible" not in bare


def test_a_ride_figure_without_a_basis_is_never_served_as_power_hr():
    """The ~689 rides transformed before the basis existed hold a whole-session
    HR:speed figure (-100 … +290 %). Sport alone would label every one of them
    a confident Pw:Hr drift; only the writer's own key may."""
    legacy_ride = _act(SportType.BIKE, hr_pace_decoupling=41.0, session_intent={"structure": "continuous"})
    assert decoupling_basis(legacy_ride) is None
    view = session_efficiency(legacy_ride).agent_view()
    assert view["hr_pace_decoupling"] == 41.0 and "decoupling_basis" not in view
    # Every run figure is served on the speed-per-beat formula, an older one converted.
    assert decoupling_basis(_act(SportType.RUN, hr_pace_decoupling=4.0)) == "speed_hr"
    # Never for a sport the transformer stores nothing for, even on a legacy row.
    assert decoupling_basis(_act(SportType.SWIM, hr_pace_decoupling=35.0)) is None
    assert decoupling_basis(_act(SportType.BIKE, hr_pace_decoupling=None)) is None


def test_a_legacy_run_and_a_new_run_read_the_same_decoupling():
    """Item 29b (E-S160): halves with EF2/EF1 = 0.95. The old writer stored the cost ratio
    EF1/EF2 - 1 = 5.26 (no basis, or "hr_speed"), the new one Friel's 5.00 ("speed_hr");
    `decoupling_pct` reads both as 5.0, so the flag window never mixes the two formulas."""
    new = _act(SportType.RUN, hr_pace_decoupling=5.0, session_intent={"decoupling_basis": "speed_hr"})
    for legacy_intent in (None, {"structure": "continuous"}, {"decoupling_basis": "hr_speed"}):
        legacy = _act(SportType.RUN, hr_pace_decoupling=5.26, session_intent=legacy_intent)
        assert decoupling_pct(legacy) == decoupling_pct(new) == 5.0
        assert session_efficiency(legacy).hr_pace_decoupling == 5.0
    # EF2/EF1 = 0.90: 11.11 then, 10.0 now; a higher second half stays negative.
    assert decoupling_pct(_act(SportType.RUN, hr_pace_decoupling=11.11)) == 10.0
    assert decoupling_pct(_act(SportType.RUN, hr_pace_decoupling=-4.76)) == -5.0
    # A ride's figure is read as stored, whatever its basis.
    ride = _act(SportType.BIKE, hr_pace_decoupling=5.26, session_intent={"decoupling_basis": "power_hr"})
    assert decoupling_pct(ride) == 5.26
    assert decoupling_pct(_act(SportType.RUN, hr_pace_decoupling=None)) is None


def test_a_run_under_a_basis_no_writer_states_has_no_figure():
    """Only a run's two known formulas are read: Friel's (``speed_hr``) as stored, and the
    older cost ratio (``hr_speed``, or no basis) converted. A run under any other basis,
    such as a ride's ``power_hr``, is neither, so it serves no figure and no basis."""
    odd = _act(SportType.RUN, hr_pace_decoupling=5.26, session_intent={"decoupling_basis": "power_hr"})
    assert decoupling_pct(odd) is None and decoupling_basis(odd) is None
    assert session_efficiency(odd).hr_pace_decoupling is None


def test_weekly_summary_needs_three_rpe_sessions_for_a_direction():
    rpe_window = [_act(SportType.BIKE, rpe=9, data_tier="manual", intensity_ratio=0.70, session_intent=_ON_POWER)
                  for _ in range(2)]
    summary = weekly_efficiency_from_rows([], [], rpe_window)
    assert summary.rpe_vs_output["bike"].direction == "insufficient_data"
    assert summary.rpe_vs_output["bike"].n == 2


def test_weekly_summary_none_when_nothing_derivable():
    assert weekly_efficiency_from_rows([], [], []) is None
    swim_only = [_act(SportType.SWIM, distance_km=2.0, avg_hr=120)]
    assert weekly_efficiency_from_rows(swim_only, [], []) is None
