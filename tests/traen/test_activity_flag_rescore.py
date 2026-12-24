"""A flag moves the thresholds a recording sets for the days after it, never its own load (WP34, D63; E-S185).

An activity is scored on thresholds from the activities before its day (``scoring_horizon``), so no threshold
its own load is scored on ever rests on it: a flag and an unflag score it alike, and what they move is the
next day's threshold, which ``traen flag`` reports with the command that re-scores those days. Two fixtures,
each the recording a threshold rests on: four strap-less runs whose hardest steady hour sets the provisional
LTHR, and a planned ftp_20min whose effort sets the FTP. Every test runs the real transform over a real
Postgres; only the FIT parse is stubbed. Keys, dates and numbers are invented.
"""

from __future__ import annotations

import datetime as dt
from datetime import timedelta, timezone

import pytest
from sqlalchemy import select

from tests.traen.engines import create_db_engine
from tests.traen.transformers.fit_factory import make_run_fit_data
from traen.db.models import ATHLETE_FLAGGED, ActivityResult, RawActivity
from traen.db.session import session_scope
from traen.memo import analytics_memo
from traen.sync.activity_flags import FlagRequest, UnflagRequest, flag_activity, unflag_activity
from traen.sync.service import SyncService
from traen.transformers.fit_parser import FitData, FitLap, FitRecord, FitSession

#: Five runs; the glitch is the last, so its own day's pool holds them all. The 145 is never among the top
#: three, so no threshold rests on it.
RUN_DAYS = {"9200000001": (dt.date(2026, 5, 1), 160), "9200000002": (dt.date(2026, 5, 8), 158),
            "9200000003": (dt.date(2026, 5, 15), 155), "9200000004": (dt.date(2026, 5, 22), 175),
            "9200000005": (dt.date(2026, 5, 20), 145)}
GLITCH_RUN = "9200000004"
FTP_TEST = "9300000001"
FTP_DAY = dt.date(2026, 6, 10)  # a Wednesday, W24
REASON = "the strap slipped"


def _run_listing(key: str, day: dt.date, hr: int) -> dict:
    return {
        "activityId": int(key), "activityName": "Steady hour", "startTimeGMT": f"{day.isoformat()} 06:30:00",
        "activityType": {"typeKey": "running"}, "duration": 3600.0, "distance": 10800.0,
        "averageHR": float(hr), "maxHR": float(hr + 1),
    }


def _steady_run(avg_hr: int) -> FitData:
    """An hour at 3 m/s with HR within a beat of ``avg_hr``: one steady 20-min window worth ``avg_hr``."""
    return make_run_fit_data(duration_s=3600, distance_m=10800.0, avg_hr=avg_hr, hr_variance=1, speeds=[3.0])


def _ftp_ride() -> FitData:
    """Ten minutes at 150 W, twenty at 300 W, ten at 120 W, each its own lap."""
    start = dt.datetime(2026, 6, 10, 16, 0, tzinfo=timezone.utc)
    parts = ((600, 150, 120), (1200, 300, 165), (600, 120, 115))
    records, laps, t = [], [], 0
    for seconds, watts, hr in parts:
        lap_start = start + timedelta(seconds=t)
        for i in range(seconds):
            records.append(FitRecord(
                timestamp=lap_start + timedelta(seconds=i), hr=hr, power=watts, speed=9.0, cadence=90,
                position=None, altitude=None,
            ))
        laps.append(FitLap(
            start=lap_start, duration_s=seconds, distance_m=9.0 * seconds, avg_hr=hr, max_hr=hr,
            avg_power=watts, avg_cadence=90, trigger="manual",
        ))
        t += seconds
    return FitData(records=records, laps=laps, session=FitSession(
        sport="cycling", total_time_s=t, total_distance_m=9.0 * t,
    ))


_FTP_WEEK = """\
iso_week: "2026-W24"
sessions:
  - id: s_wp34ftpte1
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
        estimated_duration_minutes: 40.0
        difficulty: 9
      session_structure:
        - type: segment
          name: Warm-up
          intent: warmup
          activity: ride
          prescription:
            mode: time
            time_minutes: 10.0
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
        - type: segment
          name: Cool-down
          intent: cooldown
          activity: ride
          prescription:
            mode: time
            time_minutes: 10.0
"""


@pytest.fixture
def engine(monkeypatch):
    fits = {f"fit-{key}".encode(): _steady_run(hr) for key, (_day, hr) in RUN_DAYS.items()}
    fits[f"fit-{FTP_TEST}".encode()] = _ftp_ride()
    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda blob: fits[blob])
    engine = create_db_engine()
    yield engine
    engine.dispose()


