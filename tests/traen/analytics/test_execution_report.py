"""The execution report: one planned week against what was done (``build_week_execution_report``).

The report the dashboard's Week page and ``week_review(detail=true)`` read. Pattern: a week plan
and a synced activity carrying the planned_session_id (the session's id) and the interval_analysis
the sync transform would write, then the report.

Covers:
- the week: per-session status/provenance, LIVE-recomputed adherence (from interval_analysis
  vs the current plan), per-set breakdown, multi-metric deltas, roll-up (``week_report``: the report
  without the per-bout tables);
- one session's entry in full, its bout table included (``_session``);
- dashboard-materialised manual rows → completed + manual_logged + no_device_data flag;
- a missing plan → an empty report with a note.

The ``traen plan compare`` command these cases used to drive went in WP29 step 6c; the report
is the same object it printed.
"""

from __future__ import annotations

from datetime import UTC, datetime

from tests.traen.analytics.execution_week import (
    ISO_WEEK,
    PLAN_WEEK_YAML,
    link_for,
    seed_activity,
    week_report,
    write_plan_week,
)
from tests.traen.engines import create_db_engine
from tests.traen.prediction_fixtures import issue_predictions
from traen.analytics.execution import build_week_execution_report
from traen.db.session import open_session, session_scope
from traen.enums import SportType


def _session(session_ref: str) -> dict:
    """One session's entry in its week's report, in full, found by its id."""
    from traen.plan.loader import load_all_weeks

    with open_session() as s:
        iso_week = next(week.iso_week for week in load_all_weeks(s) if any(x.id == session_ref for x in week.sessions))
        report = build_week_execution_report(s, iso_week)
    return next(r for r in report.model_dump(mode="json")["sessions"] if r["session_id"] == session_ref)


# Detected intervals as sync would store them: 3 work bouts — 240s (on
# target), 250s (+4.2%, inside ±10%), 170s (−29%, under). No thresholds in
# the empty test DB, so outcomes are duration-driven.
_INTERVAL_ANALYSIS = {
    "sets": [
        {
            "set_order": 1,
            "bouts": [
                {"duration_sec": 240, "distance_m": 1100.0, "avg_speed": 4.6, "avg_hr": 168},
                {"duration_sec": 250, "distance_m": 1120.0, "avg_speed": 4.5, "avg_hr": 171},
                {"duration_sec": 170, "distance_m": 760.0, "avg_speed": 4.5, "avg_hr": 169},
            ],
            "recoveries": [{"duration_sec": 120}, {"duration_sec": 120}],
        }
    ]
}


def _setup_week(
    tmp_path,
    monkeypatch,
    *,
    run_duration: int = 58,
    run_analysis: dict | None = _INTERVAL_ANALYSIS,
    seed_swim: bool = True,
) -> None:
    """Common fixture: plan week + matched run (+ unplanned swim)."""
    monkeypatch.chdir(tmp_path)
    write_plan_week(tmp_path, ISO_WEEK, PLAN_WEEK_YAML)
    # Written the day before the week, with no anchors on file: the planned side is the
    # prediction recorded then (session stimulus W2c).
    issue_predictions(ISO_WEEK, {}, at=datetime(2026, 6, 7, 12, 0, tzinfo=UTC))
    run_id = link_for(ISO_WEEK, PLAN_WEEK_YAML, sport="run")

    # Monday run matched the plan run, carrying detected intervals.
    seed_activity(
        started_at=datetime(2026, 6, 8, 7, 0, tzinfo=UTC),
        sport=SportType.RUN,
        planned_session_id=run_id,
        duration_minutes=run_duration,
        interval_analysis=run_analysis,
    )
    if seed_swim:
        # Friday swim — unplanned.
        seed_activity(
            started_at=datetime(2026, 6, 12, 7, 0, tzinfo=UTC),
            sport=SportType.SWIM,
            planned_session_id=None,
            duration_minutes=40,
            interval_summary="easy swim",
        )


# ---------------------------------------------------------------------------
# --week mode
# ---------------------------------------------------------------------------


