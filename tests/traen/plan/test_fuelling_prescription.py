"""Gap 12 (prescription half): the structured fuelling dose and its gates.

The strings in the detector tests follow the shapes the production census
(2026-08-12) found, reworded: one stored violation (a dose written in a step's
prose) and the qualitative prose that must stay legal. The load-bearing test is the deadlock
one — a pre-existing stored violation must not block unrelated writes (gap 2's recorded rule). The
long-session advisory `FUELLING_UNDECLARED` left with its one caller in plan-store package 5.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from tests.traen.plan_seed import seed_week
from traen.coach.write import PlanWriteError
from traen.db.coach_models import PlanSession
from traen.db.session import get_engine, session_scope
from traen.plan.prescriptions.bike import BikeGeneralInfo, BikeSession
from traen.plan.prescriptions.other import OtherSession
from traen.plan.schema import PlannedSession, WeekFile
from traen.plan.validation import (
    check_fuelling_in_prose,
    require_fuelling_structured,
)
from traen.schemas.fuelling import FuellingPlan, FuellingRange

# ── the census's shapes, reworded ────────────────────────────────────────────

#: The stored violation's step description (census §0.1) — MUST fire.
LIVE_VIOLATION = (
    "easy enough to talk the whole way; spin the climbs, no surges, get out of the "
    "saddle now and then. Eat ~60 g carbs/h from hour 1; drink "
    "500-750 ml/h with sodium (hot, long day)."
)

#: Live qualitative prose that must STAY legal — no number, no dose.
LIVE_LEGAL = [
    "Eat and drink from the first hour, before you feel you need it.",
    "long easy group ride — durability and fueling practice at zone 1",
    # The census's measured false positive for word-based detection: the pull-up bar.
    "A short pulling touch. Go to the bar, do the work, done.",
    # The OTHER gate's territory — rep/rest prose is not a fuelling dose.
    "6x400 hard then 4x200 fast, 90s jog recovery",
    "5x100 rest 20 s, stroke-count ladder",
]


def _bike(title: str, *, duration: float, description: str = "steady",
          step_description: str | None = None, fuelling: dict | None = None,
          purpose: str = "aerobic") -> PlannedSession:
    return PlannedSession(
        day="sun",
        sport="bike",
        title=title,
        purpose="test",
        prescription=BikeSession(
            description=description,
            general_info=BikeGeneralInfo(
                title=title, purpose=purpose, workout_type="endurance",
                estimated_duration_minutes=duration, difficulty=3,
            ),
            session_structure=[
                {
                    "type": "segment", "name": "Steady zone 1", "intent": "work",
                    "activity": "ride",
                    **({"description": step_description} if step_description else {}),
                    "prescription": {"mode": "time", "time_minutes": duration},
                }
            ],
            fuelling=fuelling,
        ),
    )


def _other(title: str, description: str) -> PlannedSession:
    return PlannedSession(
        day="sat", sport="other", title=title, purpose="test",
        prescription=OtherSession(
            description=description, duration_minutes=180.0,
            effort="easy", activity_type="hike",
        ),
    )


# ── the model ────────────────────────────────────────────────────────────────


def test_fuelling_plan_shapes_point_range_and_open_sides():
    plan = FuellingPlan(
        carbs_g_per_h={"min": 60, "max": 60},
        fluid_ml_per_h={"min": 500, "max": 750},
        sodium_mg_per_h={"min": 300},
    )
    assert plan.summary() == "60 g/h · 500-750 ml/h · sodium >=300 mg/h"
    assert FuellingRange(max=600).label("ml/h") == "<=600 ml/h"


@pytest.mark.parametrize(
    ("kwargs", "why"),
    [
        ({"carbs_g_per_h": {}}, "empty range asserts nothing"),
        ({"carbs_g_per_h": {"min": 90, "max": 60}}, "min above max"),
        ({"carbs_g_per_h": {"min": -5}}, "negative dose"),
        ({"notes": "just a note"}, "no dose at all"),
        ({"carbs_g_per_h": {"min": 4000}}, "a session TOTAL entered as a rate"),
    ],
)
def test_fuelling_plan_refuses(kwargs, why):
    with pytest.raises(ValidationError):
        FuellingPlan(**kwargs)


def test_fuelling_round_trips_through_the_session_and_absent_parses_none():
    session = _bike("Long ride", duration=360,
                    fuelling={"carbs_g_per_h": {"min": 60, "max": 60}, "notes": "from hour 1"})
    dumped = session.prescription.model_dump()
    again = BikeSession.model_validate(dumped)
    assert again.fuelling == session.prescription.fuelling
    # A stored tree without the key — every pre-gap-12 row — parses to None.
    dumped.pop("fuelling")
    assert BikeSession.model_validate(dumped).fuelling is None


# ── the detector, both directions ────────────────────────────────────────────


def test_detector_fires_on_the_live_violation_wherever_the_prose_sits():
    from traen.plan.validation import _fuelling_prose_hits

    for kwargs, where in [
        ({"step_description": LIVE_VIOLATION}, "segment:Steady zone 1"),
        ({"description": "Eat ~60 g carbs/h from hour 1."}, "description"),
        ({"purpose": "practice 90 g/h race fuelling"}, "general_info.purpose"),
    ]:
        hits = list(_fuelling_prose_hits(_bike("Ride", duration=360, **kwargs)))
        assert hits and hits[0][0] == where, (kwargs, hits)


def test_detector_leaves_the_live_qualitative_prose_alone():
    from traen.plan.validation import _fuelling_prose_hits

    for text in LIVE_LEGAL:
        session = _bike("Ride", duration=360, description=text, step_description=text)
        assert list(_fuelling_prose_hits(session)) == [], text


# ── the advisory pair ────────────────────────────────────────────────────────


def test_fuelling_in_prose_warns_on_every_sport_and_names_the_fix():
    week = WeekFile(iso_week="2026-W27", sessions=[
        _bike("Ride", duration=360, step_description=LIVE_VIOLATION),
        _other("Hike", "carry ~60 g/h for the long climb"),
    ])
    flags = check_fuelling_in_prose([week])
    assert [f.code for f in flags] == ["FUELLING_IN_PROSE"] * 2
    assert all(f.severity == "warning" for f in flags)
    bike_flag, other_flag = flags
    assert "prescription.fuelling" in bike_flag.message           # the fix, where it exists
    assert "No structured fuelling field" in other_flag.message   # honesty, where it does not


# ── the hard gate ────────────────────────────────────────────────────────────


def test_hard_gate_refuses_the_dose_in_prose_and_passes_the_structured_form():
    violating = _bike("Ride", duration=360, step_description=LIVE_VIOLATION)
    with pytest.raises(ValueError, match="FUELLING_IN_PROSE"):
        require_fuelling_structured([violating], scope="week:2026-W27")
    # The same session, authored correctly: dose structured, prose qualitative.
    fixed = _bike("Ride", duration=360,
                  description="Fuel and drink from the first hour.",
                  fuelling={"carbs_g_per_h": {"min": 60, "max": 60},
                            "fluid_ml_per_h": {"min": 500, "max": 750}})
    require_fuelling_structured([fixed], scope="week:2026-W27")  # does not raise


def test_hard_gate_does_not_refuse_sports_with_no_structured_home():
    # The advisory surfaces it; a refusal would demand a move with nowhere to go.
    require_fuelling_structured(
        [_other("Hike", "carry ~60 g/h for the long climb")], scope="week:2026-W30"
    )


# ── the deadlock test — the load-bearing one ─────────────────────────────────

_CLEAN_WEEK = """\
iso_week: "{week}"
sessions:
  - id: {sid}
    day: sun
    sport: bike
    title: "Long ride"
    purpose: aerobic
    prescription:
      description: steady
      general_info:
        title: "Long ride"
        purpose: aerobic
        workout_type: endurance
        estimated_duration_minutes: 360.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Steady zone 1
          intent: work
          activity: ride
          prescription:
            mode: time
            time_minutes: 360.0
