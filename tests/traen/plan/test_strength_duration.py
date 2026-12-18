"""Strength time realism: the structural duration estimate and its two gates.

Strength is the one sport whose planned minutes are not derived at write time,
so `estimated_duration_minutes` is whatever the authoring agent typed — and
agents typed it low, consistently. `estimate_strength_duration` costs the blocks
tree instead; `check_strength_duration_realism` reports a number outside the
tolerance band and `require_strength_duration_realistic` refuses one.

Three properties carry the design and are tested as such. The band is ASYMMETRIC
(10 min short, 30 min over) because the cost model is a floor by construction and
the wide over-side is the room that under-reading needs. The hard half runs on
the SUBMISSION only, so a pre-existing stored deviation never deadlocks an
unrelated write. And the estimate carries TWO totals — the full cost, and the
DECLARED minimum inside it — because a refusal may only ever be argued from the
number whose own guesses argue against refusing (issue #261): the under side
from the declared minimum, the over side from the whole estimate. The shortfall
between them is a warning, never a refusal.
"""

from __future__ import annotations

import pytest
import yaml

from tests.traen.plan_seed import seed_week
from traen.coach.write import PlanWriteError
from traen.db.coach_models import PlanSession
from traen.db.session import get_engine, session_scope
from traen.plan.loader import load_all_weeks
from traen.plan.prescriptions.strength import (
    STRENGTH_DEFAULT_REST_SECONDS,
    STRENGTH_MIN_REP_SECONDS,
    STRENGTH_REP_SET_WORK_SECONDS,
    STRENGTH_SET_SETUP_SECONDS,
    estimate_strength_duration,
)
from traen.plan.schema import PlannedSession, WeekFile
from traen.plan.validation import (
    STRENGTH_DURATION_OVER_TOLERANCE_MINUTES,
    STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES,
    check_strength_duration_realism,
    require_strength_duration_realistic,
    run_session_checks,
)


def _exercise(title: str, **dose) -> dict:
    """One straight-sets exercise item. `dose` overrides ride on the defaults."""
    return {
        "type": "exercise",
        "title": title,
        "priority": "must_do",
        "dose": {"mode": "reps", "sets": 3, "side": "bilateral", **dose},
    }


def _block(*items, kind: str = "straight_sets", title: str = "Main", **fmt) -> dict:
    return {
        "block_type": "main",
        "title": title,
        "format": {"kind": kind, **fmt},
        "items": list(items),
    }


def _session(*blocks, duration: float, title: str = "Lower strength") -> PlannedSession:
    return PlannedSession(
        day="tue",
        sport="strength",
        title=title,
        purpose="durability",
        prescription={
            "description": "lower-body maintenance dose",
            "general_info": {
                "title": title,
                "purpose": "durability",
                "workout_type": "lower",
                "estimated_duration_minutes": duration,
                "equipment_needed": ["barbell"],
                "difficulty": 6,
            },
            "blocks": list(blocks),
        },
    )


# ── the estimate ─────────────────────────────────────────────────────────────


def test_one_exercise_costs_sets_of_work_plus_the_gaps_between_them():
    """4x5 back squat at 150 s rest: four sets of defaulted work and set-up,
    three rest gaps (never a fourth — the tail rest is the transition, and is not
    double-charged) and no transition, because there is nothing to transition
    to."""
    estimate = estimate_strength_duration(
        {"blocks": [_block(_exercise("Back squat", sets=4, rest_after_item_seconds=150))]}
    )
    assert estimate.work_minutes == round(4 * STRENGTH_REP_SET_WORK_SECONDS / 60.0, 1)
    assert estimate.setup_minutes == round(4 * STRENGTH_SET_SETUP_SECONDS / 60.0, 1)
    assert estimate.rest_minutes == 7.5  # 3 gaps x 150 s
    assert estimate.transition_minutes == 0.0
    assert estimate.minutes == 11.5
    assert (estimate.exercise_count, estimate.set_count) == (1, 4)
    # Only the prescribed rest is DECLARED: the work was defaulted and the
    # set-up is pure allowance.
    assert estimate.declared_minutes == 7.5
    assert estimate.undeclared_timing == ["Back squat"]


def test_a_transition_is_charged_between_exercises_and_never_after_the_last():
    three = estimate_strength_duration(
        {"blocks": [_block(*(_exercise(f"Lift {i}", sets=1) for i in range(3)))]}
    )
    assert three.transition_minutes == 2.0  # 3 exercises, 2 gaps
    assert three.minutes == 5.0  # 3 x (40 s work + 20 s set-up) + 2 min transition