def test_week_json_execution_report(tmp_path, monkeypatch):
    _setup_week(tmp_path, monkeypatch)

    report = week_report(ISO_WEEK)
    data = report

    assert data["iso_week"] == ISO_WEEK
    sessions = {s["sport"]: s for s in data["sessions"]}

    run = sessions["run"]
    assert run["session_id"] == "s_cmp0000001"
    assert run["status"] == "completed"
    assert run["provenance"] == "garmin_matched"
    assert run["matched_activity_id"] is not None
    assert run["key"] is True  # threshold + difficulty 7

    # Adherence recomputed LIVE from interval_analysis: 2 on-target + 1 under
    # of 3 planned reps → (1 + 1 + 0.5)/3 → 83.3, "mostly".
    assert run["adherence_applicable"] is True
    assert run["adherence_score"] == 83.3
    assert run["adherence_verdict"] == "mostly"
    assert len(run["sets"]) == 1
    s = run["sets"][0]
    assert s["planned_count"] == 3 and s["actual_count"] == 3
    assert s["on_target_count"] == 2 and s["under_count"] == 1
    assert s["bout_outcomes"] == ["on_target", "on_target", "under"]
    assert "bouts" not in run  # week JSON stays lean — bouts are --session territory

    deltas = {d["metric"]: d for d in run["deltas"]}
    assert deltas["duration_min"]["planned"] == 55.0
    assert deltas["duration_min"]["actual"] == 58.0
    assert deltas["duration_min"]["delta_pct"] == 5.5
    assert deltas["distance_km"]["actual"] == 9.0
    assert deltas["load"]["planned"] is not None  # IF² estimate
    assert deltas["load"]["actual"] == 80.0

    bike = sessions["bike"]
    assert bike["status"] == "missed"
    assert bike["provenance"] == "none"
    assert bike["key"] is False

    assert data["counts"] == {"completed": 1, "missed": 1}
    assert data["unplanned_count"] == 1
    assert data["unplanned"][0]["sport"] == "swim"

    # Roll-up: planned 55+90 min vs executed 58+40 min (unplanned counts).
    assert data["duration"]["planned"] == 145.0
    assert data["duration"]["actual"] == 98.0
    assert data["load"]["planned"] is not None
    assert data["load"]["actual"] == 160.0  # two activities × 80
    assert data["mean_adherence_score"] == 83.3


def test_week_manual_logged_completion(tmp_path, monkeypatch):
    """A dashboard-materialised bike (a real manual activity row, no device
    data) is completed + manual_logged and carries its reported duration."""
    _setup_week(tmp_path, monkeypatch)
    bike_id = link_for(ISO_WEEK, PLAN_WEEK_YAML, sport="bike")
    seed_activity(
        started_at=datetime(2026, 6, 10, 12, 0, tzinfo=UTC),
        sport=SportType.BIKE,
        planned_session_id=bike_id,
        duration_minutes=90,
        provider="manual",
        generated_by="dashboard",
        distance_km=None,
    )

    report = week_report(ISO_WEEK)
    data = report
    bike = next(s for s in data["sessions"] if s["sport"] == "bike")
    assert bike["status"] == "completed"
    assert bike["provenance"] == "manual_logged"
    assert "no_device_data" in bike["flags"]
    assert bike["matched_activity_id"] is not None  # a real row now
    deltas = {d["metric"]: d for d in bike["deltas"]}
    assert deltas["duration_min"]["actual"] == 90.0
    assert data["counts"] == {"completed": 2}


# ---------------------------------------------------------------------------
# Status ladder + component scores (Phase 2)
# ---------------------------------------------------------------------------


def test_partial_status_short_duration(tmp_path, monkeypatch):
    """15 minutes against the 18 its reps and jogs time (0.83 < 0.85; the warm-up is left out, as
    the status ladder judges minutes) → PARTIAL. The duration score still reads the 55-minute
    estimate, so it is low."""
    _setup_week(tmp_path, monkeypatch, run_duration=15, seed_swim=False)

    report = week_report(ISO_WEEK)
    run = next(s for s in report["sessions"] if s["sport"] == "run")

    assert run["status"] == "partial"
    scores = run["scores"]
    # dev 72.7% → past the ramp's ±50% end: 0.
    assert scores["duration"] == 0.0
    assert scores["intensity"] == 83.3  # comparator credit unchanged
    assert scores["structure"] == 100.0  # all reps delivered
    assert scores["weights"] == {"duration": 0.3, "intensity": 0.5, "structure": 0.2}
    assert abs(scores["composite"] - 61.65) < 0.1


