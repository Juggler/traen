"""A threshold candidate and a battery trial are dated on the athlete's calendar (bug hunt WP7).

- **BH-59.** A workout-derived candidate's ``source_date`` (and from it its recency and staleness
  band), the provisional LTHR's, and ``test_review``'s battery trial days were the UTC date of the
  session's start. A session between local midnight and UTC midnight carried one date in
  ``recent_activities`` and ``week_review`` and another here: every early-morning session in
  Copenhagen, every evening one west of UTC.
- **BH-38 (the battery site).** A trial's ``started_at`` was published naive UTC, which an ISO
  reader takes for local time. It carries the athlete's offset now and names the same instant.

Every case is run east of UTC (Copenhagen, +02:00 in early autumn) and west of it (New York,
−04:00), on a clock frozen at a Copenhagen-zoned instant, so a naive ``.astimezone()`` on the path
would read the Copenhagen clock face as UTC rather than agree with it by accident.
"""

from __future__ import annotations

import datetime as dt
import itertools
from zoneinfo import ZoneInfo

import pytest
import time_machine
from sqlalchemy import func, select

from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.threshold_state.battery_review import review_battery
from traen.analytics.threshold_state.candidates import (
    derive_provisional_lthr_candidates,
    derive_workout_candidates,
    load_stored_candidates,
)
from traen.analytics.threshold_state.lthr_review import load_activity_for_review
from traen.analytics.zones_view import normalise_as_of
from traen.db.coach_models import PlanSession, PlanWeek
from traen.db.models import (
    ActivityResult,
    ActivitySplit,
    ActivityStream,
    AnchorId,
    AnchorSport,
    ProtocolQuality,
)
from traen.enums import HrSource, SportType
from traen.schemas.streams import StreamPayload, encode_stream
from traen.timezone import use_athlete_zone

CPH = ZoneInfo("Europe/Copenhagen")
NYC = ZoneInfo("America/New_York")
#: Wednesday 2026-10-14, midday in Copenhagen.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)
_STEP_S = 5
_SEQ = itertools.count()

#: One start per zone, each across the athlete's midnight from UTC's: 22:30Z on 6 October is
#: 00:30 on the 7th in Copenhagen; 01:00Z on 7 October is 21:00 on the 6th in New York.
CASES = {
    "copenhagen": (CPH, dt.datetime(2026, 10, 6, 22, 30), dt.date(2026, 10, 7)),
    "new_york": (NYC, dt.datetime(2026, 10, 7, 1, 0), dt.date(2026, 10, 6)),
}


@pytest.fixture(autouse=True)
def _copenhagen_clock():
    with time_machine.travel(CLOCK, tick=False):
        yield


def _activity(db, started_at: dt.datetime, *, sport: SportType, minutes: int, **fields) -> ActivityResult:
    return add_activity(db, started_at, sport=sport, minutes=minutes, key=f"wp7-date-{next(_SEQ)}", **fields)


def _ftp_test(db, started_at: dt.datetime) -> ActivityResult:
    """A planned ftp_20min ridden at a steady 300 W, linked to its plan session."""
    activity = _activity(db, started_at, sport=SportType.BIKE, minutes=40, workout_rpe=90)
    db.add_all([
        ActivitySplit(activity_result_id=activity.id, split_order=0, duration_seconds=600, stream_offset_s=0,
                      split_type="warmup"),
        ActivitySplit(activity_result_id=activity.id, split_order=1, duration_seconds=1200, stream_offset_s=600,
                      split_type="work"),
        ActivitySplit(activity_result_id=activity.id, split_order=2, duration_seconds=600, stream_offset_s=1800,
                      split_type="cooldown"),
    ])
    power = [150.0] * 120 + [300.0] * 240 + [120.0] * 120
    db.add(ActivityStream(
        activity_result_id=activity.id, step_s=_STEP_S, start_ts=started_at,
        payload=encode_stream(StreamPayload(step_s=_STEP_S, channels={"power": power}, pause_masked=True)),
    ))
    week = PlanWeek(iso_week="2026-W41", revision=1)
    db.add(week)
    db.flush()
    db.add(PlanSession(
        id="s_0000000a07", iso_week=week.iso_week, ordinal=0, day="wed", sport="bike", title="FTP test",
        purpose="refresh anchor",
        prescription={"general_info": {"workout_type": "test", "test_protocol_id": "ftp_20min"},
                      "session_structure": []},
        revision=1,
    ))
    activity.planned_session_id = "s_0000000a07"
    db.flush()
    return activity


