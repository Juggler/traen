"""Issue #148 — the reviewed tier beyond the two steady time trials.

`css_400_200` is recomputed from the two laps that are its efforts; a complete
`cp_multi_trial` / `cs_multi_trial` battery is refitted from one trial activity
per trial inside the registry's spacing; `ftp_ramp` is refused by name with the
rule the protocol reference lacks. Every formula here is the reference's own, and
every refusal names what is missing — a partial battery, an ambiguous lap, a
missing effort report, trials too close or too far apart. The write path
recomputes the same evidence, so the tier is earned rather than asserted, and
the two existing protocols' tests (`test_output_review.py`) are untouched.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from tests.traen.analytics.threshold_state.evidence_fixtures import (
    CP_TRIALS,
    DAY1,
    STEP_S,
    add_lap,
    add_stream,
    cp_battery,
    cp_ride,
    css_swim,
    reload_for_review,
    review_activity,
)
from traen.analytics.threshold_state.battery_review import _ols, review_battery
from traen.analytics.threshold_state.config import (
    BATTERY_REVIEW_RULES,
    CANONICAL_TEST_PROTOCOL_IDS,
    CSS_REVIEW_RULES,
    DECLARABLE_TEST_PROTOCOLS,
    PROTOCOL_REVIEW_REFUSALS,
)
from traen.analytics.threshold_state.css_review import review_css
from traen.analytics.threshold_state.declare import record_declared_candidate, verify_battery
from traen.analytics.threshold_state.models import ConfidenceLevel, SelectionStatus
from traen.analytics.threshold_state.output_review import review_output, reviewable_protocols
from traen.analytics.threshold_state.service import get_threshold_state
from traen.db.models import (
    ActivityResult,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    ProtocolQuality,
    ThresholdAnchorCandidate,
)
from traen.enums import SportType
from traen.plan.test_protocols import BATTERY_TRIALS

# ── fixtures ─────────────────────────────────────────────────────────────────


def _plan_link(session, activity: ActivityResult, protocol_id: str, *, sport: str, ordinal: int) -> None:
    from sqlalchemy import select

    from traen.db.coach_models import PlanSession, PlanWeek

    week = session.execute(select(PlanWeek).where(PlanWeek.iso_week == "2026-W36")).scalar_one_or_none()
    if week is None:
        week = PlanWeek(iso_week="2026-W36", revision=1)
        session.add(week)
        session.flush()
    session.add(PlanSession(
        id=f"s_e1a1{ordinal:06d}", iso_week=week.iso_week, ordinal=ordinal, day="wed", sport=sport,
        title=f"test {ordinal}", purpose="anchor",
        prescription={"general_info": {"workout_type": "test", "test_protocol_id": protocol_id},
                      "session_structure": []},
        revision=1,
    ))
    activity.planned_session_id = f"s_e1a1{ordinal:06d}"
    session.flush()


# ── the CSS test session: warm-up, the 400, easy recovery, the 200, cool-down ──


def test_the_rule_tables_name_only_authorable_protocols_and_a_refusal_resolves_one_anchor():
    for table in (CSS_REVIEW_RULES, BATTERY_REVIEW_RULES, PROTOCOL_REVIEW_REFUSALS):
        assert set(table) <= CANONICAL_TEST_PROTOCOL_IDS
    for battery_id, rule in BATTERY_REVIEW_RULES.items():
        assert tuple(t.protocol_id for t in rule.trials) == BATTERY_TRIALS[battery_id]
        assert set(t.protocol_id for t in rule.trials) <= CANONICAL_TEST_PROTOCOL_IDS
        assert set(rule.anchor_ids) == DECLARABLE_TEST_PROTOCOLS[battery_id][1]
    for refused in PROTOCOL_REVIEW_REFUSALS:
        assert len(DECLARABLE_TEST_PROTOCOLS[refused][1]) == 1
    assert reviewable_protocols() == [
        "cp_multi_trial", "cs_multi_trial", "css_400_200", "ftp_20min", "threshold_pace_30min",
    ]


# ── ftp_ramp: refused by name ────────────────────────────────────────────────


def test_ftp_ramp_is_refused_with_the_missing_stage_rule_named(db_session):
    ride = review_activity(db_session, sport=SportType.BIKE, started_at=DAY1, key="ramp")
    add_lap(db_session, ride, 0, 60, offset_s=600)
    evidence = review_output(db_session, reload_for_review(db_session, ride), "ftp_ramp")
    assert evidence.usable is False and evidence.value is None
    assert evidence.anchor_id is AnchorId.FTP and evidence.sport is AnchorSport.CYCLING
    (reason,) = evidence.refusals
    assert "0.75 × power of the last completed 1-min stage" in reason
    assert "what completes a stage" in reason and "target or its recorded mean" in reason


def test_a_reviewed_ftp_ramp_declaration_is_refused_and_the_self_reported_rung_remains(db_session):
    ride = review_activity(db_session, sport=SportType.BIKE, started_at=DAY1, key="ramp-declare")
    add_lap(db_session, ride, 0, 60, offset_s=600)
    db_session.flush()
    with pytest.raises(ValueError, match="what completes a stage"):
        record_declared_candidate(
            db_session, via="test_fixture", sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=260.0,
            source_date=date(2026, 9, 1), protocol_id="ftp_ramp", activity_id=str(ride.id),
        )
    assert db_session.query(ThresholdAnchorCandidate).count() == 0
    candidate, _ = record_declared_candidate(
        db_session, via="test_fixture", sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=260.0,
        source_date=date(2026, 9, 1), protocol_id="ftp_ramp", note="last completed stage 347 W",
    )
    assert candidate.protocol_quality is ProtocolQuality.ACCEPTABLE
    assert candidate.evidence_ref["self_reported"] is True


def test_a_battery_id_through_the_single_activity_dispatcher_is_a_caller_error(db_session):
    ride = review_activity(db_session, sport=SportType.BIKE, started_at=DAY1, key="battery-single")
    with pytest.raises(ValueError, match="pass activity_keys"):
        review_output(db_session, reload_for_review(db_session, ride), "cp_multi_trial")
    with pytest.raises(ValueError, match="no server-side review"):
        review_output(db_session, reload_for_review(db_session, ride), "hr_max_cycling_ramp")


# ── css_400_200 ──────────────────────────────────────────────────────────────


def test_a_complete_css_test_reviews_to_the_reference_formula_with_its_provenance(db_session):
    swim = css_swim(db_session)
    evidence = review_css(db_session, swim, "css_400_200")
    assert evidence.usable, evidence.refusals
    assert evidence.anchor_id is AnchorId.CSS and evidence.unit == "m/s"
    assert evidence.value == pytest.approx(200 / (368 - 168), abs=1e-4)
    assert evidence.display == "1:40 min/100m"
    assert evidence.formula == "(400 − 200) m / (T400 − T200) s"
    long, short = evidence.efforts
    assert (long.distance_m, long.seconds, long.lengths) == (400.0, 368, 16)
    assert (short.distance_m, short.seconds, short.lengths) == (200.0, 168, 8)
    assert long.first_half_s == 184 and long.second_half_s == 184 and long.fade == 0.0
    assert evidence.pool_length_m == 25.0
    assert evidence.recovery_seconds == 740
    assert evidence.resolved_rpe == 9 and evidence.resolved_rpe_source == "watch"
    assert evidence.flags == []
    # The same dispatcher the write path uses lands on the same review.
    assert review_output(db_session, swim, "css_400_200").value == evidence.value


def test_a_faded_400_a_short_recovery_and_a_missing_pool_length_are_flags_not_refusals(db_session):
    swim = css_swim(db_session, first_half_400=152, recovery_gap_s=120)
    evidence = review_css(db_session, swim, "css_400_200")
    assert evidence.usable, evidence.refusals
    assert evidence.efforts[0].fade == pytest.approx(216 / 152 - 1, abs=1e-3)
    assert any("faded 42% from its first 200 m" in f for f in evidence.flags)
    assert any("only 2 min between the efforts" in f for f in evidence.flags)

    bare = css_swim(db_session, t400=372, lengths=False)
    evidence = review_css(db_session, bare, "css_400_200")
    assert evidence.usable, evidence.refusals
    assert evidence.pool_length_m is None and evidence.efforts[0].fade is None
    assert any("pool length not on record" in f for f in evidence.flags)
    assert any("pacing is unchecked" in f for f in evidence.flags)


_REST_ENDING = "; a rest inside the lap slows the 400 and understates CSS; check the lap"


def test_a_400_whose_lengths_fall_short_of_its_lap_is_flagged(db_session):
    """F13 (science pre-review R2 item 5, E-S44): the 400 m lap's timer minus its active lengths'
    seconds is flagged past 0.5 s × (lengths + 1), the worst case of whole-second rounding: 8.5 s
    in a 25 m pool (16 lengths), 4.5 s in a 50 m pool (8). Advisory: the value stays usable."""
    short = review_css(db_session, css_swim(db_session, unswum_400_s=9), "css_400_200")
    assert short.usable, short.refusals
    assert short.efforts[0].lengths == 16
    assert "the 400 m lap's lengths add up to 359 s, 9 s short of its 368 s timer" + _REST_ENDING in short.flags

    rounding = review_css(db_session, css_swim(db_session, unswum_400_s=8), "css_400_200")
    assert not any("short of its" in f for f in rounding.flags), rounding.flags

    long_pool = review_css(db_session, css_swim(db_session, pool_length_m=50.0, unswum_400_s=5), "css_400_200")
    assert long_pool.efforts[0].lengths == 8
    assert "the 400 m lap's lengths add up to 363 s, 5 s short of its 368 s timer" + _REST_ENDING in long_pool.flags
    within = review_css(db_session, css_swim(db_session, pool_length_m=50.0, unswum_400_s=4), "css_400_200")
    assert not any("short of its" in f for f in within.flags), within.flags


def test_a_rest_at_the_wall_inside_the_400_is_flagged_without_a_tolerance(db_session):
    """F13 (R2 item 5): any idle length inside the 400's wall clock is a recorded rest. Its 5 s
    sit inside the length-sum tolerance, so only the idle flag fires; neither refuses."""
    evidence = review_css(db_session, css_swim(db_session, idle_400_s=5), "css_400_200")
    assert evidence.usable, evidence.refusals
    assert "a rest at the wall (5 s) is recorded inside the 400 m lap" + _REST_ENDING in evidence.flags
    assert not any("short of its" in f for f in evidence.flags), evidence.flags


def test_a_length_missing_from_the_record_is_not_called_a_rest(db_session):
    """Post-review Must 1: with fewer lengths on record than the pool gives the 400, the
    seconds the lap holds beyond them may be a swum length the watch did not record, which
    understates nothing; the flag names both readings. R2's ending stays for a full count."""
    evidence = review_css(db_session, css_swim(db_session, drop_400_lengths=1), "css_400_200")
    short = [f for f in evidence.flags if "short of its" in f]
    assert short == [
        "the 400 m lap's lengths add up to 345 s, 23 s short of its 368 s timer; "
        "a length missing from the record or a rest inside the lap; check the lap"
    ]