def test_a_warm_up_left_unrecorded_is_no_shortfall(tmp_path, monkeypatch):
    """30 of the 55 estimated minutes, but 30 against the 18 the reps and jogs time: the warm-up
    the athlete may not record leaves the judged minutes, so the run is done."""
    _setup_week(tmp_path, monkeypatch, run_duration=30, seed_swim=False)

    report = week_report(ISO_WEEK)
    run = next(s for s in report["sessions"] if s["sport"] == "run")
    assert run["status"] == "completed"


def test_interval_done_as_steady_at_the_planned_minutes_is_done(tmp_path, monkeypatch):
    """3 planned work bouts, zero detected, at the planned minutes: done by the status ladder's
    rule 0 (minutes within 20 %, D192), still scored on duration only and its reason kept."""
    _setup_week(tmp_path, monkeypatch, run_analysis={"sets": []}, seed_swim=False)

    report = week_report(ISO_WEEK)
    run = next(s for s in report["sessions"] if s["sport"] == "run")

    assert run["status"] == "completed"
    assert run["adherence_applicable"] is False
    assert run["adherence_reason"] == "no_work_bouts_detected"
    # No zone data resolvable in the empty test DB → duration carries all weight.
    assert run["scores"]["composite"] == 100.0
    assert run["scores"]["weights"] == {"duration": 1.0}


def test_continuous_ride_split_into_bouts_is_not_scored_as_missed_intervals(tmp_path, monkeypatch):
    """Issue #214, at the surface the coach actually reads.

    The planned Z2 ride is ONE continuous 80-minute work step. The detector
    segmented the execution into four bouts, and every one of them is a quarter
    of the prescribed size — so the old gate produced "0/1 planned reps; 1
    missed; 4 extra", `adherence_score` 0.0 and verdict `off_plan` on a ride
    that was ridden as asked. It now reports no rep verdict at all, says why,
    and is scored on duration + zone discipline instead.
    """
    _setup_week(tmp_path, monkeypatch, seed_swim=False)
    bike_id = link_for(ISO_WEEK, PLAN_WEEK_YAML, sport="bike")
    seed_activity(
        started_at=datetime(2026, 6, 10, 7, 0, tzinfo=UTC),
        sport=SportType.BIKE,
        planned_session_id=bike_id,
        duration_minutes=90,
        distance_km=45.0,
        interval_analysis={
            "sets": [
                {
                    "set_order": 1,
                    "bouts": [{"duration_sec": 1200, "avg_power": 180} for _ in range(4)],
                    "recoveries": [],
                }
            ]
        },
        # A powered ride stores its power zones beside its HR zones; the Z2 prescription
        # names FTP, so the power distribution is the one it is scored on (BH-25).
        power_zone_distribution={"Z1": 10.0, "Z2": 70.0},
        zone_distribution={"Z1": 30.0, "Z2": 50.0},
    )

    report = week_report(ISO_WEEK)
    bike = next(s for s in report["sessions"] if s["sport"] == "bike")

    assert bike["status"] == "completed"
    assert bike["adherence_applicable"] is False
    assert bike["adherence_reason"] == "continuous_prescription"
    assert bike["adherence_score"] is None
    assert bike["adherence_verdict"] is None
    assert bike["sets"] == []
    # The refusal states its basis where the coach reads it.
    joined = " ".join(bike["notes"])
    assert "Continuous prescription" in joined and "4 bout(s)" in joined
    assert "missed" not in joined and "extra rep" not in joined
    # Scored on the steady-state pair: duration + executed time-in-zone.
    assert bike["scores"]["structure"] is None
    # All 80 executed minutes at or below the top of the easy target (power Z2): its 10 in Z1 are no miss (D246).
    assert bike["scores"]["intensity"] == 100.0
    assert (bike["scores"]["above_target_min"], bike["scores"]["below_target_min"]) == (0.0, 10.0)
    assert set(bike["scores"]["weights"]) == {"duration", "intensity"}