def _store(engine, raws: list[RawActivity]) -> None:
    with session_scope(engine) as s:
        s.add_all(raws)
    # One pass, as a first sync: in start order each day reads only the days before it, already written.
    with session_scope(engine) as s:
        assert SyncService(s, match_plan=True).retransform()["transform_failed"] == 0


def _runs(engine) -> None:
    _store(engine, [
        RawActivity(provider="garmin", provider_activity_id=key, raw_data=_run_listing(key, day, hr),
                    fit_data=f"fit-{key}".encode(), generated_by="sync")
        for key, (day, hr) in RUN_DAYS.items()
    ])


def _ftp(engine, seed_coach_db) -> None:
    seed_coach_db(weeks={"2026-W24": _FTP_WEEK})
    _store(engine, [RawActivity(
        provider="garmin", provider_activity_id=FTP_TEST,
        raw_data={"activityId": int(FTP_TEST), "activityName": "FTP test", "startTimeGMT": "2026-06-10 16:00:00",
                  "activityType": {"typeKey": "cycling"}, "duration": 2400.0, "distance": 21600.0,
                  "averageHR": 141.0, "maxHR": 165.0, "averagePower": 218.0},
        detail_data={"summaryDTO": {"directWorkoutRpe": 90}},  # the watch's 9, x 10
        fit_data=f"fit-{FTP_TEST}".encode(), generated_by="sync",
    )])


def _scored(engine, key: str) -> tuple:
    """What a flag may move on the recording itself: its load, HR load, IF and stored zone minutes."""
    with session_scope(engine) as s:
        row = s.execute(
            select(ActivityResult).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider_activity_id == key)
        ).scalar_one()
        return (row.load_score, row.hr_load_score, row.intensity_ratio, row.zone_distribution,
                row.power_zone_distribution, row.load_basis, ATHLETE_FLAGGED in (row.anomalies or []))


def _flag(engine, key: str):
    with session_scope(engine) as s:
        return flag_activity(s, FlagRequest(activity=key, reason=REASON))


def _unflag(engine, key: str):
    with session_scope(engine) as s:
        return unflag_activity(s, UnflagRequest(activity=key))


def test_a_flag_moves_the_next_days_lthr_and_leaves_the_runs_own_load(engine):
    """The glitch is scored on the runs before its day: 158 (median of 160, 158, 155), flagged or not. The
    day after, the provisional LTHR is 160 with it (175, 160, 158) and 158 without it: that is what the flag
    moves, and the command re-scores from that day. The unflag puts back the exact start."""
    _runs(engine)
    start = _scored(engine, GLITCH_RUN)
    assert start[-1] is False and start[2] == pytest.approx(175 / 158, abs=0.01)

    outcome = _flag(engine, GLITCH_RUN)
    flagged = _scored(engine, GLITCH_RUN)
    assert flagged[-1] is True
    assert flagged[:-1] == start[:-1]  # load, HR load, IF and zone minutes: none rested on it
    after = RUN_DAYS[GLITCH_RUN][0] + timedelta(days=1)
    # Today is months later: the 90-day pool is empty then, so only the day after the recording moved.
    assert [(c.as_of, c.anchor, c.before, c.after) for c in outcome.thresholds_changed] == [
        (after, "lthr_run", 160.0, 158.0),
    ]
    assert outcome.retransform_command == f"traen db retransform --since {after.isoformat()}"

    back = _unflag(engine, GLITCH_RUN)
    assert _scored(engine, GLITCH_RUN) == start  # load, HR load, IF and zone minutes, exactly
    assert [(c.as_of, c.anchor, c.before, c.after) for c in back.thresholds_changed] == [
        (after, "lthr_run", 158.0, 160.0),
    ]


def test_a_recording_no_threshold_rests_on_keeps_its_load_exactly(engine):
    """Load case 1: the 145 run is never among the top three, so no threshold rests on it. Its load, HR load,
    IF and zone minutes are the same with and without the flag; only the code is added."""
    _runs(engine)
    quiet = "9200000005"
    start = _scored(engine, quiet)
    outcome = _flag(engine, quiet)
    assert _scored(engine, quiet)[:-1] == start[:-1] and _scored(engine, quiet)[-1] is True
    assert outcome.thresholds_changed == []
    _unflag(engine, quiet)
    assert _scored(engine, quiet) == start