def test_a_long_rest_at_the_wall_is_one_flag_not_two(db_session):
    """Post-review Should 1: the lap timer holds the idle seconds, so a 12 s rest at the wall in a
    25 m pool also left the active lengths 12 s short of the timer, past the 8.5 s tolerance,
    and raised both flags for one rest. The length sum now counts the idle seconds."""
    evidence = review_css(db_session, css_swim(db_session, idle_400_s=12), "css_400_200")
    rest_flags = [f for f in evidence.flags if f.endswith("check the lap")]
    assert rest_flags == ["a rest at the wall (12 s) is recorded inside the 400 m lap" + _REST_ENDING]


def test_the_untimed_halves_flag_says_why(db_session):
    """F14 (R2 item 5): the flag names the reason the halves went untimed, one of three."""
    def untimed(**kwargs) -> list[str]:
        flags = review_css(db_session, css_swim(db_session, **kwargs), "css_400_200").flags
        return [f for f in flags if "halves could not be timed" in f]

    assert untimed(t400=372, lengths=False) == [
        "the 400 m's halves could not be timed (its lengths or pool length are not on record); "
        "its pacing is unchecked"
    ]
    assert untimed(drop_400_lengths=1) == [
        "the 400 m's halves could not be timed (the lap holds 15 lengths where 16 were expected); "
        "its pacing is unchecked"
    ]
    # A 25-yard pool: 400 m is 17 lengths, which have no middle wall.
    assert untimed(pool_length_m=22.86) == [
        "the 400 m's halves could not be timed (17 lengths cannot be split in half); its pacing is unchecked"
    ]
    assert untimed() == []