# A declared graded LT1 bike test: eight four-minute stages at ascending % of
# FTP. Its stop criterion ("stop at the Equivocal stage") is a property of the
# protocol, read from `traen.plan.test_protocols`.
_GRADED_STAGE_PCTS = (45, 52, 59, 66, 73, 80, 87, 93)
_GRADED_WEEK_YAML = (
    """\
iso_week: "2026-W24"
sessions:
  - id: s_cmp0000009
    day: mon
    sport: bike
    title: LT1 Talk-Test Ramp
    purpose: aerobic threshold determination
    prescription:
      description: Graded ramp, four-minute stages, talk test at each stage end.
      general_info:
        title: LT1 ramp
        purpose: aerobic threshold determination
        workout_type: test
        test_protocol_id: lt1_power_talk
        estimated_duration_minutes: 52.0
        difficulty: 6
      session_structure:
        - type: segment
          name: Warm-up
          intent: warmup
          activity: ride
          prescription:
            mode: time
            time_minutes: 10.0
"""
    + "".join(
        f"""        - type: segment
          name: Stage {i + 1}
          intent: work
          activity: ride
          prescription:
            mode: time
            time_minutes: 4.0
          targets:
            intensity:
              percent: {float(pct)}
              of: ftp
"""
        for i, pct in enumerate(_GRADED_STAGE_PCTS)
    )
    + """\
        - type: segment
          name: Cool-down
          intent: cooldown
          activity: ride
          prescription:
            mode: time
            time_minutes: 10.0
"""
)


def _graded_laps(stage_watts: list[int]) -> list[dict]:
    """Warm-up lap, one lap per executed stage, cool-down lap — as a manually
    lapped ride stores them in `activity_splits`."""
    laps = [{"duration_seconds": 600, "avg_power": 120}]
    laps += [{"duration_seconds": 240, "avg_power": w} for w in stage_watts]
    laps.append({"duration_seconds": 600, "avg_power": 120})
    return laps


def _setup_graded_week(tmp_path, monkeypatch, *, stages: int, ftp: int = 300) -> str:
    monkeypatch.chdir(tmp_path)
    data_root = tmp_path / "athlete"

    write_plan_week(data_root, ISO_WEEK, _GRADED_WEEK_YAML)
    watts = [int(round(ftp * pct / 100.0)) for pct in _GRADED_STAGE_PCTS[:stages]]
    # What the sync transform stores: the intensity classifier calls only the
    # top rungs "work", so `interval_analysis` holds THREE bouts of an
    # eight-stage test. That truncation is the defect (issue #263).
    seed_activity(
        started_at=datetime(2026, 6, 8, 7, 0, tzinfo=UTC),
        sport=SportType.BIKE,
        planned_session_id=link_for(ISO_WEEK, _GRADED_WEEK_YAML, sport="bike"),
        duration_minutes=52,
        distance_km=35.0,
        interval_analysis={
            "sets": [
                {
                    "set_order": 1,
                    "bouts": [
                        {"duration_sec": 240, "avg_power": w} for w in watts if w >= ftp * 0.76
                    ],
                    "recoveries": [],
                }
            ]
        },
        splits=_graded_laps(watts),
    )
    return "s_cmp0000009"


def test_graded_test_is_scored_on_its_stages_not_the_detected_bouts(tmp_path, monkeypatch):
    """Issue #263, at the surface the coach actually reads.

    Eight prescribed stages, eight executed exactly as prescribed. The old
    comparator saw only the three bouts that cleared the generic
    work-intensity threshold and reported `off_plan`, 18.8, "Completed 3/8
    planned reps", five missed and +67.6 % target deviation.
    """
    session_id = _setup_graded_week(tmp_path, monkeypatch, stages=8)

    report = _session(session_id)
    data = report

    assert data["adherence_applicable"] is True
    assert data["adherence_reason"] is None
    assert data["adherence_verdict"] == "as_prescribed"
    assert data["adherence_score"] == 100.0
    assert [b["outcome"] for b in data["bouts"]] == ["on_target"] * 8
    assert data["sets"][0]["missed_count"] == 0
    assert data["sets"][0]["actual_count"] == 8

    joined = " ".join(data["notes"])
    assert "8 of 8 prescribed stage(s) executed" in joined
    assert "missed" not in joined and "planned rep" not in joined