"""


def test_a_stored_violation_blocks_no_unrelated_write():
    """Gap 2's rule, applied: the violation PRE-EXISTS in production (a past
    week), so it must surface as a warning on every validate — and must never
    block a put that does not re-author it. Seeded by direct row UPDATE because
    the gate itself (correctly) refuses to write the violating form.
    """
    engine = get_engine()
    seed_week(_CLEAN_WEEK.format(week="2026-W27", sid="s_aaaaaaaa01"), author="test", reason="seed")
    # Inject the live violation into the STORED row, bypassing the gate —
    # exactly what a pre-gate-12 write did.
    with session_scope(engine) as s:
        stored = s.get(PlanSession, ("00000000-0000-0000-0000-000000000001", "s_aaaaaaaa01"))
        presc = dict(stored.prescription)
        steps = [dict(step) for step in presc["session_structure"]]
        steps[0]["description"] = LIVE_VIOLATION
        presc["session_structure"] = steps
        stored.prescription = presc

    # An UNRELATED week writes fine, and the stored violation is a warning,
    # summarised out of scope — not a blocker.
    result = seed_week(_CLEAN_WEEK.format(week="2026-W28", sid="s_aaaaaaaa02"), author="test", reason="unrelated write")
    assert result["entity_ids"] == ["2026-W28"]

    # Re-authoring the violating week unchanged IS refused — the gate works
    # on the submission, and the fix is in the writer's hands.
    violating_yaml = _CLEAN_WEEK.format(week="2026-W27", sid="s_aaaaaaaa01").replace(
        "          prescription:\n            mode: time\n            time_minutes: 360.0",
        "          description: \"Eat ~60 g carbs/h from hour 1; drink 500-750 ml/h with sodium\"\n"
        "          prescription:\n            mode: time\n            time_minutes: 360.0",
    )
    with pytest.raises(PlanWriteError, match="FUELLING_IN_PROSE"):
        seed_week(violating_yaml, author="test", reason="re-author unchanged")


def test_put_accepts_the_structured_form_end_to_end():
    structured_yaml = _CLEAN_WEEK.format(week="2026-W29", sid="s_aaaaaaaa03").replace(
        "      session_structure:",
        "      fuelling:\n"
        "        carbs_g_per_h: {min: 60, max: 60}\n"
        "        fluid_ml_per_h: {min: 500, max: 750}\n"
        "        notes: start in hour 1\n"
        "      session_structure:",
    )
    engine = get_engine()
    result = seed_week(structured_yaml, author="test", reason="structured fuelling")
    assert result["entity_ids"] == ["2026-W29"]
    # Round-trip: the stored tree carries the plan verbatim.
    with session_scope(engine) as s:
        stored = s.get(PlanSession, ("00000000-0000-0000-0000-000000000001", "s_aaaaaaaa03"))
        assert stored.prescription["fuelling"]["carbs_g_per_h"] == {"min": 60, "max": 60}
        assert stored.prescription["fuelling"]["notes"] == "start in hour 1"
