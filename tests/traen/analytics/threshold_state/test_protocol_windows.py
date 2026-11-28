"""A threshold test's window holds what the athlete rode, over the time the test meant (bug hunt WP7).

- **BH-06.** The protocol extractors dropped every 0 W bin before averaging. A 20-min test is the
  mean over the 20 minutes, coasting included (Garmin's own average and Coggan's protocol both
  count it), so an outdoor test with 5 % coasting read its FTP about 5 % high. The reader could not tell
  a coast from a pause: both were 0 in the stored stream. Since WP1 the stream builder writes a
  pause second as a gap (None) and marks the payload (``StreamPayload.pause_masked``), so on a
  marked payload a 0 W bin is a coast and counts. A payload stored before carries its pause seconds
  as 0; there a 0 is read as a gap only when the test lap held a pause (its wall-clock span exceeds
  its timer), and the evidence says so.
- **BH-69.** The window ran from the lap's wall-clock stream offset for the lap's TIMER duration, so
  a pause inside the lap cut the end off an FTP window and slid Friel's "last 20 of 30 minutes"
  back into the ramp-up. A lap ends where the next one starts (the wall clock); the coverage floor
  counts the timer's seconds, which a pause does not eat.
- **The anomaly decision.** WP2's ``multisport_fit`` (every leg's records on one leg) and
  ``unmapped_type_key`` (an activity type nobody has reviewed) make a file no threshold evidence;
  ``clock_jump`` does not, because the parser cut the jump and moved every later record and lap with it.

The fixtures are stored payloads in the 5-s binned shape the stream builder writes: a warm-up lap,
the test lap and a cool-down lap, each lap's ``stream_offset_s`` the wall clock in the gap-filled
stream and its ``duration_seconds`` the timer. A pause is None on a marked payload and 0 on an
unmarked one, as the two builders wrote it. The ratings are the watch's, ×10, as a device row
carries them.
"""

from __future__ import annotations

import datetime as dt
import itertools

import pytest
from sqlalchemy import select

from tests.traen.activity_fixtures import add_activity
from traen.analytics.threshold_state.battery_review import review_battery
from traen.analytics.threshold_state.candidates import derive_workout_candidates
from traen.analytics.threshold_state.css_review import review_css
from traen.analytics.threshold_state.declare import record_declared_candidate
from traen.analytics.threshold_state.lthr_review import load_activity_for_review, review_lthr_window
from traen.analytics.threshold_state.output_review import review_protocol_output
from traen.db.coach_models import PlanSession, PlanWeek
from traen.db.models import ActivityResult, ActivitySplit, ActivityStream, AnchorId, AnchorSport
from traen.enums import HrSource, SportType
from traen.schemas.streams import StreamPayload, encode_stream

_STEP_S = 5
#: Stored naive UTC, as the sync writes it: Wednesday 2026-10-07, mid-afternoon.
_START = dt.datetime(2026, 10, 7, 14, 0)
_AS_OF = dt.datetime(2026, 10, 14, 12, 0)
_WARMUP_S = 600
_COOLDOWN_S = 600
_SEQ = itertools.count()


def _coasting(watts: float = 280.0) -> list[float]:
    """A 20-min test lap in 5-s bins: 228 bins at ``watts`` and 12 (60 s, 5 %) of 0 W coasting,
    spread over the effort as a rolling course spreads them."""
    bins = [watts] * 240
    for i in range(10, 240, 20):
        bins[i] = 0.0
    return bins


def _plan_link(db, activity: ActivityResult, protocol_id: str) -> None:
    """Link the activity to a planned test of ``protocol_id`` — what the automatic extractor needs."""
    week = db.execute(select(PlanWeek).where(PlanWeek.iso_week == "2026-W41")).scalar_one_or_none()
    if week is None:
        week = PlanWeek(iso_week="2026-W41", revision=1)
        db.add(week)
        db.flush()
    ordinal = next(_SEQ)
    session_id = f"s_{ordinal:010x}"
    db.add(PlanSession(
        id=session_id, iso_week=week.iso_week, ordinal=ordinal, day="wed", sport=activity.sport_type.value,
        title=f"Test {ordinal}", purpose="refresh anchor",
        prescription={"general_info": {"workout_type": "test", "test_protocol_id": protocol_id},
                      "session_structure": []},
        revision=1,
    ))
    # The authored stable id, as a preset link names the session (plan_sessions_for_links reads both forms).
    activity.planned_session_id = session_id
    db.flush()