def test_a_timed_set_is_charged_its_own_seconds_and_each_side_is_charged_twice():
    timed = estimate_strength_duration(
        {"blocks": [_block(_exercise("Side plank", mode="time", seconds=90, sets=1))]}
    )
    assert timed.work_minutes == 1.5
    assert timed.setup_minutes == round(STRENGTH_SET_SETUP_SECONDS / 60.0, 1)
    # The prescribed seconds are a DECLARED fact; the set-up around them is not.
    assert timed.declared_minutes == 1.5
    assert timed.undeclared_timing == []

    per_side = estimate_strength_duration(
        {"blocks": [_block(_exercise("Split squat", sets=1, side="each_side"))]}
    )
    assert per_side.work_minutes == round(STRENGTH_REP_SET_WORK_SECONDS * 2 / 60.0, 1)
    assert per_side.setup_minutes == round(STRENGTH_SET_SETUP_SECONDS * 2 / 60.0, 1)

    # `alternating` is ONE bout of alternating reps, not two — charged once.
    alternating = estimate_strength_duration(
        {"blocks": [_block(_exercise("Alt lunge", sets=1, side="alternating"))]}
    )
    assert alternating.work_minutes == round(STRENGTH_REP_SET_WORK_SECONDS / 60.0, 1)


# ── declared timing: the defect in issue #261 ────────────────────────────────


def test_reps_at_a_declared_tempo_cost_the_time_they_declare_not_a_flat_minute():
    """Five reps at 1-0-1-0 is ten seconds of work, and the estimate must say
    ten seconds. It used to charge a flat minute — six times the declared work —
    and then refuse the write for "needing" the difference."""
    declared = estimate_strength_duration(
        {"blocks": [_block(_exercise("Split squat", sets=1,
                                     reps={"min": 5, "max": 5}, tempo="1-0-1-0"))]}
    )
    assert declared.work_minutes == round(10 / 60.0, 1)
    assert declared.declared_minutes == round(10 / 60.0, 1)
    assert declared.undeclared_timing == []

    # A rep count with no tempo does NOT determine a duration, so it is not read:
    # the default stands and the exercise is named as guessed at.
    reps_only = estimate_strength_duration(
        {"blocks": [_block(_exercise("Split squat", sets=1, reps={"min": 5, "max": 5}))]}
    )
    assert reps_only.work_minutes == round(STRENGTH_REP_SET_WORK_SECONDS / 60.0, 1)
    assert reps_only.declared_minutes == 0.0
    assert reps_only.undeclared_timing == ["Split squat"]


def test_a_rep_range_is_costed_at_its_floor_and_prose_tempo_is_not_read():
    """`min` is the commitment an 8-12 range makes. Anything that does not read
    as a tempo is not a declaration — it falls back to the default rather than
    being guessed at."""
    ranged = estimate_strength_duration(
        {"blocks": [_block(_exercise("Row", sets=1, reps={"min": 8, "max": 12},
                                     tempo="2-0-1-0"))]}
    )
    assert ranged.work_minutes == round(8 * 3 / 60.0, 1)

    for junk in ("controlled", "3-1", "slow-0-1-0", "-1-0-1-0"):
        fallen_back = estimate_strength_duration(
            {"blocks": [_block(_exercise("Row", sets=1, reps={"min": 8, "max": 8},
                                         tempo=junk))]}
        )
        assert fallen_back.work_minutes == round(STRENGTH_REP_SET_WORK_SECONDS / 60.0, 1), junk
        assert fallen_back.declared_minutes == 0.0, junk


def test_a_degenerate_tempo_cannot_buy_free_work():
    """`X` is "as fast as possible" and costs nothing on its own, so the per-rep
    floor is what stops a tempo string from being a way to author unlimited work
    into no time at all."""
    for tempo in ("0-0-0-0", "X-0-X-0", "0-0-X"):
        estimate = estimate_strength_duration(
            {"blocks": [_block(_exercise("Jump", sets=1, reps={"min": 10, "max": 10},
                                         tempo=tempo))]}
        )
        assert estimate.work_minutes == round(10 * STRENGTH_MIN_REP_SECONDS / 60.0, 1), tempo
    # And the set-up allowance is never removed by any declaration.
    assert estimate.setup_minutes == round(STRENGTH_SET_SETUP_SECONDS / 60.0, 1)


