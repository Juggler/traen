"""Activities that are threshold evidence, for the selection pipeline's tests and the readers that sit
on it. Made-up rows only, built through ``activity_fixtures``; a candidate row itself comes from
``candidate_fixtures``.

- ``hr_session`` / ``steady_series``: ordinary sessions dated against ``LTHR_AS_OF``, the provisional
  LTHR's input (``derive_lthr`` reads it; ``seed_wrist_runs`` is the three-session minimum).
- ``css_swim`` / ``cp_battery``: reviewed protocol tests on ``DAY1``, laps and streams the reviews read
  (``review_activity``, ``add_lap``, ``add_stream`` and ``reload_for_review`` build any other).
- ``protocol_activity``: a planned protocol test with its stream, the workout candidates' input.
"""

from __future__ import annotations

import itertools
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from tests.traen.activity_fixtures import add_activity, add_raw
from traen.analytics.threshold_state.candidates import derive_provisional_lthr_candidates
from traen.analytics.threshold_state.lthr_review import load_activity_for_review
from traen.analytics.threshold_state.models import AnchorCandidate, AnchorId
from traen.analytics.threshold_state.models import AnchorSport as PA
from traen.db.coach_models import PlanSession, PlanWeek
from traen.db.models import ActivityResult, ActivitySplit, ActivityStream
from traen.enums import HrSource, SportType
from traen.schemas.streams import StreamPayload, encode_stream

STEP_S = 5
#: The provisional LTHR's day: ``hr_session`` dates its sessions ``days_ago`` before it.
LTHR_AS_OF = datetime(2026, 9, 3, 23, 59, 59)
#: The reviewed tests' first day.
DAY1 = datetime(2026, 9, 1, 8, 0, tzinfo=timezone.utc)


# ── ordinary sessions with a steady HR block: the provisional LTHR ──────────