def test_graded_test_stopped_at_its_criterion_reports_stages_not_reached(tmp_path, monkeypatch):
    """The athlete stopped at the Equivocal stage, exactly as `lt1_power_talk`
    prescribes. The three higher rungs are `not_reached`, not missed, and they
    leave the score alone."""
    session_id = _setup_graded_week(tmp_path, monkeypatch, stages=5)

    report = _session(session_id)
    data = report

    assert [b["outcome"] for b in data["bouts"]] == ["on_target"] * 5 + ["not_reached"] * 3
    assert data["sets"][0]["not_reached_count"] == 3
    assert data["sets"][0]["missed_count"] == 0
    assert data["adherence_verdict"] == "as_prescribed"
    assert data["status"] == "completed"
    assert any("stops at its own criterion" in n for n in data["notes"])


def test_graded_test_without_lap_evidence_refuses_instead_of_scoring(tmp_path, monkeypatch):
    """No laps on file: the comparator says it cannot determine protocol
    adherence rather than scoring the three bouts the classifier kept."""
    monkeypatch.chdir(tmp_path)
    data_root = tmp_path / "athlete"
    write_plan_week(data_root, ISO_WEEK, _GRADED_WEEK_YAML)
    seed_activity(
        started_at=datetime(2026, 6, 8, 7, 0, tzinfo=UTC),
        sport=SportType.BIKE,
        planned_session_id=link_for(ISO_WEEK, _GRADED_WEEK_YAML, sport="bike"),
        duration_minutes=52,
        distance_km=35.0,
        interval_analysis={
            "sets": [{"set_order": 1, "bouts": [{"duration_sec": 240, "avg_power": 240}] * 3}]
        },
        zone_distribution={"Z1": 20.0, "Z2": 32.0},
    )

    report = _session("s_cmp0000009")
    data = report

    assert data["adherence_applicable"] is False
    assert data["adherence_reason"] == "graded_stages_unmeasured"
    assert data["adherence_score"] is None
    assert data["sets"] == []
    joined = " ".join(data["notes"])
    assert "stage adherence cannot be determined" in joined
    assert "missed" not in joined


def _lap_queries(engine) -> tuple[dict, callable]:
    from sqlalchemy import event

    counter = {"n": 0}

    def _count(conn, cursor, statement, parameters, context, executemany):
        if "activity_splits" in statement:
            counter["n"] += 1

    event.listen(engine, "before_cursor_execute", _count)
    return counter, lambda: event.remove(engine, "before_cursor_execute", _count)


def test_lap_evidence_is_read_once_for_graded_sessions_and_never_otherwise(tmp_path, monkeypatch):
    """The plan-side predicate decides BEFORE any I/O, so an ordinary week pays
    nothing and a graded week pays one batched query — not a lazy
    `activity.splits` per session."""
    from traen.analytics.execution import build_week_execution_report
    from traen.db.session import session_scope

    _setup_graded_week(tmp_path, monkeypatch, stages=8)
    engine = create_db_engine()
    counter, stop = _lap_queries(engine)
    try:
        with session_scope(engine) as s:
            build_week_execution_report(s, ISO_WEEK, as_of=datetime(2026, 6, 15).date())
        assert counter["n"] == 1
    finally:
        stop()
        engine.dispose()

    _setup_week(tmp_path, monkeypatch)
    engine = create_db_engine()
    counter, stop = _lap_queries(engine)
    try:
        with session_scope(engine) as s:
            build_week_execution_report(s, ISO_WEEK, as_of=datetime(2026, 6, 15).date())
        assert counter["n"] == 0
    finally:
        stop()
        engine.dispose()


