"""A swim drill is shown by its drill and a set's kit as chips (the authoring contract, "Swim drills
and kit").

Before this, the planner wrote the kit into a step's name ("50 drill, fins and snorkel") and the
drills into its description ("Catch-up, left arm only, fist..."), since the contract named neither
``equipment`` nor ``drill_info``, and the screen showed both as small print. The fixture is a set written
the way the contract says, and the contract is checked to name the fields.
"""

from __future__ import annotations

from pathlib import Path

from traen.analytics.forecast.estimator import session_duration_minutes
from traen.pages.dashboard import plan_view as pv
from traen.plan.schema import PlannedSession, WeekFile
from traen.plan.validation import check_structure_in_prose, submission_blockers

_CONTRACT = Path(__file__).resolve().parents[4] / "docs" / "mcp" / "authoring-contract.md"


def _drill_set(name: str, cue: str) -> dict:
    rep = {
        "type": "segment",
        "name": f"50 {name.lower()}",
        "intent": "technique",
        "activity": "drill",
        "prescription": {"mode": "distance", "distance_meters": 50},
        "drill_info": {"drill_name": name, "focus_cue": cue},
    }
    return {
        "type": "repeat",
        "name": name,
        "intent": "technique",
        "repeat": {"count": 2, "send_off_seconds": 70},
        "equipment": ["fins", "snorkel"],
        "children": [rep],
    }


def _contract_drill_block() -> dict:
    """A rotating drill set as the contract says to write it: a block of one repeat per drill."""
    return {
        "type": "block",
        "name": "Drills",
        "intent": "technique",
        "children": [
            _drill_set("Catch-up", "reach long before the pull"),
            _drill_set("Fist", "catch with the forearm"),
        ],
    }


def test_the_contract_names_the_drill_and_kit_fields():
    section = _CONTRACT.read_text(encoding="utf-8").split("### Swim drills and kit", 1)[1].split("\n### ", 1)[0]
    for word in ("`equipment`", "drill_name", "focus_cue", "`block` of one `repeat`"):
        assert word in section


def _swim(structure: list[dict]) -> PlannedSession:
    info = {"title": "Swim", "purpose": "p", "workout_type": "drill", "difficulty": 3}
    return PlannedSession.model_validate(
        {
            "id": "s_drillkit01",
            "day": "2026-12-01",
            "sport": "swim",
            "title": "Swim",
            "purpose": "p",
            "prescription": {"description": "d", "general_info": info, "session_structure": structure},
        }
    )


def test_the_contracts_drill_block_is_a_valid_swim_timed_by_its_send_offs():
    timed = session_duration_minutes(_swim([_contract_drill_block()]), {}, {})
    # Two drills, each 2 x 50 on 1:10: 280 s.
    assert timed.resolved and round(timed.minutes * 60) == 280


def test_each_drill_is_titled_by_its_drill_and_its_set_carries_the_kit():
    (block,) = pv.normalize_steps([_contract_drill_block()], sport="swim")
    assert block.kind == "group" and [g.name for g in block.children] == ["Catch-up", "Fist"]
    catch_up = block.children[0]
    assert catch_up.count == 2 and catch_up.equipment == ["fins", "snorkel"]
    (rep,) = catch_up.children
    assert rep.drill is not None and rep.drill.name == "Catch-up"
    assert rep.drill.focus == "reach long before the pull"


def test_a_step_without_a_drill_name_has_no_drill():
    step = {
        "type": "segment",
        "name": "50 drill",
        "intent": "technique",
        "activity": "drill",
        "prescription": {"mode": "distance", "distance_meters": 50.0},
        "drill_info": {"drill_name": " ", "focus_cue": "x"},
    }
    (out,) = pv.normalize_steps([step], sport="swim")
    assert out.drill is None


def test_the_sessions_gear_includes_a_sets_own_kit():
    (block,) = pv.normalize_steps([_contract_drill_block()], sport="swim")
    assert pv._collect_equipment([block]) == ["fins", "snorkel"]


def test_the_contracts_drill_block_passes_the_write_gates():
    session = _swim([_contract_drill_block()])
    assert submission_blockers([session], where="week:2026-W49") == []
    assert check_structure_in_prose([WeekFile(iso_week="2026-W49", sessions=[session])]) == []
