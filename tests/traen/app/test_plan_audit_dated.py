"""``plan_audit(start?, end?, draft?)`` — the audit over dates (the MCP pivot, WP3b).

Driven through the handler ``/mcp`` runs (``build_specs(subject, caller="mcp")``), so the
arguments are validated against the published contract and the result is the JSON the
athlete's Claude reads. The audit covers the ISO weeks holding a date range, reads the
stored sessions with a draft laid over them as ``put_sessions`` would leave them, needs no
season plan, keeps the week audit's numbers and four flags (D4), absorbs ``plan_validate``'s
session checks, and keeps the commute in the ramp (D1, option B).
"""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import get_args

import pytest
import time_machine
from pydantic import BaseModel
from sqlalchemy import select

from tests.traen.activity_fixtures import add_activity
from tests.traen.analytics.prescription.builders import cooldown, rep, rest, seg, session_dict, warmup
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.candidate_fixtures import seed_candidate
from tests.traen.mcp_calls import ToolError, mcp_call
from tests.traen.plan_seed import seed_week
from traen.analytics.audit.models import ExposureScope, FlagCode, WeekAudit
from traen.app import tools
from traen.app.mcp.toolspec import description_for, schema_for
from traen.coach.commitments import put_commitment
from traen.db.coach_models import PlanMacro, PlanSession
from traen.db.context import use_athlete
from traen.db.models import AnchorId, AnchorSport
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.plan.commitments import StandingCommitment

SUBJECT = "github|plan-audit-dated"
#: Wednesday 2026-10-14 (2026-W42), midday.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=dt.timezone.utc)
TODAY = CLOCK.date()
NEXT = "2026-W43"  # Monday 2026-10-19
EASY, HILLS_WED, HILLS_THU, LONG = "s_auditd0001", "s_auditd0002", "s_auditd0003", "s_auditd0004"


def _yaml(session: dict) -> str:
    """One builder session as a draft item: JSON is YAML, `day` an ISO date."""
    return json.dumps(session)


@pytest.fixture(autouse=True)
def _plan():
    """No season plan at all: a week of runs, two hard ones on consecutive days and a long
    run far past anything run lately, and one executed run of an hour ten days ago."""
    aid = provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml(NEXT, [
            endurance_session(sport="run", day="tue", minutes=45, workout_type="easy", sid=EASY, title="Easy run"),
            endurance_session(sport="run", day="wed", minutes=50, workout_type="hills", sid=HILLS_WED,
                              title="Hill reps", percent=105.0),
            endurance_session(sport="run", day="thu", minutes=50, workout_type="hills", sid=HILLS_THU,
                              title="More hills", percent=105.0),
            endurance_session(sport="run", day="sat", minutes=150, workout_type="long", sid=LONG,
                              title="Long run"),
        ]))
    with use_athlete(aid), open_session() as s:
        assert s.execute(select(PlanMacro)).first() is None
        add_activity(s, dt.datetime.combine(TODAY - dt.timedelta(days=10), dt.time(7, 0), tzinfo=dt.timezone.utc),
                     minutes=60, key="900001", distance_km=12.0, load_score=60.0)
    return aid


def _tool(name: str, args: dict, *, clock: dt.datetime = CLOCK):
    return mcp_call(SUBJECT, name, args, clock=clock)


def _audit(**args):
    return _tool("plan_audit", args)


def _week(report: dict, iso: str) -> dict:
    return next(w for w in report["weeks"] if w["iso_week"] == iso)


def _sport(week: dict, sport: str) -> dict:
    return next(s for s in week["ramp"]["sports"] if s["sport"] == sport)


def _codes(week: dict) -> set[str]:
    return {f["code"] for f in week.get("flags", [])}


def _rows():
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        return {row.id: (row.iso_week, row.day, row.revision) for row in s.execute(select(PlanSession)).scalars()}


# ── the published definition ──────────────────────────────────────────────────


def test_the_published_definition_is_dates_and_a_draft_within_its_budget():
    schema = schema_for(tools.plan_audit)
    assert set(schema["properties"]) == {"start", "end", "draft"}
    assert "required" not in schema
    assert set(schema["properties"]["draft"]["properties"]) == {"items", "remove"}
    description = description_for(tools.plan_audit)
    assert len(description) <= 400
    assert "exposure_scope" in description and "submission_blockers" in description
    for prop in schema["properties"].values():
        assert len(prop["description"]) <= 100
    size = len(description) + len(json.dumps(schema, ensure_ascii=False))
    assert size <= 1_500, size
    # It names no tool /mcp does not publish.
    published = {name for name, _ in tools.iter_tools()}
    assert {"put_sessions"} <= published
    for gone in ("put_week", "put_session", "plan_validate", "open_decision", "accepted_flags"):
        assert not re.search(r"\b" + gone + r"\b", description), gone


