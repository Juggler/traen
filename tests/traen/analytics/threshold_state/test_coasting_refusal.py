"""A test ridden with coasting, or no sustained effort at all, is refused as what it is (the bug
hunt's F1 and F7 decisions, 2026-10-17).

Since BH-06 a 0 W bin in a test window is a reading, and the pacing gates judge every reading,
coasting included: an outdoor FTP test whose descents swing its minute means past the
interval-set bar is refused, never averaged into an FTP the athlete cannot hold at even power — a
wrong FTP is worse than no FTP, and the served protocol asks for even power, a trainer preferred.
F1 changed only the words: a gate the coasting alone carried past its bar says the test was
ridden with coasting and names the share (``config.COASTING_MATERIAL_SHARE``), not "an interval
set"; a stretch at 0 W of a minute or more is an interval's recovery or a stop, and the gate's
own message stands for it (``config.COAST_MAX_SECONDS``).

F7 caps the share. A set of short intervals with 0 W recoveries passes every pacing gate (each
minute block holds one on and one off), and BH-06 took away the coverage floor that used to refuse
it by accident: 20 x [30 s at 400 W, 30 s at 0 W] reviewed as an FTP of 190 W. A window with more
than ``config.MAX_ZERO_SHARE`` (10 %) of its readings at 0 is refused as not a sustained effort,
before the pacing gates read it, by the reviews, the automatic extractor and each battery trial.

The outdoor sessions are the WP7 review's probe courses, built the way the transform builds them:
1 Hz FIT records through the real gap-fill (``fit_parser._fill_timestamp_gaps``) and stream
builder (``stream_builder.build_stream_payload``), so the stored payload is the 5-s binned,
pause-masked shape every new sync writes; its unmarked twin is the same bins with no marker, as a
payload stored before WP1 holds them when the lap held no pause. Laps: a 15-min warm-up, the
20-min test lap, a 10-min cool-down, each lap's offset the wall clock in the stream. The ratings
are the watch's, x 10.
"""

from __future__ import annotations

import datetime as dt
import itertools
import random

import pytest
from sqlalchemy import select

from tests.traen.activity_fixtures import add_activity
from traen.analytics.threshold_state.battery_review import review_battery
from traen.analytics.threshold_state.candidates import derive_workout_candidates
from traen.analytics.threshold_state.declare import record_declared_candidate
from traen.analytics.threshold_state.lthr_review import load_activity_for_review
from traen.analytics.threshold_state.output_review import review_protocol_output
from traen.db.coach_models import PlanSession, PlanWeek
from traen.db.models import ActivityResult, ActivitySplit, ActivityStream, AnchorId, AnchorSport
from traen.enums import HrSource, SportType
from traen.schemas.streams import StreamPayload, encode_stream
from traen.transformers.fit_parser import FitRecord, _fill_timestamp_gaps
from traen.transformers.stream_builder import build_stream_payload

_STEP_S = 5
#: Stored naive UTC, as the sync writes it: Wednesday 2026-10-07, mid-afternoon.
_START = dt.datetime(2026, 10, 7, 14, 0)
_AS_OF = dt.datetime(2026, 10, 14, 12, 0)
_WARMUP_S, _TEST_S, _COOLDOWN_S = 900, 1200, 600
_SEQ = itertools.count()

#: The probe's courses at a 285 W target: (coasts as (test-lap second, seconds at 0 W, seconds
#: soft-pedalled after), climbs as (second, seconds, watts)).
COURSES = {
    "flat": ([(400, 6, 4), (590, 8, 6)] + [(t, 2, 0) for t in (120, 820, 1010)], []),
    "rolling": (
        [(170, 15, 6), (480, 12, 4), (760, 16, 5), (1050, 10, 3)] + [(t, 3, 0) for t in (60, 300, 420, 610, 900, 1150)],
        [(110, 60, 320.0), (420, 60, 310.0), (700, 60, 320.0), (990, 60, 310.0)],
    ),
    "hilly": (
        [(170, 25, 8), (480, 20, 6), (760, 30, 8), (1050, 18, 5)] + [(t, 3, 0) for t in (60, 300, 420, 610, 900, 1150)],
        [(100, 70, 330.0), (400, 80, 320.0), (680, 80, 330.0), (970, 80, 320.0)],
    ),
}


