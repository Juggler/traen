"""An athlete whose every page reads threshold evidence on many days (WP19).

The request-read tests build Today, Week, Session, Activity and Stats (with the threshold
history) on this athlete, with and without the request memo, and count statements. So the
fixture holds what makes a threshold read expensive and what makes a batched read risky:

- explicit protocol tests in and out of the 90-day windows: an FTP test on 2026-06-10
  (in today's window), one on 2026-02-04 (outside it, inside the window of the 2026-03-01
  replay day), a run threshold test on 2026-07-01 (an own day of Today's week);
- the run test admitted by the athlete's post-session record alone (no watch rating), and an
  FTP test on 2026-06-24 the athlete flagged as a glitch (refused as evidence);
- a stored FTP declared on 2026-06-10, the same day as the derived one;
- matched sessions on ``own_days`` of the current week and on three days of the two before;
- no stored LTHR, so the provisional LTHR is read out of ordinary sessions with HR streams;
- ``replay_days`` extra stored FTPs, each a day the threshold history replays on.

Everything sits around :data:`TODAY` (a Friday); a test pins the clock with
``time_machine`` at :data:`NOW`. Not a test module: it defines no ``test_*`` function.
"""

from __future__ import annotations

import datetime as dt
import uuid

from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from traen.db.models import (
    ATHLETE_FLAGGED,
    ActivityResult,
    ActivitySplit,
    ActivityStream,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
)
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.enums import SportType
from traen.schemas.streams import StreamPayload, encode_stream

TODAY = dt.date(2026, 7, 3)  # Friday of 2026-W27
NOW = dt.datetime(2026, 7, 3, 18, 0, tzinfo=dt.UTC)
CURRENT_WEEK = "2026-W27"
STEP_S = 5

#: The current week's sessions by weekday: (session id, sport, kind). ``own_days`` picks
#: which of the past ones were done. Wednesday is the run threshold test.
_W27 = {
    "mon": ("s_wp19w27mon", "run", "easy"),
    "tue": ("s_wp19w27tue", "bike", "easy"),
    "wed": ("s_wp19w27wed", "run", "threshold_pace_30min"),
    "thu": ("s_wp19w27thu", "run", "easy"),
    "sat": ("s_wp19w27sat", "bike", "easy"),
}
#: The day of every key above in the current week.
W27_DAYS = {day: dt.date(2026, 6, 29) + dt.timedelta(days=i)
            for i, day in enumerate(("mon", "tue", "wed", "thu", "fri", "sat", "sun"))}
_OTHER_WEEKS = {
    "2026-W06": [("s_wp19w06wed", "wed", "bike", "ftp_20min")],
    "2026-W24": [("s_wp19w24wed", "wed", "bike", "ftp_20min")],
    "2026-W25": [("s_wp19w25mon", "mon", "run", "easy"), ("s_wp19w25wed", "wed", "bike", "easy")],
    "2026-W26": [("s_wp19w26mon", "mon", "run", "easy"), ("s_wp19w26wed", "wed", "bike", "ftp_20min")],
    "2026-W28": [("s_wp19w28tue", "tue", "run", "easy")],
}
#: Provider keys of the activities a test opens by key.
FTP_IN_WINDOW_KEY = "wp19-ftp-0610"
RUN_TEST_KEY = "wp19-run-0701"
FLAGGED_KEY = "wp19-ftp-0624"
#: Sessions a test opens: the report-admitted run test and a matched easy run of W26.
RUN_TEST_SESSION = "s_wp19w27wed"
W26_RUN_SESSION = "s_wp19w26mon"


def _session_yaml(sid: str, day: str, sport: str, kind: str) -> str:
    activity = {"run": "run", "bike": "ride"}[sport]
    if kind == "easy":
        info = f"workout_type: {'easy' if sport == 'run' else 'endurance'}"
        steps = [("Main", "work", 45.0, 3, 4)]
    else:
        info = f"workout_type: test, test_protocol_id: {kind}"
        main = 30.0 if sport == "run" else 20.0
        steps = [("Warm-up", "warmup", 10.0, 2, 3), ("Test", "work", main, 9, 10),
                 ("Cool-down", "cooldown", 10.0, 2, 3)]
    minutes = sum(step[2] for step in steps)
    structure = "".join(
        f"        - {{type: segment, name: {name}, intent: {intent}, activity: {activity}, "
        f"prescription: {{mode: time, time_minutes: {length}}}, targets: {{rpe: {{min: {lo}, max: {hi}}}}}}}\n"
        for name, intent, length, lo, hi in steps
    )
    return (
        f"  - id: {sid}\n    day: {day}\n    sport: {sport}\n    title: \"{kind} {sport} {day}\"\n"
        f"    purpose: fixture\n    prescription:\n      description: fixture session\n"
        f"      general_info: {{title: x, purpose: y, {info}, estimated_duration_minutes: {minutes}, "
        f"difficulty: 5}}\n      session_structure:\n{structure}"
    )