def test_a_lap_read_the_database_fails_leaves_the_transaction_usable(tmp_path, monkeypatch):
    """The lap read runs in a savepoint: a database error there costs the graded session its lap
    evidence (``graded_stages_unmeasured``), never the rest of the report or the reads after it on
    the same session; the page cache's watch still sees the database error, so a page built from
    it is not stored."""
    from sqlalchemy import event, text

    from traen.pages.cache import _build_watch

    _setup_graded_week(tmp_path, monkeypatch, stages=8)
    engine = create_db_engine()

    def _gone(conn, cursor, statement, parameters, context, executemany):
        if "FROM activity_splits" in statement:
            statement = statement.replace("activity_splits", "activity_splits_gone")
        return statement, parameters

    event.listen(engine, "before_cursor_execute", _gone, retval=True)
    try:
        with session_scope(engine) as s, _build_watch() as degraded:
            report = build_week_execution_report(s, ISO_WEEK, as_of=datetime(2026, 6, 15).date())
            assert s.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        event.remove(engine, "before_cursor_execute", _gone)
        engine.dispose()
    graded = next(r for r in report.sessions if r.session_id == "s_cmp0000009")
    assert graded.adherence_reason == "graded_stages_unmeasured"
    assert degraded == ["UndefinedTable"]


def test_modified_status_duration_overshoot(tmp_path, monkeypatch):
    """Intervals executed, but 75 min against 55 planned (+36% > 25%) → MODIFIED."""
    _setup_week(tmp_path, monkeypatch, run_duration=75, seed_swim=False)

    report = week_report(ISO_WEEK)
    run = next(s for s in report["sessions"] if s["sport"] == "run")

    assert run["status"] == "modified"
    assert run["adherence_applicable"] is True  # intervals were there — just long


def test_steady_state_zone_discipline(tmp_path, monkeypatch):
    """A Z2 ride with no interval data is scored on duration + zone discipline."""
    monkeypatch.chdir(tmp_path)
    data_root = tmp_path / "athlete"

    write_plan_week(data_root, ISO_WEEK, PLAN_WEEK_YAML)
    bike_id = link_for(ISO_WEEK, PLAN_WEEK_YAML, sport="bike")
    # Wednesday ride: 60 of 90 planned minutes, 40 min in the prescribed (power) Z2. Its HR
    # zones say something else, and are not what a power prescription is judged on (BH-25).
    seed_activity(
        started_at=datetime(2026, 6, 10, 7, 0, tzinfo=UTC),
        sport=SportType.BIKE,
        planned_session_id=bike_id,
        duration_minutes=60,
        power_zone_distribution={"Z2": 40.0, "Z3": 20.0},
        zone_distribution={"Z1": 15.0, "Z2": 45.0},
    )

    report = _session("s_cmp0000002")
    data = report

    assert data["status"] == "partial"  # 60 of the 80 minutes its one step times < 85%
    assert data["adherence_applicable"] is False
    assert data["adherence_reason"] == "no_interval_analysis"

    scores = data["scores"]
    assert scores["duration"] == 41.7  # dev 33.3% on the 10→50% ramp
    assert scores["intensity"] == 66.7  # 40 of 60 min in the prescribed Z2
    assert scores["structure"] is None
    assert scores["weights"] == {"duration": 0.5, "intensity": 0.5}
    assert abs(scores["composite"] - 54.2) < 0.1

    zones = {(z["sport"], z["metric"], z["zone"]): z for z in data["zones"]}
    assert set(zones) == {("bike", "power", "Z2"), ("bike", "power", "Z3")}
    assert zones["bike", "power", "Z2"]["planned_min"] == 80.0  # the prescribed steady block
    assert zones["bike", "power", "Z2"]["actual_min"] == 40.0
    assert zones["bike", "power", "Z3"]["planned_min"] is None
    assert zones["bike", "power", "Z3"]["actual_min"] == 20.0
    assert "zones_not_comparable" not in data["flags"]