def test_css_refusals_name_what_is_missing(db_session):
    swapped = review_css(db_session, css_swim(db_session, order_swapped=True), "css_400_200")
    assert not swapped.usable
    assert any("200 m effort precedes the 400 m" in r for r in swapped.refusals)

    not_slower = review_css(db_session, css_swim(db_session, t400=160, t200=168), "css_400_200")
    assert not not_slower.usable and not_slower.value is None
    assert any("was not slower than" in r for r in not_slower.refusals)

    no_rpe = review_css(db_session, css_swim(db_session, t400=361, rpe=None), "css_400_200")
    assert not no_rpe.usable
    assert any("maximality is not established" in r for r in no_rpe.refusals)
    assert no_rpe.value is not None  # still computed, so the coach sees the number a self-report would store

    ride = review_activity(db_session, sport=SportType.BIKE, started_at=DAY1, key="css-bike")
    wrong_sport = review_css(db_session, reload_for_review(db_session, ride), "css_400_200")
    assert any("swim protocol but this activity is bike" in r for r in wrong_sport.refusals)
    assert any("no 400 m lap" in r and "laps on record" in r for r in wrong_sport.refusals)


def test_a_warm_up_400_is_told_apart_by_the_work_label_or_refused_as_ambiguous(db_session):
    tie_broken = review_css(db_session, css_swim(db_session, extra_400_warmup=True), "css_400_200")
    assert tie_broken.usable, tie_broken.refusals
    assert tie_broken.efforts[0].split_order == 2

    ambiguous = review_css(
        db_session, css_swim(db_session, t400=362, extra_400_warmup=True, extra_400_is_work=True), "css_400_200"
    )
    assert not ambiguous.usable
    assert any("2 laps of 400 m and no single work lap" in r for r in ambiguous.refusals)


def test_a_swim_prescribed_as_another_protocol_is_refused(db_session):
    swim = css_swim(db_session, t400=363)
    _plan_link(db_session, swim, "lt1_swim_step", sport="swim", ordinal=0)
    evidence = review_css(db_session, reload_for_review(db_session, swim), "css_400_200")
    assert not evidence.usable
    assert evidence.prescribed_protocol_id == "lt1_swim_step"
    assert any("prescribed as lt1_swim_step" in r for r in evidence.refusals)


