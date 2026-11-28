"""Tests for the week summary (`get_week_summary`), the core under the ``week_review`` tool.

Each test seeds a week and reads the core's summary as JSON (`_week`), the fields the
tool's ``review_view`` is built from.

Covers:
- Seeded week: activities across days/sports + wellness rows including one
  big HRV deviation → assert day grouping, totals math, wellness flag present.
- ISO weeks: explicit week selection; year-boundary week (2026-W01) resolves to
  correct dates (a malformed week is refused at the REST edge: test_rest_dashboard).
- No week given = most recent complete week.
- Empty week: seven empty days, zero totals.
- Planned vs executed: matching, collisions, links in either id form, tied claims.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from tests.traen.activity_fixtures import add_activity
from traen.analytics.week import get_week_summary
from traen.db.models import (
    ActivityResult,
    WellnessEvidenceTier,
    WellnessMetric,
    WellnessObservation,
    WellnessSourceKind,
    WellnessStatus,
)
from traen.db.session import get_engine, open_session, session_scope
from traen.enums import SportType
from traen.timezone import athlete_today


def _week(iso_week: str | None) -> dict:
    """The core's summary of ``iso_week`` (``None``: the last complete week), as JSON."""
    with open_session() as session:
        return get_week_summary(session, iso_week=iso_week).model_dump(mode="json")


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------


def _seed_activity(
    *,
    started_at: datetime,
    sport: SportType = SportType.RUN,
    duration_minutes: int = 60,
    distance_km: float = 10.0,
    load_score: float | None = 80.0,
    data_tier: str = "full",
    interval_summary: str | None = None,
) -> str:
    """Seed a single ActivityResult.  Returns the UUID string."""
    engine = get_engine()
    with session_scope(engine) as session:
        act = add_activity(session, started_at, sport=sport, minutes=duration_minutes, distance_km=distance_km,
                           load_score=load_score, data_tier=data_tier, interval_summary=interval_summary)
        return str(act.id)


def _seed_wellness_observation(
    *,
    obs_date: date,
    metric: WellnessMetric,
    value: float | None,
    status: WellnessStatus = WellnessStatus.OBSERVED,
):
    """Seed a single WellnessObservation row."""
    engine = get_engine()
    with session_scope(engine) as session:
        session.add(
            WellnessObservation(
                date=obs_date,
                metric=metric,
                value=value,
                unit="ms",
                status=status,
                source_kind=WellnessSourceKind.DIRECT_SENSOR_ESTIMATE,
                evidence_tier=WellnessEvidenceTier.PRIMARY_OBSERVED,
                quality={},
                source_endpoint="test",
            )
        )


def _seed_wellness_range(
    *,
    metric: WellnessMetric,
    start: date,
    days: int,
    value: float,
):
    """Seed `days` consecutive OBSERVED rows with a fixed value."""
    for i in range(days):
        _seed_wellness_observation(
            obs_date=start + timedelta(days=i),
            metric=metric,
            value=value,
        )


def _monday_of_last_complete_week() -> date:
    """Return the Monday of the most recent complete Mon-Sun week.

    ``athlete_today()``, not ``date.today()``: the default week resolves
    through ``week.last_complete_iso_week()``, which is on the athlete's calendar
    (audit §2.14). Anchoring the expectation on the process date compares two
    calendars and is right only where they agree."""
    today = athlete_today()
    last_sunday = today - timedelta(days=today.weekday() + 1)
    return last_sunday - timedelta(days=6)


def _iso_label(d: date) -> str:
    """Return 'YYYY-Www' for the ISO week containing date d."""
    iso = d.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


# ---------------------------------------------------------------------------
# 1. Seeded week — day grouping, totals, wellness flag
# ---------------------------------------------------------------------------


def test_seeded_week_day_grouping_and_totals(tmp_path, monkeypatch):
    """Seed activities across 3 days/sports; assert day grouping and totals math."""
    monkeypatch.chdir(tmp_path)

    monday = _monday_of_last_complete_week()
    # Activity on Monday: run, 60 min, 10 km, load=80
    _seed_activity(
        started_at=datetime(monday.year, monday.month, monday.day, 8, 0, tzinfo=UTC),
        sport=SportType.RUN,
        duration_minutes=60,
        distance_km=10.0,
        load_score=80.0,
    )
    # Activity on Wednesday: bike, 90 min, 30 km, load=100
    wednesday = monday + timedelta(days=2)
    _seed_activity(
        started_at=datetime(wednesday.year, wednesday.month, wednesday.day, 10, 0, tzinfo=UTC),
        sport=SportType.BIKE,
        duration_minutes=90,
        distance_km=30.0,
        load_score=100.0,
    )
    # Activity on Wednesday: run, 45 min, 8 km, load=60 (two activities same day)
    _seed_activity(
        started_at=datetime(wednesday.year, wednesday.month, wednesday.day, 18, 0, tzinfo=UTC),
        sport=SportType.RUN,
        duration_minutes=45,
        distance_km=8.0,
        load_score=60.0,
    )

    week_label = _iso_label(monday)
    data = _week(week_label)

    assert data["week"] == week_label
    assert len(data["days"]) == 7

    # Monday has 1 run activity
    mon_day = next(d for d in data["days"] if d["weekday"] == "Monday")
    assert len(mon_day["activities"]) == 1
    assert mon_day["activities"][0]["sport"] == "run"
    assert mon_day["activities"][0]["minutes"] == 60

    # Wednesday has 2 activities
    wed_day = next(d for d in data["days"] if d["weekday"] == "Wednesday")
    assert len(wed_day["activities"]) == 2

    # Friday is rest (no activities)
    fri_day = next(d for d in data["days"] if d["weekday"] == "Friday")
    assert len(fri_day["activities"]) == 0

    # Totals: run = 60+45=105 min; bike = 90 min; total = 195 min
    totals = data["totals"]
    assert totals["session_count"] == 3
    assert totals["total_minutes"] == 195

    run_totals = totals["by_sport"]["run"]
    assert run_totals["minutes"] == 105  # hand-check: 60 + 45
    assert run_totals["session_count"] == 2

    bike_totals = totals["by_sport"]["bike"]
    assert bike_totals["minutes"] == 90
    assert bike_totals["session_count"] == 1

    # Total load: 80 + 100 + 60 = 240
    assert totals["total_load"] == 240.0

    # No plan for this week → planned is a populated-but-empty summary
    # (not None: the summary always reads the plan). Empty + note.
    assert data["planned"] is not None
    assert data["planned"]["sessions"] == []
    assert data["planned"]["planned_count"] == 0
    assert "note" in data["planned"]