def test_an_undeclared_dose_still_costs_exactly_what_it_always_did():
    """The default work seconds and the set-up allowance sum to the flat minute
    this model used to charge, so every session that declares no timing — which
    is most of the stored corpus — is costed to the same number as before."""
    estimate = estimate_strength_duration(
        {"blocks": [_block(*(_exercise(f"Lift {i}", sets=4,
                                       rest_after_item_seconds=120) for i in range(8)))]}
    )
    assert STRENGTH_REP_SET_WORK_SECONDS + STRENGTH_SET_SETUP_SECONDS == 60.0
    assert estimate.minutes == 87.0  # 32 min work+set-up, 48 min rest, 7 min moving


def test_undeclared_rest_falls_back_to_the_default_and_names_the_exercise():
    estimate = estimate_strength_duration(
        {"blocks": [_block(_exercise("Back squat", sets=3))]}
    )
    assert estimate.rest_minutes == 2 * STRENGTH_DEFAULT_REST_SECONDS / 60.0
    assert estimate.undeclared_rest == ["Back squat"]
    # A single-set exercise has no gap to guess at, so it is never named.
    single = estimate_strength_duration({"blocks": [_block(_exercise("Carry", sets=1))]})
    assert single.undeclared_rest == []


def test_a_rotating_block_charges_the_round_gap_once_per_round_not_once_per_item():
    """The load-bearing arithmetic: a circuit rests between ROUNDS. Charging the
    gap per item per round would over-count a six-station circuit by ~10 min and
    manufacture a false refusal."""
    estimate = estimate_strength_duration(
        {
            "blocks": [
                _block(
                    *(_exercise(f"Station {i}", sets=1) for i in range(6)),
                    kind="circuit",
                    rounds=3,
                    rest_between_rounds_seconds=60,
                )
            ]
        }
    )
    assert estimate.work_minutes == 12.0  # 6 stations x 3 rounds x 40 s
    assert estimate.setup_minutes == 6.0  # ...x 20 s
    assert estimate.rest_minutes == 2.0  # 2 round gaps, NOT 6 x 2
    assert estimate.transition_minutes == 5.0
    assert estimate.set_count == 18
    # A DECLARED round gap is a declared fact; the work here was defaulted.
    assert estimate.declared_minutes == 2.0


def test_a_rotating_block_with_no_declared_round_rest_is_defaulted_and_named():
    estimate = estimate_strength_duration(
        {
            "blocks": [
                _block(
                    _exercise("Station", sets=1),
                    kind="superset",
                    title="A1/A2",
                    rounds=3,
                )
            ]
        }
    )
    assert estimate.rest_minutes == 2 * STRENGTH_DEFAULT_REST_SECONDS / 60.0
    assert estimate.undeclared_rest == ["A1/A2 (between rounds)"]


def test_straight_sets_items_inherit_the_blocks_rounds_when_they_declare_no_sets():
    estimate = estimate_strength_duration(
        {"blocks": [_block(_exercise("Back squat", sets=None), rounds=4)]}
    )
    assert estimate.set_count == 4


def test_notes_and_empty_blocks_cost_nothing():
    estimate = estimate_strength_duration(
        {
            "blocks": [
                _block({"type": "note", "title": "Keep the trunk braced", "priority": "must_do"}),
                _block(title="Empty"),
            ]
        }
    )
    assert (estimate.minutes, estimate.exercise_count) == (0.0, 0)


def test_the_estimate_reads_the_model_and_its_dump_identically():
    session = _session(_block(_exercise("Back squat", sets=4)), duration=30.0)
    assert estimate_strength_duration(session.prescription) == estimate_strength_duration(
        session.prescription.model_dump()
    )


def test_a_realistic_well_authored_session_is_not_flagged():
    """The calibration case for BOTH sides of the band. The estimate is a floor,
    not a mean, so an honestly authored 50 min session reads ~10 min "over" — it
    must still pass, or the over-side gate refuses good authoring."""
    session = _session(
        _block(
            _exercise("Back squat", sets=4, rest_after_item_seconds=150),
            _exercise("Romanian deadlift", sets=3, rest_after_item_seconds=120),
        ),
        _block(
            _exercise("Split squat", sets=3, side="each_side", rest_after_item_seconds=90),
            _exercise("Calf raise", sets=3, rest_after_item_seconds=60),
            _exercise("Plank", mode="time", seconds=45, sets=3, rest_after_item_seconds=45),
            title="Accessory",
        ),
        duration=50.0,
    )
    assert check_strength_duration_realism([
        WeekFile(iso_week="2026-W27", sessions=[session])
    ]) == []
    require_strength_duration_realistic([session], scope="week:2026-W27")


# ── the advisory ─────────────────────────────────────────────────────────────