def test_a_reviewed_css_is_declared_at_high_quality_and_sets_zones(db_session):
    swim = css_swim(db_session)
    evidence = review_css(db_session, swim, "css_400_200")
    candidate, _ = record_declared_candidate(
        db_session, via="test_fixture", sport=AnchorSport.SWIMMING, anchor_id=AnchorId.CSS, value=evidence.value,
        source_date=date(2026, 9, 1), protocol_id="css_400_200", activity_id=str(swim.id),
        note="calm pool, felt fresh",
    )
    db_session.commit()
    assert candidate.source_type is CandidateSourceType.PROTOCOL_TEST
    assert candidate.protocol_quality is ProtocolQuality.HIGH
    assert candidate.supporting_efforts_count == 1
    assert candidate.derivation_method == "css_400_200: (400 − 200) m / (T400 − T200) s (reviewed)"
    ref = candidate.evidence_ref
    assert ref["self_reported"] is False and ref["activity_id"] == str(swim.id)
    assert ref["window_seconds"] is None and ref["pool_length_m"] == 25.0 and ref["recovery_seconds"] == 740
    assert [e["seconds"] for e in ref["efforts"]] == [368, 168]
    assert "400 m in 368 s (lap #1, halves 184/184 s)" in candidate.evidence_summary
    assert candidate.evidence_summary.endswith("calm pool, felt fresh")

    result = get_threshold_state(
        sports=[AnchorSport.SWIMMING], anchor_ids=[AnchorId.CSS], anchor_families=None,
        as_of=datetime(2026, 9, 3), include_candidates=False,
        max_candidates_per_anchor=5, include_stale_candidates=False,
        session=db_session,
    )
    state = result.sport_states[AnchorSport.SWIMMING]
    anchor = next(a for a in state.interpretation.authoritative_anchors if a.anchor_id == AnchorId.CSS)
    conf = next(c for c in state.confidence.per_anchor if c.anchor_id == AnchorId.CSS)
    assert anchor.selection_status is SelectionStatus.AUTHORITATIVE
    assert conf.confidence_level is ConfidenceLevel.HIGH and conf.usable_for_zone_setting is True


def test_a_css_that_disagrees_with_the_laps_or_fails_a_gate_is_not_written(db_session):
    swim = css_swim(db_session)
    with pytest.raises(ValueError, match="does not match the 1 m/s computed"):
        record_declared_candidate(
            db_session, via="test_fixture", sport=AnchorSport.SWIMMING, anchor_id=AnchorId.CSS, value=1.10,
            source_date=date(2026, 9, 1), protocol_id="css_400_200", activity_id=str(swim.id),
        )
    swapped = css_swim(db_session, t400=364, order_swapped=True)
    with pytest.raises(ValueError, match="does not support a reviewed css"):
        record_declared_candidate(
            db_session, via="test_fixture", sport=AnchorSport.SWIMMING, anchor_id=AnchorId.CSS, value=1.04,
            source_date=date(2026, 9, 1), protocol_id="css_400_200", activity_id=str(swapped.id),
        )
    assert db_session.query(ThresholdAnchorCandidate).count() == 0


# ── the CP battery ───────────────────────────────────────────────────────────


def _expected_cp() -> tuple[float, float]:
    slope, intercept, _r2 = _ols([float(t) for t, _ in CP_TRIALS], [w * t for t, w in CP_TRIALS])
    return slope, intercept / 1000.0


def test_a_complete_cp_battery_is_refitted_on_the_reference_form_with_full_provenance(db_session):
    rides = cp_battery(db_session)
    evidence = review_battery(db_session, list(reversed(rides)), "cp_multi_trial")  # any order in
    assert evidence.usable, evidence.refusals
    cp, w_prime = _expected_cp()
    assert evidence.values[AnchorId.CRITICAL_POWER] == pytest.approx(cp, abs=1e-3)
    assert evidence.values[AnchorId.W_PRIME] == pytest.approx(w_prime, abs=1e-3)
    assert evidence.units == {AnchorId.CRITICAL_POWER: "W", AnchorId.W_PRIME: "kJ"}
    assert evidence.displays[AnchorId.CRITICAL_POWER] == f"{round(cp)} W"
    assert evidence.fit.model == "W = W' + CP × t" and evidence.fit.r_squared > 0.99
    assert evidence.fit.points == [(180.0, 68400.0), (300.0, 105000.0), (720.0, 223200.0)]
    assert not hasattr(evidence.fit, "standard_error")
    # chronological once matched, whatever order they were passed in
    assert evidence.activity_ids == [str(r.id) for r in rides]
    assert evidence.activity_id == str(rides[-1].id)
    assert [t.protocol_id for t in evidence.trials] == list(BATTERY_TRIALS["cp_multi_trial"])
    assert [t.mean_power_w for t in evidence.trials] == [380.0, 350.0, 310.0]
    assert [t.started_after_seconds for t in evidence.trials] == [600, 600, 600]
    assert all(t.resolved_rpe == 9 and t.fade == 0.0 and len(t.block_means) == 4 for t in evidence.trials)
    assert evidence.spacing == {"separations_hours": [72.0, 72.0], "span_days": 6.0}
    assert evidence.flags == []


def test_a_partial_battery_is_refused_with_the_missing_trial_named(db_session):
    rides = cp_battery(db_session)
    evidence = review_battery(db_session, rides[:2], "cp_multi_trial")
    assert not evidence.usable and evidence.fit is None and evidence.values == {}
    (reason,) = evidence.refusals
    assert reason.startswith("partial battery: no 12 min (cp_multi_trial_12min) trial")
    assert "hand determination" in reason

    lone = review_battery(db_session, rides[:1], "cp_multi_trial")
    assert "no 5 min (cp_multi_trial_5min), 12 min (cp_multi_trial_12min) trial" in lone.refusals[0]