def _test_session(
    db,
    *,
    active: list[float],
    marked: bool,
    sport: SportType = SportType.BIKE,
    channel: str = "power",
    pause_s: int = 0,
    pause_at_s: int = 0,
    warmup: float = 150.0,
    cooldown: float = 120.0,
    anomalies: list[str] | None = None,
    protocol: str | None = None,
    started_at: dt.datetime = _START,
) -> ActivityResult:
    """Warm-up, the test lap, cool-down. The test lap's timer is ``len(active)`` bins; a pause of
    ``pause_s`` seconds after ``pause_at_s`` timer seconds lengthens its wall clock by as much."""
    timer = len(active) * _STEP_S
    activity = add_activity(
        db, started_at, sport=sport, minutes=(_WARMUP_S + timer + _COOLDOWN_S) // 60,
        key=f"wp7-window-{next(_SEQ)}", workout_rpe=90,  # the watch's 9, x 10
        hr_source=HrSource.PAIRED_SENSOR, anomalies=anomalies,
    )
    db.add_all([
        ActivitySplit(activity_result_id=activity.id, split_order=0, duration_seconds=_WARMUP_S,
                      stream_offset_s=0, split_type="warmup"),
        ActivitySplit(activity_result_id=activity.id, split_order=1, duration_seconds=timer,
                      stream_offset_s=_WARMUP_S, split_type="work", elevation_gain_m=0, elevation_loss_m=0),
        ActivitySplit(activity_result_id=activity.id, split_order=2, duration_seconds=_COOLDOWN_S,
                      stream_offset_s=_WARMUP_S + timer + pause_s, split_type="cooldown"),
    ])
    pause_bin = None if marked else 0.0
    k = pause_at_s // _STEP_S
    effort = active[:k] + [pause_bin] * (pause_s // _STEP_S) + active[k:]
    series = [warmup] * (_WARMUP_S // _STEP_S) + effort + [cooldown] * (_COOLDOWN_S // _STEP_S)
    db.add(ActivityStream(
        activity_result_id=activity.id, step_s=_STEP_S, start_ts=started_at,
        payload=encode_stream(StreamPayload(
            step_s=_STEP_S, channels={channel: series}, pause_masked=True if marked else None,
        )),
    ))
    db.flush()
    if protocol is not None:
        _plan_link(db, activity, protocol)
    return activity


def _output_review(db, activity, protocol="ftp_20min"):
    return review_protocol_output(db, load_activity_for_review(db, str(activity.id)), protocol)


def _lthr_review(db, activity, protocol):
    return review_lthr_window(db, load_activity_for_review(db, str(activity.id)), protocol)


# ── BH-06: a coast is a reading once a pause is a gap ────────────────────────


def test_a_coast_in_a_marked_test_window_is_a_zero_watt_reading(db_session):
    """60 s of coasting in a 20-min test at 280 W: the athlete averaged 266 W, so the FTP is
    252.7. Dropping every 0 W bin read 280 W and 266."""
    activity = _test_session(db_session, active=_coasting(), marked=True, protocol="ftp_20min")

    (candidate,) = derive_workout_candidates(db_session, AnchorSport.CYCLING, _AS_OF)
    assert candidate.evidence_ref["observed_mean"] == 266.0
    assert candidate.value == pytest.approx(252.7)
    assert candidate.evidence_ref["zero_share"] == 0.05
    assert candidate.evidence_ref["zeros_read_as_pause"] is False

    review = _output_review(db_session, activity)
    assert review.usable, review.refusals
    assert review.observed_mean == 266.0
    assert review.value == pytest.approx(252.7)
    assert review.zero_share == 0.05
    assert not any("pause masking" in f for f in review.flags)


def test_an_unmarked_stream_keeps_its_zeros_when_the_test_lap_held_no_pause(db_session):
    """A payload stored before the masking: its pause seconds may sit there as 0, but this lap's
    wall clock equals its timer, so it held no pause and every 0 W bin in it is a coast."""
    activity = _test_session(db_session, active=_coasting(), marked=False, protocol="ftp_20min")

    (candidate,) = derive_workout_candidates(db_session, AnchorSport.CYCLING, _AS_OF)
    assert candidate.evidence_ref["observed_mean"] == 266.0
    assert candidate.value == pytest.approx(252.7)
    assert candidate.evidence_ref["zero_share"] == 0.05

    review = _output_review(db_session, activity)
    assert review.usable, review.refusals
    assert review.observed_mean == 266.0 and review.zero_share == 0.05


def test_an_unmarked_stream_reads_its_zeros_as_the_pause_when_the_test_lap_paused(db_session):
    """The same coasting with a 2-min auto-pause inside the lap, on an unmarked payload: a 0 W bin
    there may be the pause, so the zeros stay out (the rule before the masking), the mean is the
    pedalled 280 W, and the evidence says the coast could not be counted. The window still runs to
    the next lap, so the pause's bins do not eat the coverage floor."""
    activity = _test_session(
        db_session, active=_coasting(), marked=False, pause_s=120, pause_at_s=600, protocol="ftp_20min",
    )

    (candidate,) = derive_workout_candidates(db_session, AnchorSport.CYCLING, _AS_OF)
    assert candidate.evidence_ref["observed_mean"] == 280.0
    assert candidate.evidence_ref["zero_share"] is None
    assert candidate.evidence_ref["zeros_read_as_pause"] is True

    review = _output_review(db_session, activity)
    assert review.usable, review.refusals
    assert review.observed_mean == 280.0 and review.zero_share is None
    assert any("pause masking" in f and "retransform" in f for f in review.flags)


def test_a_marked_stream_counts_the_coast_around_a_pause_in_the_test_lap(db_session):
    """On a marked payload the pause is None and the coast is 0: the mean is the lap's timer
    seconds, coasting included, whatever the pause did to the wall clock."""
    activity = _test_session(
        db_session, active=_coasting(), marked=True, pause_s=120, pause_at_s=600, protocol="ftp_20min",
    )

    (candidate,) = derive_workout_candidates(db_session, AnchorSport.CYCLING, _AS_OF)
    assert candidate.evidence_ref["observed_mean"] == 266.0
    assert candidate.value == pytest.approx(252.7)

    review = _output_review(db_session, activity)
    assert review.usable, review.refusals
    assert review.samples == 240 and review.observed_mean == 266.0


def test_a_battery_trial_counts_its_coast_on_a_marked_stream(db_session):
    """The CP battery reads its trials through the same window: a 12-min trial at 310 W with 30 s
    of coasting averaged 297.1 W, and that is the point the fit takes."""
    trials = []
    for i, (watts, bins) in enumerate(((380.0, 36), (350.0, 60), (310.0, 144))):
        active = [watts] * bins
        if i == 2:
            for j in range(12, 144, 24):
                active[j] = 0.0
        activity = _test_session(
            db_session, active=active, marked=True, started_at=_START + dt.timedelta(days=3 * i),
        )
        trials.append(load_activity_for_review(db_session, str(activity.id)))

    evidence = review_battery(db_session, trials, "cp_multi_trial")
    assert evidence.usable, evidence.refusals
    assert [t.mean_power_w for t in evidence.trials] == [380.0, 350.0, 297.1]
    assert evidence.trials[2].zero_share == pytest.approx(6 / 144, abs=1e-4)
    assert evidence.trials[2].fit_y == pytest.approx(297.083 * 720, rel=1e-4)


def test_a_reviewed_declaration_stores_the_coasting_share_its_value_counted(db_session):
    """The share reaches the candidate ``declare_threshold`` stores from a reviewed test, as it
    reaches a derived candidate's evidence (WP7 review): the stored FTP is the coasting-inclusive
    mean's, and its evidence says how much of that mean was coasting."""
    activity = _test_session(db_session, active=_coasting(), marked=True)
    candidate, _ = record_declared_candidate(
        db_session, via="test_fixture", sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=252.7,
        source_date=dt.date(2026, 10, 7), protocol_id="ftp_20min", activity_id=str(activity.id),
    )
    assert candidate.value == pytest.approx(252.7)
    assert candidate.evidence_ref["observed_mean"] == 266.0
    assert candidate.evidence_ref["zero_share"] == 0.05


def _last_lap_test(db, *, pause_s: int) -> ActivityResult:
    """A warm-up lap, then the 20-min test lap recorded to the end of the activity — no cool-down
    lap — on a payload stored before pause masking. The FIT's closing record is a second past the
    test's timer, so the gap-filled stream holds 1 801 seconds plus any pause, binned to 5 s with
    a last bin of one second: the stream's end rounds up past the lap's timer by a whole bin."""
    activity = add_activity(db, _START, sport=SportType.BIKE, minutes=30, key=f"wp7-window-{next(_SEQ)}",
                            workout_rpe=90, hr_source=HrSource.PAIRED_SENSOR)
    db.add_all([
        ActivitySplit(activity_result_id=activity.id, split_order=0, duration_seconds=_WARMUP_S,
                      stream_offset_s=0, split_type="warmup"),
        ActivitySplit(activity_result_id=activity.id, split_order=1, duration_seconds=1200,
                      stream_offset_s=_WARMUP_S, split_type="work", elevation_gain_m=0, elevation_loss_m=0),
    ])
    effort = _coasting()
    effort = effort[:120] + [0.0] * (pause_s // _STEP_S) + effort[120:]  # an unmarked pause is 0
    series = [150.0] * (_WARMUP_S // _STEP_S) + effort + [280.0]  # the closing second's bin
    db.add(ActivityStream(
        activity_result_id=activity.id, step_s=_STEP_S, start_ts=_START,
        payload=encode_stream(StreamPayload(step_s=_STEP_S, channels={"power": series})),
    ))
    db.flush()
    _plan_link(db, activity, "ftp_20min")
    return activity


def test_a_test_lap_that_ends_the_recording_counts_its_coast_when_it_held_no_pause(db_session):
    """The last lap ends where the stream does, known only to the bin: read against one bin, this
    unpaused lap read as paused and its coasting was dropped as "the pause" (WP7 review)."""
    activity = _last_lap_test(db_session, pause_s=0)

    (candidate,) = derive_workout_candidates(db_session, AnchorSport.CYCLING, _AS_OF)
    assert candidate.evidence_ref["zeros_read_as_pause"] is False
    assert candidate.evidence_ref["zero_share"] == round(12 / 241, 4)
    assert candidate.evidence_ref["observed_mean"] == pytest.approx(229 * 280.0 / 241, abs=1e-3)

    review = _output_review(db_session, activity)
    assert review.usable, review.refusals
    assert not any("pause masking" in f for f in review.flags)


def test_a_test_lap_that_ends_the_recording_still_reads_a_real_pause_on_an_unmarked_stream(db_session):
    """The two-bin margin still sees a pause: a 30-s auto-pause in that last lap keeps today's rule."""
    activity = _last_lap_test(db_session, pause_s=30)

    (candidate,) = derive_workout_candidates(db_session, AnchorSport.CYCLING, _AS_OF)
    assert candidate.evidence_ref["zeros_read_as_pause"] is True
    assert candidate.evidence_ref["zero_share"] is None
    assert candidate.evidence_ref["observed_mean"] == 280.0
    assert any("pause masking" in f for f in _output_review(db_session, activity).flags)


# ── BH-69: the window ends where the lap does ────────────────────────────────


def test_the_ftp_window_ends_at_the_next_laps_offset_across_a_pause(db_session):
    """A 2-min pause after 9 minutes. The timer-length window from the lap's wall-clock start ended
    2 minutes early and lost the closing 330 W; the lap's own wall clock keeps them."""
    activity = _test_session(
        db_session, active=[300.0] * 216 + [330.0] * 24, marked=True, pause_s=120, pause_at_s=540,
        protocol="ftp_20min",
    )

    review = _output_review(db_session, activity)
    assert review.usable, review.refusals
    assert review.observed_mean == 303.0
    assert review.value == pytest.approx(287.85)

    (candidate,) = derive_workout_candidates(db_session, AnchorSport.CYCLING, _AS_OF)
    assert candidate.value == pytest.approx(287.85)


@pytest.mark.parametrize("marked", [True, False], ids=["marked", "unmarked"])
def test_the_lthr_tail_of_a_paused_30_minute_test_is_its_last_20_wall_clock_minutes(db_session, marked):
    """Friel's window is the final 20 minutes. With a 2-min pause in the ramp-up, a tail measured
    from the lap's start by the timer began 2 minutes early, in the 150 bpm ramp it exists to skip,
    and ended 2 minutes before the effort did."""
    activity = _test_session(
        db_session, active=[150.0] * 120 + [170.0] * 240, marked=marked, sport=SportType.RUN, channel="hr",
        pause_s=120, pause_at_s=300, warmup=120.0, cooldown=110.0,
    )

    evidence = _lthr_review(db_session, activity, "threshold_pace_30min")
    assert evidence.usable, evidence.refusals
    assert evidence.mean_bpm == 170.0 and evidence.lthr_bpm == 170
    assert evidence.samples == 240


def test_the_ftp_20min_lthr_window_is_the_whole_effort_lap_across_a_pause(db_session):
    """Coggan's LTHR is the mean HR of the whole 20-min effort, the same window as its power. With
    a 2-min pause in the lap, every timer second of the lap counts: the first two minutes at 150 and
    the last two at 180 as well as the 170 between."""
    activity = _test_session(
        db_session, active=[150.0] * 24 + [170.0] * 192 + [180.0] * 24, marked=True, channel="hr",
        pause_s=120, pause_at_s=600, warmup=120.0, cooldown=110.0,
    )

    evidence = _lthr_review(db_session, activity, "ftp_20min")
    assert evidence.usable, evidence.refusals
    assert evidence.mean_bpm == 169.0 and evidence.samples == 240


def test_the_css_400s_lengths_are_found_across_a_pause_inside_its_lap(db_session):
    """BH-69 in the CSS review (WP7 review). The 400 m stopped for 45 s at the wall after eight
    lengths, the watch paused: the lap's timer is the 368 s swum, its wall clock 413 s. Its pool
    lengths were looked for from the lap's offset to the offset plus the timer, which missed the
    last one, so the halves went untimed and the pacing flag could not fire; they are looked for
    over the lap's wall clock, to the next lap's offset."""
    swim = add_activity(db_session, _START, sport=SportType.SWIM, minutes=45, key=f"wp7-window-{next(_SEQ)}",
                        workout_rpe=90)
    pause = 45
    laps = (  # (offset, timer, metres, kind): the recovery lap starts where the 400's wall clock ends
        (0, 900, 800.0, "warmup"), (1000, 368, 400.0, "work"), (1000 + 368 + pause, 640, 0.0, "recovery"),
        (2053, 168, 200.0, "work"), (2221, 300, 300.0, "cooldown"),
    )
    for order, (offset, seconds, metres, kind) in enumerate(laps):
        db_session.add(ActivitySplit(activity_result_id=swim.id, split_order=order, duration_seconds=seconds,
                                     stream_offset_s=offset, distance_meters=metres, split_type=kind))
    starts = [1000 + 23 * i for i in range(8)] + [1000 + 23 * i + pause for i in range(8, 16)]
    starts += [2053 + 21 * i for i in range(8)]
    for order, start in enumerate(starts):
        db_session.add(ActivitySplit(activity_result_id=swim.id, split_order=100 + order,
                                     duration_seconds=23 if order < 16 else 21, stream_offset_s=start,
                                     distance_meters=25.0, split_type="length"))
    db_session.flush()

    evidence = review_css(db_session, load_activity_for_review(db_session, str(swim.id)), "css_400_200")
    assert evidence.usable, evidence.refusals
    long, short = evidence.efforts
    assert (long.lengths, long.first_half_s, long.second_half_s, long.fade) == (16, 184, 184, 0.0)
    assert short.lengths == 8
    assert not any("halves could not be timed" in f for f in evidence.flags)


# ── the anomalies that make a file no evidence ───────────────────────────────


@pytest.mark.parametrize("anomaly", ["multisport_fit", "unmapped_type_key"])
def test_a_multisport_or_unmapped_file_is_no_threshold_evidence(db_session, anomaly):
    """A multisport FIT is transformed whole against one leg, every leg's records on it; a type
    key traen does not map took its Garmin parent's sport and nobody has read what it records.
    Neither file sets a threshold, automatically or on review."""
    activity = _test_session(
        db_session, active=[300.0] * 240, marked=True, anomalies=[anomaly], protocol="ftp_20min",
    )

    assert derive_workout_candidates(db_session, AnchorSport.CYCLING, _AS_OF) == []
    review = _output_review(db_session, activity)
    assert not review.usable
    assert any(anomaly in r for r in review.refusals)


def test_a_clock_jump_the_parser_cut_still_reviews(db_session):
    """``clock_jump`` stays out of the blocking set: the parser cut the jump from the timeline and
    moved every later record, lap and length back with it, so the samples and the lap offsets are
    the recorded ones."""
    activity = _test_session(
        db_session, active=[300.0] * 240, marked=True, anomalies=["clock_jump"], protocol="ftp_20min",
    )

    (candidate,) = derive_workout_candidates(db_session, AnchorSport.CYCLING, _AS_OF)
    assert candidate.value == pytest.approx(285.0)
    assert _output_review(db_session, activity).usable