def _flags(session: PlannedSession):
    return check_strength_duration_realism(
        [WeekFile(iso_week="2026-W27", sessions=[session])]
    )


#: Eight exercises at four sets, 2 min rest: 32 min work + 48 min rest + 7 min
#: transitions = 87 min. The measured failure mode, authored as "45 min".
def _eight_by_four(duration: float, title: str = "Lower strength") -> PlannedSession:
    return _session(
        _block(
            *(
                _exercise(f"Lift {i}", sets=4, rest_after_item_seconds=120)
                for i in range(8)
            )
        ),
        duration=duration,
        title=title,
    )


#: The same eight lifts, with the timing DECLARED: eight reps at 3-0-1-0 is
#: 32 s of work a set, so the tree states 17 min of work on top of the 48 min of
#: prescribed rest. Nothing about the dose changed — only what the estimate is
#: allowed to read.
def _eight_by_four_declared(duration: float, title: str = "Lower strength") -> PlannedSession:
    return _session(
        _block(
            *(
                _exercise(f"Lift {i}", sets=4, rest_after_item_seconds=120,
                          reps={"min": 8, "max": 8}, tempo="3-0-1-0")
                for i in range(8)
            )
        ),
        duration=duration,
        title=title,
    )


def test_a_shortfall_against_the_declared_minimum_is_refused_and_names_both_numbers():
    """37 min claimed against 48 min of PRESCRIBED REST alone: the accusation
    needs nothing this estimator invented, so it is arithmetic the author can
    redo by hand — and a refusal."""
    (flag,) = _flags(_eight_by_four(37.0))
    assert flag.code == "STRENGTH_DURATION_UNDERESTIMATED"
    assert flag.severity == "warning"
    assert flag.location == "week:2026-W27/session:Lower strength"
    assert "claims 37 min" in flag.message
    assert "DECLARED doses need about 48 min" in flag.message
    assert "estimated_duration_minutes" in flag.message  # the fix, named
    with pytest.raises(ValueError, match="STRENGTH_DURATION_UNDERESTIMATED"):
        require_strength_duration_realistic([_eight_by_four(37.0)], scope="week:2026-W27")


def test_a_shortfall_that_lives_only_in_the_allowance_is_said_and_never_enforced():
    """Issue #261's rule, on the measured fixture. 45 min against 48 min of
    prescribed rest is inside the band on the author's own numbers; the 42 min
    gap to the full estimate is set-up, moving between exercises and work whose
    timing nobody declared. Refusing THAT is what made agents delete prescribed
    work rather than argue with an estimate they could not answer."""
    (flag,) = _flags(_eight_by_four(45.0))
    assert flag.code == "STRENGTH_DURATION_OPTIMISTIC"
    assert flag.severity == "warning"
    assert "about 87 min" in flag.message
    assert "48 min of work and prescribed rest" in flag.message
    assert "Do not cut prescribed work" in flag.message
    # ...and the write it predicts goes through untouched.
    require_strength_duration_realistic([_eight_by_four(45.0)], scope="week:2026-W27")


def test_declaring_the_timing_turns_a_guess_into_arithmetic_the_author_owns():
    """The supported repair, and its teeth. Declaring the timing does not change
    the prescription — it changes what the estimate may read — and it can just as
    easily turn a warning into a refusal, which is the point: the gate ends up
    arguing from the author's numbers either way."""
    guessed = estimate_strength_duration(_eight_by_four(45.0).prescription)
    declared = estimate_strength_duration(_eight_by_four_declared(45.0).prescription)
    assert (guessed.declared_minutes, declared.declared_minutes) == (48.0, 65.1)
    assert guessed.undeclared_timing and not declared.undeclared_timing
    assert [f.code for f in _flags(_eight_by_four(45.0))] == ["STRENGTH_DURATION_OPTIMISTIC"]
    assert [f.code for f in _flags(_eight_by_four_declared(45.0))] == [
        "STRENGTH_DURATION_UNDERESTIMATED"
    ]