def test_the_single_session_variant_and_a_duplicated_trial_are_refused(db_session):
    rides = cp_battery(db_session, overrides={0: {"extra_trial_s": 300}})
    evidence = review_battery(db_session, rides, "cp_multi_trial")
    assert not evidence.usable
    assert any("holds laps matching 2 trials (3 min, 5 min)" in r for r in evidence.refusals)

    rides = cp_battery(db_session)
    twin = cp_ride(db_session, day=DAY1 + timedelta(days=8), duration_s=300, watts=352.0, key="cp-twin")
    evidence = review_battery(db_session, rides + [twin], "cp_multi_trial")
    assert any("two activities hold a 5 min trial" in r for r in evidence.refusals)
    twice = review_battery(db_session, rides + [rides[0]], "cp_multi_trial")
    assert any("was passed twice" in r for r in twice.refusals)


def test_battery_refusals_name_a_trial_by_its_day_never_its_analytics_id(db_session):
    """``test_review`` takes activity keys and maps every id it returns to one, but publishes the
    refusals verbatim: a refusal naming ``ActivityResult.id`` named a handle the caller never
    passed and the next transform re-mints (survey C-6). Each names the activity by its day."""
    rides = cp_battery(db_session)
    run = review_activity(db_session, sport=SportType.RUN, started_at=DAY1 + timedelta(days=1), key="cp-run")
    run = reload_for_review(db_session, run)
    twin = cp_ride(db_session, day=DAY1 + timedelta(days=8), duration_s=300, watts=352.0, key="cp-twin")
    two_hits = cp_battery(db_session, overrides={0: {"extra_trial_s": 300}})
    spiky = cp_battery(db_session, overrides={1: {"anomalies": ["power_spikes"]}})
    no_stream = cp_battery(db_session, overrides={2: {"stream": False}})
    prescribed = cp_battery(db_session)
    _plan_link(db_session, prescribed[1], "ftp_20min", sport="bike", ordinal=0)
    prescribed[1] = reload_for_review(db_session, prescribed[1])
    batteries = {
        "twice": rides + [rides[0]],
        "wrong sport": rides + [run],
        "two activities, one trial": rides + [twin],
        "two trials, one activity": two_hits,
        "untrustworthy file": spiky,
        "no stream": no_stream,
        "prescribed otherwise": prescribed,
    }
    for case, activities in batteries.items():
        refusals = review_battery(db_session, activities, "cp_multi_trial").refusals
        assert refusals, case
        for activity in activities:
            assert not any(str(activity.id) in r for r in refusals), (case, refusals)
    twice = review_battery(db_session, rides + [rides[0]], "cp_multi_trial").refusals
    assert twice == ["the activity of 2026-09-01 was passed twice"]
    wrong = review_battery(db_session, rides + [run], "cp_multi_trial").refusals
    assert "cp_multi_trial is a bike battery but the activity of 2026-09-02 is run" in wrong


def test_two_activities_of_one_day_are_named_apart_by_their_start(db_session):
    """A refusal naming two trials of one day by the day alone read "the 12 min trial
    (2026-09-01) came 6 h after the 3 min trial (2026-09-01)". Where a day holds two of the
    activities passed, each is named by its local start too; a day with one stays the day."""
    from traen.timezone import athlete_local

    rides = cp_battery(db_session, days=(0, 0.25, 6))
    refusals = review_battery(db_session, rides, "cp_multi_trial").refusals
    first, second = (f"2026-09-01 {athlete_local(ride.started_at):%H:%M}" for ride in rides[:2])
    assert first != second
    assert any(f"({second}) came 6 h after" in r and f"trial ({first})" in r for r in refusals), refusals
    # One activity on its day is named by the day alone (and passed twice is still one).
    twice = review_battery(db_session, rides + [rides[2]], "cp_multi_trial").refusals
    assert twice == ["the activity of 2026-09-07 was passed twice"]


def test_trials_too_close_or_too_spread_are_refused_by_the_registry_spacing(db_session):
    close = review_battery(db_session, cp_battery(db_session, days=(0, 1, 6)), "cp_multi_trial")
    assert not close.usable
    assert any("came 24 h after the 3 min trial" in r and "at least 48 h apart" in r for r in close.refusals)
    assert close.fit is not None  # the number is still shown; it is just not declarable

    spread = review_battery(db_session, cp_battery(db_session, days=(0, 4, 12)), "cp_multi_trial")
    assert any("spans 12.0 days" in r and "inside 10 days" in r for r in spread.refusals)


def test_each_trial_needs_its_own_effort_report_stream_and_a_clean_file(db_session):
    unrated = review_battery(db_session, cp_battery(db_session, rpes=(9, None, 9)), "cp_multi_trial")
    assert any("RPE 8 on the 5 min trial (2026-09-04)" in r for r in unrated.refusals)

    no_stream = review_battery(db_session, cp_battery(db_session, overrides={2: {"stream": False}}), "cp_multi_trial")
    assert any("no stored power stream for the 12 min trial" in r for r in no_stream.refusals)
    assert no_stream.fit is None

    spiky = review_battery(
        db_session, cp_battery(db_session, overrides={1: {"anomalies": ["power_spikes"]}}), "cp_multi_trial"
    )
    assert any("power_spikes" in r for r in spiky.refusals)