def test_a_power_prescription_on_a_ride_without_power_is_not_comparable(tmp_path, monkeypatch):
    """The same Z2-of-FTP ride, recorded without a power meter: its HR minutes are a
    different zone system, so the intensity is not scored (never as 0, never off HR
    labels) and the session says why. Its HR zones are still shown, under their own key."""
    monkeypatch.chdir(tmp_path)
    data_root = tmp_path / "athlete"

    write_plan_week(data_root, ISO_WEEK, PLAN_WEEK_YAML)
    bike_id = link_for(ISO_WEEK, PLAN_WEEK_YAML, sport="bike")
    seed_activity(
        started_at=datetime(2026, 6, 10, 7, 0, tzinfo=UTC),
        sport=SportType.BIKE,
        planned_session_id=bike_id,
        duration_minutes=60,
        zone_distribution={"Z2": 40.0, "Z3": 20.0},
    )

    report = _session("s_cmp0000002")
    data = report

    assert data["scores"]["intensity"] is None
    assert data["scores"]["weights"] == {"duration": 1.0}
    assert "zones_not_comparable" in data["flags"]
    zones = {(z["sport"], z["metric"], z["zone"]): z for z in data["zones"]}
    assert zones["bike", "power", "Z2"]["planned_min"] == 80.0
    assert zones["bike", "power", "Z2"]["actual_min"] is None
    assert zones["bike", "heart_rate", "Z2"]["actual_min"] == 40.0
    assert zones["bike", "heart_rate", "Z2"]["planned_min"] is None


def test_week_rollup_mean_scores_and_zones(tmp_path, monkeypatch):
    _setup_week(tmp_path, monkeypatch)

    report = week_report(ISO_WEEK)
    data = report

    # Only the run carries scores (bike missed, swim unplanned).
    ms = data["mean_scores"]
    assert ms["duration"] == 100.0
    assert ms["intensity"] == 83.3
    assert ms["structure"] == 100.0
    assert abs(ms["composite"] - 91.65) < 0.06

    # The missed bike's planned Z2 block still shows in week intensity compliance, as
    # power Z2: a roll-up row names its zone system (BH-25).
    zones = {(z["sport"], z["metric"], z["zone"]): z for z in data["zones"]}
    assert zones["bike", "power", "Z2"]["planned_min"] == 80.0
    assert zones["bike", "power", "Z2"]["actual_min"] is None


def test_manual_logged_scored_on_duration_only(tmp_path, monkeypatch):
    """A manual row carries duration but no zones/intervals — scoring degrades
    to the duration component, structure stays unscored."""
    _setup_week(tmp_path, monkeypatch)
    bike_id = link_for(ISO_WEEK, PLAN_WEEK_YAML, sport="bike")
    seed_activity(
        started_at=datetime(2026, 6, 10, 12, 0, tzinfo=UTC),
        sport=SportType.BIKE,
        planned_session_id=bike_id,
        duration_minutes=90,
        provider="manual",
        generated_by="dashboard",
        distance_km=None,
    )

    report = week_report(ISO_WEEK)
    bike = next(s for s in report["sessions"] if s["sport"] == "bike")
    assert bike["provenance"] == "manual_logged"
    scores = bike["scores"]
    assert scores["duration"] == 100.0  # 90 of 90 planned minutes
    assert scores["structure"] is None  # nothing to compare without device data


# ---------------------------------------------------------------------------
# --session mode
# ---------------------------------------------------------------------------


def test_session_json_full_report(tmp_path, monkeypatch):
    _setup_week(tmp_path, monkeypatch)

    report = _session("s_cmp0000001")
    data = report

    assert data["session_id"] == "s_cmp0000001"
    assert data["status"] == "completed"
    assert data["adherence_score"] == 83.3
    assert len(data["bouts"]) == 3  # full bout table in --session output
    first = data["bouts"][0]
    assert first["outcome"] == "on_target"
    assert first["planned_duration_s"] == 240.0
    assert first["actual_duration_s"] == 240
    assert first["planned_intensity"] == "100% of threshold_pace"
    under = data["bouts"][2]
    assert under["outcome"] == "under"
    assert under["duration_delta_pct"] == -29.2


# ---------------------------------------------------------------------------
# --weeks trend mode
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_no_plan_week_exit_zero_with_note(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    report = week_report(ISO_WEEK)
    data = report
    assert data["sessions"] == []
    assert data["note"]

