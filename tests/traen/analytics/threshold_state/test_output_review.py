"""Reviewed protocol OUTPUT — the extractor's gates, with the numbers attached,
and a declaration tier that is earned from the file rather than typed in.

Two things are pinned here. First, the pacing gate is judged across the effort's
QUARTERS, never raw samples: the 2026-08-19 ftp_20min — the test four gaps
waited for — was ridden to within 0.1 % between halves and the extractor still
refused it, because a raw-sample CV measures the power meter and the finishing
kick, not pacing. The Zwift fixture file, a synthetic ride of that shape, is the
regression. Second, `ftp` and
`threshold_pace` now have the reviewed `activity_id` tier LTHR has had since
2026-07-31: the write recomputes the value and refuses one that disagrees.
"""

from __future__ import annotations

import statistics
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.threshold_state.candidates import (
    derive_workout_candidates,
    failed_pacing_gates,
    pacing_profile,
    population_cv,
)
from traen.analytics.threshold_state.config import (
    MAX_MINUTE_BLOCK_CV,
    PACING_BLOCKS,
    PROTOCOL_EXTRACTION_RULES,
)
from traen.analytics.threshold_state.declare import record_declared_candidate
from traen.analytics.threshold_state.lthr_review import load_activity_for_review
from traen.analytics.threshold_state.models import ConfidenceLevel, SelectionStatus
from traen.analytics.threshold_state.output_review import review_protocol_output
from traen.analytics.threshold_state.service import get_threshold_state
from traen.db.models import (
    ActivityResult,
    ActivitySplit,
    ActivityStream,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    ProtocolQuality,
    ThresholdAnchorCandidate,
)
from traen.enums import SportType
from traen.schemas.streams import StreamPayload, encode_stream
from traen.transformers.fit_parser import parse_fit

_START = datetime(2026, 9, 16, 6, 30, tzinfo=timezone.utc)
_STEP_S = 5
_FIXTURE = Path(__file__).resolve().parents[2] / "transformers" / "fixtures" / "zwift_app_authored.fit"


def _fixture_test_lap_power() -> list[float]:
    """The 1200 s work lap of the Zwift fixture's FTP-test ride (synthetic:
    ``transformers/fixtures/make_zwift_fixture.py``), at the file's own 1 s records."""
    fit = parse_fit(_FIXTURE.read_bytes())
    lap = next(lap for lap in fit.laps if abs(lap.duration_s - 1200) <= 30)
    end = lap.start + timedelta(seconds=lap.duration_s)
    return [
        float(r.power)
        for r in fit.records
        if r.timestamp is not None and lap.start <= r.timestamp < end and r.power
    ]


# ── the pacing gate, judged over quarters ────────────────────────────────────


def test_the_fixture_ftp_test_passes_the_pacing_gate_over_quarters():
    """The regression the recalibration exists for, on a ride of its shape. Raw-sample
    CV on this lap is ~7 % (a 121 W boundary second, a kick to 409 W); its quarters
    sit within about 2 % of each other and its halves within 0.3 %. The old gate
    refused that shape."""
    values = _fixture_test_lap_power()
    rule = PROTOCOL_EXTRACTION_RULES["ftp_20min"]
    assert len(values) > 1100
    assert population_cv(values) > rule.max_cv, "the raw-sample CV is supposed to fail — that was the bug"

    profile = pacing_profile(values, step_s=1)
    assert profile is not None
    assert len(profile.block_means) == PACING_BLOCKS
    assert profile.cv < rule.max_cv
    assert abs(profile.fade) < 0.01
    # Minute blocks: ~2 % with the finishing kick included — under a third of the bound.
    assert profile.minute_cv < MAX_MINUTE_BLOCK_CV / 3
    assert statistics.mean(values) == pytest.approx(262, abs=1)


def test_surges_and_a_fade_are_still_refused_over_quarters():
    """Smoothing must not let a badly paced test through: a 330/310/295/285 W
    surge-and-fade ride fails both the quarter CV and the half fade."""
    rule = PROTOCOL_EXTRACTION_RULES["ftp_20min"]
    surge = [330.0] * 60 + [310.0] * 60 + [295.0] * 60 + [285.0] * 60
    profile = pacing_profile(surge, step_s=5)
    assert profile.cv > rule.max_cv
    assert profile.fade > rule.max_positive_fade


def test_an_interval_set_hides_in_identical_quarters_and_the_minute_cv_catches_it():
    """4 × [4 min on, 1 min off] has four IDENTICAL quarters and no fade —
    quarter means alone would pass it as a textbook time trial. The
    minute-block CV is the detector, and it is what the raw-sample CV used to
    do before granularity made it unusable."""
    rule = PROTOCOL_EXTRACTION_RULES["ftp_20min"]
    intervals = ([340.0] * 48 + [150.0] * 12) * 4
    profile = pacing_profile(intervals, step_s=5)
    assert profile.cv == 0.0 and profile.fade == 0.0
    assert profile.minute_cv > 2 * MAX_MINUTE_BLOCK_CV
    assert failed_pacing_gates(profile, rule) == ["minute_cv"]