def test_a_trial_prescribed_as_another_test_cannot_join_the_battery(db_session):
    rides = cp_battery(db_session)
    _plan_link(db_session, rides[1], "ftp_20min", sport="bike", ordinal=0)
    rides[1] = reload_for_review(db_session, rides[1])
    evidence = review_battery(db_session, rides, "cp_multi_trial")
    assert not evidence.usable
    assert any("prescribed as ftp_20min, not cp_multi_trial_5min" in r for r in evidence.refusals)
    assert evidence.trials[1].prescribed_protocol_id == "ftp_20min"


def test_a_lone_trial_lap_is_never_a_fitted_result():
    """The per-trial ids never declare a fit: only the battery-level id does."""
    for trial in BATTERY_TRIALS["cp_multi_trial"] + BATTERY_TRIALS["cs_multi_trial"]:
        assert trial not in DECLARABLE_TEST_PROTOCOLS


def test_trials_that_do_not_describe_a_power_duration_curve_are_refused_by_the_band(db_session):
    """A 12-min trial at HIGHER power than the 3-min one fits a negative W'."""
    rides = []
    for i, (duration_s, watts) in enumerate(((180, 300.0), (300, 320.0), (720, 340.0))):
        rides.append(cp_ride(
            db_session, day=DAY1 + timedelta(days=3 * i), duration_s=duration_s, watts=watts, key=f"cp-neg-{i}"
        ))
    evidence = review_battery(db_session, rides, "cp_multi_trial")
    assert not evidence.usable and evidence.fit is not None
    assert evidence.values[AnchorId.W_PRIME] < 0
    assert any("fitted w_prime" in r and "outside the plausible" in r for r in evidence.refusals)


def test_both_fitted_anchors_are_declared_from_the_battery_and_rank_on_three_efforts(db_session):
    rides = cp_battery(db_session)
    ids = [str(r.id) for r in rides]
    cp, w_prime = _expected_cp()
    cp_row, _ = record_declared_candidate(
        db_session, via="test_fixture", sport=AnchorSport.CYCLING, anchor_id=AnchorId.CRITICAL_POWER, value=round(cp),
        source_date=date(2026, 9, 7), protocol_id="cp_multi_trial", activity_ids=ids, note="all three indoors",
    )
    w_row, _ = record_declared_candidate(
        db_session, via="test_fixture", sport=AnchorSport.CYCLING, anchor_id=AnchorId.W_PRIME, value=round(w_prime, 1),
        source_date=date(2026, 9, 7), protocol_id="cp_multi_trial", activity_ids=ids,
    )
    db_session.commit()
    for row in (cp_row, w_row):
        assert row.source_type is CandidateSourceType.PROTOCOL_TEST
        assert row.protocol_quality is ProtocolQuality.HIGH
        assert row.supporting_efforts_count == 3
        ref = row.evidence_ref
        assert ref["self_reported"] is False
        assert ref["activity_id"] == ids[-1] and ref["activity_ids"] == ids
        assert len(ref["activity_keys"]) == 3  # one durable key per trial: what a replay matches on
        assert ref["window_seconds"] is None
        assert [t["protocol_id"] for t in ref["trials"]] == list(BATTERY_TRIALS["cp_multi_trial"])
        assert ref["fit"]["model"] == "W = W' + CP × t" and "standard_error" not in ref["fit"]
        assert set(ref["computed_values"]) == {"critical_power", "w_prime"}
        assert row.derivation_method == (
            "cp_multi_trial: OLS W = W' + CP × t over 3 min, 5 min, 12 min trials (reviewed)"
        )
        assert "3 min 2026-09-01: 380 W, RPE 9" in row.evidence_summary
        assert "3 sessions over 6 days" in row.evidence_summary
    assert cp_row.evidence_summary.endswith("all three indoors")
    assert cp_row.unit == "W" and w_row.unit == "kJ"

    result = get_threshold_state(
        sports=[AnchorSport.CYCLING], anchor_ids=[AnchorId.CRITICAL_POWER, AnchorId.W_PRIME], anchor_families=None,
        as_of=datetime(2026, 9, 9), include_candidates=False,
        max_candidates_per_anchor=5, include_stale_candidates=False,
        session=db_session,
    )
    state = result.sport_states[AnchorSport.CYCLING]
    for anchor_id in (AnchorId.CRITICAL_POWER, AnchorId.W_PRIME):
        anchor = next(a for a in state.interpretation.authoritative_anchors if a.anchor_id == anchor_id)
        conf = next(c for c in state.confidence.per_anchor if c.anchor_id == anchor_id)
        assert anchor.selection_status is SelectionStatus.AUTHORITATIVE
        assert conf.confidence_level is ConfidenceLevel.HIGH


