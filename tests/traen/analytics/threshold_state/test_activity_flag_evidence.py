"""A flagged recording is no threshold evidence and no execution evidence (WP34, WORKLOG D63).

The readers here honoured a narrower set of anomalies than ``BLOCKING_ANOMALIES``, or none, and now honour
the flag through the one predicate ``athlete_flagged`` and nothing else: the provisional LTHR pool, the
reviewed LTHR (and with it ``declare_threshold``), and the execution flags behind ``week_review`` and the
``thresholds`` retest reason. The numbers are the WP34 science pre review's ("Tests the science needs").
Every recording, key and value is invented. Direct ``ThresholdAnchorCandidate``-free fixtures: the
pipeline reads only the rows below.
"""

from __future__ import annotations

import datetime

import pytest
from sqlalchemy import select

from tests.traen.analytics.test_execution_flags import _act, _adherence, _clean
from tests.traen.analytics.threshold_state.evidence_fixtures import derive_lthr, hr_session, steady_series
from tests.traen.analytics.threshold_state.test_protocol_windows import _test_session
from traen.analytics.execution_flags import ExecutionFlagsResult
from traen.analytics.flagged_recording import flagged_count_sentence, flagged_refusal
from traen.analytics.threshold_state.candidates import ProvisionalLthrEvidence, athlete_flagged
from traen.analytics.threshold_state.declare import verify_against_activity
from traen.analytics.threshold_state.lthr_review import review_lthr_window
from traen.analytics.threshold_state.output_review import review_protocol_output
from traen.db.models import ATHLETE_FLAGGED, ActivityFlag, ActivityResult, AnchorId, RawActivity
from traen.enums import HrSource, SportType

REASON = "the strap slipped: the HR is the cadence"
#: Strings a sentence about a flag must never carry (the science pre review's Q4, rule 1).
_NEVER = ("the transform flagged", ATHLETE_FLAGGED, "GPS spike")


def _set_flag(db, activity: ActivityResult, *, on: bool, reason: str = REASON) -> None:
    """The flag as ``traen flag`` leaves it: the table's row, and the code every transform writes."""
    raw = db.get(RawActivity, activity.raw_activity_id)
    if on:
        db.add(ActivityFlag(provider=raw.provider, provider_activity_id=raw.provider_activity_id, reason=reason))
        activity.anomalies = [*(activity.anomalies or []), ATHLETE_FLAGGED]
    else:
        live = db.execute(select(ActivityFlag).where(
            ActivityFlag.provider_activity_id == raw.provider_activity_id, ActivityFlag.unflagged_at.is_(None),
        )).scalar_one()
        live.unflagged_at = datetime.datetime.now(datetime.UTC)
        activity.anomalies = [code for code in activity.anomalies or [] if code != ATHLETE_FLAGGED] or None
    db.flush()


def test_the_predicate_reads_the_stored_code_and_nothing_else():
    assert athlete_flagged([ATHLETE_FLAGGED])
    assert athlete_flagged(["hr_dropouts", ATHLETE_FLAGGED])
    assert not athlete_flagged(None)
    assert not athlete_flagged([])
    assert not athlete_flagged(["power_spikes", "multisport_fit", "unmapped_type_key"])


# ── the provisional LTHR ─────────────────────────────────────────────────────


def test_a_flagged_session_leaves_the_provisional_lthr_and_returns_on_unflag(db_session):
    """Four strap sessions at 160, 158, 155 and a glitched 175: the median of the top three is 160 with
    the glitch, 158 without it, and 160 again the moment the flag is taken back."""
    for days_ago, bpm in ((30, 160), (23, 158), (16, 155)):
        hr_session(db_session, days_ago=days_ago, hr=steady_series(bpm, 25), hr_source=HrSource.PAIRED_SENSOR)
    glitch = hr_session(db_session, days_ago=9, hr=steady_series(175, 25), hr_source=HrSource.PAIRED_SENSOR)

    (before,) = derive_lthr(db_session)
    assert before.value == pytest.approx(160.0, abs=0.5)

    _set_flag(db_session, glitch, on=True)
    (flagged,) = derive_lthr(db_session)
    assert flagged.value == pytest.approx(158.0, abs=0.5)
    evidence = ProvisionalLthrEvidence.model_validate(flagged.evidence_ref)
    assert str(glitch.id) not in evidence.contributing_activity_ids
    assert evidence.sessions_scanned == 3

    _set_flag(db_session, glitch, on=False)
    (after,) = derive_lthr(db_session)
    assert after.value == before.value and after.evidence_ref == before.evidence_ref