def test_no_cached_answer_serves_the_rescore(engine):
    """Under a request memo warmed before the flag, the flag still reads the next day's thresholds without
    the glitch: ``traen flag`` computes outside any memo (``memo_suspended``)."""
    _runs(engine)
    start = _scored(engine, GLITCH_RUN)
    after = RUN_DAYS[GLITCH_RUN][0] + timedelta(days=1)
    with analytics_memo():
        with session_scope(engine) as s:
            from traen.analytics.zones_view import build_threshold_dict, scoring_horizon

            assert build_threshold_dict(s, as_of=scoring_horizon(after), include_stale=True)["lthr_run"] == 160.0
            build_threshold_dict(s, include_stale=True)
            outcome = flag_activity(s, FlagRequest(activity=GLITCH_RUN, reason=REASON))
        assert [(c.as_of, c.before, c.after) for c in outcome.thresholds_changed] == [(after, 160.0, 158.0)]
        with session_scope(engine) as s:
            unflag_activity(s, UnflagRequest(activity=GLITCH_RUN))
    assert _scored(engine, GLITCH_RUN) == start


def test_a_flagged_ftp_test_takes_the_next_days_ftp_and_was_never_scored_on_it(engine, seed_coach_db):
    """The protocol scan already leaves a flagged test's FTP out (``BLOCKING_ANOMALIES``). The test itself is
    scored on the FTP before its day, none here, so it is off power flagged or not; the day after loses the
    285 W it set. The unflag restores the start exactly."""
    _ftp(engine, seed_coach_db)
    start = _scored(engine, FTP_TEST)
    assert start[5].value != "power" and not start[4], start  # no FTP before the test's day

    outcome = _flag(engine, FTP_TEST)
    flagged = _scored(engine, FTP_TEST)
    assert flagged[-1] is True
    assert flagged[:-1] == start[:-1]
    assert [(c.as_of, c.anchor, c.before, c.after) for c in outcome.thresholds_changed] == [
        (FTP_DAY + timedelta(days=1), "ftp", 285.0, None),
    ]

    _unflag(engine, FTP_TEST)
    assert _scored(engine, FTP_TEST) == start


def test_traen_flag_says_what_moved_names_the_command_and_warns_of_a_declaration(engine, cli_subject):
    """What the operator reads (owner choices 1 and 3): the threshold that moved, the command that would
    re-score the other sessions, and a declaration resting on the recording, which stays as declared.
    The stored row below is sanctioned test seeding of a reviewed declaration's evidence."""
    from typer.testing import CliRunner

    from traen.analytics.threshold_state.declare import display_canonical
    from traen.cli import app
    from traen.db.models import (
        AnchorId,
        AnchorSport,
        CandidateSourceType,
        OutlierStatus,
        ProtocolQuality,
        ThresholdAnchorCandidate,
    )

    _runs(engine)
    with session_scope(engine) as s:
        s.add(ThresholdAnchorCandidate(
            sport=AnchorSport.RUNNING, anchor_id=AnchorId.THRESHOLD_PACE, value=3.6, unit="m/s",
            source_type=CandidateSourceType.PROTOCOL_TEST, source_date=dt.date(2026, 5, 22),
            evidence_ref={"declared_via": "test_review", "activity_keys": [GLITCH_RUN], "self_reported": False},
            protocol_quality=ProtocolQuality.HIGH, outlier_status=OutlierStatus.NONE, sport_specificity_ok=True,
        ))
    day = RUN_DAYS[GLITCH_RUN][0].isoformat()
    after = (RUN_DAYS[GLITCH_RUN][0] + timedelta(days=1)).isoformat()
    assert display_canonical(AnchorId.THRESHOLD_PACE, 3.6) == "4:38 min/km"  # a pace, never m/s
    result = CliRunner().invoke(app, ["flag", GLITCH_RUN, "--reason", REASON])
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[1:] == [
        f"  threshold moved as of {after}: lthr_run 160 bpm -> 158 bpm",
        "  this recording was re-scored; other sessions keep the load they were scored with until "
        f"`traen db retransform --since {after}` re-scores them (add --dry-run first to see what moves); "
        "after an all-out ride, the next sync re-scores the rides around it",
        f"  warning: threshold_pace {display_canonical(AnchorId.THRESHOLD_PACE, 3.6)}, declared on {day} from this "
        "recording, stays as declared",
    ]
    unflagged = CliRunner().invoke(app, ["unflag", GLITCH_RUN])
    assert unflagged.exit_code == 0, unflagged.output
    assert f"  threshold moved as of {after}: lthr_run 158 bpm -> 160 bpm" in unflagged.stdout.splitlines()
    assert "warning" not in unflagged.stdout
