"""Populated-path tests for the read tools.

The surface tests exercise auth and empty-state shapes; these seed real activity
rows and assert the populated envelopes — the paths a coach actually reads.
Regression anchor for the 2026-07 review of the tool surface (then served on
`/mcp` too): `duration_curve` shipped without `agent_view()` and crashed on any data.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.plan_seed import seed_week
from traen.app import tools
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, PeakEffort, RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.timezone import athlete_today

SUBJECT = "github|alice"


def _seed_activity_with_peaks(athlete_id) -> None:
    """One bike ride 8 days ago carrying power peaks at two standard anchors."""
    started = dt.datetime.now(dt.UTC) - dt.timedelta(days=8)
    with use_athlete(athlete_id), open_session() as s:
        act = add_activity(s, started, sport=SportType.BIKE, minutes=65, key="g-curve-1", distance_km=30.0,
                           load_score=100.0)
        for dur_s, watts in ((300, 322.0), (1200, 282.0)):
            s.add(
                PeakEffort(
                    id=uuid.uuid4(),
                    activity_result_id=act.id,
                    sport_type=SportType.BIKE,
                    effort_type="power",
                    duration_seconds=dur_s,
                    distance_meters=None,
                    value=watts,
                    recorded_at=started,
                )
            )


def test_duration_curve_populated_returns_tsv_rows():
    athlete = provision_user(SUBJECT)
    _seed_activity_with_peaks(athlete)

    with use_subject(SUBJECT):
        view = tools.duration_curve("bike")

    assert view["sport"] == "bike"
    # Rows are one TSV block: header + one line per anchor found.
    lines = view["rows"].splitlines()
    assert lines[0].startswith("anchor\t")
    assert any(line.startswith("5min\t322") for line in lines[1:])
    assert any(line.startswith("20min\t282") for line in lines[1:])
    assert "bike activities with peak efforts" in view["coverage"]
    # Anchors with no observed effort are reported, not silently absent.
    assert "60min" in view["missing"]


def test_duration_curve_empty_window_is_a_note_not_an_error():
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        view = tools.duration_curve("run")
    assert view["rows"] == ""
    assert "note" in view


def test_duration_curve_rejects_unsupported_sport():
    provision_user(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="bike or run"):
        tools.duration_curve("swim")


WEEK_FOR_MATCHING = """\
iso_week: "{iso_week}"
sessions:
  - id: s_matchrun01
    day: {day}
    sport: run
    title: "Easy Run"
    purpose: easy aerobic
    prescription:
      description: easy
      general_info:
        title: "Easy Run"
        purpose: easy
        workout_type: easy
        estimated_duration_minutes: 50.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy
          intent: work
          activity: run
          prescription:
            mode: time
            time_minutes: 50.0