def test_a_window_too_short_for_quarters_has_no_profile():
    assert pacing_profile([300.0, 301.0, 299.0], step_s=5) is None


# ── the reviewed output, end to end ─────────────────────────────────────────


def _seed(
    session,
    *,
    sport: SportType = SportType.BIKE,
    effort_s: int = 1200,
    power: list[float] | None = None,
    rpe: int | None = 9,
    anomalies: list[str] | None = None,
    gain_m: float | None = 0,
    warmup_s: int = 600,
    channel: str = "power",
    raw_data: dict | None = None,
) -> ActivityResult:
    """One test session: a warmup lap then a single 'work' lap of `effort_s`."""
    activity = add_activity(
        session, _START, sport=sport, minutes=(warmup_s + effort_s) // 60, key=f"out-{effort_s}-{sport.value}-{rpe}",
        raw_data=raw_data, workout_rpe=rpe * 10 if rpe is not None else None, anomalies=anomalies,
    )
    session.add_all([
        ActivitySplit(
            activity_result_id=activity.id, split_order=0, duration_seconds=warmup_s,
            split_type="warmup", stream_offset_s=0,
        ),
        ActivitySplit(
            activity_result_id=activity.id, split_order=1, duration_seconds=effort_s,
            split_type="work", stream_offset_s=warmup_s,
            elevation_gain_m=gain_m, elevation_loss_m=0,
        ),
    ])
    effort = power if power is not None else [305.0] * (effort_s // _STEP_S)
    series = [150.0] * (warmup_s // _STEP_S) + effort
    session.add(ActivityStream(
        activity_result_id=activity.id, step_s=_STEP_S, start_ts=_START,
        payload=encode_stream(StreamPayload(step_s=_STEP_S, channels={channel: series})),
    ))
    session.flush()
    return activity


def _review(session, activity, protocol="ftp_20min"):
    return review_protocol_output(session, load_activity_for_review(session, str(activity.id)), protocol)


def _declare(session, activity, value, *, anchor=AnchorId.FTP, protocol="ftp_20min"):
    candidate, _ = record_declared_candidate(
        session, via="test_fixture", sport=AnchorSport.CYCLING, anchor_id=anchor, value=value,
        source_date=date(2026, 9, 16), protocol_id=protocol, activity_id=str(activity.id),
    )
    return candidate


def _noisy_even_ride(effort_s: int = 1200) -> list[float]:
    """Even to the watt by quarter, rough to the sample — free-ride granularity
    plus a boundary bin and an end-kick, the shape of the Zwift fixture file."""
    n = effort_s // _STEP_S
    base = [305.0 + (17.0 if i % 2 else -17.0) for i in range(n)]  # raw cv ≈ 5.6 %
    base[0] = 121.0
    base[-6:] = [318.0, 341.0, 367.0, 392.0, 404.0, 352.0]
    return base


def test_an_even_ride_reviews_usable_with_the_formula_applied(db_session):
    activity = _seed(db_session)
    evidence = _review(db_session, activity)
    assert evidence.usable, evidence.refusals
    assert evidence.anchor_id is AnchorId.FTP and evidence.unit == "W"
    assert evidence.observed_mean == 305.0
    assert evidence.value == pytest.approx(0.95 * 305.0)
    assert evidence.display == "290 W"
    assert evidence.formula == "0.95 × 20-min mean power"
    assert len(evidence.block_means) == PACING_BLOCKS
    assert evidence.pacing_cv == 0.0 and evidence.fade == 0.0 and evidence.minute_cv == 0.0
    assert evidence.resolved_rpe == 9


def test_a_rough_but_even_ride_is_usable_because_quarters_not_samples_are_judged(db_session):
    activity = _seed(db_session, power=_noisy_even_ride())
    evidence = _review(db_session, activity)
    assert evidence.usable, evidence.refusals
    assert evidence.pacing_cv < PROTOCOL_EXTRACTION_RULES["ftp_20min"].max_cv


def test_surges_are_refused_with_the_quarters_shown(db_session):
    surge = [330.0] * 60 + [310.0] * 60 + [295.0] * 60 + [285.0] * 60
    activity = _seed(db_session, power=surge)
    evidence = _review(db_session, activity)
    assert not evidence.usable
    assert any("uneven pacing" in r for r in evidence.refusals)
    assert any("faded" in r for r in evidence.refusals)
    assert evidence.block_means == [330.0, 310.0, 295.0, 285.0]
    # The value is still computed — the coach sees what a self-reported
    # declaration on judgement would store — it is just not reviewable.
    assert evidence.value == pytest.approx(0.95 * 305.0)


def test_an_interval_set_in_a_test_lap_is_refused(db_session):
    intervals = ([340.0] * 48 + [150.0] * 12) * 4
    activity = _seed(db_session, power=intervals)
    evidence = _review(db_session, activity)
    assert not evidence.usable
    assert any("interval set" in r for r in evidence.refusals)
    assert evidence.pacing_cv == 0.0  # the quarters alone would have passed it


def test_no_reported_maximality_is_refused(db_session):
    activity = _seed(db_session, rpe=None)
    evidence = _review(db_session, activity)
    assert not evidence.usable
    assert any("maximality" in r for r in evidence.refusals)


def test_a_blocking_anomaly_is_refused(db_session):
    activity = _seed(db_session, anomalies=["power_spikes"])
    evidence = _review(db_session, activity)
    assert not evidence.usable
    assert any("power_spikes" in r for r in evidence.refusals)


def test_wrong_effort_length_is_refused(db_session):
    activity = _seed(db_session, effort_s=900)
    evidence = _review(db_session, activity)
    assert not evidence.usable
    assert any("20-minute work lap" in r for r in evidence.refusals)
    assert evidence.value is None


def test_sport_mismatch_is_refused(db_session):
    activity = _seed(db_session, sport=SportType.RUN, channel="speed", power=[4.1] * 240)
    evidence = _review(db_session, activity)
    assert any("bike protocol but this activity is run" in r for r in evidence.refusals)


def test_a_hilly_run_is_refused_for_threshold_pace(db_session):
    activity = _seed(
        db_session, sport=SportType.RUN, effort_s=1800, channel="speed",
        power=[4.1] * 360, gain_m=40,
    )
    evidence = _review(db_session, activity, protocol="threshold_pace_30min")
    assert not evidence.usable
    assert any("flat course" in r for r in evidence.refusals)
    assert evidence.anchor_id is AnchorId.THRESHOLD_PACE and evidence.unit == "m/s"


def test_a_flat_run_reviews_to_a_pace(db_session):
    activity = _seed(
        db_session, sport=SportType.RUN, effort_s=1800, channel="speed", power=[4.0] * 360,
    )
    evidence = _review(db_session, activity, protocol="threshold_pace_30min")
    assert evidence.usable, evidence.refusals
    assert evidence.value == pytest.approx(4.0)
    assert evidence.display == "4:10 min/km"


def test_a_protocol_with_no_extraction_rule_is_a_caller_bug(db_session):
    activity = _seed(db_session)
    with pytest.raises(ValueError, match="no server-side extraction"):
        _review(db_session, activity, protocol="ftp_ramp")


def test_a_jump_above_the_standing_protocol_result_is_flagged_not_refused(db_session):
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", date(2026, 5, 1),
                  protocol_quality=ProtocolQuality.ACCEPTABLE)
    db_session.flush()
    activity = _seed(db_session)
    evidence = _review(db_session, activity)
    assert evidence.usable
    assert evidence.standing_protocol_max == 250.0
    assert any("above the highest stored protocol result" in f for f in evidence.flags)


# ── the write path ───────────────────────────────────────────────────────────


def test_reviewed_ftp_stores_high_not_self_reported_with_the_pacing_on_record(db_session):
    activity = _seed(db_session, power=_noisy_even_ride())
    evidence = _review(db_session, activity)
    candidate = _declare(db_session, activity, evidence.value)
    db_session.commit()

    assert candidate.source_type == CandidateSourceType.PROTOCOL_TEST
    assert candidate.protocol_quality == ProtocolQuality.HIGH
    assert candidate.evidence_ref["self_reported"] is False
    assert candidate.evidence_ref["activity_id"] == str(activity.id)
    assert candidate.evidence_ref["computed_value"] == evidence.value
    assert candidate.evidence_ref["block_means"] == evidence.block_means
    assert candidate.evidence_ref["resolved_rpe"] == 9
    assert "(reviewed)" in candidate.derivation_method
    assert "quarters" in candidate.evidence_summary and "RPE 9" in candidate.evidence_summary
    assert candidate.supporting_efforts_count == 1


def test_reviewed_ftp_records_the_conditions_of_the_activity_it_was_reviewed_from(db_session):
    """#138: the reviewed tier has an activity behind it, so its block is read, not declared."""
    activity = _seed(
        db_session,
        power=_noisy_even_ride(),
        raw_data={"activityType": {"typeKey": "virtual_ride"}, "deviceId": 42},
    )
    evidence = _review(db_session, activity)
    candidate = _declare(db_session, activity, evidence.value)
    db_session.commit()

    block = candidate.evidence_ref["conditions"]
    assert block["state"] == "not_outdoor"
    assert block["setting"] == "indoor"
    assert block["device"] == "42"
    assert block["absent"] == {"pool_length_m": "not_applicable", "course": "not_applicable"}


def test_reviewed_ftp_becomes_a_usable_high_confidence_anchor(db_session):
    activity = _seed(db_session)
    evidence = _review(db_session, activity)
    _declare(db_session, activity, 290.0)  # the rounded number a coach would type
    db_session.commit()

    result = get_threshold_state(
        sports=[AnchorSport.CYCLING], anchor_ids=[AnchorId.FTP], anchor_families=None,
        as_of=datetime(2026, 9, 18), include_candidates=False,
        max_candidates_per_anchor=5, include_stale_candidates=False,
        session=db_session,
    )
    state = result.sport_states[AnchorSport.CYCLING]
    anchor = next(a for a in state.interpretation.authoritative_anchors if a.anchor_id == AnchorId.FTP)
    conf = next(c for c in state.confidence.per_anchor if c.anchor_id == AnchorId.FTP)
    assert anchor.selection_status == SelectionStatus.AUTHORITATIVE
    assert anchor.value == 290.0
    assert conf.confidence_level == ConfidenceLevel.HIGH
    assert conf.usable_for_zone_setting is True
    assert evidence.value == pytest.approx(289.75)


def test_a_value_that_disagrees_with_the_file_is_refused(db_session):
    """The agent accepts or declines the computed number; it does not shade it.
    1 % is rounding slack (289.75 -> 290), not room for 295."""
    activity = _seed(db_session)
    with pytest.raises(ValueError, match="does not match the 289.75 W computed"):
        _declare(db_session, activity, 295.0)


def test_a_failed_gate_blocks_the_write_entirely(db_session):
    activity = _seed(db_session, rpe=None)
    with pytest.raises(ValueError, match="does not support a reviewed ftp"):
        _declare(db_session, activity, 290.0)
    assert db_session.query(ThresholdAnchorCandidate).count() == 0


def test_an_anchor_with_no_reviewed_tier_says_so_before_reading_the_file(db_session):
    activity = _seed(db_session)
    with pytest.raises(ValueError, match="has no reviewed tier"):
        record_declared_candidate(
            db_session, via="test_fixture", sport=AnchorSport.CYCLING, anchor_id=AnchorId.LT1_POWER, value=200.0,
            source_date=date(2026, 9, 16), protocol_id="lt1_power_talk", activity_id=str(activity.id),
        )


def test_the_self_reported_tier_still_exists_for_a_refused_output(db_session):
    """The ladder's second rung: a coach may still declare on judgement, at
    ACCEPTABLE, when the review refused — the test was real even if the effort
    report is missing. LTHR has no such rung (test_lthr_review pins that)."""
    candidate, _ = record_declared_candidate(
        db_session, via="test_fixture", sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=290.0,
        source_date=date(2026, 9, 16), protocol_id="ftp_20min",
        note="review refused: no effort report; judged maximal from the file",
    )
    assert candidate.protocol_quality == ProtocolQuality.ACCEPTABLE
    assert candidate.evidence_ref["self_reported"] is True


# ── the automatic extractor judges the same shape ────────────────────────────


def _plan_link(db, activity: ActivityResult, protocol_id: str) -> None:
    from traen.db.coach_models import PlanSession, PlanWeek

    week = PlanWeek(iso_week="2026-W38", revision=1)
    db.add(week)
    db.flush()
    db.add(PlanSession(
        id="s_e1a1000006", iso_week=week.iso_week, ordinal=0, day="wed", sport="bike",
        title="FTP test", purpose="refresh anchor",
        prescription={"general_info": {"workout_type": "test", "test_protocol_id": protocol_id},
                      "session_structure": []},
        revision=1,
    ))
    activity.planned_session_id = "s_e1a1000006"
    db.flush()


def test_the_extractor_accepts_the_rough_even_ride_and_records_its_quarters(db_session):
    """Same ride, same gate, same numbers: what the review shows, the extractor
    judged. Before the recalibration this ride produced no candidate."""
    activity = _seed(db_session, power=_noisy_even_ride())
    _plan_link(db_session, activity, "ftp_20min")
    out = derive_workout_candidates(db_session, AnchorSport.CYCLING, as_of=datetime(2026, 9, 18))
    assert len(out) == 1
    candidate = out[0]
    assert candidate.value == pytest.approx(0.95 * statistics.mean(_noisy_even_ride()), rel=1e-6)
    assert len(candidate.evidence_ref["block_means"]) == PACING_BLOCKS
    assert candidate.evidence_ref["pacing_cv"] == _review(db_session, activity).pacing_cv