def test_the_band_is_silent_inside_it_and_fires_one_step_outside_either_edge():
    estimate = estimate_strength_duration(_eight_by_four(45.0).prescription)
    under_edge = estimate.minutes - STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES
    over_edge = estimate.minutes + STRENGTH_DURATION_OVER_TOLERANCE_MINUTES
    declared_edge = estimate.declared_minutes - STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES
    # Exactly at either edge is inside the band — the tolerance is inclusive.
    assert _flags(_eight_by_four(under_edge)) == []
    assert _flags(_eight_by_four(over_edge)) == []
    assert [f.code for f in _flags(_eight_by_four(under_edge - 1))] == [
        "STRENGTH_DURATION_OPTIMISTIC"
    ]
    assert [f.code for f in _flags(_eight_by_four(over_edge + 1))] == [
        "STRENGTH_DURATION_OVERESTIMATED"
    ]
    # ONE tolerance, spent twice: the same 10 min against the declared minimum is
    # where the under side stops warning and starts refusing.
    assert [f.code for f in _flags(_eight_by_four(declared_edge))] == [
        "STRENGTH_DURATION_OPTIMISTIC"
    ]
    assert [f.code for f in _flags(_eight_by_four(declared_edge - 1))] == [
        "STRENGTH_DURATION_UNDERESTIMATED"
    ]


def test_the_overestimate_message_names_its_own_fix_not_the_underestimates():
    """An inflated number books a window the session does not need and charges
    the week load it never earned — so the fix is to lower it OR to author the
    work that fills it, never to cut sets."""
    (flag,) = _flags(_eight_by_four(180.0))
    assert flag.code == "STRENGTH_DURATION_OVERESTIMATED"
    assert flag.severity == "warning"
    assert "only fill" in flag.message
    assert "93 min less than it says" in flag.message  # 180 authored vs 87 costed
    assert "lower general_info.estimated_duration_minutes" in flag.message
    assert "author the work that fills the window" in flag.message
    assert "cut sets" not in flag.message


def test_the_message_names_the_exercises_whose_rest_and_timing_were_guessed():
    (flag,) = _flags(
        _session(_block(*(_exercise(f"Lift {i}", sets=5) for i in range(6))), duration=20.0)
    )
    assert f"default {STRENGTH_DEFAULT_REST_SECONDS:.0f} s" in flag.message
    assert f"default {STRENGTH_REP_SET_WORK_SECONDS:.0f} s a set" in flag.message
    assert "Lift 0, Lift 1" in flag.message
    assert "dose.rest_after_item_seconds" in flag.message
    assert "dose.tempo" in flag.message
    # Naming the guess is not an invitation to shrink it: both repairs are
    # prescriptions the athlete receives.
    assert "the athlete and the Garmin export receive" in flag.message


def test_a_session_with_no_exercise_to_cost_is_not_flagged():
    notes_only = _session(
        _block({"type": "note", "title": "Mobility, athlete's choice", "priority": "must_do"}),
        duration=5.0,
    )
    assert _flags(notes_only) == []


def test_non_strength_sessions_are_untouched():
    week = WeekFile(iso_week="2026-W27", sessions=[
        PlannedSession(
            day="sat", sport="other", title="Hike", purpose="test",
            prescription={"description": "long day out", "duration_minutes": 5.0,
                          "effort": "easy", "activity_type": "hike"},
        )
    ])
    assert check_strength_duration_realism([week]) == []


def test_run_session_checks_carries_every_code():
    week = WeekFile(iso_week="2026-W27",
                    sessions=[_eight_by_four(37.0),
                              _eight_by_four(45.0, title="Optimistic"),
                              _eight_by_four(180.0, title="Inflated")])
    codes = [v.code for v in run_session_checks([week])]
    assert "STRENGTH_DURATION_UNDERESTIMATED" in codes
    assert "STRENGTH_DURATION_OPTIMISTIC" in codes
    assert "STRENGTH_DURATION_OVERESTIMATED" in codes


# ── the hard gate ────────────────────────────────────────────────────────────


def test_the_gate_refuses_both_directions_and_passes_an_honest_number():
    with pytest.raises(ValueError, match="STRENGTH_DURATION_UNDERESTIMATED"):
        require_strength_duration_realistic([_eight_by_four(37.0)], scope="week:2026-W27")
    with pytest.raises(ValueError, match="STRENGTH_DURATION_OVERESTIMATED"):
        require_strength_duration_realistic([_eight_by_four(180.0)], scope="week:2026-W27")
    # The same session, authored honestly, passes untouched.
    require_strength_duration_realistic([_eight_by_four(87.0)], scope="week:2026-W27")