def _course_power(course: str) -> list[int]:
    """The test lap's 1 Hz power: 285 W rising on the climbs, 0 W on each coast, soft after it."""
    coasts, climbs = COURSES[course]
    rng = random.Random(7)
    power = []
    for t in range(_TEST_S):
        target = next((watts for start, seconds, watts in climbs if start <= t < start + seconds), 285.0)
        power.append(max(60, int(round(rng.gauss(target, 18)))))
    for start, zeros, soft in coasts:
        power[start : start + zeros] = [0] * zeros
        power[start + zeros : start + zeros + soft] = [int(rng.uniform(90, 160)) for _ in range(soft)]
    return power


def _plan_link(db, activity: ActivityResult, protocol: str = "ftp_20min") -> None:
    """Link the activity to a planned test of ``protocol``, as the automatic extractor needs."""
    week = db.execute(select(PlanWeek).where(PlanWeek.iso_week == "2026-W41")).scalar_one_or_none()
    if week is None:
        week = PlanWeek(iso_week="2026-W41", revision=1)
        db.add(week)
        db.flush()
    ordinal = next(_SEQ)
    session_id = f"s_{ordinal:010x}"
    db.add(PlanSession(
        id=session_id, iso_week=week.iso_week, ordinal=ordinal, day="wed", sport="bike", title=f"FTP test {ordinal}",
        purpose="refresh anchor",
        prescription={"general_info": {"workout_type": "test", "test_protocol_id": protocol},
                      "session_structure": []},
        revision=1,
    ))
    activity.planned_session_id = session_id
    db.flush()


def _ride(db, test_lap_power: list[int], *, marked: bool = True) -> ActivityResult:
    """A warm-up at 180 W, the test lap, a cool-down at 140 W: FIT records, gap-filled and binned.
    Unmarked, the same bins carry no marker, as a payload stored before WP1 does: with no pause in
    the ride the two builders binned the same seconds."""
    power = [180] * _WARMUP_S + list(test_lap_power) + [140] * _COOLDOWN_S
    records = [
        FitRecord(timestamp=_START + dt.timedelta(seconds=i), hr=150 if watts else 148, power=watts,
                  speed=13.0 if watts == 0 else 9.0, cadence=0 if watts == 0 else 90, position=None, altitude=50.0)
        for i, watts in enumerate(power)
    ]
    payload, _start = build_stream_payload(_fill_timestamp_gaps(records, pause_seconds=0))
    if not marked:
        payload = payload.model_copy(update={"pause_masked": None})
    activity = add_activity(
        db, _START, sport=SportType.BIKE, minutes=(_WARMUP_S + _TEST_S + _COOLDOWN_S) // 60,
        key=f"wp7-coast-{next(_SEQ)}", workout_rpe=90, hr_source=HrSource.PAIRED_SENSOR,
    )
    for order, (offset, timer, kind) in enumerate(
        ((0, _WARMUP_S, "warmup"), (_WARMUP_S, _TEST_S, "work"), (_WARMUP_S + _TEST_S, _COOLDOWN_S, "cooldown"))
    ):
        db.add(ActivitySplit(activity_result_id=activity.id, split_order=order, duration_seconds=timer,
                             stream_offset_s=offset, split_type=kind, elevation_gain_m=0, elevation_loss_m=0))
    db.add(ActivityStream(activity_result_id=activity.id, step_s=payload.step_s, start_ts=_START,
                          payload=encode_stream(payload)))
    db.flush()
    _plan_link(db, activity)
    return activity


