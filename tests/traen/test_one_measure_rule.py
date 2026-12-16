"""The one-measure rule (session stimulus W2a; the doc's W2 item 1): the authoring
contract states it, and `plan_audit` flags heart rate targeted on a short rep or above
threshold as `HR_TARGET_UNSUITABLE` (info).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.prescription import build_prescription_section, hr_target_flag

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "docs" / "mcp" / "authoring-contract.md"


def test_the_contract_states_the_rule_once():
    text = CONTRACT.read_text(encoding="utf-8")
    assert text.count("### One measure per bout") == 1
    section = text.split("### One measure per bout", 1)[1].split("\n### ", 1)[0]
    for phrase in (
        "Reps of about 3 min or less, and any work above threshold",
        "never heart rate",
        "Steady work at or below threshold",
        "power or pace",
        "Swims:** CSS pace",
        "never HR",
        "HR_TARGET_UNSUITABLE",
        "feel cue",
    ):
        assert phrase in section, phrase
    # The four gates' codes are named where `of` and offsets are taught (the fourth, the
    # offset gate, by the owner's ruling on P1-04, 2026-10-02).
    gates = ("TARGET_ANCHOR_WRONG_SPORT", "TARGET_ZONE_UNKNOWN", "TARGET_RPE_OUT_OF_RANGE", "TARGET_OFFSET_NOT_PACE")
    for code in gates:
        assert code in text


def _segment(name: str, minutes: float, targets: str, *, intent: str = "work") -> str:
    return (
        "        - type: segment\n"
        f"          intent: {intent}\n"
        f"          name: {name}\n"
        f"          prescription: {{mode: time, time_minutes: {minutes}}}\n"
        f"          targets: {targets}\n"
    )


def _repeat(rep_minutes: float, targets: str) -> str:
    return (
        "        - type: repeat\n"
        "          intent: work\n"
        "          name: reps\n"
        "          repeat: {count: 10}\n"
        "          children:\n"
        "            - type: segment\n"
        "              intent: work\n"
        "              name: rep\n"
        f"              prescription: {{mode: time, time_minutes: {rep_minutes}}}\n"
        f"              targets: {targets}\n"
        "            - type: segment\n"
        "              intent: recovery\n"
        "              name: float\n"
        "              prescription: {mode: time, time_minutes: 1}\n"
    )


def _week(structure: str, *, sport: str = "run"):
    workout_type = {"run": "hills", "bike": "over_under"}[sport]
    return parse_week_text(week_yaml("2026-W28", [endurance_session(
        sport=sport, day="tue", minutes=40, workout_type=workout_type, sid="s_hrflag0001", structure_yaml=structure,
    )]))


PROFILE = {"threshold_speed": 4.0, "lthr_run": 170.0, "lthr_bike": 165.0, "ftp": 280.0}


@pytest.mark.parametrize(
    ("structure", "sport", "why"),
    [
        (_repeat(1.0, "{intensity: {percent: 95, of: lthr_run}}"), "run", "short rep"),
        (_repeat(3.0, "{intensity: {zone: Z3, of: lthr_bike}}"), "bike", "short rep"),
        (_segment("steady", 20, "{intensity: {percent: 104, of: lthr_run}}"), "run", "above threshold"),
        (_segment("steady", 20, "{intensity: {zone: Z5b, of: lthr_bike}}"), "bike", "above threshold"),
    ],
)
def test_hr_on_a_short_rep_or_above_threshold_is_flagged_info(structure, sport, why):
    session = _week(structure, sport=sport).sessions[0]
    flag = hr_target_flag(session, PROFILE, {})
    assert flag is not None
    assert flag.code == "HR_TARGET_UNSUITABLE" and flag.severity == "info"
    assert why in flag.message
    assert flag.session_ids == ["s_hrflag0001"]


@pytest.mark.parametrize(
    ("structure", "sport"),
    [
        # steady HR at or below threshold, as a heat guardrail or on trails: allowed
        (_segment("steady", 40, "{intensity: {zone: Z2, of: lthr_run}}"), "run"),
        (_segment("steady", 20, "{intensity: {percent: 100, of: lthr_bike}}"), "bike"),
        # short reps on power or pace: the rule's own choice
        (_repeat(1.0, "{intensity: {percent: 120, of: ftp}}"), "bike"),
        (_repeat(1.0, "{intensity: {percent: 108, of: threshold_pace}}"), "run"),
        # an HR target on a non-work step is not a measure of work
        (_segment("warm", 2, "{intensity: {zone: Z1, of: lthr_run}}", intent="warmup"), "run"),
    ],
)
def test_the_rule_leaves_its_allowed_cases_alone(structure, sport):
    assert hr_target_flag(_week(structure, sport=sport).sessions[0], PROFILE, {}) is None


def test_a_stored_lowercase_zone_reads_as_that_zone():
    """The store holds legacy lowercase zone names (``z5b``), which the distribution reads
    whatever their case; matched exactly here, HR work above threshold went unflagged."""
    structure = _segment("steady", 20, "{intensity: {zone: z5b, of: lthr_bike}}")
    flag = hr_target_flag(_week(structure, sport="bike").sessions[0], PROFILE, {})
    assert flag is not None and "above threshold" in flag.message


def test_a_distance_rep_on_hr_is_timed_at_threshold_speed():
    """400 m at 4 m/s is 100 s: a short rep even at threshold speed."""
    structure = (
        "        - type: segment\n"
        "          intent: work\n"
        "          name: 400s\n"
        "          prescription: {mode: distance, distance_meters: 400}\n"
        "          targets: {intensity: {zone: Z4, of: lthr_run}}\n"
    )
    session = _week(structure).sessions[0]
    assert "short rep" in hr_target_flag(session, PROFILE, {}).message
    assert hr_target_flag(session, {}, {}) is None  # untimed without the anchor, and not above threshold


def test_the_audit_section_raises_it():
    week = _week(_repeat(1.0, "{intensity: {percent: 95, of: lthr_run}}"))
    _, flags = build_prescription_section(week=week, profile=PROFILE, zone_sets={})
    assert [f.code for f in flags if f.code == "HR_TARGET_UNSUITABLE"] == ["HR_TARGET_UNSUITABLE"]