def test_the_battery_write_refuses_a_shaded_value_a_partial_set_and_a_misrouted_call(db_session):
    rides = cp_battery(db_session)
    ids = [str(r.id) for r in rides]
    cp, _ = _expected_cp()
    with pytest.raises(ValueError, match="does not match the .* fitted from the"):
        verify_battery(db_session, ids, "cp_multi_trial", AnchorId.CRITICAL_POWER, cp * 1.05)
    with pytest.raises(ValueError, match="partial battery"):
        verify_battery(db_session, ids[:2], "cp_multi_trial", AnchorId.CRITICAL_POWER, cp)
    with pytest.raises(ValueError, match="yields critical_power, w_prime, not ftp"):
        verify_battery(db_session, ids, "cp_multi_trial", AnchorId.FTP, cp)
    with pytest.raises(ValueError, match="is not a multi-trial battery"):
        verify_battery(db_session, ids, "ftp_20min", AnchorId.FTP, cp)
    with pytest.raises(ValueError, match="not found"):
        verify_battery(db_session, ids[:2] + ["deadbeef"], "cp_multi_trial", AnchorId.CRITICAL_POWER, cp)
    with pytest.raises(ValueError, match="not both"):
        record_declared_candidate(
            db_session, via="test_fixture", sport=AnchorSport.CYCLING, anchor_id=AnchorId.CRITICAL_POWER, value=cp,
            source_date=date(2026, 9, 7), protocol_id="cp_multi_trial", activity_id=ids[0], activity_ids=ids,
        )
    with pytest.raises(ValueError, match="pass activity_keys"):
        record_declared_candidate(
            db_session, via="test_fixture", sport=AnchorSport.CYCLING, anchor_id=AnchorId.CRITICAL_POWER, value=cp,
            source_date=date(2026, 9, 7), protocol_id="cp_multi_trial", activity_id=ids[0],
        )
    assert db_session.query(ThresholdAnchorCandidate).count() == 0


# ── the CS battery ───────────────────────────────────────────────────────────

_CS_TRIALS = ((1000.0, 240), (1609.0, 420), (3000.0, 780))