def test_the_gate_is_a_strict_subset_of_the_advisory_and_never_a_second_reading():
    """One band, two spendings of it, and one enumerator behind both. Everything
    the gate refuses is also reported; the reverse does NOT hold, because the
    heuristic shortfall is reported and never enforced. What must never happen is
    a refusal with nothing said — that is a preview lying to its caller."""
    estimate = estimate_strength_duration(_eight_by_four(45.0).prescription)
    seen = set()
    for authored in (
        estimate.minutes,
        estimate.minutes - STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES,
        estimate.minutes - STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES - 1,
        estimate.declared_minutes - STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES,
        estimate.declared_minutes - STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES - 1,
        estimate.minutes + STRENGTH_DURATION_OVER_TOLERANCE_MINUTES,
        estimate.minutes + STRENGTH_DURATION_OVER_TOLERANCE_MINUTES + 1,
    ):
        session = _eight_by_four(authored)
        flags = _flags(session)
        try:
            require_strength_duration_realistic([session], scope="week:2026-W27")
            refusal = None
        except ValueError as exc:
            refusal = str(exc)
        seen.update(f.code for f in flags)
        if refusal is None:
            continue
        # A refusal is always one of the reported findings, word for word.
        assert refusal == f"week:2026-W27: {flags[0].code} — " + flags[0].message.split(", ", 1)[1]
        assert flags[0].code != "STRENGTH_DURATION_OPTIMISTIC"
    assert seen == {
        "STRENGTH_DURATION_UNDERESTIMATED",
        "STRENGTH_DURATION_OPTIMISTIC",
        "STRENGTH_DURATION_OVERESTIMATED",
    }


def test_the_heuristic_shortfall_is_never_a_refusal_at_any_size():
    """The one-line rule: a refusal is only ever argued from the number whose own
    guesses argue AGAINST refusing. No size of set-up-and-transition shortfall
    turns into a gate."""
    for authored in (45.0, 20.0, 5.0, 0.5):
        session = _eight_by_four(authored)
        declared = estimate_strength_duration(session.prescription).declared_minutes
        if declared - authored > STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES:
            continue  # past this point the DECLARED minimum carries the refusal
        assert [f.code for f in _flags(session)] == ["STRENGTH_DURATION_OPTIMISTIC"], authored
        require_strength_duration_realistic([session], scope="week:2026-W27")


def test_the_band_is_asymmetric_because_the_estimate_is_a_floor():
    """The over side is wide on purpose: every constant in the cost model
    under-reads, so an honest author sits above the estimate. Collapsing the two
    tolerances to one number would refuse good authoring."""
    assert (
        STRENGTH_DURATION_OVER_TOLERANCE_MINUTES > STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES
    )


# ── the write path ───────────────────────────────────────────────────────────


def _week_yaml(iso_week: str, session: PlannedSession) -> str:
    return yaml.safe_dump(
        {
            "iso_week": iso_week,
            "sessions": [session.model_dump(mode="json", exclude_none=True)],
        }
    )


def test_a_write_refuses_both_directions_and_accepts_the_honest_number(seed_coach_db):
    seed_coach_db()
    with pytest.raises(PlanWriteError, match="STRENGTH_DURATION_UNDERESTIMATED"):
        seed_week(_week_yaml("2026-W27", _eight_by_four(37.0)), author="test", reason="too optimistic")
    with pytest.raises(PlanWriteError, match="STRENGTH_DURATION_OVERESTIMATED"):
        seed_week(_week_yaml("2026-W27", _eight_by_four(180.0)), author="test", reason="too pessimistic")
    result = seed_week(_week_yaml("2026-W27", _eight_by_four(87.0)), author="test", reason="honest")
    assert result["entity_ids"] == ["2026-W27"]


def test_a_stored_deviation_blocks_no_unrelated_write(seed_coach_db):
    """The deadlock rule, applied — the load-bearing test. The underestimate
    PRE-EXISTS in the stored corpus (it is the reason this guard was written), so
    it must surface as a warning on every validate and must never block a put
    that does not re-author it. Seeded by direct row UPDATE because the gate
    itself (correctly) refuses to write the violating form — exactly what a
    pre-gate write did.
    """
    seed_coach_db()
    honest = _eight_by_four(87.0).model_copy(update={"id": "s_aaaaaaaa01"})
    engine = get_engine()
    seed_week(_week_yaml("2026-W27", honest), author="test", reason="seed")
    with session_scope(engine) as sess:
        stored = sess.get(
            PlanSession, ("00000000-0000-0000-0000-000000000001", "s_aaaaaaaa01")
        )
        presc = dict(stored.prescription)
        presc["general_info"] = {**presc["general_info"], "estimated_duration_minutes": 37.0}
        stored.prescription = presc

    # An UNRELATED week writes fine despite the stored underestimate.
    result = seed_week(_week_yaml("2026-W28", _session(_block(_exercise("Back squat", sets=2,
                                                         rest_after_item_seconds=90)),
                                        duration=10.0, title="Primer")), author="test", reason="unrelated write")
    assert result["entity_ids"] == ["2026-W28"]

    # ...and the stored underestimate stands as a WARNING on validate, never
    # an error — an error would deadlock every write against that week.
    with session_scope(engine) as s:
        weeks = load_all_weeks(s)
    flags = [v for v in run_session_checks(weeks)
             if v.code.startswith("STRENGTH_DURATION_")]
    assert [(f.code, f.location) for f in flags] == [
        ("STRENGTH_DURATION_UNDERESTIMATED", "week:2026-W27/session:Lower strength")
    ]
    assert flags[0].severity == "warning"

    # Re-authoring the violating week unchanged IS refused — the gate works
    # on the submission, and the fix is in the writer's hands.
    with pytest.raises(PlanWriteError, match="STRENGTH_DURATION_UNDERESTIMATED"):
        seed_week(_week_yaml("2026-W27", _eight_by_four(37.0)), author="test", reason="re-author unchanged")


