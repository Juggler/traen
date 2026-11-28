"""Tests for traen/plan/validation.py: the session checks, each with a pass and a fail case.

Fixtures are built as Pydantic objects (WeekFile) rather than YAML files wherever possible, for speed
and to avoid YAML formatting concerns. The season checks (block, race, injury and ramp) left with
the season model in plan-store package 5 (WORKLOG D169).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from traen.plan.prescriptions.bike import BikeGeneralInfo, BikeSession
from traen.plan.prescriptions.run import RunGeneralInfo, RunSession
from traen.plan.prescriptions.swim import SwimGeneralInfo, SwimSession
from traen.plan.schema import PlannedSession, WeekFile
from traen.plan.validation import (
    check_athlete_facing_leak,
    check_structure_in_prose,
    run_session_checks,
)

FIXTURES = Path(__file__).parent / "fixtures"


# ─── Object-builder helpers ───────────────────────────────────────────────────


def _make_bike_session(title: str, workout_type: str, duration: float) -> PlannedSession:
    """Build a minimal PlannedSession with a BikeSession prescription."""
    return PlannedSession(
        day="mon",
        sport="bike",
        title=title,
        purpose="test",
        prescription=BikeSession(
            description="test",
            general_info=BikeGeneralInfo(
                title=title[:24],
                purpose="test",
                workout_type=workout_type,
                estimated_duration_minutes=duration,
                difficulty=5,
            ),
            session_structure=[],
        ),
    )


def _make_bike_session_day(day: str, title: str, workout_type: str, duration: float) -> PlannedSession:
    """Same as _make_bike_session but with a configurable day."""
    sess = _make_bike_session(title, workout_type, duration)
    return sess.model_copy(update={"day": day})


def _make_run_session(day: str, title: str, workout_type: str, duration: float) -> PlannedSession:
    """Build a minimal PlannedSession with a RunSession prescription."""
    return PlannedSession(
        day=day,
        sport="run",
        title=title,
        purpose="test",
        prescription=RunSession(
            description="test",
            general_info=RunGeneralInfo(
                title=title,
                purpose="test",
                workout_type=workout_type,
                estimated_duration_minutes=duration,
                difficulty=5,
            ),
            session_structure=[],
        ),
    )


def _make_swim_session(
    title: str,
    structure: list[dict],
    *,
    day: str = "tue",
    workout_type: str = "aerobic_endurance",
) -> PlannedSession:
    """Build a PlannedSession with a SwimSession prescription and a given structure.

    `structure` is a list of raw step dicts; Pydantic coerces them to SwimStep.
    """
    return PlannedSession(
        day=day,
        sport="swim",
        title=title,
        purpose="test",
        export_to_garmin=False,
        prescription=SwimSession(
            description="test",
            general_info=SwimGeneralInfo(
                title=title[:40],
                purpose="test",
                workout_type=workout_type,
                estimated_duration_minutes=60.0,
                pool_length="50m",
                difficulty=4,
            ),
            session_structure=structure,
        ),
    )


def _make_week(iso_week: str, sessions: list[PlannedSession] | None = None) -> WeekFile:
    return WeekFile(iso_week=iso_week, sessions=sessions or [])


class TestStructuredProtocolIds:
    def test_legacy_test_workout_without_protocol_id_remains_readable(self):
        info = BikeGeneralInfo(
            title="FTP test",
            purpose="refresh FTP",
            workout_type="test",
            difficulty=9,
        )
        assert info.test_protocol_id is None

    def test_legacy_non_test_workout_with_protocol_id_remains_readable(self):
        info = RunGeneralInfo(
            title="Tempo",
            purpose="tempo",
            workout_type="tempo",
            test_protocol_id="threshold_pace_30min",
            difficulty=6,
        )
        assert info.test_protocol_id == "threshold_pace_30min"

    @pytest.mark.parametrize(
        ("model", "protocol_id"),
        [
            (BikeGeneralInfo, "ftp_20min"),
            (RunGeneralInfo, "threshold_pace_30min"),
            (SwimGeneralInfo, "css_400_200"),
        ],
    )
    def test_sport_specific_protocol_id_is_valid(self, model, protocol_id):
        info = model(
            title="Field test",
            purpose="refresh anchor",
            workout_type="test",
            test_protocol_id=protocol_id,
            difficulty=9,
        )
        assert info.test_protocol_id == protocol_id

    def test_cross_sport_protocol_id_is_rejected(self):
        with pytest.raises(ValidationError):
            BikeGeneralInfo(
                title="Wrong protocol",
                purpose="invalid",
                workout_type="test",
                test_protocol_id="threshold_pace_30min",
                difficulty=9,
            )



# ─── 7. check_structure_in_prose ──────────────────────────────────────────────


# A leaf work segment with five sub-sets packed into the description — the exact
# failure mode this check exists to catch (the D01 baseline-block bug).
_COMPOUND_PROSE = {
    "type": "segment",
    "name": "Baseline block",
    "intent": "work",
    "activity": "swim",
    "description": (
        "6x50 easy COUNT STROKES (rest 20 s) + 100 loose + 400 TIMED even pace "
        "+ 100 loose + 2x50 steady stroke-rate check (rest 30 s)"
    ),
    "prescription": {"mode": "distance", "distance_meters": 1000.0},
}

# The same work, authored correctly as a repeat with children — must NOT fire.
_GOOD_REPEAT = {
    "type": "repeat",
    "name": "Main",
    "intent": "work",
    "repeat": {"count": 8, "label": "8 × 100"},
    "children": [
        {
            "type": "segment",
            "name": "100 swim",
            "intent": "work",
            "activity": "swim",
            "description": "steady, even pace",
            "prescription": {"mode": "distance", "distance_meters": 100.0},
        },
        {
            "type": "segment",
            "name": "Rest",
            "intent": "recovery",
            "activity": "rest",
            "recovery": {"style": "wall_rest", "guidance": "20 s"},
            "prescription": {"mode": "time", "time_seconds": 20.0},
        },
    ],
}


class TestStructureInProse:
    def test_fail_compound_set_in_work_description(self):
        """A work segment whose description packs ≥2 sets → STRUCTURE_IN_PROSE error."""
        w = _make_week("2026-W25", [_make_swim_session("D01 AM", [_COMPOUND_PROSE])])
        v = check_structure_in_prose([w])
        codes = [x.code for x in v]
        assert "STRUCTURE_IN_PROSE" in codes
        assert v[0].severity == "error"
        # Location should point at the offending segment so the author can find it.
        assert "Baseline block" in v[0].location

    def test_pass_structured_repeat(self):
        """A properly structured repeat (children) → no STRUCTURE_IN_PROSE."""
        w = _make_week("2026-W25", [_make_swim_session("D02 AM", [_GOOD_REPEAT])])
        v = check_structure_in_prose([w])
        assert not any(x.code == "STRUCTURE_IN_PROSE" for x in v)

    def test_pass_technique_segment_with_drill_aggregation(self):
        """A technique-intent leaf with drill prose is allowed — check is scoped to intent=work."""
        tech = {
            "type": "segment",
            "name": "Rotation drills",
            "intent": "technique",
            "activity": "drill",
            "description": "4x50 side-kick (200) + 4x50 6-kick switch (200) + 4x50 6-3-6 (200), rest 20 s",
            "prescription": {"mode": "distance", "distance_meters": 600.0},
        }
        w = _make_week("2026-W25", [_make_swim_session("D03 AM", [tech])])
        v = check_structure_in_prose([w])
        assert not any(x.code == "STRUCTURE_IN_PROSE" for x in v)

    def test_pass_simple_work_segment(self):
        """A single-effort work segment with a qualitative cue → no fire."""
        simple = {
            "type": "segment",
            "name": "400 timed",
            "intent": "work",
            "activity": "swim",
            "description": "TIMED — comfortably strong, even pace; not a time trial",
            "prescription": {"mode": "distance", "distance_meters": 400.0},
        }
        w = _make_week("2026-W25", [_make_swim_session("D01 AM", [simple])])
        v = check_structure_in_prose([w])
        assert not any(x.code == "STRUCTURE_IN_PROSE" for x in v)

    def test_fail_plus_joined_distances_reconcile(self):
        """No NxM tokens, but '+'-joined distances summing to the segment total → fire."""
        recon = {
            "type": "segment",
            "name": "Pyramid",
            "intent": "work",
            "activity": "swim",
            "description": "100 build + 200 steady + 100 easy",
            "prescription": {"mode": "distance", "distance_meters": 400.0},
        }
        w = _make_week("2026-W25", [_make_swim_session("D01 AM", [recon])])
        v = check_structure_in_prose([w])
        assert any(x.code == "STRUCTURE_IN_PROSE" for x in v)

    def test_fail_single_rep_token_in_work_prose(self):
        """A single rep scheme in work prose is a violation (MCP review 2026-07):
        the doctrine forbids ANY interval pattern in a work step's description —
        '6x800m @ 3:20/km with 90s jog' once passed with zero findings."""
        single = {
            "type": "segment",
            "name": "Strides",
            "intent": "work",
            "activity": "swim",
            "description": "4x50 build to fast, relaxed turnover",
            "prescription": {"mode": "distance", "distance_meters": 200.0},
        }
        w = _make_week("2026-W25", [_make_swim_session("D01 AM", [single])])
        v = check_structure_in_prose([w])
        assert any(x.code == "STRUCTURE_IN_PROSE" for x in v)

    def test_pass_easy_pacing_prose_with_duration(self):
        """Review follow-up: 'easy' is a pacing adjective, not a rest word — a
        long-run cue like 'start easy for 15 min, then build' must not block
        the put (this gate is a hard error)."""
        seg = {
            "type": "segment",
            "name": "Long run",
            "intent": "work",
            "activity": "swim",
            "description": "start easy for 15 min, then settle into steady",
            "prescription": {"mode": "distance", "distance_meters": 2000.0},
        }
        w = _make_week("2026-W25", [_make_swim_session("D01 AM", [seg])])
        v = check_structure_in_prose([w])
        assert not any(x.code == "STRUCTURE_IN_PROSE" for x in v)

    def test_fail_easy_jog_recovery_prose_still_fires(self):
        """'90s easy jog between' is prescribed rest — fires via the jog word."""
        seg = {
            "type": "segment",
            "name": "Main",
            "intent": "work",
            "activity": "swim",
            "description": "strong throughout, 90s easy jog between efforts",
            "prescription": {"mode": "distance", "distance_meters": 2000.0},
        }
        w = _make_week("2026-W25", [_make_swim_session("D01 AM", [seg])])
        v = check_structure_in_prose([w])
        assert any(x.code == "STRUCTURE_IN_PROSE" for x in v)

    def test_fail_rest_prescription_in_work_prose(self):
        """Prescribed rest in prose ('90s jog recovery') is structure — flagged
        even with no rep token."""
        seg = {
            "type": "segment",
            "name": "Main set",
            "intent": "work",
            "activity": "swim",
            "description": "strong effort, 30s rest between lengths",
            "prescription": {"mode": "distance", "distance_meters": 400.0},
        }
        w = _make_week("2026-W25", [_make_swim_session("D01 AM", [seg])])
        v = check_structure_in_prose([w])
        assert any(x.code == "STRUCTURE_IN_PROSE" for x in v)

    def test_pass_intra_rep_phase_split_drill_swim(self):
        """A single rep in two phases ('25 drill + 75 swim') is NOT a compound set.

        Real-world false positive: the per-rep description inside a structured 8×100
        repeat. Two phases of one rep, plus '+2' stroke-cap noise — must not fire.
        """
        seg = {
            "type": "segment",
            "name": "100 swim",
            "intent": "work",
            "activity": "swim",
            "description": "25 deep-spear catch-up + 75 swim; stroke cap = Day-1 baseline + 2",
            "prescription": {"mode": "distance", "distance_meters": 100.0},
        }
        rep = {
            "type": "repeat",
            "name": "Main",
            "intent": "work",
            "repeat": {"count": 8, "label": "8 × 100"},
            "children": [seg],
        }
        w = _make_week("2026-W25", [_make_swim_session("D02 AM", [rep])])
        v = check_structure_in_prose([w])
        assert not any(x.code == "STRUCTURE_IN_PROSE" for x in v)

    def test_pass_intra_rep_phase_split_equipment(self):
        """'100 w/ paddles + 100 bare-hand' is one 200 rep in two phases — not flagged."""
        seg = {
            "type": "segment",
            "name": "200 paddle/bare-hand",
            "intent": "work",
            "activity": "swim",
            "description": "100 w/ paddles+buoy + 100 bare-hand; STEADY; bare-hand stroke cap +2",
            "prescription": {"mode": "distance", "distance_meters": 200.0},
        }
        rep = {
            "type": "repeat",
            "name": "Main",
            "intent": "work",
            "repeat": {"count": 4, "label": "4 × 200"},
            "children": [seg],
        }
        w = _make_week("2026-W25", [_make_swim_session("D08 AM", [rep])])
        v = check_structure_in_prose([w])
        assert not any(x.code == "STRUCTURE_IN_PROSE" for x in v)

    def test_fail_compound_set_single_nxm_reconciles(self):
        """A compound set with only ONE NxM token is still caught via reconciliation.

        The D13 retest: '6x50 + 100 + 400 + 100' = 900 m — four sub-sets, one NxM.
        Rule A (>=2 tokens) misses it; the >=3-component reconciliation catches it.
        """
        seg = {
            "type": "segment",
            "name": "Retest",
            "intent": "work",
            "activity": "swim",
            "description": "6x50 easy count strokes rest 20 s + 100 loose + 400 TIMED + 100 loose",
            "prescription": {"mode": "distance", "distance_meters": 900.0},
        }
        w = _make_week("2026-W25", [_make_swim_session("D13 AM", [seg])])
        v = check_structure_in_prose([w])
        assert any(x.code == "STRUCTURE_IN_PROSE" for x in v)

    def test_pass_no_structure(self):
        """A session with no endurance structure (e.g. empty) → no violations, no crash."""
        w = _make_week("2026-W25", [_make_swim_session("Empty", [])])
        v = check_structure_in_prose([w])
        assert v == []

    # G-1: the gate once read only leaves that said intent "work", and only their description.

    def _run(self, structure: list[dict], description: str = "steady aerobic running") -> PlannedSession:
        return PlannedSession.model_validate({
            "day": "wed", "sport": "run", "title": "Track", "purpose": "test",
            "prescription": {
                "description": description,
                "general_info": {"title": "Track", "purpose": "test", "workout_type": "vo2max", "difficulty": 7,
                                 "estimated_duration_minutes": 45.0},
                "session_structure": structure,
            },
        })

    def _locations(self, session: PlannedSession) -> list[str]:
        return [v.location for v in check_structure_in_prose([_make_week("2026-W25", [session])])
                if v.code == "STRUCTURE_IN_PROSE" and v.severity == "error"]

    _SET = "6x800m @ 3:20/km with 90s jog recovery"
    _WARMUP = {"type": "segment", "name": "Warm-up", "intent": "warmup", "activity": "jog",
               "prescription": {"mode": "time", "time_minutes": 15.0}}

    @pytest.mark.parametrize("where", ["description", "open_instruction"])
    def test_fail_a_leaf_with_no_intent_is_read_as_work(self, where):
        leaf = {"type": "segment", "name": "Main set", "activity": "run",
                "prescription": {"mode": "time", "time_minutes": 30.0}}
        if where == "description":
            leaf["description"] = self._SET
        else:
            leaf["prescription"] = {"mode": "open", "open_instruction": self._SET}
        assert self._locations(self._run([self._WARMUP, leaf])) == [
            "week:2026-W25/session:Track/segment:Main set"]

    def test_fail_a_work_leafs_open_instruction_is_read_like_its_description(self):
        leaf = {"type": "segment", "name": "Main set", "intent": "work", "activity": "run",
                "prescription": {"mode": "open", "open_instruction": self._SET}}
        assert self._locations(self._run([leaf])) == ["week:2026-W25/session:Track/segment:Main set"]

    _REST = {"type": "segment", "name": "Rest", "activity": "rest",
             "prescription": {"mode": "time", "time_minutes": 2.0}}

    @pytest.mark.parametrize("structure", [[], [_WARMUP], [_WARMUP, _REST]],
                             ids=["empty", "warm-up-only", "warm-up-and-rest"])
    def test_fail_the_session_description_when_no_step_could_carry_the_set(self, structure):
        assert self._locations(self._run(structure, description=self._SET)) == ["week:2026-W25/session:Track"]

    def test_the_refusal_of_a_step_with_no_intent_says_so_and_names_both_repairs(self):
        leaf = {"type": "segment", "name": "Main set", "activity": "run", "description": self._SET,
                "prescription": {"mode": "time", "time_minutes": 30.0}}
        [violation] = check_structure_in_prose([_make_week("2026-W25", [self._run([self._WARMUP, leaf])])])
        assert violation.message == (
            "Week '2026-W25', session 'Track': step 'Main set' has no intent, so it is read as a work step, and "
            "its description or open_instruction names a set. Give it its intent — a warm-up, cool-down, recovery "
            "or technique step may summarise drills in prose — or, if it is work, carry the set in structure: a "
            "repeat with the rep count, per-rep distance and rest in structured fields. See the Structured "
            "Authoring Contract.")

    # A step with no intent, and a session description, are read for a set only: their timed easy cue is how
    # long the step lasts, not a prescribed rest (rest prose is refused only in an intent "work" step).
    _WORK = {"type": "segment", "name": "Tempo", "intent": "work", "activity": "run",
             "prescription": {"mode": "time", "time_minutes": 20.0}}

    @pytest.mark.parametrize("structure,description", [
        ([{"type": "segment", "name": "Warm-up", "activity": "jog", "description": "15 min easy jog",
           "prescription": {"mode": "time", "time_minutes": 15.0}},
          _WORK,
          {"type": "segment", "name": "Cool-down", "activity": "jog", "description": "10 min walk/jog",
           "prescription": {"mode": "time", "time_minutes": 10.0}}], "steady"),
        ([{"type": "repeat", "name": "Reps", "repeat": {"count": 6}, "children": [
            {"type": "segment", "name": "Rep", "intent": "work", "activity": "run",
             "prescription": {"mode": "distance", "distance_meters": 800.0}},
            {"type": "segment", "name": "Jog", "activity": "jog", "description": "90 s easy jog",
             "prescription": {"mode": "time", "time_minutes": 1.5}}]}], "intervals"),
        ([{"type": "repeat", "name": "Run-walk", "repeat": {"count": 6}, "children": [
            {"type": "segment", "name": "Run", "intent": "work", "activity": "run",
             "prescription": {"mode": "time", "time_minutes": 4.0}},
            {"type": "segment", "name": "Walk", "activity": "walk", "description": "walk 1 min",
             "prescription": {"mode": "time", "time_minutes": 1.0}}]}], "run-walk"),
        ([], "Easy recovery jog, 30 min"),
        ([], "Easy 40 min run; walk 1 min if HR drifts"),
        ([_WARMUP, {"type": "segment", "name": "Cool-down", "intent": "cooldown", "activity": "jog",
                    "prescription": {"mode": "time", "time_minutes": 10.0}}], "Easy recovery jog, 30 min"),
    ], ids=["untagged-warm-up-and-cool-down", "untagged-recovery-jog", "untagged-walk", "empty-recovery-jog",
            "empty-walk-breaks", "warm-up-and-cool-down-only"])
    def test_pass_a_timed_easy_cue_where_only_a_set_is_read(self, structure, description):
        assert self._locations(self._run(structure, description=description)) == []

    @pytest.mark.parametrize("structure,description", [
        # A work leaf carries the session: its description is the session's framing, read as before.
        ([{"type": "segment", "name": "Run", "intent": "work", "activity": "run",
           "prescription": {"mode": "time", "time_minutes": 40.0}}], "the 6x800m session's easy sibling"),
        # A recovery jog and a technique set may summarise themselves, and so may their session.
        ([{"type": "segment", "name": "Jog", "intent": "recovery", "activity": "jog",
           "prescription": {"mode": "time", "time_minutes": 30.0}}], "Easy recovery jog, 30 min"),
        ([{"type": "segment", "name": "Drills", "intent": "technique", "activity": "drill",
           "description": "4x50m A-skips", "prescription": {"mode": "distance", "distance_meters": 200.0}}],
         "drill focus: 4x50m A-skips"),
        # Exempt leaves keep their prose, open_instruction included, and a rest is no set.
        ([{**_WARMUP, "prescription": {"mode": "open", "open_instruction": "jog 10 min, then 4x20s strides"}},
          {"type": "segment", "name": "Rest", "activity": "rest", "description": "90s rest",
           "prescription": {"mode": "time", "time_minutes": 1.5}},
          {"type": "segment", "name": "Run", "activity": "run", "description": "relaxed turnover",
           "prescription": {"mode": "time", "time_minutes": 30.0}}], "steady"),
    ], ids=["work-leaf", "recovery-run", "technique-only", "exempt-leaves"])
    def test_pass_what_was_allowed_stays_allowed(self, structure, description):
        assert self._locations(self._run(structure, description=description)) == []

    def test_run_session_checks_includes_structure_in_prose(self):
        """run_session_checks surfaces STRUCTURE_IN_PROSE for a compound-prose work segment."""
        sess = _make_swim_session("D01 AM", [_COMPOUND_PROSE]).model_copy(update={"id": "s_cccccccccc"})
        w = _make_week("2026-W25", [sess])
        violations = run_session_checks([w])
        assert any(x.code == "STRUCTURE_IN_PROSE" for x in violations)


# ─── 9. intensity percent bounds (enforced in the prescription models) ───────


def _bike_with_steps(
    steps: list[dict],
    *,
    title: str = "Ride",
    description: str = "steady aerobic work",
    workout_type: str = "endurance",
    day: str = "mon",
) -> PlannedSession:
    """A PlannedSession (bike) with an explicit structured step list + description.

    Gives per-test control over title, session-level description, and the step
    tree — the surfaces the authoring guards inspect.
    """
    return PlannedSession(
        day=day,
        sport="bike",
        title=title,
        purpose="test",
        prescription=BikeSession(
            description=description,
            general_info=BikeGeneralInfo(
                title=title[:24],
                purpose="test",
                workout_type=workout_type,
                estimated_duration_minutes=60.0,
                difficulty=5,
            ),
            session_structure=steps,
        ),
    )


def _intensity_step(percent: float, *, of: str = "ftp", name: str = "Work") -> dict:
    """A work segment whose intensity target is a percent-of-anchor."""
    return {
        "type": "segment",
        "name": name,
        "intent": "work",
        "activity": "ride",
        "description": "steady",
        "prescription": {"mode": "time", "time_minutes": 30.0},
        "targets": {"intensity": {"percent": percent, "of": of}},
    }


class TestIntensityPercentModelBounds:
    """percent is a whole-number percent of the anchor; the MODELS reject the
    rest — a fraction typo (0.65 for 65%) can never reach the stored plan."""

    def test_fraction_percent_rejected_with_hint(self):
        with pytest.raises(ValidationError, match="did you mean 65"):
            _bike_with_steps([_intensity_step(0.65)])

    def test_nested_fraction_in_repeat_rejected(self):
        rep = {
            "type": "repeat",
            "name": "Intervals",
            "intent": "work",
            "repeat": {"count": 4, "label": "4x"},
            "children": [_intensity_step(0.95, name="Interval")],
        }
        with pytest.raises(ValidationError, match="did you mean 95"):
            _bike_with_steps([rep])

    def test_normal_percent_targets_pass(self):
        for pct in (20.0, 65.0, 100.0, 106.0, 300.0):
            _bike_with_steps([_intensity_step(pct)])

    def test_bike_upper_bound_allows_sprint_but_not_garbage(self):
        with pytest.raises(ValidationError, match="20-300"):
            _bike_with_steps([_intensity_step(301.0)])

    def test_just_below_lower_bound_rejected(self):
        with pytest.raises(ValidationError, match="20-300"):
            _bike_with_steps([_intensity_step(19.9)])

    def test_zone_only_target_passes(self):
        step = {
            "type": "segment",
            "name": "Z2",
            "intent": "work",
            "activity": "ride",
            "prescription": {"mode": "time", "time_minutes": 30.0},
            "targets": {"intensity": {"zone": "Z2", "of": "ftp"}},
        }
        _bike_with_steps([step])


# ─── 10. check_athlete_facing_leak ────────────────────────────────────────────


class TestAthleteFacingLeak:
    def test_fail_title_codename_am(self):
        """'D03 AM — Rotation' carries a coach-internal day code → TITLE_CODENAME_LEAK."""
        w = _make_week("2026-W25", [_bike_with_steps([], title="D03 AM — Rotation")])
        v = check_athlete_facing_leak([w])
        codes = [x.code for x in v]
        assert "TITLE_CODENAME_LEAK" in codes
        assert v[0].severity == "warning"
        assert "D03 AM — Rotation" in v[0].location

    def test_fail_title_codename_no_ampm(self):
        """'D01 — Baseline' (no AM/PM) is still a day code → leak."""
        w = _make_week("2026-W25", [_bike_with_steps([], title="D01 — Baseline")])
        v = check_athlete_facing_leak([w])
        assert any(x.code == "TITLE_CODENAME_LEAK" for x in v)

    def test_fail_title_codename_pm(self):
        """'D13 PM — Farewell Run' → leak."""
        w = _make_week("2026-W25", [_bike_with_steps([], title="D13 PM — Farewell Run")])
        v = check_athlete_facing_leak([w])
        assert any(x.code == "TITLE_CODENAME_LEAK" for x in v)

    def test_pass_zone_title(self):
        """'Z2 Ride' is a legitimate title, not a codename."""
        w = _make_week("2026-W25", [_bike_with_steps([], title="Z2 Ride")])
        v = check_athlete_facing_leak([w])
        assert not any(x.code == "TITLE_CODENAME_LEAK" for x in v)

    def test_pass_legit_titles_not_flagged(self):
        """'VO2 4x4', 'VO2 — Threshold', 'Long Run' — the D-anchor avoids these."""
        for title in ("VO2 4x4", "VO2 — Threshold", "Long Run"):
            w = _make_week("2026-W25", [_bike_with_steps([], title=title)])
            v = check_athlete_facing_leak([w])
            assert not any(x.code == "TITLE_CODENAME_LEAK" for x in v), title

    def test_fail_internal_ref_in_session_description(self):
        """A session description ending in a 'Full detail: …md' ref → leak."""
        w = _make_week(
            "2026-W25",
            [
                _bike_with_steps(
                    [],
                    description="Swim easy, focus rotation. Full detail: camp/D03-AM-Swim.md",
                )
            ],
        )
        v = check_athlete_facing_leak([w])
        codes = [x.code for x in v]
        assert "DESCRIPTION_INTERNAL_REF_LEAK" in codes
        assert v[0].severity == "warning"

    def test_fail_internal_ref_trailing_period(self):
        """The trailing-period variant ('…w27-ride.md.') is caught too."""
        w = _make_week(
            "2026-W25",
            [_bike_with_steps([], description="Long ride, steady. Full detail: plans/w27-ride.md.")],
        )
        v = check_athlete_facing_leak([w])
        assert any(x.code == "DESCRIPTION_INTERNAL_REF_LEAK" for x in v)

    def test_fail_internal_ref_in_step_description_located_at_segment(self):
        """A leak in a step description is caught and located at that segment."""
        step = {
            "type": "segment",
            "name": "Main set",
            "intent": "work",
            "activity": "ride",
            "description": "hold power. Full detail: plans/w27-intervals.md",
            "prescription": {"mode": "time", "time_minutes": 30.0},
        }
        w = _make_week("2026-W25", [_bike_with_steps([step], description="clean note")])
        v = check_athlete_facing_leak([w])
        leak = [x for x in v if x.code == "DESCRIPTION_INTERNAL_REF_LEAK"]
        assert leak
        assert "Main set" in leak[0].location

    def test_pass_clean_title_and_description(self):
        """Clean title + clean session and step descriptions → no leaks."""
        step = {
            "type": "segment",
            "name": "Work",
            "intent": "work",
            "activity": "ride",
            "description": "steady, even effort",
            "prescription": {"mode": "time", "time_minutes": 30.0},
        }
        w = _make_week(
            "2026-W25",
            [
                _bike_with_steps(
                    [step],
                    title="Endurance Ride",
                    description="Easy aerobic ride, nothing fancy.",
                )
            ],
        )
        v = check_athlete_facing_leak([w])
        assert v == []


# ─── Integration: authoring guards in run_session_checks ──────────────────────


class TestAuthoringGuardsInRunSessionChecks:
    def test_run_session_checks_surfaces_both_leak_codes(self):
        """A session leaking on both athlete-facing surfaces → both codes appear.
        (The old third code, INTENSITY_PERCENT_SUSPICIOUS, retired: the models
        now hard-reject fraction-style percents at load time.)"""
        leaky = _bike_with_steps(
            [_intensity_step(65.0)],
            title="D03 AM — Rotation",
            description="focus rotation. Full detail: camp/D03-AM-Swim.md",
        ).model_copy(update={"id": "s_leak000001"})
        w = _make_week("2026-W25", [leaky])
        codes = {x.code for x in run_session_checks([w])}
        assert {
            "TITLE_CODENAME_LEAK",
            "DESCRIPTION_INTERNAL_REF_LEAK",
        } <= codes

    def test_authoring_guards_are_advisory_not_blocking(self):
        """The new codes stay advisory.

        traen/coach/write/validate.py blocks a put only on severity=="error" or
        code=="STRUCTURE_IN_PROSE"; these guards must be warnings and must not
        borrow the blocking special-case.
        """
        leaky = _bike_with_steps(
            [_intensity_step(65.0)],
            title="D03 AM — Rotation",
            description="Full detail: plans/x.md",
        ).model_copy(update={"id": "s_leak000002"})
        w = _make_week("2026-W25", [leaky])
        new_codes = {
            "TITLE_CODENAME_LEAK",
            "DESCRIPTION_INTERNAL_REF_LEAK",
        }
        for x in run_session_checks([w]):
            if x.code in new_codes:
                assert x.severity == "warning"
                assert x.code != "STRUCTURE_IN_PROSE"