def _week_yaml(iso: str, sessions: list[tuple[str, str, str, str]]) -> str:
    return f'iso_week: "{iso}"\nsessions:\n' + "".join(_session_yaml(*s) for s in sessions)


#: The plan's macro: an athlete profile, so Stats builds the Profile on its own horizon.
PLAN_YAML = """athlete_profile:
  name: "Fixture Athlete"
  descriptor: "Triathlete"
  weight_kg: 72
  sports: ["run", "bike", "swim"]
goal_races: []
blocks: []
"""


def week_yamls() -> dict[str, str]:
    weeks = {iso: _week_yaml(iso, rows) for iso, rows in _OTHER_WEEKS.items()}
    weeks[CURRENT_WEEK] = _week_yaml(CURRENT_WEEK, [(sid, day, sport, kind)
                                                    for day, (sid, sport, kind) in _W27.items()])
    return weeks


#: Ids are named after the provider key, so two builds of the fixture serialise alike.
_IDS = uuid.UUID("5e1f0019-0000-4000-8000-000000000000")


def activity_id(key: str) -> uuid.UUID:
    """The id of the activity seeded under the provider key ``key``."""
    return uuid.uuid5(_IDS, key)


def _activity(db, *, key: str, sport: SportType, day: dt.date, sid: str | None, minutes: int,
              avg_hr: int | None, workout_rpe: int | None = None, anomalies: list[str] | None = None,
              hour: int = 7) -> ActivityResult:
    return add_activity(
        db, dt.datetime.combine(day, dt.time(hour), dt.UTC), sport=sport, minutes=minutes, key=key,
        raw_data={"activityId": key, "activityType": {"typeKey": "indoor_cycling"}}, generated_by="test",
        raw_fields={"id": uuid.uuid5(_IDS, f"raw:{key}")}, id=activity_id(key), planned_session_id=sid,
        distance_km=10.0, avg_hr=avg_hr, load_score=50.0, workout_rpe=workout_rpe, anomalies=anomalies,
    )


def _easy(db, *, key: str, sport: SportType, day: dt.date, sid: str | None, hr: float) -> None:
    """A 45-minute session at a steady HR, with the stream the provisional LTHR reads."""
    activity = _activity(db, key=key, sport=sport, day=day, sid=sid, minutes=45, avg_hr=round(hr))
    samples = 45 * 60 // STEP_S
    db.add(ActivityStream(activity_result_id=activity.id, step_s=STEP_S, start_ts=activity.started_at,
                          payload=encode_stream(StreamPayload(step_s=STEP_S, channels={"hr": [hr] * samples}))))