@pytest.mark.parametrize("zone, started_at, local_day", CASES.values(), ids=CASES.keys())
def test_a_workout_derived_candidate_is_dated_on_the_athletes_day(db_session, zone, started_at, local_day):
    """The candidate's date is the day the test was ridden on the athlete's calendar, and its
    recency is measured from the same horizon day as a stored candidate's — so a derived and a
    declared result of one day stand level in selection."""
    with use_athlete_zone(zone):
        _ftp_test(db_session, started_at)
        add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 280.0, "W", local_day,
                      protocol_quality=ProtocolQuality.ACCEPTABLE)
        db_session.flush()
        as_of = normalise_as_of(dt.date(2026, 10, 14))
        (derived,) = derive_workout_candidates(db_session, AnchorSport.CYCLING, as_of)
        (stored,) = load_stored_candidates(db_session, AnchorSport.CYCLING, [AnchorId.FTP], as_of)

    assert derived.source_date == local_day
    assert derived.recency_days == stored.recency_days
    assert derived.staleness_band == stored.staleness_band


def _steady_run(db, started_at: dt.datetime, bpm: float) -> None:
    """A 45-min run held at ``bpm`` (±1) from a paired strap — a session the provisional LTHR reads."""
    hr = [bpm + (1.0 if i % 2 else -1.0) for i in range(45 * 60 // _STEP_S)]
    activity = _activity(db, started_at, sport=SportType.RUN, minutes=45, avg_hr=round(bpm), max_hr=round(bpm) + 1,
                         hr_source=HrSource.PAIRED_SENSOR)
    db.add(ActivityStream(
        activity_result_id=activity.id, step_s=_STEP_S, start_ts=started_at,
        payload=encode_stream(StreamPayload(step_s=_STEP_S, channels={"hr": hr}, pause_masked=True)),
    ))
    db.flush()


@pytest.mark.parametrize("zone, started_at, local_day", CASES.values(), ids=CASES.keys())
def test_a_provisional_lthr_is_dated_on_the_athletes_day(db_session, zone, started_at, local_day):
    """The provisional LTHR is dated by the newest session it rests on, on the athlete's calendar."""
    with use_athlete_zone(zone):
        for days_back, bpm in ((0, 166.0), (5, 165.0), (10, 164.0)):
            _steady_run(db_session, started_at - dt.timedelta(days=days_back), bpm)
        (candidate,) = derive_provisional_lthr_candidates(
            db_session, AnchorSport.RUNNING, normalise_as_of(dt.date(2026, 10, 14)), stored_anchor_ids=frozenset(),
        )
    assert candidate.source_date == local_day


# ── the battery ───────────────────────────────────────────────────────────────


def _cp_trial(db, started_at: dt.datetime, duration_s: int, watts: float, *, rpe: int | None = 9) -> ActivityResult:
    activity = _activity(db, started_at, sport=SportType.BIKE, minutes=30,
                         workout_rpe=rpe * 10 if rpe is not None else None)
    db.add_all([
        ActivitySplit(activity_result_id=activity.id, split_order=0, duration_seconds=600, stream_offset_s=0,
                      split_type="warmup"),
        ActivitySplit(activity_result_id=activity.id, split_order=1, duration_seconds=duration_s,
                      stream_offset_s=600, split_type="work"),
    ])
    power = [120.0] * 120 + [watts] * (duration_s // _STEP_S)
    db.add(ActivityStream(
        activity_result_id=activity.id, step_s=_STEP_S, start_ts=started_at,
        payload=encode_stream(StreamPayload(step_s=_STEP_S, channels={"power": power}, pause_masked=True)),
    ))
    db.flush()
    return load_activity_for_review(db, str(activity.id))


def _battery(db, first: dt.datetime, *, rpes=(9, 9, 9)) -> list[ActivityResult]:
    trials = ((180, 380.0), (300, 350.0), (720, 310.0))
    return [
        _cp_trial(db, first + dt.timedelta(days=3 * i), duration_s, watts, rpe=rpe)
        for i, ((duration_s, watts), rpe) in enumerate(zip(trials, rpes, strict=True))
    ]


@pytest.mark.parametrize("zone, started_at, local_day", CASES.values(), ids=CASES.keys())
def test_battery_trials_fall_on_the_athletes_days_with_an_aware_start(db_session, zone, started_at, local_day):
    with use_athlete_zone(zone):
        evidence = review_battery(db_session, _battery(db_session, started_at), "cp_multi_trial")

    assert evidence.usable, evidence.refusals
    days = [local_day + dt.timedelta(days=3 * i) for i in range(3)]
    assert [t.date for t in evidence.trials] == days
    offset = started_at.replace(tzinfo=dt.UTC).astimezone(zone).utcoffset()
    for i, trial in enumerate(evidence.trials):
        assert trial.started_at.utcoffset() == offset
        assert trial.started_at == (started_at + dt.timedelta(days=3 * i)).replace(tzinfo=dt.UTC)
    assert f"3 min {days[0].isoformat()}: 380 W" in evidence.evidence_summary()
    # Spacing is measured between instants, which no calendar moves.
    assert evidence.spacing == {"separations_hours": [72.0, 72.0], "span_days": 6.0}


def _local_day(instant: dt.datetime, zone: ZoneInfo) -> dt.date:
    """A stored naive-UTC instant's day in ``zone``, by the standard library alone."""
    return instant.replace(tzinfo=dt.UTC).astimezone(zone).date()


@pytest.mark.parametrize("zone, started_at, local_day", CASES.values(), ids=CASES.keys())
def test_a_battery_refusal_names_the_trial_by_the_athletes_day(db_session, zone, started_at, local_day):
    second_start = started_at + dt.timedelta(hours=20)
    with use_athlete_zone(zone):
        evidence = review_battery(db_session, _battery(db_session, started_at, rpes=(9, None, 9)), "cp_multi_trial")
        close = review_battery(
            db_session,
            [_cp_trial(db_session, started_at, 180, 380.0),
             _cp_trial(db_session, second_start, 300, 350.0),
             _cp_trial(db_session, started_at + dt.timedelta(days=6), 720, 310.0)],
            "cp_multi_trial",
        )

    unrated = (local_day + dt.timedelta(days=3)).isoformat()
    assert any(f"RPE 8 on the 5 min trial ({unrated})" in r for r in evidence.refusals), evidence.refusals
    # 20 h after a start across the athlete's midnight from UTC's: the two dates differ on one
    # calendar and agree on the other, in opposite ways east and west of UTC. Where they agree on
    # the athlete's, each trial is named by its local start too.
    first, second = local_day.isoformat(), _local_day(second_start, zone).isoformat()
    if first == second:
        first, second = (
            f"{first} {instant.replace(tzinfo=dt.UTC).astimezone(zone):%H:%M}" for instant in (started_at, second_start)
        )
    assert any(
        f"the 5 min trial ({second}) came 20 h after the 3 min trial ({first})" in r for r in close.refusals
    ), close.refusals


def test_the_published_trial_start_reads_back_as_the_stored_instant(db_session):
    """The trial's start as ``test_review`` serializes it: ISO with the athlete's offset, which a
    reader parses to the stored instant instead of taking a UTC clock face for local time."""
    with use_athlete_zone(CPH):
        evidence = review_battery(
            db_session, _battery(db_session, dt.datetime(2026, 9, 1, 5, 30)), "cp_multi_trial"
        )
    block = evidence.model_dump(mode="json")
    first = block["trials"][0]
    assert first["started_at"] == "2026-09-01T07:30:00+02:00"
    assert dt.datetime.fromisoformat(first["started_at"]) == dt.datetime(2026, 9, 1, 5, 30, tzinfo=dt.UTC)
    assert first["date"] == "2026-09-01"
    stored = db_session.execute(select(func.min(ActivityResult.started_at))).scalar_one()
    assert stored == dt.datetime(2026, 9, 1, 5, 30)  # the store keeps naive UTC; only the read converts
