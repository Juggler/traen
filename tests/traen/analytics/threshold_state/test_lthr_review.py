"""Reviewed LTHR — code computes and gates, the agent judges the day.

LTHR is the one anchor a bare declaration can never produce (owner, 2026-07-31:
"we only trust real data from strap"), because HR from an unverified sensor is
not evidence and an LTHR anchor never expires — `STALENESS_BANDS[LTHR_*]` has
`stale_max=None`, so a wrong value is permanent and quietly distorts every
HR-derived load score.

These tests pin the two halves: what the window computation says, and that the
write path recomputes it so the tier is earned rather than asserted.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timezone

import pytest

from tests.traen.activity_fixtures import add_activity
from traen.analytics.threshold_state.config import LTHR_DRIFT_FLAG_BPM, LTHR_MAX_CV
from traen.analytics.threshold_state.declare import record_declared_candidate
from traen.analytics.threshold_state.lthr_review import load_activity_for_review, review_lthr_window
from traen.analytics.threshold_state.models import ConfidenceLevel, SelectionStatus
from traen.analytics.threshold_state.service import get_threshold_state
from traen.db.models import (
    ActivityResult,
    ActivitySplit,
    ActivityStream,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    ProtocolQuality,
)
from traen.enums import HrSource, SportType
from traen.schemas.streams import StreamPayload, encode_stream

_START = datetime(2026, 7, 28, 6, 0, tzinfo=timezone.utc)
_STEP_S = 5


def _hr_series(*, seconds: int, start_bpm: float, end_bpm: float, wobble: float = 0.0) -> list[float]:
    """A linear HR ramp with optional oscillation, at the stored 5 s bin size."""
    n = seconds // _STEP_S
    out = []
    for i in range(n):
        base = start_bpm + (end_bpm - start_bpm) * (i / max(1, n - 1))
        out.append(round(base + wobble * math.sin(i / 3.0), 1))
    return out


def _seed(
    session,
    *,
    sport: SportType = SportType.RUN,
    effort_s: int = 1800,
    hr: list[float] | None = None,
    hr_source: HrSource | None = HrSource.PAIRED_SENSOR,
    rpe: int | None = 9,
    warmup_s: int = 600,
) -> ActivityResult:
    """One test session: a warmup lap then a single 'work' lap of `effort_s`."""
    activity = add_activity(
        session, _START, sport=sport, minutes=(warmup_s + effort_s) // 60, key=f"t-{effort_s}-{sport.value}",
        hr_source=hr_source,
        # The rating as a device row carries it: the watch's prompt, x 10 (OD-1).
        workout_rpe=rpe * 10 if rpe is not None else None,
    )
    session.add_all([
        ActivitySplit(
            activity_result_id=activity.id, split_order=0, duration_seconds=warmup_s,
            split_type="recovery", stream_offset_s=0,
        ),
        ActivitySplit(
            activity_result_id=activity.id, split_order=1, duration_seconds=effort_s,
            split_type="work", stream_offset_s=warmup_s,
        ),
    ])
    series = ([120.0] * (warmup_s // _STEP_S)) + (
        hr if hr is not None else _hr_series(seconds=effort_s, start_bpm=166, end_bpm=172)
    )
    session.add(
        ActivityStream(
            activity_result_id=activity.id, step_s=_STEP_S, start_ts=_START,
            payload=encode_stream(StreamPayload(step_s=_STEP_S, channels={"hr": series})),
        )
    )
    session.flush()
    return activity


def _review(session, activity, protocol="threshold_pace_30min"):
    return review_lthr_window(session, load_activity_for_review(session, str(activity.id)), protocol)


# ── the window ───────────────────────────────────────────────────────────────


def test_run_window_is_the_final_20_minutes_not_the_whole_effort(db_session):
    """Friel's derivation. The first 10 min of the 30-min effort must be excluded —
    including them would drag the mean down and understate LTHR."""
    # 30 min rising 150 -> 180. Last 20 min average is well above the full-effort one.
    activity = _seed(db_session, hr=_hr_series(seconds=1800, start_bpm=150, end_bpm=180))
    evidence = _review(db_session, activity)

    assert evidence.usable, evidence.refusals
    assert evidence.window_seconds == 1200
    assert evidence.anchor_id == AnchorId.LTHR_RUNNING
    # Full-effort mean is ~165; the final-20 mean is ~170.
    assert evidence.lthr_bpm == pytest.approx(170, abs=1)


def test_bike_window_is_the_whole_20_minute_effort(db_session):
    """Coggan's derivation — and the reason the window is a per-protocol rule
    rather than one shared 'average HR of the test'."""
    activity = _seed(
        db_session, sport=SportType.BIKE, effort_s=1200,
        hr=_hr_series(seconds=1200, start_bpm=160, end_bpm=180),
    )
    evidence = _review(db_session, activity, protocol="ftp_20min")

    assert evidence.usable, evidence.refusals
    assert evidence.window_seconds == 1200
    assert evidence.anchor_id == AnchorId.LTHR_CYCLING
    assert evidence.lthr_bpm == pytest.approx(170, abs=1)


def test_normal_cardiovascular_drift_is_not_flagged(db_session):
    """~6 bpm across the window is what Vobejda et al. measured at MLSS. Flagging
    it would train the agent to ignore the flag."""
    activity = _seed(db_session, hr=_hr_series(seconds=1800, start_bpm=164, end_bpm=174))
    evidence = _review(db_session, activity)

    assert 0 < evidence.drift_bpm < LTHR_DRIFT_FLAG_BPM
    assert evidence.flags == []
    assert evidence.usable


def test_high_drift_flags_but_does_not_refuse(db_session):
    """Owner decision: drift is contextual, so it informs the agent rather than
    blocking the write."""
    activity = _seed(db_session, hr=_hr_series(seconds=1800, start_bpm=150, end_bpm=195))
    evidence = _review(db_session, activity)

    assert evidence.drift_bpm > LTHR_DRIFT_FLAG_BPM
    assert any("drift" in f for f in evidence.flags)
    assert evidence.usable is True
    assert evidence.refusals == []


# ── the refusals ─────────────────────────────────────────────────────────────


def test_wrist_optical_is_refused(db_session):
    activity = _seed(db_session, hr_source=HrSource.WRIST_OPTICAL)
    evidence = _review(db_session, activity)
    assert not evidence.usable
    assert any("paired sensor" in r for r in evidence.refusals)


@pytest.mark.parametrize("source", [HrSource.UNKNOWN, None])
def test_unknown_and_missing_sensor_are_refused_too(db_session, source):
    """Neither is a negative statement about the sensor — but neither is evidence,
    and the anchor is permanent once written."""
    activity = _seed(db_session, hr_source=source)
    evidence = _review(db_session, activity)
    assert not evidence.usable
    assert any("paired sensor" in r for r in evidence.refusals)


def test_interval_shaped_hr_is_refused_as_not_a_time_trial(db_session):
    """The CV gate's whole job: a session whose HR swings between recovery and
    threshold is not a steady effort, whatever its average says."""
    swing = [120.0 if (i // 24) % 2 == 0 else 180.0 for i in range(1800 // _STEP_S)]
    activity = _seed(db_session, hr=swing)
    evidence = _review(db_session, activity)

    assert evidence.cv > LTHR_MAX_CV
    assert not evidence.usable
    assert any("interval set" in r for r in evidence.refusals)


def test_no_reported_maximality_is_refused(db_session):
    activity = _seed(db_session, rpe=4)
    evidence = _review(db_session, activity)
    assert not evidence.usable
    assert any("maximality" in r for r in evidence.refusals)


def test_wrong_effort_length_is_refused(db_session):
    """A 30-min protocol needs a ~30-min work lap. Without one the window would be
    guessed, which is exactly what this path exists to avoid."""
    activity = _seed(db_session, effort_s=900)
    evidence = _review(db_session, activity)
    assert not evidence.usable
    assert any("work lap" in r for r in evidence.refusals)


def test_sport_mismatch_is_refused(db_session):
    activity = _seed(db_session, sport=SportType.BIKE, effort_s=1800)
    evidence = _review(db_session, activity)
    assert not evidence.usable
    assert any("run protocol" in r for r in evidence.refusals)


def test_a_protocol_with_no_lthr_window_is_a_caller_bug(db_session):
    activity = _seed(db_session)
    with pytest.raises(ValueError, match="has no LTHR window"):
        review_lthr_window(db_session, activity, "css_400_200")


# ── the write ────────────────────────────────────────────────────────────────


def _declare(session, activity, value, protocol="threshold_pace_30min", anchor=AnchorId.LTHR_RUNNING):
    candidate, _ = record_declared_candidate(
        session, via="test_fixture",
        sport=AnchorSport.RUNNING if anchor is AnchorId.LTHR_RUNNING else AnchorSport.CYCLING,
        anchor_id=anchor,
        value=value,
        source_date=date.today(),
        protocol_id=protocol,
        activity_id=str(activity.id),
    )
    return candidate


def test_a_reviewed_declaration_made_twice_is_one_row_named_by_its_activity_key(db_session):
    """A replay of the reviewed tier is recognised by the activity's durable key, which the
    declaration stores beside the analytics id the next transform re-mints."""
    from traen.db.models import ThresholdAnchorCandidate

    activity = _seed(db_session)
    evidence = _review(db_session, activity)
    first = _declare(db_session, activity, evidence.lthr_bpm)
    again = _declare(db_session, activity, evidence.lthr_bpm)
    db_session.commit()

    assert again.id == first.id
    assert first.evidence_ref["activity_keys"] == ["t-1800-run"]
    assert db_session.query(ThresholdAnchorCandidate).count() == 1


def test_reviewed_declaration_stores_high_and_not_self_reported(db_session):
    activity = _seed(db_session)
    evidence = _review(db_session, activity)
    candidate = _declare(db_session, activity, evidence.lthr_bpm)
    db_session.commit()

    assert candidate.source_type == CandidateSourceType.PROTOCOL_TEST
    assert candidate.protocol_quality == ProtocolQuality.HIGH
    assert candidate.evidence_ref["self_reported"] is False
    assert candidate.evidence_ref["activity_id"] == str(activity.id)
    assert candidate.evidence_ref["hr_source"] == "paired_sensor"
    # One verified window — ranks alongside an automatic extraction, not below it.
    assert candidate.supporting_efforts_count == 1


def test_reviewed_lthr_becomes_usable_for_zones(db_session):
    """The point of the whole spec: HR zones and the HR load model need a usable
    LTHR, and this is the only way to get one."""
    activity = _seed(db_session)
    evidence = _review(db_session, activity)
    _declare(db_session, activity, evidence.lthr_bpm)
    db_session.commit()

    result = get_threshold_state(
        sports=[AnchorSport.RUNNING], anchor_ids=[AnchorId.LTHR_RUNNING], anchor_families=None,
        as_of=datetime.now(), include_candidates=False,
        max_candidates_per_anchor=5, include_stale_candidates=False, session=db_session,
    )
    state = result.sport_states[AnchorSport.RUNNING]
    anchor = next(a for a in state.interpretation.authoritative_anchors if a.anchor_id == AnchorId.LTHR_RUNNING)
    conf = next(c for c in state.confidence.per_anchor if c.anchor_id == AnchorId.LTHR_RUNNING)

    assert anchor.selection_status == SelectionStatus.AUTHORITATIVE
    assert conf.confidence_level == ConfidenceLevel.HIGH
    assert conf.usable_for_zone_setting is True


def test_a_value_that_disagrees_with_the_samples_is_refused(db_session):
    """The gate that makes this tier earned rather than asserted — the agent
    accepts or declines the computed number, it does not get to adjust it."""
    activity = _seed(db_session)
    evidence = _review(db_session, activity)
    with pytest.raises(ValueError, match="does not match"):
        _declare(db_session, activity, evidence.lthr_bpm + 8)


def test_rounding_slack_is_allowed(db_session):
    activity = _seed(db_session)
    evidence = _review(db_session, activity)
    assert _declare(db_session, activity, evidence.lthr_bpm - 2) is not None


def test_a_failed_gate_blocks_the_write_entirely(db_session):
    activity = _seed(db_session, hr_source=HrSource.WRIST_OPTICAL)
    with pytest.raises(ValueError, match="does not support a reviewed lthr_run"):
        _declare(db_session, activity, 170)


def test_declaring_the_other_sports_lthr_is_refused(db_session):
    """Reaches the sport check before the anchor one — bike and run LTHR differ by
    5-10 bpm, so crossing them is a real error, not a technicality."""
    activity = _seed(db_session)
    with pytest.raises(ValueError, match="is a run protocol, not bike"):
        _declare(db_session, activity, 170, anchor=AnchorId.LTHR_CYCLING)


def test_declaring_an_anchor_the_protocol_does_not_measure_is_refused(db_session):
    """Same sport, wrong anchor: the protocol/anchor gate still runs on the
    reviewed path, before any activity is read."""
    activity = _seed(db_session)
    with pytest.raises(ValueError, match="does not measure critical_speed"):
        record_declared_candidate(
            db_session, via="test_fixture", sport=AnchorSport.RUNNING, anchor_id=AnchorId.CRITICAL_SPEED,
            value=170.0, source_date=date.today(),
            protocol_id="threshold_pace_30min", activity_id=str(activity.id),
        )


def test_reviewed_tier_does_not_leak_into_the_self_reported_tier(db_session):
    """A protocol declaration with no activity keeps its ACCEPTABLE/self-reported
    shape — the new tier is additive, not a rewrite of the old one."""
    candidate, _ = record_declared_candidate(
        db_session, via="test_fixture", sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=262.0,
        source_date=date.today(), protocol_id="ftp_20min",
    )
    assert candidate.protocol_quality == ProtocolQuality.ACCEPTABLE
    assert candidate.evidence_ref["self_reported"] is True
    assert candidate.supporting_efforts_count is None
