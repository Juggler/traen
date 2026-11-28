"""A populated threshold surface, for the tests that read every threshold tool at once.

One athlete in Copenhagen, on a clock frozen at a Copenhagen-zoned Wednesday, holding one
anchor in each state the pipeline can put an anchor in, the training that reaches the load
reads, two sessions titled as tests, and a planned week whose sessions target every anchor a
session target may name (the authoring contract's ``of:``):

- ``ftp`` — a 20-min test 130 days old: past its 98-day aging band (``STALENESS_BANDS``), so STALE;
- ``lthr_bike`` — a test 20 days old: current;
- ``threshold_pace`` — a test 10 days old: current;
- ``lthr_run`` — a bare number the athlete said: provisional;
- ``hr_max_run`` — a hill test 30 days old: current;
- ``css`` — a 400/200 five days old: current;
- every other anchor (``hr_max_bike`` among them): nothing on record.

The rows are in the shapes the sync and the declaration write (a candidate inserted
directly is test seeding only, as everywhere in the suite); nothing here is athlete data.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import time_machine

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import week_yaml
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.mcp_calls import mcp_call, mcp_result
from tests.traen.plan_seed import seed_week
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.models import (
    ActivityResult,
    ActivitySplit,
    ActivityStream,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    ProtocolQuality,
)
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import HrSource, LoadBasis, SportType
from traen.schemas.streams import StreamPayload, encode_stream

CPH = ZoneInfo("Europe/Copenhagen")
#: Wednesday 2026-10-14 (2026-W42), midday in Copenhagen — the zone production runs in.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)
TODAY = CLOCK.date()
#: The planned week every target anchor is named in.
NEXT_WEEK = "2026-W43"
NEXT_MONDAY = dt.date(2026, 10, 19)

#: The two sessions titled as tests, by their durable activity_key.
FTP_TEST_KEY = "21000000901"
RUN_TEST_KEY = "21000000902"
FTP_TEST_DAY = TODAY - dt.timedelta(days=130)
RUN_TEST_DAY = TODAY - dt.timedelta(days=10)

#: (sport, anchor, value, unit, days old, source, protocol) — the anchors on record.
ANCHORS: tuple[tuple[AnchorSport, AnchorId, float, str, int, CandidateSourceType, str | None], ...] = (
    (AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", 130, CandidateSourceType.PROTOCOL_TEST, "ftp_20min"),
    (AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, 160.0, "bpm", 20, CandidateSourceType.PROTOCOL_TEST, "ftp_20min"),
    (AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 1000 / 255, "m/s", 10, CandidateSourceType.PROTOCOL_TEST,
     "threshold_pace_30min"),
    (AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, 170.0, "bpm", 3, CandidateSourceType.MANUAL_ENTRY, None),
    (AnchorSport.RUNNING, AnchorId.HR_MAX_RUNNING, 191.0, "bpm", 30, CandidateSourceType.PROTOCOL_TEST,
     "hr_max_running_hill"),
    (AnchorSport.SWIMMING, AnchorId.CSS, 100 / 95, "m/s", 5, CandidateSourceType.PROTOCOL_TEST, "css_400_200"),
)


def mcp(subject: str, name: str, **args) -> dict:
    """One tool call as ``/mcp`` makes it, on the Copenhagen clock."""
    return mcp_call(subject, name, args, clock=CLOCK)


def mcp_raw(subject: str, name: str, **args) -> str:
    """The same call's raw output — the text the athlete's Claude reads, error or not."""
    return mcp_result(subject, name, args, clock=CLOCK).output


def _at(day: dt.date, hour: int) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour, 0), tzinfo=CPH)


def _activity(s, *, key: str, sport: SportType, start: dt.datetime, minutes: int, **fields) -> ActivityResult:
    return add_activity(s, start, sport=sport, minutes=minutes, key=key, **fields)


def _candidates(s) -> None:
    for sport, anchor, value, unit, days, source, protocol in ANCHORS:
        quality = ProtocolQuality.HIGH if source is CandidateSourceType.PROTOCOL_TEST else ProtocolQuality.UNKNOWN
        ref: dict = {"declared_via": "test_fixture"}
        if protocol is not None:
            ref["test_protocol_id"] = protocol
        add_candidate(s, sport, anchor, value, unit, TODAY - dt.timedelta(days=days), source_type=source,
                      derivation_method="test fixture", evidence_ref=ref, protocol_quality=quality)


def _training(s) -> None:
    """Three weeks of rides with power, runs on pace and swims on CSS, and the two tests."""
    for back in range(1, 22):
        day = TODAY - dt.timedelta(days=back)
        if back % 2:
            _activity(
                s, key=f"2100000{back:04d}", sport=SportType.BIKE, start=_at(day, 7), minutes=60, distance_km=30.0,
                avg_power=190, weighted_power=200, avg_hr=135, max_hr=158, hr_source=HrSource.PAIRED_SENSOR,
                load_score=60.0, load_basis=LoadBasis.POWER, intensity_ratio=0.8,
            )
        if back % 3 == 0:
            _activity(
                s, key=f"2200000{back:04d}", sport=SportType.RUN, start=_at(day, 18), minutes=45, distance_km=9.0,
                avg_hr=148, max_hr=165, hr_source=HrSource.PAIRED_SENSOR, load_score=50.0,
                load_basis=LoadBasis.PACE, intensity_ratio=0.85,
            )
        if back % 7 == 2:
            _activity(
                s, key=f"2300000{back:04d}", sport=SportType.SWIM, start=_at(day, 12), minutes=50, distance_km=2.5,
                load_score=40.0, load_basis=LoadBasis.CSS, intensity_ratio=0.85,
            )
    _activity(
        s, key=FTP_TEST_KEY, sport=SportType.BIKE, title="FTP test 20 min", start=_at(FTP_TEST_DAY, 9), minutes=60,
        distance_km=32.0, avg_power=230, weighted_power=245, avg_hr=150, max_hr=171, peak_power_1min=330,
        peak_power_5min=290, peak_power_20min=263, hr_source=HrSource.PAIRED_SENSOR, load_score=80.0,
        load_basis=LoadBasis.POWER, intensity_ratio=0.92,
    )
    run = _activity(
        s, key=RUN_TEST_KEY, sport=SportType.RUN, title="Threshold run test", start=_at(RUN_TEST_DAY, 7),
        minutes=40, distance_km=9.2, avg_hr=166, max_hr=176, hr_source=HrSource.PAIRED_SENSOR, workout_rpe=90,
        load_score=60.0, load_basis=LoadBasis.PACE, intensity_ratio=0.95,
    )
    # A threshold_pace_30min as the watch records it: a 10-min warm-up lap, then 30 min at
    # 4.0 m/s with HR rising 164 -> 174.
    s.add_all([
        ActivitySplit(activity_result_id=run.id, split_order=0, duration_seconds=600, stream_offset_s=0,
                      split_type="warmup"),
        ActivitySplit(activity_result_id=run.id, split_order=1, duration_seconds=1800, stream_offset_s=600,
                      split_type="work", elevation_gain_m=2, elevation_loss_m=2),
    ])
    n = 1800 // 5
    s.add(ActivityStream(
        activity_result_id=run.id, step_s=5, start_ts=run.started_at,
        payload=encode_stream(StreamPayload(step_s=5, pause_masked=True, channels={
            "hr": [120.0] * 120 + [round(164 + 10 * i / (n - 1), 1) for i in range(n)],
            "speed": [2.5] * 120 + [4.0] * n,
        })),
    ))


def _session(*, sid: str, day: str, sport: str, workout_type: str, title: str, of: str, percent: float) -> str:
    return (
        f"  - id: {sid}\n"
        f"    day: {day}\n"
        f"    sport: {sport}\n"
        f"    title: {title}\n"
        "    purpose: test\n"
        "    prescription:\n"
        f"      description: {title}\n"
        "      general_info:\n"
        f"        title: {title}\n"
        f"        workout_type: {workout_type}\n"
        "        estimated_duration_minutes: 50\n"
        "        purpose: test\n"
        "        difficulty: 5\n"
        "      session_structure:\n"
        "        - type: segment\n"
        "          intent: work\n"
        "          name: main\n"
        "          prescription: {mode: time, time_minutes: 50}\n"
        f"          targets: {{intensity: {{percent: {percent}, of: {of}}}}}\n"
    )


#: The planned week: one session per target anchor (the authoring contract's ``of:``).
PLANNED = (
    ("s_tkaplan001", "mon", "bike", "endurance", "Power ride", "ftp", 70.0),
    ("s_tkaplan002", "tue", "run", "easy", "Pace run", "threshold_pace", 75.0),
    ("s_tkaplan003", "wed", "bike", "endurance", "HR ride", "lthr_bike", 75.0),
    ("s_tkaplan004", "thu", "run", "easy", "HR run", "lthr_run", 80.0),
    ("s_tkaplan005", "sat", "swim", "aerobic_endurance", "CSS swim", "css", 90.0),
)


def seed(subject: str):
    """Provision ``subject`` in Copenhagen and seed the whole surface; returns the athlete id."""
    athlete = provision_user(subject)
    with time_machine.travel(CLOCK, tick=False):
        with use_athlete(athlete), open_session() as s:
            set_athlete_timezone(s, "Europe/Copenhagen")
            _candidates(s)
            _training(s)
            s.commit()
        with use_subject(subject):
            seed_week(week_yaml(NEXT_WEEK, [
                _session(sid=sid, day=day, sport=sport, workout_type=workout_type, title=title, of=of, percent=pct)
                for sid, day, sport, workout_type, title, of, pct in PLANNED
            ]))
    return athlete