def _test(db, *, key: str, sport: SportType, day: dt.date, sid: str, value: float,
          workout_rpe: int | None = 90, anomalies: list[str] | None = None) -> ActivityResult:
    """One explicit protocol test: a 10-minute warm-up lap, the work lap, a 10-minute cool-down."""
    main = 1800 if sport == SportType.RUN else 1200
    channel = "speed" if sport == SportType.RUN else "power"
    activity = _activity(db, key=key, sport=sport, day=day, sid=sid, minutes=(main + 1200) // 60,
                         avg_hr=165, workout_rpe=workout_rpe, anomalies=anomalies, hour=17)
    for order, (length, offset, kind) in enumerate([(600, 0, "warmup"), (main, 600, "work"),
                                                     (600, 600 + main, "cooldown")]):
        db.add(ActivitySplit(activity_result_id=activity.id, split_order=order, duration_seconds=length,
                             stream_offset_s=offset, split_type=kind, elevation_gain_m=0, elevation_loss_m=0))
    output = [value * 0.5] * (600 // STEP_S) + [value] * (main // STEP_S) + [value * 0.4] * (600 // STEP_S)
    db.add(ActivityStream(
        activity_result_id=activity.id, step_s=STEP_S, start_ts=activity.started_at,
        payload=encode_stream(StreamPayload(step_s=STEP_S, channels={channel: output, "hr": [165.0] * len(output)})),
    ))
    db.flush()
    return activity


def _stored(db, anchor_id: AnchorId, sport: AnchorSport, value: float, unit: str, day: dt.date,
            source: CandidateSourceType = CandidateSourceType.PROTOCOL_TEST) -> None:
    add_candidate(db, sport, anchor_id, value, unit, day, source_type=source)


def seed(seed_coach_db, *, own_days: tuple[str, ...] = ("mon", "tue", "wed", "thu"), replay_days: int = 0) -> None:
    """Seed the default athlete: the plan, the tests, the ordinary sessions and the stored
    evidence, then :func:`add_own_days` and :func:`add_replay_days`."""
    seed_coach_db(plan_yaml=PLAN_YAML, weeks=week_yamls())
    with open_session() as db:
        # Protocol tests: in and out of today's 90-day window, and one the athlete flagged.
        _test(db, key="wp19-ftp-0204", sport=SportType.BIKE, day=dt.date(2026, 2, 4), sid="s_wp19w06wed", value=270.0)
        _test(db, key=FTP_IN_WINDOW_KEY, sport=SportType.BIKE, day=dt.date(2026, 6, 10), sid="s_wp19w24wed",
              value=280.0)
        _test(db, key=FLAGGED_KEY, sport=SportType.BIKE, day=dt.date(2026, 6, 24), sid="s_wp19w26wed", value=400.0,
              anomalies=[ATHLETE_FLAGGED])
        # Ordinary sessions of the two weeks before: own days of Stats and the Week page.
        _easy(db, key="wp19-run-0615", sport=SportType.RUN, day=dt.date(2026, 6, 15), sid="s_wp19w25mon", hr=150.0)
        _easy(db, key="wp19-bike-0617", sport=SportType.BIKE, day=dt.date(2026, 6, 17), sid="s_wp19w25wed", hr=140.0)
        _easy(db, key="wp19-run-0622", sport=SportType.RUN, day=dt.date(2026, 6, 22), sid=W26_RUN_SESSION, hr=152.0)
        # Unplanned sessions: more pool for the provisional LTHR.
        _easy(db, key="wp19-run-0520", sport=SportType.RUN, day=dt.date(2026, 5, 20), sid=None, hr=151.0)
        _easy(db, key="wp19-bike-0521", sport=SportType.BIKE, day=dt.date(2026, 5, 21), sid=None, hr=141.0)
        _easy(db, key="wp19-bike-0525", sport=SportType.BIKE, day=dt.date(2026, 5, 25), sid=None, hr=142.0)
        # Stored evidence: FTP declared the day the in-window test was ridden, older FTPs, a pace, a CSS.
        _stored(db, AnchorId.FTP, AnchorSport.CYCLING, 262.0, "W", dt.date(2026, 6, 10))
        _stored(db, AnchorId.FTP, AnchorSport.CYCLING, 255.0, "W", dt.date(2026, 3, 1))
        _stored(db, AnchorId.FTP, AnchorSport.CYCLING, 240.0, "W", dt.date(2025, 11, 20))
        _stored(db, AnchorId.THRESHOLD_PACE, AnchorSport.RUNNING, 3.9, "m/s", dt.date(2026, 4, 15),
                CandidateSourceType.MANUAL_ENTRY)
        _stored(db, AnchorId.CSS, AnchorSport.SWIMMING, 1.25, "m/s", dt.date(2026, 5, 20))
    add_own_days(own_days)
    add_replay_days(replay_days)


def add_own_days(days: tuple[str, ...]) -> None:
    """The current week's sessions done on ``days`` (``mon``..``thu``; Wednesday is the run
    test, which carries no watch rating: the athlete's post-session record admits it)."""
    with open_session() as db:
        for day in days:
            sid, sport, kind = _W27[day]
            if kind == "easy":
                _easy(db, key=f"wp19-{day}", sport=SportType(sport), day=W27_DAYS[day], sid=sid, hr=149.0)
                continue
            run = _test(db, key=RUN_TEST_KEY, sport=SportType.RUN, day=W27_DAYS[day], sid=sid, value=4.1,
                        workout_rpe=None)
            db.add(SessionReport(raw_activity_id=run.raw_activity_id, session_rpe=9, source="dashboard",
                                 updated_by="athlete", created_at=NOW, updated_at=NOW))


def add_replay_days(count: int, *, first: int = 0) -> None:
    """``count`` stored FTPs, a day apart from 2026-02-10 (+ ``first`` days): each a day the
    threshold history replays the selection on, with the 2026-02-04 test in its window."""
    with open_session() as db:
        for index in range(first, first + count):
            _stored(db, AnchorId.FTP, AnchorSport.CYCLING, 245.0 + index, "W",
                    dt.date(2026, 2, 10) + dt.timedelta(days=index))