"""


def _seed_run_activity(athlete_id, day: dt.date, planned_session_id: str | None = None) -> None:
    with use_athlete(athlete_id), open_session() as s:
        add_activity(s, dt.datetime(day.year, day.month, day.day, 7, 0, tzinfo=dt.UTC), minutes=48, key="g-match-1",
                     distance_km=8.5, load_score=55.0, planned_session_id=planned_session_id)


def test_week_review_infers_match_for_plan_written_after_sync():
    """Regression (MCP review 2026-07): sync-time matching is the only writer of
    planned_session_id, so a plan written AFTER activities synced reported every
    executed session as missed + unplanned. The read now infers same-day,
    same-sport links and labels them."""
    athlete = provision_user(SUBJECT)

    # Activity exists FIRST (synced); the plan for its week is written after.
    # The athlete's calendar: week_review resolves its label through it.
    today = athlete_today()
    monday = today - dt.timedelta(days=today.weekday(), weeks=1)
    _seed_run_activity(athlete, monday)
    iso_week = f"{monday.isocalendar().year}-W{monday.isocalendar().week:02d}"

    with use_subject(SUBJECT):
        seed_week(
            WEEK_FOR_MATCHING.format(iso_week=iso_week, day="mon"),
            base_revision="new",
            reason="retroactive plan",
        )
        view = tools.week_review(iso_week)

    (planned,) = view["planned"]["sessions"]
    assert planned["session_id"] == "s_matchrun01" and planned["date"] == monday.isoformat()
    assert planned["status"] == "completed"
    assert planned["match_inferred"] is True
    assert planned["activity_key"] == "g-match-1"
    act = view["days"][0]["activities"][0]
    assert act["activity_key"] == "g-match-1" and act["session_id"] == "s_matchrun01"
    assert "unplanned" not in act


def test_week_review_default_is_the_current_week():
    """Regression (MCP review 2026-07): the no-arg default returned the LAST
    complete week while the description said current."""
    provision_user(SUBJECT)
    iso = athlete_today().isocalendar()  # week_review's own calendar
    with use_subject(SUBJECT):
        view = tools.week_review()
    assert view["week"] == f"{iso.year}-W{iso.week:02d}"


def test_week_review_last_sentinel_is_the_previous_complete_week():
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        view = tools.week_review("last")
    _today = athlete_today()  # week_review's own calendar
    last_sunday = _today - dt.timedelta(days=_today.weekday() + 1)
    iso = last_sunday.isocalendar()
    assert view["week"] == f"{iso.year}-W{iso.week:02d}"


def test_activity_detail_exposes_rpe_and_athlete_notes():
    """Regression (MCP review 2026-07): rpe and athlete_notes were on the row
    but never serialized — the athlete's own words were invisible to the coach.

    The row is a SELF-REPORT's, whose own ``rpe`` and notes are the athlete's log (the
    manual transformer's ``data_tier``). It was a Garmin row carrying both, a shape
    production holds only as a copy a superseded self-report left behind, which the reads
    trust only while the raw holds no record (the 2026-10 bug hunt's OD-1, BH-11)."""
    athlete = provision_user(SUBJECT)
    with use_athlete(athlete), open_session() as s:
        raw = RawActivity(
            id=uuid.uuid4(), provider="manual", provider_activity_id="man_notes0001",
            raw_data={}, generated_by="chat", processed=True,
        )
        s.add(raw)
        s.flush()
        s.add(ActivityResult(
            id=uuid.uuid4(), raw_activity_id=raw.id, sport_type=SportType.RUN,
            started_at=dt.datetime.now(dt.UTC) - dt.timedelta(days=1),
            duration_minutes=50, distance_km=8.4, load_score=54.0,
            rpe=4, athlete_notes="legs flat, HR a touch high for easy pace",
            generated_by="chat", data_tier="manual",
        ))

    with use_subject(SUBJECT):
        response = tools.recent_activities(5)
        lines = response["activities"].splitlines()
        row = dict(zip(lines[0].split("\t"), lines[1].split("\t")))
        assert row["rpe"] == "4" and row["rpe_source"] == "athlete_log" and row["has_notes"] == "true"
        detail = tools.activity_detail(row["activity_key"])
    assert detail["rpe"] == 4 and detail["rpe_source"] == "athlete_log"
    assert detail["athlete_notes"] == "legs flat, HR a touch high for easy pace"
    assert "has_notes" not in detail
    assert "stream" not in detail
    assert all(value not in (None, [], {}) for value in detail.values())


def _seed_wellness_with_dip(athlete_id, days: int = 35, unsynced_days: int = 0) -> None:
    """Stable HRV baseline, last 4 seeded days suppressed (the tactical signal).
    ``unsynced_days`` leaves the most recent N days with NO observations —
    the morning-run case where today has not synced yet."""
    from traen.db.models import (
        METRIC_ATTRIBUTES,
        WellnessMetric,
        WellnessObservation,
        WellnessStatus,
    )

    today = dt.date.today()
    with use_athlete(athlete_id), open_session() as s:
        for i in range(days):
            d = today - dt.timedelta(days=days - 1 - i)
            if (today - d).days < unsynced_days:
                continue  # not yet synced
            dip = 12.0 if (today - d).days < 4 + unsynced_days else 0.0
            base = 62.0 + (i % 5) - 2  # gentle deterministic wobble
            for metric, value in (
                (WellnessMetric.OVERNIGHT_HRV, base - dip),
                (WellnessMetric.RESTING_HR, 47.0 + (3.0 if dip else 0.0)),
            ):
                s.add(
                    WellnessObservation(
                        date=d,
                        metric=metric,
                        value=value,
                        unit=METRIC_ATTRIBUTES[metric][0],
                        status=WellnessStatus.OBSERVED,
                        source_kind=METRIC_ATTRIBUTES[metric][1],
                        evidence_tier=METRIC_ATTRIBUTES[metric][2],
                        quality={},
                        source_endpoint="test",
                    )
                )


def test_wellness_default_is_the_compact_summary():
    """Regression (MCP review 2026-07): the default 28-day read returned an
    ~80k-char per-day dump. The default now carries a typed HRV trend signal
    plus a compact pointwise table for the remaining context."""
    athlete = provision_user(SUBJECT)
    _seed_wellness_with_dip(athlete)

    with use_subject(SUBJECT):
        view = tools.wellness(days=14)

    lines = view["metrics"].splitlines()
    assert lines[0].startswith("metric\tlatest\tdate\t")
    hrv = next(line for line in lines if line.startswith("overnight_hrv"))
    cols = dict(zip(lines[0].split("\t"), hrv.split("\t")))
    assert cols["daily_band"].startswith("low")
    assert "consec_dev" not in cols
    assert view["hrv_trend"]["state"] == "concern_candidate"
    assert view["hrv_trend"]["low_streak_days"] >= 3
    assert view["hrv_trend"]["action"] == "corroboration_required"
    assert not any("overnight_hrv" in f for f in view["flags"])
    assert len(str(view)) < 4000  # compact by construction
    assert "days" not in view  # no per-day dump in the default


def test_wellness_detail_returns_per_day_newest_first():
    athlete = provision_user(SUBJECT)
    _seed_wellness_with_dip(athlete)
    with use_subject(SUBJECT):
        view = tools.wellness(days=7, detail=True)
    dates = [d["date"] for d in view["days"]]
    assert dates == sorted(dates, reverse=True)
    assert "baselines" in view["days"][0]


def test_sync_status_distinguishes_stale_from_empty():
    athlete = provision_user(SUBJECT)
    with use_subject(SUBJECT):
        empty = tools.sync_status()
    assert empty["activities"] == 0
    assert "no data has ever synced" in empty["note"]
    # sync_status also carries the COMPLETENESS verdict now (traen.analytics.sync_health),
    # so the coach can tell "the athlete did nothing" from "the data never arrived".
    assert set(empty) == {"today", "iso_week", "timezone", "activities", "note", "ok", "checked_on"}
    assert empty["ok"] is True  # an athlete who never synced has no GAP to report
    # The athlete's calendar, which every date on this surface is on.
    iso = athlete_today().isocalendar()
    assert empty["today"] == athlete_today().isoformat()
    assert empty["iso_week"] == f"{iso.year}-W{iso.week:02d}"
    assert empty["timezone"]

    _seed_run_activity(athlete, dt.date.today() - dt.timedelta(days=1))
    with use_subject(SUBJECT):
        view = tools.sync_status()
    assert view["activities"] == 1
    assert view["latest_activity"] == (dt.date.today() - dt.timedelta(days=1)).isoformat()


def test_wellness_hrv_trend_survives_an_unsynced_today():
    """Review follow-up: a morning read comes BEFORE today's
    HRV syncs. The trend must stay anchored to the newest observed endpoint
    without fabricating another persistence day."""
    athlete = provision_user(SUBJECT)
    _seed_wellness_with_dip(athlete, unsynced_days=1)

    with use_subject(SUBJECT):
        view = tools.wellness(days=14)

    lines = view["metrics"].splitlines()
    hrv = dict(zip(lines[0].split("\t"), next(x for x in lines[1:] if x.startswith("overnight_hrv")).split("\t")))
    assert hrv["date"] == (dt.date.today() - dt.timedelta(days=1)).isoformat()
    assert view["hrv_trend"]["as_of"] == (dt.date.today() - dt.timedelta(days=1)).isoformat()
    assert view["hrv_trend"]["low_streak_days"] >= 3


def test_week_review_reinfers_when_a_sync_link_dangles():
    """Review follow-up: synthetic ids embed week/ordinal/day/slug, so a
    reshape of the week dangles every sync-written link. A dangling link must not
    block inference — otherwise the common 'plan edited after sync' flow
    reproduces the missed+unplanned symptom."""
    athlete = provision_user(SUBJECT)
    # The athlete's calendar: week_review resolves its label through it.
    today = athlete_today()
    monday = today - dt.timedelta(days=today.weekday(), weeks=1)
    iso_week = f"{monday.isocalendar().year}-W{monday.isocalendar().week:02d}"
    # The activity carries a link written against a PREVIOUS plan revision.
    _seed_run_activity(athlete, monday, planned_session_id=f"{iso_week}:3:mon:run:old-title")

    with use_subject(SUBJECT):
        seed_week(
            WEEK_FOR_MATCHING.format(iso_week=iso_week, day="mon"),
            base_revision="new",
            reason="reshaped week",
        )
        view = tools.week_review(iso_week)

    (planned,) = view["planned"]["sessions"]
    assert planned["status"] == "completed" and planned["match_inferred"] is True
    act = view["days"][0]["activities"][0]
    assert "unplanned" not in act
    assert act["session_id"] == planned["session_id"]  # dangling id replaced by the resolving claim