# ── dates, and no season plan ─────────────────────────────────────────────────


def test_every_section_served_says_which_exposures_it_counts():
    """Issue #268: one authored ride became eleven exposures in ``ramp.session_count``, a total that
    combined two kinds of exposure without saying so. Each section ``plan_audit`` serves carries an
    ``exposure_scope`` from the closed vocabulary, and the published description points at it; a new
    kind of exposure changes the vocabulary and the contract together."""
    assert set(get_args(ExposureScope)) == {"authored_only", "authored_and_commitments", "recorded_then_authored"}
    sections = [
        field.annotation for field in WeekAudit.model_fields.values()
        if isinstance(field.annotation, type) and issubclass(field.annotation, BaseModel)
    ]
    assert {model.__name__ for model in sections} >= {"RampSection", "DistributionSection", "SpacingSection",
                                                       "RecoverySection"}
    assert [model.__name__ for model in sections if "exposure_scope" not in model.model_fields] == []
    assert "exposure_scope" in description_for(tools.plan_audit)


def test_no_season_plan_is_needed_and_the_default_is_the_athletes_week():
    report = _audit()
    assert [w["iso_week"] for w in report["weeks"]] == ["2026-W42"]
    assert (report["start"], report["end"], report["evidence_date"]) == ("2026-10-12", "2026-10-18", "2026-10-14")
    assert "draft" not in report
    for gone in ("block", "block_focus", "availability", "constraint_conflicts", "previous_week", "iso_week"):
        assert gone not in report


def test_a_range_covers_the_whole_iso_weeks_holding_it():
    report = _audit(start="2026-10-21", end="2026-10-27")
    assert [w["iso_week"] for w in report["weeks"]] == ["2026-W43", "2026-W44"]
    assert (report["start"], report["end"]) == ("2026-10-19", "2026-11-01")
    assert [w["iso_week"] for w in _audit(start="2026-10-22")["weeks"]] == ["2026-W43"]
    assert [w["iso_week"] for w in _audit(end="2026-10-22")["weeks"]] == ["2026-W43"]


def test_more_than_four_iso_weeks_is_refused_naming_the_limit():
    with pytest.raises(ToolError, match="at most 4"):
        _audit(start="2026-10-19", end="2026-11-16")
    with pytest.raises(ToolError, match="before start"):
        _audit(start="2026-10-20", end="2026-10-19")


# ── D4: the numbers stay, four flags are served ──────────────────────────────


def test_only_the_published_flags_are_served_and_the_numbers_stay():
    week = _week(_audit(start="2026-10-19"), NEXT)
    codes = _codes(week)
    assert codes <= set(get_args(FlagCode))
    # The running spike stays: 150 min against an hour run ten days ago.
    (spike,) = [f for f in week["flags"] if f["code"] == "LONG_RUN_SPIKE"]
    assert spike["severity"] == "warning" and "2.50x" in spike["message"]
    # Two hard runs on consecutive days: no spacing flag is built or served; the spike is all...
    assert [f["code"] for f in week["flags"]] == ["LONG_RUN_SPIKE"]
    # ... and the numbers it read are.
    hard = [(h["date"], h["session_id"]) for h in week["spacing"]["hard_sessions"]]
    assert hard == [("2026-10-21", HILLS_WED), ("2026-10-22", HILLS_THU)]
    assert week["recovery"]["hard_count_by_sport"] == {"run": 2}
    run = _sport(week, "run")
    assert run["planned_minutes"] == 295.0 and run["longest_planned_minutes"] == 150.0
    assert run["longest_executed_minutes_30d"] == 60.0
    assert week["ramp"]["exposure_scope"] == "authored_and_commitments"
    assert week["spacing"]["exposure_scope"] == week["recovery"]["exposure_scope"] == "authored_only"
    # No block, so no phase and no deload reading.
    assert "phase" not in week["distribution"] and "deload_context" not in week["recovery"]


def _anchor(sport: AnchorSport, anchor: AnchorId, value: float, unit: str, *, age_days: int) -> None:
    with use_athlete(provision_user(SUBJECT)):
        seed_candidate(sport, anchor, value, unit, source_date=TODAY - dt.timedelta(days=age_days))