def test_a_flagged_peak_no_longer_reads_the_estimate_as_a_floor(db_session):
    """One glitched minute at 215 bpm made three honest 150s read as a floor (150/215 < 82 %)."""
    for days_ago in (30, 23, 16):
        hr_session(db_session, days_ago=days_ago, hr=steady_series(150, 25), hr_source=HrSource.PAIRED_SENSOR)
    spike = steady_series(150, 25)
    spike[200:212] = [215.0] * 12  # one minute, 5-s bins
    glitch = hr_session(db_session, days_ago=9, hr=spike, hr_source=HrSource.WRIST_OPTICAL)

    (before,) = derive_lthr(db_session)
    assert ProvisionalLthrEvidence.model_validate(before.evidence_ref).floor_suspected

    _set_flag(db_session, glitch, on=True)
    (after,) = derive_lthr(db_session)
    evidence = ProvisionalLthrEvidence.model_validate(after.evidence_ref)
    assert not evidence.floor_suspected
    assert evidence.peak_60s_hr_bpm < 160


def test_a_flag_that_leaves_two_strap_sessions_falls_back_to_the_mixed_set(db_session):
    """Three straps (160, 158 and a glitched 175) and three wrist sessions (150, 148, 146): with the glitch
    the strap set is used, median 160; without it two straps are no population, and the estimate is the
    median of the top three of all five qualifying sessions, 158, on the mixed basis."""
    for days_ago, bpm in ((30, 160), (23, 158)):
        hr_session(db_session, days_ago=days_ago, hr=steady_series(bpm, 25), hr_source=HrSource.PAIRED_SENSOR)
    glitch = hr_session(db_session, days_ago=9, hr=steady_series(175, 25), hr_source=HrSource.PAIRED_SENSOR)
    for days_ago, bpm in ((28, 150), (21, 148), (14, 146)):
        hr_session(db_session, days_ago=days_ago, hr=steady_series(bpm, 25))

    (before,) = derive_lthr(db_session)
    assert before.value == pytest.approx(160.0, abs=0.5)
    assert ProvisionalLthrEvidence.model_validate(before.evidence_ref).sensor_basis == "paired_sensor"

    _set_flag(db_session, glitch, on=True)
    (after,) = derive_lthr(db_session)
    assert after.value == pytest.approx(158.0, abs=0.5)
    assert ProvisionalLthrEvidence.model_validate(after.evidence_ref).sensor_basis == "mixed"


def test_no_flag_leaves_the_provisional_pool_as_it_was(db_session):
    """The pool still refuses only what it refused: a transform artefact outside its set stays in."""
    for days_ago, bpm in ((30, 160), (23, 158), (16, 155)):
        hr_session(db_session, days_ago=days_ago, hr=steady_series(bpm, 25), anomalies=["power_spikes"])
    (candidate,) = derive_lthr(db_session)
    assert candidate.value == pytest.approx(158.0, abs=0.5)


# ── the reviewed LTHR, test_review and declare_threshold ─────────────────────


def _ftp_test_with_strap_hr(db):
    """A completed ftp_20min with a steady strap HR of 170 bpm across the effort lap, rated 9."""
    activity = _test_session(
        db, active=[170.0] * 240, marked=True, channel="hr", warmup=130.0, cooldown=120.0, protocol="ftp_20min",
    )
    assert activity.hr_source is HrSource.PAIRED_SENSOR
    return activity