def test_seeded_week_wellness_flag(tmp_path, monkeypatch):
    """A sustained rolling HRV trend, not one point, becomes the weekly flag."""
    monkeypatch.chdir(tmp_path)

    monday = _monday_of_last_complete_week()

    # Seed enough history for the non-overlapping 28-day reference + 7-day trend.
    history_start = monday - timedelta(days=35)
    pattern = [55.0, 65.0] * 18
    for i, v in enumerate(pattern):
        if i >= 35:
            break
        _seed_wellness_observation(
            obs_date=history_start + timedelta(days=i),
            metric=WellnessMetric.OVERNIGHT_HRV,
            value=v,
        )

    # Four low nights make three or more consecutive low trend endpoints.
    for offset in range(4):
        _seed_wellness_observation(
            obs_date=monday + timedelta(days=offset),
            metric=WellnessMetric.OVERNIGHT_HRV,
            value=25.0,
        )

    week_label = _iso_label(monday)
    data = _week(week_label)

    flags = data["wellness_flags"]
    assert len(flags) >= 1, "Expected at least one wellness flag for extreme HRV drop"

    hrv_flag = next(
        (f for f in flags if f["metric"] == "overnight_hrv"),
        None,
    )
    assert hrv_flag is not None, f"No sustained HRV flag found. Flags: {flags}"
    assert hrv_flag["level"] == "concern_candidate"
    assert hrv_flag["basis"] == "hrv_7d_trend"
    assert hrv_flag["z"] < 0


