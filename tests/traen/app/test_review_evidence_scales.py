"""``test_review`` publishes the athlete's effort and the battery's starts on the athlete's terms
(bug hunt WP7).

- **BH-42 (``test_review``'s half).** The review evidence published the watch's raw device
  encodings, ``workout_rpe`` on 10-100 and ``feel`` on 0-100, beside a resolved 1-10 RPE: a watch
  RPE of 9 read ``workout_rpe: 90`` next to ``resolved_rpe: 9.0``, and a feel of 4 read ``feel: 75``.
  It publishes the one resolution every read uses now (``efficiency.resolve_effort``, OD-1): the
  RPE with its source, the watch's own figure beside it when the athlete's differs, and the feel on
  1-5 with its source.
- **BH-38 (the battery site).** A battery trial's ``started_at`` was naive UTC, which an ISO reader
  takes for the athlete's local time. It carries the athlete's offset now.

Driven through the handler ``/mcp`` runs (``build_specs(subject, caller="mcp")``), on a clock frozen at
a Copenhagen-zoned instant, for an athlete whose stored zone is Copenhagen. The device rows are in the
census's shape: the watch's prompt ×10 in ``workout_rpe``, its feel on the 0-100 grid in steps of 25,
the row's own ``rpe`` empty.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.mcp_calls import mcp_call
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, ActivitySplit, ActivityStream
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import HrSource, SportType
from traen.schemas.streams import StreamPayload, encode_stream

SUBJECT = "review-scales@example.invalid"
CPH = ZoneInfo("Europe/Copenhagen")
#: Wednesday 2026-10-14, midday in Copenhagen — the zone production runs in.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)
RUN_KEY = "21000000701"
SWIM_KEY = "21000000702"


def _mcp(name: str, **args) -> dict:
    return mcp_call(SUBJECT, name, args, clock=CLOCK)


def _named(payload, word: str, path: str = "") -> list[tuple[str, float]]:
    """Every numeric value anywhere in ``payload`` whose key names ``word``."""
    found: list[tuple[str, float]] = []
    if isinstance(payload, dict):
        for key, value in payload.items():
            here = f"{path}.{key}" if path else key
            if word in key and isinstance(value, (int, float)) and not isinstance(value, bool):
                found.append((here, value))
            found += _named(value, word, here)
    elif isinstance(payload, list):
        for i, value in enumerate(payload):
            found += _named(value, word, f"{path}[{i}]")
    return found


@pytest.fixture
def athlete():
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
        s.commit()
    return athlete_id


def _device_row(s, key: str, sport: SportType, started_at: dt.datetime, minutes: int) -> ActivityResult:
    return add_activity(
        s, started_at, sport=sport, minutes=minutes, key=key, hr_source=HrSource.PAIRED_SENSOR,
        workout_rpe=90, feel=75,  # the watch's RPE 9 (x 10) and feel 4 (0-100, steps of 25); rpe empty
    )


def _seed_run_test(athlete_id) -> None:
    """A threshold_pace_30min: a 10-min warm-up lap, then 30 min at 4.0 m/s with HR rising 164 -> 174."""
    with use_athlete(athlete_id), open_session() as s:
        run = _device_row(s, RUN_KEY, SportType.RUN, dt.datetime(2026, 10, 13, 5, 30), 40)
        s.add_all([
            ActivitySplit(activity_result_id=run.id, split_order=0, duration_seconds=600, stream_offset_s=0,
                          split_type="warmup"),
            ActivitySplit(activity_result_id=run.id, split_order=1, duration_seconds=1800, stream_offset_s=600,
                          split_type="work", elevation_gain_m=2, elevation_loss_m=2),
        ])
        n = 1800 // 5
        channels = {
            "hr": [120.0] * 120 + [round(164 + 10 * i / (n - 1), 1) for i in range(n)],
            "speed": [2.5] * 120 + [4.0] * n,
        }
        s.add(ActivityStream(
            activity_result_id=run.id, step_s=5, start_ts=run.started_at,
            payload=encode_stream(StreamPayload(step_s=5, channels=channels, pause_masked=True)),
        ))
        s.commit()


def _seed_css_test(athlete_id) -> None:
    """A css_400_200: warm-up, the 400 m in 368 s, 12 min of recovery, the 200 m in 168 s, cool-down."""
    with use_athlete(athlete_id), open_session() as s:
        swim = _device_row(s, SWIM_KEY, SportType.SWIM, dt.datetime(2026, 10, 12, 16, 0), 45)
        laps = ((0, 900, 800.0, "warmup"), (1000, 368, 400.0, "work"), (1400, 600, 300.0, "recovery"),
                (2100, 168, 200.0, "work"), (2300, 300, 300.0, "cooldown"))
        for order, (offset, seconds, metres, kind) in enumerate(laps):
            s.add(ActivitySplit(
                activity_result_id=swim.id, split_order=order, duration_seconds=seconds, stream_offset_s=offset,
                distance_meters=metres, split_type=kind,
            ))
        s.commit()


def _assert_on_the_athletes_scales(evidence: dict) -> None:
    rpes = _named(evidence, "rpe")
    assert rpes and all(v <= 10 for _k, v in rpes), rpes
    feels = _named(evidence, "feel")
    assert feels and all(1 <= v <= 5 for _k, v in feels), feels
    assert "workout_rpe" not in evidence and "rpe" not in evidence  # the raw columns are not served


def test_the_review_publishes_the_watchs_rating_on_the_athletes_scales(athlete):
    _seed_run_test(athlete)
    review = _mcp("test_review", activity_key=RUN_KEY, protocol="threshold_pace_30min")

    assert set(review["anchors"]) == {"threshold_pace", "lthr_run"}
    for evidence in review["anchors"].values():
        assert (evidence["resolved_rpe"], evidence["resolved_rpe_source"]) == (9.0, "watch")
        assert (evidence["feel"], evidence["feel_source"]) == (4, "watch")
        assert "watch_rpe" not in evidence  # the watch's figure IS the rating
        _assert_on_the_athletes_scales(evidence)
    assert review["usable_anchors"] == ["threshold_pace", "lthr_run"]


def test_the_athletes_record_wins_and_the_watch_stays_beside_it(athlete):
    _seed_run_test(athlete)
    recorded = _mcp("record_session_report", activity_key=RUN_KEY, report={"session_rpe": 8, "feel": 3})
    assert recorded["recorded"] is True

    review = _mcp("test_review", activity_key=RUN_KEY, protocol="threshold_pace_30min")
    for evidence in review["anchors"].values():
        assert (evidence["resolved_rpe"], evidence["resolved_rpe_source"]) == (8.0, "athlete")
        assert evidence["watch_rpe"] == 9.0
        assert (evidence["feel"], evidence["feel_source"]) == (3, "athlete")
        _assert_on_the_athletes_scales(evidence)


def test_the_css_review_publishes_the_same_scales(athlete):
    _seed_css_test(athlete)
    review = _mcp("test_review", activity_key=SWIM_KEY, protocol="css_400_200")

    css = review["anchors"]["css"]
    assert css["usable"] is True, css["refusals"]
    assert (css["resolved_rpe"], css["resolved_rpe_source"]) == (9.0, "watch")
    assert (css["feel"], css["feel_source"]) == (4, "watch")
    _assert_on_the_athletes_scales(css)


#: The battery's first trial, stored naive UTC: 22:30Z — half past midnight the next day in Copenhagen.
_FIRST_TRIAL = dt.datetime(2026, 9, 28, 22, 30)


def _seed_cp_battery(athlete_id) -> list[str]:
    """Three trials three days apart, each at 22:30Z."""
    keys = []
    with use_athlete(athlete_id), open_session() as s:
        for i, (duration_s, watts) in enumerate(((180, 380.0), (300, 350.0), (720, 310.0))):
            key = f"2100000071{i}"
            ride = _device_row(s, key, SportType.BIKE, _FIRST_TRIAL + dt.timedelta(days=3 * i), 30)
            s.add_all([
                ActivitySplit(activity_result_id=ride.id, split_order=0, duration_seconds=600, stream_offset_s=0,
                              split_type="warmup"),
                ActivitySplit(activity_result_id=ride.id, split_order=1, duration_seconds=duration_s,
                              stream_offset_s=600, split_type="work"),
            ])
            s.add(ActivityStream(
                activity_result_id=ride.id, step_s=5, start_ts=ride.started_at,
                payload=encode_stream(StreamPayload(
                    step_s=5, channels={"power": [120.0] * 120 + [watts] * (duration_s // 5)}, pause_masked=True,
                )),
            ))
            keys.append(key)
        s.commit()
    return keys


def test_a_battery_trials_start_is_published_with_the_athletes_offset(athlete):
    keys = _seed_cp_battery(athlete)
    review = _mcp("test_review", activity_key=None, protocol="cp_multi_trial", activity_keys=keys)

    trials = review["battery"]["trials"]
    assert [t["date"] for t in trials] == ["2026-09-29", "2026-10-02", "2026-10-05"]
    for i, trial in enumerate(trials):
        assert trial["started_at"].endswith("+02:00"), trial["started_at"]
        stored = (_FIRST_TRIAL + dt.timedelta(days=3 * i)).replace(tzinfo=dt.UTC)
        assert dt.datetime.fromisoformat(trial["started_at"]) == stored
        assert (trial["resolved_rpe"], trial["resolved_rpe_source"]) == (9.0, "watch")
    rpes = _named(review["battery"], "rpe")
    assert rpes and all(v <= 10 for _k, v in rpes), rpes