def _cs_run(
    session, *, day: datetime, distance_m: float, duration_s: int, key: str, first_half_s: float | None = None,
    gain_m: float = 0.0, distance_channel: bool = True, recorded_distance_m: float | None = None,
    pause: tuple[int, int] | None = None, distance_scale: float = 1.0,
) -> ActivityResult:
    """One run trial: its lap is the last, and its stream ends a bin past the lap's timer. ``pause``
    is (seconds into the lap, seconds paused): the distance holds still and the wall clock runs on.
    ``distance_scale`` shortens the distance channel against the lap (a GPS that reads short)."""
    run = review_activity(session, sport=SportType.RUN, started_at=day, key=key)
    add_lap(session, run, 0, 600, offset_s=0, split_type="warmup", distance_m=1500.0)
    add_lap(session, run, 1, duration_s, offset_s=600, distance_m=recorded_distance_m or distance_m, gain_m=gain_m)
    if distance_channel:
        first = first_half_s if first_half_s is not None else duration_s / 2
        second = duration_s - first
        series: list[float | None] = [i * STEP_S * 2.5 for i in range(600 // STEP_S)]
        base = series[-1] + STEP_S * 2.5
        trial: list[float | None] = []
        for i in range(duration_s // STEP_S + 1):
            t = i * STEP_S
            covered = (t / first) * (distance_m / 2) if t <= first else distance_m / 2 + ((t - first) / second) * (
                distance_m / 2
            )
            trial.append(base + min(covered, distance_m) * distance_scale)
        if pause is not None:
            at = pause[0] // STEP_S
            trial[at:at] = [trial[at]] * (pause[1] // STEP_S)
        add_stream(session, run, {"distance": series + trial})
    return reload_for_review(session, run)


def _cs_battery(session, overrides=None) -> list[ActivityResult]:
    overrides = overrides or {}
    runs = []
    for i, (distance_m, duration_s) in enumerate(_CS_TRIALS):
        params = {"distance_m": distance_m, "duration_s": duration_s} | overrides.get(i, {})
        runs.append(_cs_run(session, day=DAY1 + timedelta(days=3 * i), key=f"cs-{i}", **params))
    return runs


def test_a_complete_cs_battery_uses_nominal_distance_over_lap_time_and_the_reference_pacing_flag(db_session):
    evidence = review_battery(db_session, _cs_battery(db_session), "cs_multi_trial")
    assert evidence.usable, evidence.refusals
    slope, intercept, _ = _ols([float(t) for _, t in _CS_TRIALS], [d for d, _ in _CS_TRIALS])
    assert evidence.values[AnchorId.CRITICAL_SPEED] == pytest.approx(slope, abs=1e-3)
    assert evidence.values[AnchorId.D_PRIME] == pytest.approx(intercept, abs=1e-3)
    assert evidence.units == {AnchorId.CRITICAL_SPEED: "m/s", AnchorId.D_PRIME: "m"}
    assert evidence.displays[AnchorId.CRITICAL_SPEED].endswith("min/km")
    assert evidence.fit.model == "d = CS × t + D'"
    assert [t.distance_m for t in evidence.trials] == [1000.0, 1609.0, 3000.0]
    halves = [(t.first_half_s, t.second_half_s) for t in evidence.trials]
    assert halves == [(120.0, 120.0), (210.0, 210.0), (390.0, 390.0)]
    assert evidence.flags == []

    fast_start = review_battery(
        db_session, _cs_battery(db_session, overrides={0: {"first_half_s": 110.0}}), "cs_multi_trial"
    )
    assert fast_start.usable, fast_start.refusals
    assert fast_start.trials[0].fade == pytest.approx(130 / 110 - 1, abs=1e-3)
    assert any("1000 m trial's first half was 18.2% faster than its second (> 3%)" in f for f in fast_start.flags)

    untimed = review_battery(
        db_session, _cs_battery(db_session, overrides={1: {"distance_channel": False}}), "cs_multi_trial"
    )
    assert untimed.usable
    assert any("1609 m trial's halves could not be timed" in f for f in untimed.flags)


def test_a_run_trials_halves_are_timed_on_one_clock_or_say_why_they_are_not(db_session):
    """Survey C-9. The first half was wall clock from the lap's start, so a pause in it made the
    first half slower and the second (the timer minus that) faster by the pause: a 60 s pause hid a
    360 s / 420 s fast start as 420 s / 360 s. The halves are timed only on a lap that held no
    pause, where the wall clock is the timer, and an untimed trial's flag says which of its causes."""
    def untimed(**override) -> tuple[list[str], tuple]:
        evidence = review_battery(db_session, _cs_battery(db_session, overrides={2: override}), "cs_multi_trial")
        trial = evidence.trials[2]
        return [f for f in evidence.flags if "halves could not be timed" in f], (trial.first_half_s, trial.fade)

    assert untimed(first_half_s=360.0, pause=(180, 60)) == (
        ["the 3000 m trial's halves could not be timed (the lap held a pause) — its pacing is unchecked"],
        (None, None),
    )
    assert untimed(distance_scale=0.4)[0] == [
        "the 3000 m trial's halves could not be timed (the distance channel does not reach half the trial's "
        "distance inside the lap) — its pacing is unchecked"
    ]
    assert untimed(distance_channel=False)[0] == [
        "the 3000 m trial's halves could not be timed (no distance channel over the lap) — its pacing is unchecked"
    ]
    assert untimed(first_half_s=360.0) == ([], (360.0, pytest.approx(420 / 360 - 1, abs=1e-3)))


def test_a_hilly_or_over_long_run_trial_is_refused(db_session):
    hilly = review_battery(db_session, _cs_battery(db_session, overrides={2: {"gain_m": 40.0}}), "cs_multi_trial")
    assert not hilly.usable
    assert any("3000 m trial (2026-09-07) climbs or descends more than 15 m" in r for r in hilly.refusals)

    slow = review_battery(db_session, _cs_battery(db_session, overrides={2: {"duration_s": 960}}), "cs_multi_trial")
    assert not slow.usable
    assert any("took 960 s, outside the 120–900 s window" in r for r in slow.refusals)


# ── the 120–900 s window's edges (E-S05), inclusive, on both batteries ───────

_WINDOW = "outside the 120–900 s window"


def test_the_cs_window_takes_120_and_900_s_and_refuses_119_and_901_s(db_session):
    """A run trial is matched by distance, so its time can sit on either edge."""
    inside = review_battery(
        db_session, _cs_battery(db_session, overrides={0: {"duration_s": 120}, 2: {"duration_s": 900}}),
        "cs_multi_trial",
    )
    assert not [r for r in inside.refusals if _WINDOW in r], inside.refusals
    outside = review_battery(
        db_session, _cs_battery(db_session, overrides={0: {"duration_s": 119}, 2: {"duration_s": 901}}),
        "cs_multi_trial",
    )
    assert any(f"took 119 s, {_WINDOW}" in r for r in outside.refusals), outside.refusals
    assert any(f"took 901 s, {_WINDOW}" in r for r in outside.refusals), outside.refusals


def test_the_cp_window_takes_120_and_900_s_and_refuses_119_and_901_s(db_session, monkeypatch):
    """A ride trial is matched by its target duration and tolerance (3, 5 and 12 min), so
    no lap that matches a real trial reaches an edge: the edge is pinned on a battery whose
    shortest and longest trials are moved onto it, with the window itself unchanged."""
    from dataclasses import replace

    rule = BATTERY_REVIEW_RULES["cp_multi_trial"]
    short, middle, long_ = rule.trials
    assert rule.trial_duration_bounds_s == (120, 900)
    monkeypatch.setitem(BATTERY_REVIEW_RULES, "cp_multi_trial", replace(rule, trials=(
        replace(short, target_duration_seconds=120, duration_tolerance_seconds=2),
        middle,
        replace(long_, target_duration_seconds=900, duration_tolerance_seconds=2),
    )))

    def battery(first_s: int, last_s: int, tag: str) -> list[ActivityResult]:
        trials = ((first_s, 400.0), (300, 350.0), (last_s, 300.0))
        return [
            cp_ride(db_session, day=DAY1 + timedelta(days=3 * i), duration_s=s, watts=w, key=f"cp-edge-{tag}-{i}")
            for i, (s, w) in enumerate(trials)
        ]

    inside = review_battery(db_session, battery(120, 900, "in"), "cp_multi_trial")
    assert not [r for r in inside.refusals if _WINDOW in r], inside.refusals
    outside = review_battery(db_session, battery(119, 901, "out"), "cp_multi_trial")
    assert any(f"took 119 s, {_WINDOW}" in r for r in outside.refusals), outside.refusals
    assert any(f"took 901 s, {_WINDOW}" in r for r in outside.refusals), outside.refusals


def test_a_run_lap_that_matches_no_trial_distance_is_named_in_the_refusal(db_session):
    runs = _cs_battery(db_session, overrides={1: {"recorded_distance_m": 1500.0}})
    evidence = review_battery(db_session, runs, "cs_multi_trial")
    assert not evidence.usable
    assert any("holds no single work lap matching a trial of 1000 m, 1609 m, 3000 m" in r for r in evidence.refusals)
    assert any("#1 1500 m / 420 s (work)" in r for r in evidence.refusals)