def test_seeded_week_single_hrv_outlier_is_not_a_wellness_flag(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monday = _monday_of_last_complete_week()
    history_start = monday - timedelta(days=35)
    for i in range(35):
        _seed_wellness_observation(
            obs_date=history_start + timedelta(days=i),
            metric=WellnessMetric.OVERNIGHT_HRV,
            value=55.0 if i % 2 == 0 else 65.0,
        )
    _seed_wellness_observation(
        obs_date=monday,
        metric=WellnessMetric.OVERNIGHT_HRV,
        value=25.0,
    )

    flags = _week(_iso_label(monday))["wellness_flags"]
    assert not any(flag["metric"] == "overnight_hrv" for flag in flags)


# ---------------------------------------------------------------------------
# 2. ISO parsing
# ---------------------------------------------------------------------------


def test_explicit_iso_week_selection(tmp_path, monkeypatch):
    """2026-W24 selects the correct Mon-Sun window."""
    monkeypatch.chdir(tmp_path)

    data = _week("2026-W24")

    assert data["week"] == "2026-W24"
    # ISO week 24 of 2026: Mon=2026-06-08, Sun=2026-06-14
    assert data["start_date"] == "2026-06-08"
    assert data["end_date"] == "2026-06-14"
    assert len(data["days"]) == 7
    assert data["days"][0]["weekday"] == "Monday"
    assert data["days"][6]["weekday"] == "Sunday"


def test_year_boundary_week_2026_w01(tmp_path, monkeypatch):
    """2026-W01 resolves to correct dates (starts in Dec 2025)."""
    monkeypatch.chdir(tmp_path)

    data = _week("2026-W01")

    assert data["week"] == "2026-W01"
    # 2026-W01: Mon=2025-12-29, Sun=2026-01-04
    assert data["start_date"] == "2025-12-29"
    assert data["end_date"] == "2026-01-04"


# ---------------------------------------------------------------------------
# 3. Default = most recent complete week
# ---------------------------------------------------------------------------


def test_default_is_last_complete_week(tmp_path, monkeypatch):
    """No week given → the most recent complete Mon-Sun week."""
    monkeypatch.chdir(tmp_path)

    data = _week(None)

    monday = _monday_of_last_complete_week()
    expected_label = _iso_label(monday)
    assert data["week"] == expected_label


# ---------------------------------------------------------------------------
# 4. Empty week
# ---------------------------------------------------------------------------


def test_empty_week(tmp_path, monkeypatch):
    """Empty DB → seven empty days and zero totals."""
    monkeypatch.chdir(tmp_path)

    data = _week("2026-W24")

    assert data["week"] == "2026-W24"
    assert len(data["days"]) == 7
    # All days have empty activity lists
    for day in data["days"]:
        assert day["activities"] == []
    assert data["totals"]["session_count"] == 0
    assert data["wellness_flags"] == []


# ---------------------------------------------------------------------------
# 8. Planned-vs-executed side (Phase 3 Task 4)
# ---------------------------------------------------------------------------

# Monday run + Wednesday bike in 2026-W24 (Mon 2026-06-08 .. Sun 06-14).
_PLAN_WEEK_YAML = """\
iso_week: "2026-W24"
sessions:
  - id: s_run0000001
    day: mon
    sport: run
    title: 5x800m Threshold
    purpose: threshold development
    prescription:
      description: 5x800m at threshold pace.
      general_info:
        title: 5x800m
        purpose: threshold
        workout_type: threshold
        estimated_duration_minutes: 55.0
        difficulty: 7
      session_structure:
        - type: segment
          name: Run
          intent: work
          activity: run
          prescription:
            mode: distance
            distance_meters: 800.0
          targets:
            intensity:
              percent: 100.0
              of: threshold_pace
  - id: s_bike000001
    day: wed
    sport: bike
    title: Z2 Endurance Ride
    purpose: aerobic base
    prescription:
      description: Long aerobic ride.
      general_info:
        title: Z2 Ride
        purpose: aerobic base
        workout_type: endurance
        estimated_duration_minutes: 90.0
        difficulty: 4
      session_structure:
        - type: segment
          name: Steady Z2
          intent: work
          activity: ride
          prescription:
            mode: time
            time_minutes: 80.0
          targets:
            intensity:
              percent: 65.0
              of: ftp
"""


def _link_for(iso_week: str, yaml_text: str, *, sport: str):
    """The link the sync transform would store for the fixture's ``sport`` session
    (its ``s_`` id), so the test can seed an activity that links to it."""
    import yaml as _yaml

    from traen.plan.match_source import planned_session_to_dict
    from traen.plan.schema import WeekFile

    wf = WeekFile.model_validate(_yaml.safe_load(yaml_text))
    for s in wf.sessions:
        if s.sport == sport:
            return planned_session_to_dict(iso_week, s)["id"]
    raise AssertionError(f"no {sport} session in fixture")


def _seed_activity_with_link(
    *,
    started_at: datetime,
    sport: SportType,
    planned_session_id: str | None,
    interval_adherence: dict | None = None,
    duration_minutes: int = 55,
) -> str:
    engine = get_engine()
    with session_scope(engine) as session:
        act = add_activity(session, started_at, sport=sport, minutes=duration_minutes, distance_km=9.0,
                           load_score=80.0, planned_session_id=planned_session_id,
                           interval_adherence=interval_adherence)
        return str(act.id)


def test_week_planned_side_matched_missed_unplanned(tmp_path, monkeypatch, seed_coach_db):
    """Seeded plan (Mon run + Wed bike) + executed Mon run (matched) + an unplanned
    Fri swim → planned summary reflects 1 completed, 1 missed, 1 unplanned. The
    summary carries no adherence: the run's stored copy is the sync's, and every
    reader takes it live off the execution report (``test_live_adherence_readers``)."""
    monkeypatch.chdir(tmp_path)

    iso_week = "2026-W24"
    seed_coach_db(weeks={iso_week: _PLAN_WEEK_YAML})

    run_id = _link_for(iso_week, _PLAN_WEEK_YAML, sport="run")

    # Monday run, matched to the plan run, with a stored adherence payload.
    _seed_activity_with_link(
        started_at=datetime(2026, 6, 8, 7, 0, tzinfo=UTC),
        sport=SportType.RUN,
        planned_session_id=run_id,
        interval_adherence={
            "applicable": True,
            "adherence_score": 95.0,
            "verdict": "as_prescribed",
        },
    )
    # Friday swim — no plan session → unplanned.
    _seed_activity_with_link(
        started_at=datetime(2026, 6, 12, 7, 0, tzinfo=UTC),
        sport=SportType.SWIM,
        planned_session_id=None,
    )

    data = _week(iso_week)

    planned = data["planned"]
    assert planned is not None
    assert planned["planned_count"] == 2
    assert planned["completed_count"] == 1
    assert planned["missed_count"] == 1
    assert planned["unplanned_count"] == 1
    assert "mean_adherence_score" not in planned

    by_sport = {s["sport"]: s for s in planned["sessions"]}
    assert by_sport["run"]["executed"] is True
    assert "adherence_score" not in by_sport["run"]
    assert by_sport["run"]["matched_activity_id"] is not None
    assert by_sport["bike"]["executed"] is False  # missed

    # Per-day linkage: Monday's run activity is matched; Friday swim unplanned.
    mon = next(d for d in data["days"] if d["weekday"] == "Monday")
    assert mon["activities"][0]["matched"] is True
    assert len(mon["planned"]) == 1 and mon["planned"][0]["sport"] == "run"
    fri = next(d for d in data["days"] if d["weekday"] == "Friday")
    assert fri["activities"][0]["unplanned"] is True


def test_week_empty_plan_graceful(tmp_path, monkeypatch):
    """No plan for the week → planned summary is empty + carries a note,
    week view still renders, exit 0."""
    monkeypatch.chdir(tmp_path)

    data = _week("2026-W24")
    assert data["planned"] is not None
    assert data["planned"]["sessions"] == []
    assert data["planned"]["note"]


def test_week_dashboard_completion_marks_executed(tmp_path, monkeypatch, seed_coach_db):
    """A planned session with no synced activity, marked complete on the
    dashboard, is a REAL manual activity row (materialize_completion) and
    counts as executed/DONE.

    This is the rehab/strength case: export_to_garmin is false so no device
    activity ever links, and the completion path is the dashboard toggle.
    """
    monkeypatch.chdir(tmp_path)

    iso_week = "2026-W24"
    seed_coach_db(weeks={iso_week: _PLAN_WEEK_YAML})

    from traen.analytics.week import get_week_summary
    from traen.sync.manual import materialize_completion

    engine = get_engine()
    with session_scope(engine) as session:
        # The dashboard toggle references the DURABLE id from the YAML.
        materialize_completion(session, "s_bike000001")

    with session_scope(engine) as session:
        summary = get_week_summary(session, iso_week=iso_week)

    planned = summary.planned
    assert planned is not None
    assert planned.planned_count == 2
    # Bike marked done on the dashboard; run has neither activity nor mark.
    assert planned.completed_count == 1
    assert planned.missed_count == 1

    by_sport = {s.sport: s for s in planned.sessions}
    assert by_sport["bike"].executed is True
    assert by_sport["bike"].matched_activity_id is not None  # a real manual row
    assert by_sport["run"].executed is False

    # The completed entry is attached to its day too.
    wed = next(d for d in summary.days if d.weekday == "Wednesday")
    assert any(p.sport == "bike" and p.executed for p in wed.planned)


def test_chart_planned_summary_matches_coaching_review_without_unused_signals(tmp_path, seed_coach_db, monkeypatch):
    from traen.analytics import execution, week
    from traen.memo import analytics_memo

    engine = get_engine()
    iso_week = "2026-W24"
    seed_coach_db(weeks={iso_week: _PLAN_WEEK_YAML})
    _seed_activity_with_link(
        started_at=datetime(2026, 6, 8, 7, tzinfo=UTC),
        sport=SportType.RUN,
        planned_session_id=_link_for(iso_week, _PLAN_WEEK_YAML, sport="run"),
        interval_adherence={"applicable": True, "adherence_score": 95.0, "verdict": "as_prescribed"},
    )
    with session_scope(engine) as session:
        full_summary = week.get_week_summary(session, iso_week)
        expected = full_summary.planned
        with monkeypatch.context() as patch:
            patch.setattr(execution, "get_week_execution_summary", week.get_week_summary)
            expected_report = execution.build_week_execution_report(
                session, iso_week, as_of=date(2026, 6, 14), metrics={}, zone_sets={},
            )

    def unwanted(*args, **kwargs):
        raise AssertionError("A plan-only chart must not compute wellness or efficiency")

    with session_scope(engine) as session, analytics_memo():
        with monkeypatch.context() as patch:
            patch.setattr(week, "_wellness_flags_for_week", unwanted)
            patch.setattr(week, "weekly_efficiency_from_rows", unwanted)
            actual = week.get_planned_summary(session, iso_week)
            assert actual == expected
            assert actual.completed_count == 1 and actual.missed_count == 1
            actual_report = execution.build_week_execution_report(
                session, iso_week, as_of=date(2026, 6, 14), metrics={}, zone_sets={},
            )
            assert actual_report == expected_report

        # A narrow dashboard read cannot suppress the full coaching review in
        # the same request. Both signal builders must run and retain their data.
        from unittest.mock import Mock

        wellness = Mock(wraps=week._wellness_flags_for_week)
        efficiency = Mock(wraps=week.weekly_efficiency_from_rows)
        monkeypatch.setattr(week, "_wellness_flags_for_week", wellness)
        monkeypatch.setattr(week, "weekly_efficiency_from_rows", efficiency)
        assert week.get_week_summary(session, iso_week) == full_summary
        wellness.assert_called_once()
        efficiency.assert_called_once()


def test_week_no_manual_rows_is_activity_match_only(tmp_path, monkeypatch, seed_coach_db):
    """With no synced activities and nothing marked done, the planned side is
    activity-match-only: everything reads missed (no crash)."""
    monkeypatch.chdir(tmp_path)

    iso_week = "2026-W24"
    seed_coach_db(weeks={iso_week: _PLAN_WEEK_YAML})

    data = _week(iso_week)
    assert data["planned"]["completed_count"] == 0
    assert data["planned"]["missed_count"] == 2


def test_week_double_claim_same_plan_session(tmp_path, monkeypatch, seed_coach_db):
    """Two same-sport activities both carrying the same planned_session_id
    (e.g. a run done Monday and a run done Tuesday both linking to Monday's
    plan run) must not double-count.  The view must:
    - planned_count == 1 (one planned session)
    - completed_count == 1 (completed once, by the best-FITTING claimant —
      here the Monday run: it is on the session's planned day)
    - unplanned_count == 1 (the losing claimant is treated as unplanned)
    - No crash; counts are sane.
    """
    monkeypatch.chdir(tmp_path)

    iso_week = "2026-W24"
    # Plan with only the Monday run session.
    plan_yaml = """\
iso_week: "2026-W24"
sessions:
  - id: s_monrun0001
    day: mon
    sport: run
    title: Monday Run
    purpose: base
    prescription:
      description: Easy run.
      general_info:
        title: Easy Run
        purpose: base
        workout_type: easy
        estimated_duration_minutes: 45.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy
          intent: work
          activity: run
          prescription:
            mode: time
            time_minutes: 45.0
          targets:
            intensity:
              percent: 65.0
              of: ftp
"""
    seed_coach_db(weeks={iso_week: plan_yaml})

    run_id = _link_for(iso_week, plan_yaml, sport="run")

    # Monday run: on the session's planned day, so the canonical claimant.
    _seed_activity_with_link(
        started_at=datetime(2026, 6, 8, 7, 0, tzinfo=UTC),  # Monday
        sport=SportType.RUN,
        planned_session_id=run_id,
        duration_minutes=45,
    )
    # Second activity: Tuesday run, also linking to the same plan session
    # (this is what sync writes when match_session finds a DATE_SHIFTED match).
    _seed_activity_with_link(
        started_at=datetime(2026, 6, 9, 8, 0, tzinfo=UTC),  # Tuesday
        sport=SportType.RUN,
        planned_session_id=run_id,
        duration_minutes=48,
    )

    data = _week(iso_week)

    planned = data["planned"]
    assert planned is not None
    assert planned["planned_count"] == 1, "Only one plan session in the file"
    assert planned["completed_count"] == 1, "Session completed exactly once"
    assert planned["missed_count"] == 0
    assert planned["unplanned_count"] == 1, "Second activity surfaces as unplanned"

    # The plan session's matched_activity_id must be the FIRST (Monday) activity.
    run_session = next(s for s in planned["sessions"] if s["sport"] == "run")
    assert run_session["executed"] is True
    assert run_session["matched_activity_id"] is not None

    # Per-day: Monday run is matched; Tuesday run is unplanned.
    mon = next(d for d in data["days"] if d["weekday"] == "Monday")
    assert mon["activities"][0]["matched"] is True
    assert mon["activities"][0]["unplanned"] is False

    tue = next(d for d in data["days"] if d["weekday"] == "Tuesday")
    assert tue["activities"][0]["unplanned"] is True
    assert tue["activities"][0]["matched"] is False


# One Wednesday bike FTP test, 57 min — the 2026-08-19 incident's plan shape.
_WED_BIKE_TEST_YAML = """\
iso_week: "2026-W24"
sessions:
  - id: s_wedftptest
    day: wed
    sport: bike
    title: FTP test 20 min
    purpose: re-anchor bike power
    prescription:
      description: 20-min FTP test.
      general_info:
        title: FTP test
        purpose: re-anchor
        workout_type: test
        test_protocol_id: ftp_20min
        estimated_duration_minutes: 57.0
        difficulty: 9
      session_structure:
        - type: segment
          name: Test effort
          intent: work
          activity: ride
          prescription:
            mode: time
            time_minutes: 20.0
          targets:
            intensity:
              percent: 100.0
              of: ftp
"""


def test_week_same_day_collision_resolves_by_duration_fit(tmp_path, monkeypatch, seed_coach_db):
    """Two same-day same-sport activities of differing duration both carrying
    one planned session's id, no commitment declared: the claim goes to the
    closest-duration activity, NOT the earliest — an earlier short ride must
    not hold the session against the day's real execution."""
    monkeypatch.chdir(tmp_path)

    iso_week = "2026-W24"
    seed_coach_db(weeks={iso_week: _WED_BIKE_TEST_YAML})
    test_id = _link_for(iso_week, _WED_BIKE_TEST_YAML, sport="bike")

    # Earlier but the worse fit: 28 min vs 57 planned.
    short_id = _seed_activity_with_link(
        started_at=datetime(2026, 6, 10, 6, 0, tzinfo=UTC),  # Wednesday morning
        sport=SportType.BIKE,
        planned_session_id=test_id,
        duration_minutes=28,
    )
    # Later but the better fit: 45 min vs 57 planned (the real test ride).
    real_id = _seed_activity_with_link(
        started_at=datetime(2026, 6, 10, 17, 0, tzinfo=UTC),  # Wednesday evening
        sport=SportType.BIKE,
        planned_session_id=test_id,
        duration_minutes=45,
    )

    data = _week(iso_week)

    session = next(s for s in data["planned"]["sessions"] if s["sport"] == "bike")
    assert session["executed"] is True
    assert session["matched_activity_id"] == real_id
    assert data["planned"]["completed_count"] == 1
    assert data["planned"]["unplanned_count"] == 1

    wed = next(d for d in data["days"] if d["weekday"] == "Wednesday")
    by_id = {a["activity_id"]: a for a in wed["activities"]}
    assert by_id[real_id]["matched"] is True
    assert by_id[short_id]["unplanned"] is True


def test_week_cross_day_collision_resolves_to_the_planned_day(tmp_path, monkeypatch, seed_coach_db):
    """The 2026-08-19 incident's read-side shape: a Tuesday ride claimed
    Wednesday's FTP test a day early (DATE_SHIFTED) and, under earliest-wins,
    held it — the real Wednesday test rendered unplanned. The claim must go to
    the activity on the session's planned day regardless of arrival order."""
    monkeypatch.chdir(tmp_path)

    iso_week = "2026-W24"
    seed_coach_db(weeks={iso_week: _WED_BIKE_TEST_YAML})
    test_id = _link_for(iso_week, _WED_BIKE_TEST_YAML, sport="bike")

    commute_id = _seed_activity_with_link(
        started_at=datetime(2026, 6, 9, 5, 52, tzinfo=UTC),  # Tuesday
        sport=SportType.BIKE,
        planned_session_id=test_id,
        duration_minutes=28,
    )
    real_id = _seed_activity_with_link(
        started_at=datetime(2026, 6, 10, 17, 0, tzinfo=UTC),  # Wednesday
        sport=SportType.BIKE,
        planned_session_id=test_id,
        duration_minutes=45,
    )

    data = _week(iso_week)

    session = next(s for s in data["planned"]["sessions"] if s["sport"] == "bike")
    assert session["executed"] is True
    assert session["matched_activity_id"] == real_id

    tue = next(d for d in data["days"] if d["weekday"] == "Tuesday")
    assert tue["activities"][0]["activity_id"] == commute_id
    assert tue["activities"][0]["unplanned"] is True
    wed = next(d for d in data["days"] if d["weekday"] == "Wednesday")
    assert wed["activities"][0]["matched"] is True


def test_commitment_shaped_activity_is_not_inference_claimed(tmp_path, monkeypatch, seed_coach_db):
    """Gap 22 read-side guard: a Wednesday commute leg (unlinked, commitment-
    shaped) must not be claimed for Wednesday's planned ride by the read-time
    inference. The session reads missed; the leg stays unplanned (and is
    labelled a commitment downstream). Without the guard, the leg is the only
    same-day bike candidate and inference hands it the session."""
    monkeypatch.chdir(tmp_path)

    iso_week = "2026-W24"
    seed_coach_db(weeks={iso_week: _PLAN_WEEK_YAML})  # Mon run + Wed bike (90 min)

    engine = get_engine()
    with session_scope(engine) as session:
        from traen.coach.commitments import put_commitment
        from traen.plan.commitments import StandingCommitment

        put_commitment(session, StandingCommitment.model_validate({
            "label": "Bike commute",
            "sport": "bike",
            "active_from": date(2026, 1, 1),
            "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
            "expected": {"duration_minutes": 31.0, "estimated_load": 19.0},
            "load_basis": "device",
            "consumes_availability": False,
            # Duration-only rule: an absent constraint never narrows a match.
            "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45},
        }))

    # Wednesday commute-shaped bike leg, never linked by sync.
    _seed_activity_with_link(
        started_at=datetime(2026, 6, 10, 5, 30, tzinfo=UTC),
        sport=SportType.BIKE,
        planned_session_id=None,
        duration_minutes=31,
    )

    data = _week(iso_week)

    planned = data["planned"]
    bike = next(s for s in planned["sessions"] if s["sport"] == "bike")
    assert bike["executed"] is False, "the commute leg must not complete the planned ride"
    assert bike["matched_activity_id"] is None
    assert planned["unplanned_count"] == 1

    wed = next(d for d in data["days"] if d["weekday"] == "Wednesday")
    assert wed["activities"][0]["unplanned"] is True
    assert wed["activities"][0]["matched"] is False


# ---------------------------------------------------------------------------
# 9. A stored link is a statement: it resolves to its session, never demoted to inference
#
# A link is the session's own `s_` id (traen.plan.match_source). Until 2026-11 sync wrote
# two forms (a positional id and the stable one) and the week summary once looked up only
# one of them, reading the other as DANGLING: re-claimed by same-day inference, or, on
# another day, missed + unplanned.
# ---------------------------------------------------------------------------

_STABLE_RUN_ID = "s_run0000001"  # the Monday run's authored id in _PLAN_WEEK_YAML
_STABLE_BIKE_ID = "s_bike000001"  # the Wednesday ride's


def test_week_resolves_a_sync_link(tmp_path, monkeypatch, seed_coach_db):
    """One completed Monday run, linked: executed, NOT inferred (an explicit link is a
    statement, never a read-time guess), and the day view carries the session's id."""
    monkeypatch.chdir(tmp_path)

    iso_week = "2026-W24"
    seed_coach_db(weeks={iso_week: _PLAN_WEEK_YAML})
    activity_id = _seed_activity_with_link(
        started_at=datetime(2026, 6, 8, 7, 0, tzinfo=UTC),
        sport=SportType.RUN,
        planned_session_id=_STABLE_RUN_ID,
    )

    data = _week(iso_week)

    planned = data["planned"]
    assert planned["completed_count"] == 1
    assert planned["unplanned_count"] == 0
    run = next(s for s in planned["sessions"] if s["sport"] == "run")
    assert run["executed"] is True
    assert run["matched_activity_id"] == activity_id
    assert run["match_inferred"] is False, "a stored link must not be demoted to inference"

    mon = next(d for d in data["days"] if d["weekday"] == "Monday")
    assert mon["activities"][0]["matched"] is True
    assert mon["activities"][0]["planned_session_id"] == _STABLE_RUN_ID


def test_week_honours_a_link_to_another_day(tmp_path, monkeypatch, seed_coach_db):
    """The link, not the calendar, says which session this was: the Monday run
    done on Tuesday still completes Monday's session when the stored link names
    it. Same-day inference could never have rescued this one."""
    monkeypatch.chdir(tmp_path)

    iso_week = "2026-W24"
    seed_coach_db(weeks={iso_week: _PLAN_WEEK_YAML})

    activity_id = _seed_activity_with_link(
        started_at=datetime(2026, 6, 9, 7, 0, tzinfo=UTC),  # Tuesday
        sport=SportType.RUN,
        planned_session_id=_STABLE_RUN_ID,
    )

    data = _week(iso_week)

    planned = data["planned"]
    assert planned["completed_count"] == 1
    assert planned["missed_count"] == 1  # the Wednesday ride
    assert planned["unplanned_count"] == 0
    run = next(s for s in planned["sessions"] if s["sport"] == "run")
    assert run["executed"] is True
    assert run["matched_activity_id"] == activity_id
    assert run["match_inferred"] is False

    tue = next(d for d in data["days"] if d["weekday"] == "Tuesday")
    assert tue["activities"][0]["matched"] is True
    assert tue["activities"][0]["unplanned"] is False


def test_week_resolving_link_wins_over_commitment_shape(tmp_path, monkeypatch, seed_coach_db):
    """Gap 22's rule 1 through the week reader: a commute-shaped leg that CARRIES
    a resolving link is the planned session, whatever its shape says (the link set
    handed to `attribute_activities` holds it)."""
    monkeypatch.chdir(tmp_path)

    iso_week = "2026-W24"
    seed_coach_db(weeks={iso_week: _PLAN_WEEK_YAML})  # Mon run + Wed bike (90 min)

    engine = get_engine()
    with session_scope(engine) as session:
        from traen.coach.commitments import put_commitment
        from traen.plan.commitments import StandingCommitment

        put_commitment(session, StandingCommitment.model_validate({
            "label": "Bike commute",
            "sport": "bike",
            "active_from": date(2026, 1, 1),
            "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
            "expected": {"duration_minutes": 31.0, "estimated_load": 19.0},
            "load_basis": "device",
            "consumes_availability": False,
            "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45},
        }))

    bike_link = _STABLE_BIKE_ID
    # Commute-shaped (31 min) Wednesday bike leg that sync linked to the ride.
    activity_id = _seed_activity_with_link(
        started_at=datetime(2026, 6, 10, 5, 30, tzinfo=UTC),
        sport=SportType.BIKE,
        planned_session_id=bike_link,
        duration_minutes=31,
    )

    data = _week(iso_week)

    bike = next(s for s in data["planned"]["sessions"] if s["sport"] == "bike")
    assert bike["executed"] is True, "a resolving link must win over the commute shape"
    assert bike["matched_activity_id"] == activity_id
    assert bike["match_inferred"] is False
    assert data["planned"]["unplanned_count"] == 0


# ---------------------------------------------------------------------------
# 10. A tie on every fit key goes by a fixed rule, never by row order (WP17, WORKLOG D43)
#
# Two hand logs of one strength session sit at the 12:00 placeholder on its planned day with
# its minutes, so the claim's fit keys (planned day, duration fit, start) tie, and the claim
# went to whichever row the week's read returned first. A retransform re-inserts every row, and
# a session's status moved that way. The owner's rule: more sets done, then logged first, then
# the provider's activity key. Each case hands the claim the week's activities in both orders,
# for the sync-linked claim and the same-day inference alike. Every value here is made up.
# ---------------------------------------------------------------------------

_WED_STRENGTH_YAML = """\
iso_week: "2026-W24"
sessions:
  - id: s_str0000024
    day: wed
    sport: strength
    title: Lower strength
    purpose: maintain force capacity
    export_to_garmin: false
    prescription:
      description: three working sets
      general_info:
        title: Lower strength
        purpose: maintain force capacity
        workout_type: lower
        estimated_duration_minutes: 40.0
        equipment_needed: [kettlebell]
        difficulty: 5
      blocks:
        - block_type: main
          title: Main lift
          format: {kind: straight_sets}
          items:
            - type: exercise
              title: Goblet squat
              program_exercise_id: goblet-squat
              prescription_id: lower-a-squat
              priority: must_do
              dose: {mode: reps, sets: 3, reps: {min: 8, max: 10}, side: bilateral}
              load_prescription: {mode: kg, min: 20, max: 24}
"""
_WED_NOON = datetime(2026, 6, 10, 12, 0, tzinfo=UTC)  # the placeholder start of an untimed log
_LOGGED = datetime(2026, 6, 10, 19, 0, tzinfo=UTC)  # when the first log was written


def _sets(*statuses: str) -> list[dict]:
    """A set log of the session's goblet squats, one entry per status, in set order."""
    log = []
    for index, status in enumerate(statuses, start=1):
        entry = {
            "block_index": 0, "item_index": 0, "set_index": index, "title": "Goblet squat",
            "program_exercise_id": "goblet-squat", "prescription_id": "lower-a-squat", "mode": "reps",
            "load_unit": "kg", "load_semantics": "external", "side": "bilateral", "status": status,
        }
        if status == "done":
            entry.update(actual_reps=8, actual_load=22.0)
        log.append(entry)
    return log


def _seed_hand_log(
    *, key: str, ingested_at: datetime, sets: list[dict], linked: bool, minutes: int = 40
) -> str:
    """One self-reported strength session on the Wednesday: its raw and its result, as the manual
    path stores them. ``linked`` carries the session's id (the sync-linked claim); without it the
    same-day inference claims it."""
    link = _link_for("2026-W24", _WED_STRENGTH_YAML, sport="strength") if linked else None
    engine = get_engine()
    with session_scope(engine) as session:
        act = add_activity(
            session, _WED_NOON, sport=SportType.STRENGTH, minutes=minutes, key=key, provider="manual",
            generated_by="chat", raw_fields={"ingested_at": ingested_at}, title="Lower strength", load_score=20.0,
            data_tier="manual", planned_session_id=link, strength_sets=sets,
        )
        return str(act.id)


def _claimant() -> list[tuple[str | None, bool]]:
    """The strength session's claim, ``(matched activity, inferred)``: the week's activities handed
    to the claim in their stored order, then reversed, then through the week's own read."""
    from traen.analytics import week

    monday = date(2026, 6, 8)
    engine = get_engine()
    out: list[tuple[str | None, bool]] = []
    with session_scope(engine) as session:
        stored = list(
            session.execute(select(ActivityResult).order_by(ActivityResult.started_at, ActivityResult.id)).scalars()
        )
        assert len(stored) == 2
        for order in (stored, stored[::-1]):
            summary = week._build_planned_summary(
                session, order, week._activity_days(order, monday), "2026-W24", monday
            )
            entry = next(e for e in summary.sessions if e.sport == "strength")
            out.append((entry.matched_activity_id, entry.match_inferred))
        planned = week.get_week_summary(session, "2026-W24").planned
        assert planned is not None
        entry = next(e for e in planned.sessions if e.sport == "strength")
        assert planned.completed_count == 1 and planned.unplanned_count == 1
        out.append((entry.matched_activity_id, entry.match_inferred))
    return out


@pytest.mark.parametrize("linked", [True, False], ids=["sync-linked", "inferred"])
def test_a_tied_claim_goes_to_the_log_with_more_sets_done(tmp_path, monkeypatch, seed_coach_db, linked):
    """The fuller log wins, although the thinner one was logged first and has the smaller key.
    A set done as prescribed is done; a skipped one is not."""
    monkeypatch.chdir(tmp_path)
    seed_coach_db(weeks={"2026-W24": _WED_STRENGTH_YAML})

    _seed_hand_log(
        key="man_000000000001", ingested_at=_LOGGED,
        sets=_sets("done", "skipped", "skipped"), linked=linked,
    )
    fuller = _seed_hand_log(
        key="man_000000000002", ingested_at=_LOGGED + timedelta(minutes=5),
        sets=_sets("done", "as_prescribed", "done"), linked=linked,
    )

    assert _claimant() == [(fuller, not linked)] * 3


@pytest.mark.parametrize("linked", [True, False], ids=["sync-linked", "inferred"])
def test_a_tied_claim_with_equal_sets_goes_to_the_log_logged_first(tmp_path, monkeypatch, seed_coach_db, linked):
    """Two sets done in each (one as prescribed): the earlier log wins, although its key is the
    larger. When it was logged is the raw's, which a retransform keeps."""
    monkeypatch.chdir(tmp_path)
    seed_coach_db(weeks={"2026-W24": _WED_STRENGTH_YAML})

    _seed_hand_log(
        key="man_000000000001", ingested_at=_LOGGED + timedelta(hours=1),
        sets=_sets("as_prescribed", "done", "skipped"), linked=linked,
    )
    first = _seed_hand_log(
        key="man_000000000009", ingested_at=_LOGGED,
        sets=_sets("done", "done", "skipped"), linked=linked,
    )

    assert _claimant() == [(first, not linked)] * 3


@pytest.mark.parametrize("linked", [True, False], ids=["sync-linked", "inferred"])
def test_a_tied_claim_logged_together_goes_to_the_smaller_activity_key(
    tmp_path, monkeypatch, seed_coach_db, linked
):
    """Logged in one transaction (one ``ingested_at``) with the same sets: the provider's activity
    key, which never changes, decides."""
    monkeypatch.chdir(tmp_path)
    seed_coach_db(weeks={"2026-W24": _WED_STRENGTH_YAML})

    smaller = _seed_hand_log(
        key="man_00000000000a", ingested_at=_LOGGED, sets=_sets("done", "done"), linked=linked,
    )
    _seed_hand_log(key="man_00000000000b", ingested_at=_LOGGED, sets=_sets("done", "done"), linked=linked)

    assert _claimant() == [(smaller, not linked)] * 3


@pytest.mark.parametrize("linked", [True, False], ids=["sync-linked", "inferred"])
def test_more_sets_never_beat_a_better_duration_fit(tmp_path, monkeypatch, seed_coach_db, linked):
    """The new keys come after the old ones: the log with the plan's 40 minutes wins over a fuller
    60-minute one."""
    monkeypatch.chdir(tmp_path)
    seed_coach_db(weeks={"2026-W24": _WED_STRENGTH_YAML})

    fits = _seed_hand_log(
        key="man_000000000002", ingested_at=_LOGGED + timedelta(minutes=5),
        sets=_sets("done", "skipped", "skipped"), linked=linked,
    )
    _seed_hand_log(
        key="man_000000000001", ingested_at=_LOGGED,
        sets=_sets("done", "done", "done"), linked=linked, minutes=60,
    )

    assert _claimant() == [(fits, not linked)] * 3