def test_the_over_side_stands_down_on_an_uncostable_tree():
    """An exercise with no `dose` is charged the FABRICATED default work seconds
    plus the set-up allowance. That is safe to accuse upward off (it can only
    understate a shortfall) but not downward: a warm-up of undosed mobility items
    is real work loosely expressed, and refusing its author would argue from a
    number the tree never supplied."""
    undosed = _session(
        _block({"type": "exercise", "title": "Mobility flow", "priority": "must_do"}),
        duration=60.0,
    )
    estimate = estimate_strength_duration(undosed.prescription)
    assert (estimate.minutes, estimate.undosed_exercise_count) == (1.0, 1)
    assert estimate.declared_minutes == 0.0  # nothing here is declared at all
    assert _flags(undosed) == []
    require_strength_duration_realistic([undosed], scope="week:2026-W27")

    # Dose it and the same 60 min claim IS answerable — and refused.
    dosed = _session(_block(_exercise("Mobility flow", sets=1)), duration=60.0)
    assert [f.code for f in _flags(dosed)] == ["STRENGTH_DURATION_OVERESTIMATED"]

    # One undosed item among dosed ones still stands the over side down...
    mixed = _session(
        _block(
            _exercise("Back squat", sets=4, rest_after_item_seconds=120),
            {"type": "exercise", "title": "Mobility flow", "priority": "must_do"},
        ),
        duration=90.0,
    )
    assert _flags(mixed) == []
    # ...but never the UNDER side, which the floor can only ever understate.
    assert [f.code for f in _flags(_eight_by_four(37.0))] == [
        "STRENGTH_DURATION_UNDERESTIMATED"
    ]


# ── issue #261's two declarations, as a regression ───────────────────────────


def _seven_each_side(dose: dict, duration: float = 16.0) -> PlannedSession:
    """Seven exercises, three sets, `each_side`, 10 s prescribed rest, authored
    at 16 min — the issue's synthetic pair, differing only in how the same work
    is written down."""
    return _session(
        _block(*({"type": "exercise", "title": f"Lift {i}", "priority": "must_do",
                  "dose": {"sets": 3, "side": "each_side",
                           "rest_after_item_seconds": 10, **dose}} for i in range(7))),
        duration=duration,
    )


#: Five reps at 1-0-1-0 is five two-second reps: ten seconds a side, either way.
AS_REPS = {"mode": "reps", "reps": {"min": 5, "max": 5}, "tempo": "1-0-1-0"}
AS_TIME = {"mode": "time", "seconds": 10}


def test_the_same_work_written_two_ways_is_costed_and_judged_identically():
    """Issue #261's executable fixture. The rep form used to cost 50.3 min (42
    work) and hard-refuse; the timed form cost 15.3 (7 work) and passed. Nothing
    but the notation differed."""
    as_reps = _seven_each_side(AS_REPS)
    as_time = _seven_each_side(AS_TIME)
    assert estimate_strength_duration(as_reps.prescription) == estimate_strength_duration(
        as_time.prescription
    )
    estimate = estimate_strength_duration(as_reps.prescription)
    assert (estimate.work_minutes, estimate.declared_minutes) == (7.0, 9.3)
    for session in (as_reps, as_time):
        assert [f.code for f in _flags(session)] == ["STRENGTH_DURATION_OPTIMISTIC"]
        require_strength_duration_realistic([session], scope="week:2026-W27")