def test_a_workout_type_its_structure_contradicts_is_flagged():
    _anchor(AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s", age_days=7)
    tempo = session_dict("run", "tempo", warmup(15), rep(6, seg(min_=3, pct=107), rest(min_=2)), cooldown(10),
                         sid="s_auditd0005", day="2026-10-23", title="Tempo Friday")
    week = _week(_audit(draft={"items": [_yaml(tempo)]}), NEXT)
    (flag,) = [f for f in week["flags"] if f["code"] == "WORKOUT_TYPE_MISMATCH"]
    assert flag["session_ids"] == ["s_auditd0005"] and "labelled tempo" in flag["message"]


def test_a_target_on_a_stale_anchor_is_flagged():
    """An FTP test 130 days old is STALE on the athlete's today (FTP: fresh to 42 days,
    aging to 98, stale to 168), and a ride targeting a percent of FTP inherits its error."""
    _anchor(AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", age_days=130)
    ride = session_dict("bike", "over_under", seg(min_=60, pct=100), sid=None, day="2026-10-20", title="Over-unders")
    del ride["id"]
    report = _audit(draft={"items": [_yaml(ride)]})
    assert report["evidence_date"] == TODAY.isoformat()
    (flag,) = [f for f in _week(report, NEXT)["flags"] if f["code"] == "STALE_ANCHOR_TARGETS"]
    assert "ftp" in flag["message"] and "stale" in flag["message"]


# ── the draft: laid over the stored sessions, nothing written ────────────────


def test_a_draft_is_audited_as_put_sessions_would_leave_it_and_nothing_is_written():
    before = _rows()
    token = _tool("plan_session", {"session_id": LONG})["base_revision"]
    shorter = session_dict("run", "long", seg(min_=60, pct=70), sid=LONG, day="2026-10-24", title="Long run")
    ride = session_dict("bike", "endurance", seg(min_=90, pct=65), sid=None, day="2026-10-25", title="Sunday ride")
    del ride["id"]
    report = _audit(draft={"items": [_yaml(shorter), _yaml(ride)], "remove": [EASY]})
    assert report["draft"] == {"items": 2, "removed": [EASY]}
    assert [w["iso_week"] for w in report["weeks"]] == [NEXT]  # the draft's own weeks
    week = _week(report, NEXT)
    assert _sport(week, "run")["planned_minutes"] == 160.0  # 50 + 50 + 60, the easy run left out
    assert _sport(week, "run")["longest_planned_minutes"] == 60.0
    assert _sport(week, "bike")["planned_minutes"] == 90.0
    assert "LONG_RUN_SPIKE" not in _codes(week)
    # Nothing was written: the rows and the token are as they were.
    assert _rows() == before
    assert _tool("plan_session", {"session_id": LONG})["base_revision"] == token


def test_a_drafted_move_leaves_one_week_and_lands_in_the_next():
    moved = session_dict("run", "hills", seg(min_=50, pct=105), sid=HILLS_THU, day="2026-10-27", title="More hills")
    report = _audit(start="2026-10-19", end="2026-11-01", draft={"items": [_yaml(moved)]})
    assert _sport(_week(report, NEXT), "run")["planned_minutes"] == 245.0
    assert _sport(_week(report, "2026-W44"), "run")["planned_minutes"] == 50.0
    # The week it left no longer holds two hard runs back to back.
    assert _week(report, NEXT)["recovery"]["hard_count_by_sport"] == {"run": 1}


def test_the_week_before_is_read_from_the_draft_too():
    """The first audited week's neighbour is the overlaid plan's: a drafted session in the
    week before is what the week-over-week comparison reads."""
    stored = _week(_audit(start="2026-10-19"), NEXT)
    assert _sport(stored, "run").get("prev_week_minutes") is None  # nothing planned the week before
    before = session_dict("run", "easy", seg(min_=40, pct=70), sid=None, day="2026-10-17", title="Saturday jog")
    del before["id"]
    drafted = _week(_audit(start="2026-10-19", draft={"items": [_yaml(before)]}), NEXT)
    assert _sport(drafted, "run")["prev_week_minutes"] == 40.0
    assert drafted["spacing"]["seam_considered"] is True


@pytest.mark.parametrize(
    ("draft", "message"),
    [
        ({"items": ["day: [unclosed"]}, "draft items[0]"),
        ({"items": [json.dumps({**session_dict("run", "easy", seg(min_=30, pct=70)), "day": "tue"})]},
         "weekday names no day"),
        ({"items": [json.dumps(session_dict("run", "easy", seg(min_=30, pct=70), sid=EASY, day="2026-10-20"))],
          "remove": [EASY]}, "more than once"),
        ({"remove": ["s_nosuchxxxx"]}, "not on record"),
        ({"remove": ["Easy run"]}, "not a session id"),
    ],
    ids=["unparseable", "weekday-day", "named-twice", "unknown-removal", "not-an-id"],
)
def test_a_draft_is_refused_only_when_it_cannot_be_laid_over_the_plan(draft, message):
    with pytest.raises(ToolError, match=re.escape(message)):
        _audit(draft=draft)


# ── plan_validate's session checks: blockers and warnings, never both ────────


def test_the_session_checks_split_into_what_put_sessions_refuses_and_what_it_does_not():
    prose = session_dict("run", "easy", seg(min_=40, pct=70), sid=None, day="2026-10-20", title="Prose reps")
    del prose["id"]
    prose["prescription"]["session_structure"][0]["description"] = "6x800m @ 3:20/km with 90s jog recovery"
    open_step = session_dict("run", "easy", seg(min_=30, pct=70), seg(), sid=None, day="2026-10-21",
                             title="Open finish")
    del open_step["id"]
    test = session_dict("run", "test", seg(min_=30, pct=100), sid=None, day="2026-10-22", title="Untagged test")
    del test["id"]
    derived = session_dict("run", "easy", seg(min_=30, pct=70), sid=None, day="2026-10-23", title="Authored field")
    del derived["id"]
    derived["prescription"]["general_info"]["effective_intensity"] = "easy"
    report = _audit(draft={"items": [_yaml(s) for s in (prose, open_step, test, derived)]})

    blockers = {(b["code"], b["location"].split("/")[0]) for b in report["submission_blockers"]}
    assert ("STRUCTURE_IN_PROSE", "items[0] 2026-10-20") in blockers
    assert ("TEST_PROTOCOL_MARKER", "items[2] 2026-10-22") in blockers
    assert ("EFFECTIVE_INTENSITY_AUTHORED", "items[3] 2026-10-23") in blockers
    warnings = {(w["code"], w["date"]) for w in report["warnings"]}
    assert ("DURATION_UNRESOLVED", "2026-10-21") in warnings
    # A finding the write refuses is never repeated as a warning.
    assert not {code for code, _ in warnings} & {code for code, _ in blockers}
    # A new session has no id yet, and the stored ones carry theirs.
    assert all("session_id" not in w for w in report["warnings"])


def test_a_stored_session_the_write_would_refuse_shows_as_a_blocker():
    """plan_validate's `submission_blockers` over the store survive the merge: the
    re-writability of what is on record, read without attempting the write."""
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        row = s.get(PlanSession, (provision_user(SUBJECT), EASY))
        prescription = json.loads(json.dumps(row.prescription))
        prescription["general_info"]["workout_type"] = "test"
        row.prescription = prescription
    report = _audit(start="2026-10-19")
    assert [(b["code"], b["session_id"]) for b in report["submission_blockers"]] == [("TEST_PROTOCOL_MARKER", EASY)]


# ── D1, option B: the commute stays in the ramp ──────────────────────────────


def test_the_commute_stays_on_the_ramps_side_of_the_comparison():
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        put_commitment(s, StandingCommitment.model_validate({
            "id": "c_00000000aa", "label": "Bike commute", "sport": "bike",
            "active_from": "2026-01-01",
            "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
            "expected": {"duration_minutes": 30.0, "distance_km": 13.0, "estimated_load": 17.0},
            "load_basis": "device", "consumes_availability": False,
            "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45},
        }), today=TODAY)
    week = _week(_audit(start="2026-10-19"), NEXT)
    bike = _sport(week, "bike")
    assert (bike["commitment_minutes"], bike["commitment_occurrence_count"], bike["authored_minutes"]) == (
        300.0, 10, 0.0)
    # Nothing is stored the week before, so it has no planned figures, its commutes included:
    # alone they read as a ramp from a commute-only week (BH-87, per sport).
    assert week["ramp"].get("prev_week_total_minutes") is None
    assert {"prev_week_minutes", "prev_week_commitment_minutes", "wow_ratio"}.isdisjoint(bike)
    assert week["ramp"]["total_commitment_minutes"] == 300.0
    # Spacing and recovery count authored sessions only: no commute is a session.
    assert all(h["sport"] == "run" for h in week["spacing"]["hard_sessions"])
    # The notes say so, and point at nothing the audit does not serve: it carries no
    # availability budget (the WP3b review, F5).
    (note,) = [n for n in week["ramp"]["notes"] if "standing-commitment occurrence(s)" in n]
    assert note.startswith("bike: 10 exposure(s) = 0 authored session(s) + 10 standing-commitment")
    assert "rest day(s) carry a standing commitment" in " ".join(week["recovery"]["notes"])
    notes = [*week["ramp"]["notes"], *week["recovery"]["notes"], *week["spacing"]["notes"], *week.get("notes", [])]
    assert not [n for n in notes if "availability" in n]