def test_a_flagged_ftp_test_gives_no_reviewed_lthr_and_cannot_be_declared(db_session):
    activity = _ftp_test_with_strap_hr(db_session)
    clean = review_lthr_window(db_session, activity, "ftp_20min")
    assert clean.usable and clean.lthr_bpm == 170, clean.refusals

    _set_flag(db_session, activity, on=True)
    flagged = review_lthr_window(db_session, activity, "ftp_20min")
    assert not flagged.usable
    (refusal,) = [r for r in flagged.refusals if "glitch" in r]
    assert refusal == flagged_refusal(REASON)
    assert REASON in refusal and "time, distance and load still count" in refusal and "traen unflag" in refusal
    assert not any(word in refusal for word in _NEVER)
    with pytest.raises(ValueError, match="flagged as a glitch"):
        verify_against_activity(db_session, str(activity.id), "ftp_20min", AnchorId.LTHR_CYCLING, 170)

    _set_flag(db_session, activity, on=False)
    assert review_lthr_window(db_session, activity, "ftp_20min").usable
    verify_against_activity(db_session, str(activity.id), "ftp_20min", AnchorId.LTHR_CYCLING, 170)


def test_the_output_review_says_the_flag_in_words_and_lists_no_bare_code(db_session):
    """The FTP review refused a flagged test before WP34; now it says why in the flag's words, and the
    published anomaly list keeps the transform's codes only."""
    activity = _test_session(db_session, active=[300.0] * 240, marked=True, protocol="ftp_20min")
    activity.anomalies = ["clock_jump"]
    _set_flag(db_session, activity, on=True)

    evidence = review_protocol_output(db_session, activity, "ftp_20min")
    assert not evidence.usable
    assert evidence.anomalies == ["clock_jump"]
    assert flagged_refusal(REASON) in evidence.refusals
    assert not any(word in refusal for refusal in evidence.refusals for word in _NEVER)

    # A transform artefact keeps its sentence, unchanged, beside the flag's.
    activity.anomalies = ["power_spikes", ATHLETE_FLAGGED]
    refusals = review_protocol_output(db_session, activity, "ftp_20min").refusals
    assert "the transform flagged power_spikes — the power channel is not trustworthy" in refusals
    assert flagged_refusal(REASON) in refusals


# ── the execution flags ──────────────────────────────────────────────────────


def _overshoot_rides(flag_one: bool) -> list[ActivityResult]:
    rows = [
        _act(d, rpe=3, intensity_ratio=0.85, compared=_adherence(0.05))
        for d in (6, 8, 13)
    ]
    if flag_one:
        rows[0].anomalies = [ATHLETE_FLAGGED]
    return rows


def test_a_flagged_session_is_no_execution_evidence_in_any_class():
    """Three rides beating their power targets read as a stale-low FTP; with one of them flagged, two
    are not enough, and neither the headroom nor the retest reason it drives fires."""
    assert "anchor_stale_low" in {f.flag for f in _clean(_overshoot_rides(flag_one=False))}
    flags = _clean(_overshoot_rides(flag_one=True))
    assert {f.flag for f in flags} == {"neutral"}

    # The RPE-versus-output and under-target classes rest on the recording too: three hard-felt
    # sessions under their targets read as overreach; with one flagged, two RPE readings are no median
    # and nothing fires.
    runs = [
        _act(d, rpe=9, intensity_ratio=0.70, sport_type=SportType.RUN, compared=_adherence(-0.08))
        for d in (6, 9, 12)
    ]
    assert "overreach_candidate" in {f.flag for f in _clean(runs)}
    runs[1].anomalies = [ATHLETE_FLAGGED]
    assert {f.flag for f in _clean(runs)} == {"neutral"}


def test_week_review_counts_the_flagged_sessions_left_out_only_when_there_is_one():
    plain = ExecutionFlagsResult(as_of=datetime.date(2026, 7, 20)).agent_view()
    assert "flagged_left_out" not in plain
    keys = ["9400000001", "9400000002"]
    counted = ExecutionFlagsResult(as_of=datetime.date(2026, 7, 20), flagged_left_out=keys).agent_view()
    sentence = counted["flagged_left_out"]
    assert sentence == flagged_count_sentence(2, "left out of every execution flag in this window", keys=keys)
    assert sentence.startswith("2 recordings flagged as a glitch (9400000001, 9400000002) left out")
    assert "activity_detail" in sentence and "traen flags" in sentence
    assert "their time, distance and load still count" in sentence
    assert not any(word in sentence for word in _NEVER)