def test_the_two_forms_agree_on_the_refusal_too_not_just_on_the_pass():
    """Equal treatment has to hold on both answers, or the fix is a threshold
    move dressed up as a classification: at 16 min neither is refused, and at
    the same overstated claim both are."""
    for authored, codes in ((16.0, ["STRENGTH_DURATION_OPTIMISTIC"]),
                            (60.0, ["STRENGTH_DURATION_OVERESTIMATED"]),
                            (29.0, [])):
        as_reps = _seven_each_side(AS_REPS, authored)
        as_time = _seven_each_side(AS_TIME, authored)
        assert [f.code for f in _flags(as_reps)] == codes, authored
        assert [f.code for f in _flags(as_time)] == codes, authored


# ── the checks issue #261 required be PRESERVED ──────────────────────────────


def test_the_verdict_never_looks_at_the_workout_type():
    """The fix must not be an exemption. Two sessions with identical blocks and
    an identical claim get an identical answer whatever they are called — the
    split is about which arithmetic is defensible, never about which kind of work
    is excused from it."""
    for workout_type in ("lower", "rehab", "mobility", "power"):
        session = _eight_by_four(37.0)
        info = session.prescription.general_info.model_copy(
            update={"workout_type": workout_type}
        )
        session = session.model_copy(
            update={"prescription": session.prescription.model_copy(
                update={"general_info": info}
            )}
        )
        assert [f.code for f in _flags(session)] == [
            "STRENGTH_DURATION_UNDERESTIMATED"
        ], workout_type


def test_genuinely_under_costed_timed_work_is_still_refused():
    """Six planks, three sets of 60 s a side, 30 s prescribed rest: 42 min of
    DECLARED work and rest against a 10 min claim."""
    session = _session(
        _block(*(_exercise(f"Plank {i}", mode="time", seconds=60, side="each_side",
                           rest_after_item_seconds=30) for i in range(6))),
        duration=10.0,
    )
    assert estimate_strength_duration(session.prescription).declared_minutes == 42.0
    with pytest.raises(ValueError, match="STRENGTH_DURATION_UNDERESTIMATED"):
        require_strength_duration_realistic([session], scope="week:2026-W27")


def test_genuinely_under_costed_explicit_rest_is_still_refused():
    """Eight lifts at four sets with 3 min PRESCRIBED rest is 72 min of standing
    around before a rep is lifted, whatever the work costs."""
    session = _session(
        _block(*(_exercise(f"Lift {i}", sets=4, rest_after_item_seconds=180)
                 for i in range(8))),
        duration=20.0,
    )
    assert estimate_strength_duration(session.prescription).declared_minutes == 72.0
    with pytest.raises(ValueError, match="STRENGTH_DURATION_UNDERESTIMATED"):
        require_strength_duration_realistic([session], scope="week:2026-W27")


def test_per_side_declared_work_is_still_charged_twice():
    """`each_side` doubles the DECLARED seconds too, so the per-side check
    survives into the number the refusal is argued from."""
    one_side = _session(
        _block(_exercise("Side plank", mode="time", seconds=180, sets=4,
                         rest_after_item_seconds=60)),
        duration=15.0,
    )
    both = _session(
        _block(_exercise("Side plank", mode="time", seconds=180, sets=4,
                         side="each_side", rest_after_item_seconds=60)),
        duration=15.0,
    )
    assert estimate_strength_duration(one_side.prescription).declared_minutes == 15.0
    assert estimate_strength_duration(both.prescription).declared_minutes == 27.0
    require_strength_duration_realistic([one_side], scope="week:2026-W27")
    with pytest.raises(ValueError, match="STRENGTH_DURATION_UNDERESTIMATED"):
        require_strength_duration_realistic([both], scope="week:2026-W27")


def test_a_rotating_format_is_still_refused_on_its_own_declared_numbers():
    """Six stations x 5 rounds of 60 s, resting a declared 2 min between rounds:
    30 min of declared work + 8 min of declared round gaps against a 12 min
    claim. The round gap is still charged once per gap, not once per item."""
    session = _session(
        _block(
            *(_exercise(f"Station {i}", mode="time", seconds=60, sets=1)
              for i in range(6)),
            kind="circuit", rounds=5, rest_between_rounds_seconds=120,
        ),
        duration=12.0,
    )
    estimate = estimate_strength_duration(session.prescription)
    assert (estimate.work_minutes, estimate.rest_minutes) == (30.0, 8.0)
    assert estimate.declared_minutes == 38.0
    with pytest.raises(ValueError, match="STRENGTH_DURATION_UNDERESTIMATED"):
        require_strength_duration_realistic([session], scope="week:2026-W27")