def steady_series(steady_bpm: float, steady_minutes: int) -> list[float]:
    """10 min warm-up rising to the block, the steady block (±1 bpm wobble), 5 min down."""
    warmup = [steady_bpm * (0.7 + 0.25 * i / (600 // STEP_S)) for i in range(600 // STEP_S)]
    block = [steady_bpm + (1.0 if i % 2 else -1.0) for i in range(steady_minutes * 60 // STEP_S)]
    cooldown = [steady_bpm * 0.7] * (300 // STEP_S)
    return warmup + block + cooldown


def hr_session(
    db,
    *,
    sport: SportType = SportType.RUN,
    days_ago: int = 7,
    hr: list[float | None],
    hr_source: HrSource | None = HrSource.WRIST_OPTICAL,
    anomalies: list[str] | None = None,
    stream: bool = True,
    duration_minutes: int | None = None,
) -> ActivityResult:
    started = LTHR_AS_OF.replace(hour=7, minute=0, second=0) - timedelta(days=days_ago)
    valid = [v for v in hr if v is not None and v > 0]
    activity = add_activity(
        db, started, sport=sport, provider="test",
        minutes=duration_minutes if duration_minutes is not None else len(hr) * STEP_S // 60,
        avg_hr=round(sum(valid) / len(valid)) if valid else None,
        max_hr=round(max(valid)) if valid else None,
        hr_source=hr_source,
        anomalies=anomalies,
    )
    if stream:
        add_stream(db, activity, {"hr": hr})
        db.flush()
    return activity


def derive_lthr(db, sport: PA = PA.RUNNING, *, stored: set[AnchorId] | None = None) -> list[AnchorCandidate]:
    return derive_provisional_lthr_candidates(db, sport, LTHR_AS_OF, stored_anchor_ids=frozenset(stored or set()))


def seed_wrist_runs(session, sport: SportType = SportType.RUN) -> None:
    """Three ordinary wrist-HR sessions with a steady 20+-minute block each: the minimum the
    provisional LTHR needs."""
    for days_ago, bpm in ((20, 168), (12, 172), (5, 165)):
        hr_session(session, sport=sport, days_ago=days_ago, hr=steady_series(bpm, 25))


# ── reviewed protocol tests: the CSS swim and the CP battery ────────────────


_SEQ = itertools.count()


def review_activity(
    session,
    *,
    sport: SportType,
    started_at: datetime,
    rpe: int | None = 9,
    anomalies: list[str] | None = None,
    key: str,
) -> ActivityResult:
    # Every seeded activity gets a distinct durable key, however many a test builds.
    return add_activity(
        session, started_at, sport=sport, minutes=60, key=f"{key}-{next(_SEQ)}", anomalies=anomalies,
        # The rating as a device row carries it: the watch's prompt, x 10 (OD-1).
        workout_rpe=rpe * 10 if rpe is not None else None,
    )


def add_lap(
    session, activity, order: int, duration_s: int, *, offset_s: int | None, distance_m: float | None = None,
    split_type: str | None = "work", gain_m: float | None = 0.0,
) -> ActivitySplit:
    lap = ActivitySplit(
        activity_result_id=activity.id, split_order=order, duration_seconds=duration_s, distance_meters=distance_m,
        split_type=split_type, stream_offset_s=offset_s, elevation_gain_m=gain_m, elevation_loss_m=0.0,
    )
    session.add(lap)
    return lap


def add_stream(session, activity, channels: dict[str, list[float | None]]) -> None:
    session.add(ActivityStream(
        activity_result_id=activity.id, step_s=STEP_S, start_ts=activity.started_at,
        payload=encode_stream(StreamPayload(step_s=STEP_S, channels=channels)),
    ))


def reload_for_review(session, activity) -> ActivityResult:
    session.flush()
    session.expire_all()
    return load_activity_for_review(session, str(activity.id))


def css_swim(
    session,
    *,
    t400: int = 368,
    t200: int = 168,
    first_half_400: int | None = None,
    order_swapped: bool = False,
    recovery_gap_s: int = 740,
    pool_length_m: float | None = 25.0,
    extra_400_warmup: bool = False,
    extra_400_is_work: bool = False,
    rpe: int | None = 9,
    lengths: bool = True,
    unswum_400_s: int = 0,
    idle_400_s: int = 0,
    drop_400_lengths: int = 0,
) -> ActivityResult:
    """The test session. The 400's lengths share its lap time in whole seconds, less
    ``unswum_400_s`` (time the lap holds that no length does) and ``idle_400_s`` (a
    ``length_idle`` rest at the wall between its halves); ``drop_400_lengths`` leaves its last
    lengths off the record."""
    swim = review_activity(session, sport=SportType.SWIM, started_at=DAY1, rpe=rpe, key=f"css-{t400}-{t200}")
    long_off, short_off = 1000, 1000 + t400 + recovery_gap_s
    if order_swapped:
        long_off, short_off = short_off, long_off
    first_end, last_end = min(long_off + t400, short_off + t200), max(long_off + t400, short_off + t200)
    laps = [
        (100 if extra_400_warmup else 0, 900, 800.0, "warmup"),
        (long_off, t400, 400.0, "work"),
        (first_end + 40, 600, 300.0, "recovery"),
        (short_off, t200, 200.0, "work"),
        (last_end + 60, 300, 200.0, "cooldown"),
    ]
    if extra_400_warmup:
        # a 400 m warm-up swim beside the 400 m test; "work" too when the
        # tie-break must fail
        laps.insert(0, (0, 90, 400.0, "work" if extra_400_is_work else "warmup"))
    for order, (offset, duration, distance, kind) in enumerate(sorted(laps)):
        add_lap(session, swim, order, duration, offset_s=offset, distance_m=distance, split_type=kind)
    if lengths and pool_length_m:
        n_long = round(400 / pool_length_m)
        swum = t400 - unswum_400_s - idle_400_s
        first = first_half_400 if first_half_400 is not None else swum // 2
        durations = _whole_seconds(first, n_long // 2) + _whole_seconds(swum - first, n_long - n_long // 2)
        offset = long_off
        for i, dur in enumerate(durations[: n_long - drop_400_lengths]):
            if idle_400_s and i == n_long // 2:
                add_lap(session, swim, 150, idle_400_s, offset_s=offset, split_type="length_idle")
                offset += idle_400_s
            add_lap(session, swim, 100 + i, dur, offset_s=offset, distance_m=pool_length_m, split_type="length")
            offset += dur
        n_short = round(200 / pool_length_m)
        offset = short_off
        for i in range(n_short):
            add_lap(session, swim, 200 + i, round(t200 / n_short), offset_s=round(offset), distance_m=pool_length_m,
                 split_type="length")
            offset += t200 / n_short
    return reload_for_review(session, swim)


def _whole_seconds(total: int, n: int) -> list[int]:
    """``total`` seconds over ``n`` lengths, whole seconds as the transform stores them."""
    base, extra = divmod(total, n)
    return [base + 1 if i < extra else base for i in range(n)]


CP_TRIALS = ((180, 380.0), (300, 350.0), (720, 310.0))


def cp_ride(session, *, day: datetime, duration_s: int, watts: float, key: str, rpe: int | None = 9,
             anomalies=None, extra_trial_s: int | None = None, stream: bool = True) -> ActivityResult:
    ride = review_activity(session, sport=SportType.BIKE, started_at=day, rpe=rpe, anomalies=anomalies, key=key)
    add_lap(session, ride, 0, 600, offset_s=0, split_type="warmup")
    add_lap(session, ride, 1, duration_s, offset_s=600)
    power = [120.0] * (600 // STEP_S) + [watts] * (duration_s // STEP_S)
    if extra_trial_s is not None:
        add_lap(session, ride, 2, 300, offset_s=600 + duration_s + 300)
        add_lap(session, ride, 3, extra_trial_s, offset_s=600 + duration_s + 600)
        power += [100.0] * (300 // STEP_S) + [340.0] * (extra_trial_s // STEP_S)
    if stream:
        add_stream(session, ride, {"power": power})
    return reload_for_review(session, ride)


def cp_battery(session, *, days=(0, 3, 6), rpes=(9, 9, 9), overrides=None) -> list[ActivityResult]:
    overrides = overrides or {}
    rides = []
    for i, ((duration_s, watts), offset, rpe) in enumerate(zip(CP_TRIALS, days, rpes)):
        params = {"duration_s": duration_s, "watts": watts, "rpe": rpe} | overrides.get(i, {})
        rides.append(cp_ride(session, day=DAY1 + timedelta(days=offset), key=f"cp-{i}", **params))
    return rides


# ── a planned protocol test with its stream: the workout candidates ─────────


def _plan_test(db, *, session_id: str, sport: str, protocol_id: str) -> str:
    week = db.execute(select(PlanWeek).where(PlanWeek.iso_week == "2026-W14")).scalar_one_or_none()
    if week is None:
        week = PlanWeek(iso_week="2026-W14", revision=1)
        db.add(week)
        db.flush()
    db.add(
        PlanSession(
            id=session_id,
            iso_week=week.iso_week,
            ordinal=0,
            day="wed",
            sport=sport,
            title="Protocol test",
            purpose="refresh anchor",
            prescription={
                "general_info": {
                    "workout_type": "test",
                    "test_protocol_id": protocol_id,
                },
                "session_structure": [],
            },
            revision=1,
        )
    )
    return session_id


def protocol_activity(
    db,
    *,
    sport: SportType,
    protocol_id: str,
    main_duration_seconds: int,
    channel: str,
    main_value: float,
    rpe: int | None = 9,
    workout_rpe: int | None = None,
    second_half_value: float | None = None,
    include_stream: bool = True,
    pause_before_main_seconds: int = 0,
    raw_data: dict | None = None,
    weather: dict | None = None,
    started_at: datetime = datetime(2026, 4, 1, 17, 0),
    activity_id: uuid.UUID | None = None,
    raw_id: uuid.UUID | None = None,
) -> ActivityResult:
    session_id = f"s_{uuid.uuid4().hex[:10]}"
    planned_session_id = _plan_test(
        db, session_id=session_id, sport=sport.value, protocol_id=protocol_id
    )
    activity = ActivityResult(
        id=activity_id or uuid.uuid4(),
        raw_activity_id=add_raw(db, provider="test", raw_data=raw_data, **({"id": raw_id} if raw_id else {})).id,
        planned_session_id=planned_session_id,
        sport_type=sport,
        started_at=started_at,
        duration_minutes=(main_duration_seconds + 1200) // 60,
        # The rating as a device row carries it: the watch's prompt, x 10 (OD-1).
        workout_rpe=workout_rpe if workout_rpe is not None else (rpe * 10 if rpe is not None else None),
        session_intent={"primary": "threshold"},
        weather=weather,
        generated_by="test",
    )
    db.add(activity)
    db.flush()

    splits = [
        ActivitySplit(
            activity_result_id=activity.id,
            split_order=0,
            duration_seconds=600,
            stream_offset_s=0,
            split_type="warmup",
        ),
        ActivitySplit(
            activity_result_id=activity.id,
            split_order=1,
            duration_seconds=main_duration_seconds,
            stream_offset_s=600 + pause_before_main_seconds,
            split_type="work",
            avg_power=int(main_value) if channel == "power" else None,
            avg_pace="4:00" if channel == "speed" else None,
            elevation_gain_m=0,
            elevation_loss_m=0,
        ),
        ActivitySplit(
            activity_result_id=activity.id,
            split_order=2,
            duration_seconds=600,
            stream_offset_s=600 + pause_before_main_seconds + main_duration_seconds,
            split_type="cooldown",
        ),
    ]
    db.add_all(splits)

    if include_stream:
        step_s = 5
        warmup_samples = 600 // step_s
        main_samples = main_duration_seconds // step_s
        cooldown_samples = 600 // step_s
        second = main_value if second_half_value is None else second_half_value
        output = (
            [main_value * 0.5] * warmup_samples
            + [0.0] * (pause_before_main_seconds // step_s)
            + [main_value] * (main_samples // 2)
            + [second] * (main_samples - main_samples // 2)
            + [main_value * 0.4] * cooldown_samples
        )
        db.add(
            ActivityStream(
                activity_result_id=activity.id,
                step_s=step_s,
                start_ts=activity.started_at,
                payload=encode_stream(StreamPayload(step_s=step_s, channels={channel: output})),
            )
        )
    db.flush()
    return activity