def _binned_ride(
    db, test_lap_bins: list[float], *, marked: bool = True, started_at=_START, protocol: str = "ftp_20min"
) -> ActivityResult:
    """The same session with the test lap given directly as stored 5-s bins, marked or not."""
    activity = add_activity(db, started_at, sport=SportType.BIKE, minutes=45, key=f"wp7-coast-{next(_SEQ)}",
                            workout_rpe=90, hr_source=HrSource.PAIRED_SENSOR)
    timer = len(test_lap_bins) * _STEP_S
    for order, (offset, seconds, kind) in enumerate(
        ((0, _WARMUP_S, "warmup"), (_WARMUP_S, timer, "work"), (_WARMUP_S + timer, _COOLDOWN_S, "cooldown"))
    ):
        db.add(ActivitySplit(activity_result_id=activity.id, split_order=order, duration_seconds=seconds,
                             stream_offset_s=offset, split_type=kind, elevation_gain_m=0, elevation_loss_m=0))
    series = [180.0] * (_WARMUP_S // _STEP_S) + list(test_lap_bins) + [140.0] * (_COOLDOWN_S // _STEP_S)
    db.add(ActivityStream(activity_result_id=activity.id, step_s=_STEP_S, start_ts=started_at, payload=encode_stream(
        StreamPayload(step_s=_STEP_S, channels={"power": series}, pause_masked=True if marked else None)
    )))
    db.flush()
    _plan_link(db, activity, protocol)
    return activity


def _review(db, activity):
    return review_protocol_output(db, load_activity_for_review(db, str(activity.id)), "ftp_20min")


_STREAMS = pytest.mark.parametrize("marked", [True, False], ids=["marked", "unmarked"])


@_STREAMS
def test_a_hilly_outdoor_test_is_refused_as_ridden_with_coasting(db_session, marked):
    """The probe's hilly course: four 18-30 s descents coasted, 9.3 % of the lap's seconds and
    7.5 % of its bins at 0 W, under the 10 % cap. The minute means swing to 14.9 %, past the
    interval-set bar, and the pedalled effort alone is steady. Refused — no FTP of 252 W that a
    flat road would not give — and the refusal says the test was ridden with coasting, with the
    share, wherever it surfaces: the review (``test_review``) and ``declare_threshold``. No
    automatic candidate. A marked and an unmarked stream with no pause read alike."""
    power = _course_power("hilly")
    assert sum(1 for watts in power if watts == 0) / _TEST_S == pytest.approx(0.0925)
    activity = _ride(db_session, power, marked=marked)

    review = _review(db_session, activity)
    assert not review.usable
    assert review.zero_share == 0.075
    (refusal,) = review.refusals
    assert refusal.startswith("the test was ridden with coasting: 7.5% of the lap's readings are 0 W")
    assert "up to 30 s" in refusal and "minute-to-minute cv to 14.9% (> 10%)" in refusal
    assert "trainer, a flat road or a steady climb" in refusal
    assert "interval set" not in refusal

    with pytest.raises(ValueError, match="ridden with coasting: 7.5% of the lap's readings are 0 W") as refused:
        record_declared_candidate(
            db_session, via="test_fixture", sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=252.3,
            source_date=dt.date(2026, 10, 7), protocol_id="ftp_20min", activity_id=str(activity.id),
        )
    assert "interval set" not in str(refused.value)
    assert derive_workout_candidates(db_session, AnchorSport.CYCLING, _AS_OF) == []


@_STREAMS
@pytest.mark.parametrize("course", ["flat", "rolling"])
def test_the_flat_and_rolling_outdoor_tests_are_unchanged(db_session, course, marked):
    """The probe's other two courses pass the cap and every gate, so nothing in their review
    changes: the FTP is 0.95 times the coasting-inclusive mean of the lap's seconds, and the
    candidate's evidence carries the coasting share it counted, on a marked stream and an
    unmarked one alike."""
    power = _course_power(course)
    activity = _ride(db_session, power, marked=marked)
    truth = 0.95 * sum(power) / len(power)

    review = _review(db_session, activity)
    assert review.usable, review.refusals
    assert review.value == pytest.approx(truth, abs=0.01)
    assert review.flags == []

    (candidate,) = derive_workout_candidates(db_session, AnchorSport.CYCLING, _AS_OF)
    assert candidate.value == pytest.approx(truth, abs=0.01)
    assert candidate.evidence_ref["zero_share"] == review.zero_share == {"flat": 0.0083, "rolling": 0.0417}[course]


def test_an_interval_set_with_zero_watt_recoveries_is_refused_as_one_and_no_coasting_is_claimed(db_session):
    """4 x [4 min at 340 W, 1 min at 0 W] in one 20-min lap: a fifth of its readings are 0 W, past
    the 10 % cap, so it is refused before the pacing gates as not a sustained effort, which reads
    as an interval set. It is never called a test ridden with coasting (F1's refusal): each stretch
    at 0 W lasts a minute, an interval's recovery."""
    activity = _binned_ride(db_session, ([340.0] * 48 + [0.0] * 12) * 4)

    review = _review(db_session, activity)
    assert not review.usable and review.zero_share == 0.2
    (refusal,) = review.refusals
    assert refusal.startswith("not a sustained effort: 20.0% of the readings over the lap are 0 W, more than 10%")
    assert "this reads as an interval set" in refusal
    assert "ridden with coasting" not in refusal


#: The two short-interval sets with 0 W recoveries that passed every pacing gate once BH-06 counted
#: the zeros: each minute block holds one on and one off, so the minute CV read 0.
F7_SETS = {
    "30-30 at 400-0 W": ([400.0] * 6 + [0.0] * 6) * 20,  # half the readings at 0: reviewed as 190 W
    "40-20 at 380-0 W": ([380.0] * 8 + [0.0] * 4) * 20,  # a third at 0: reviewed as 240.7 W
}


@_STREAMS
@pytest.mark.parametrize("label", F7_SETS)
def test_a_short_interval_set_with_stopped_recoveries_is_not_a_sustained_effort(db_session, label, marked):
    """F7: refused by the cap before any pacing gate reads it (the pacing statistics are not even
    published), in the review, in a declaration, and by the automatic extractor, on a marked
    stream and an unmarked one alike. BH-06 took away the coverage floor that refused these by
    accident; without the cap the 30/30 reviewed as an FTP of 190 W."""
    bins = F7_SETS[label]
    share = sum(1 for watts in bins if watts == 0) / len(bins)
    activity = _binned_ride(db_session, bins, marked=marked)

    review = _review(db_session, activity)
    assert not review.usable and review.zero_share == round(share, 4)
    (refusal,) = review.refusals
    assert refusal == (
        f"not a sustained effort: {share:.1%} of the readings over the lap are 0 W, more than 10% — this reads "
        "as an interval set, or a course with that much coasting, not a test at even output"
    )
    assert review.minute_cv is None and review.pacing_cv is None

    with pytest.raises(ValueError, match=f"not a sustained effort: {share:.1%} of the readings"):
        record_declared_candidate(
            db_session, via="test_fixture", sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP,
            value=round(review.value, 1),
            source_date=dt.date(2026, 10, 7), protocol_id="ftp_20min", activity_id=str(activity.id),
        )
    assert derive_workout_candidates(db_session, AnchorSport.CYCLING, _AS_OF) == []


def test_a_battery_trial_ridden_as_short_intervals_is_not_a_sustained_effort(db_session):
    """The cap holds for each CP battery trial too: a 12-min trial ridden as 40/20 s at 380/0 W is
    no maximal effort and its work no point on the power-duration curve, so the battery is refused
    and nothing is fitted."""
    trials = []
    for i, (minutes, bins) in enumerate(
        ((3, [380.0] * 36), (5, [350.0] * 60), (12, ([380.0] * 8 + [0.0] * 4) * 12))
    ):
        activity = _binned_ride(
            db_session, bins, started_at=_START + dt.timedelta(days=3 * i), protocol=f"cp_multi_trial_{minutes}min"
        )
        trials.append(load_activity_for_review(db_session, str(activity.id)))

    evidence = review_battery(db_session, trials, "cp_multi_trial")
    assert not evidence.usable and evidence.fit is None
    assert evidence.trials[2].zero_share == 0.3333
    (refusal,) = evidence.refusals
    assert refusal.startswith(
        "not a sustained effort: 33.3% of the readings over the 12 min trial (2026-10-13) are 0 W"
    )


def test_coasting_that_carries_two_gates_is_one_refusal_naming_both(db_session):
    """Five 10-s coasts in the last quarter of an even 280 W test, one a minute: the quarter means
    and the half-to-half fade fail on them alone (the pedalled 280 W is dead even), and the minute
    means do not. One refusal says so, with both statistics; neither "surges" nor "a start that
    was too hard" is claimed."""
    bins = [280.0] * 240
    for i in range(181, 240, 12):
        bins[i : i + 2] = [0.0, 0.0]
    activity = _binned_ride(db_session, bins)

    review = _review(db_session, activity)
    assert not review.usable and review.zero_share == 0.0417
    assert review.minute_cv < 0.10
    (refusal,) = review.refusals
    assert refusal.startswith(
        "the test was ridden with coasting: 4.2% of the lap's readings are 0 W, in stretches of up to 10 s"
    )
    assert "the 4 block means' cv to 7.5% (> 4%)" in refusal
    assert "the second half to 8.3% below the first (> 5%)" in refusal
    assert "surges" not in refusal and "too hard" not in refusal


def test_a_surge_and_fade_with_some_coasting_keeps_its_own_refusals(db_session):
    """The coasting is no excuse for pacing the pedalled effort itself fails: a 330/310/295/285 W
    surge-and-fade with 2.5 % of its bins coasted fails the quarter CV and the fade on its pedalled
    readings too, so it is refused as surges and a start that was too hard."""
    bins = [330.0] * 60 + [310.0] * 60 + [295.0] * 60 + [285.0] * 60
    for i in range(15, 240, 40):
        bins[i] = 0.0
    activity = _binned_ride(db_session, bins)

    review = _review(db_session, activity)
    assert not review.usable
    assert review.zero_share == pytest.approx(6 / 240, abs=1e-4)
    assert any("this reads as surges" in r for r in review.refusals)
    assert any("a start that was too hard" in r for r in review.refusals)
    assert not any("coasting" in r for r in review.refusals)
