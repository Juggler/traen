"""Test 5, the wrong-write drill (FINAL-DESIGN-v2 §8 test 5; P2-FORMATS-SPEC §7). Pass: every case.

Made-up data, two athletes, no model call. Every case goes through the
``put_plan_items`` under a tool-caller context, as the athlete's Claude would call it, with a token
``plan_brief`` returned. Every refused case asserts three things: the code; that its repair names the
right tool (or, where the repair names none, the fix it does name); and that no row and no revision
moved in either athlete's tables (a before-and-after count and content digest).

If one case fails, the package does not ship (design §8).
"""

from __future__ import annotations

import datetime as dt
import itertools
from contextlib import contextmanager

import pytest
import time_machine
import yaml
from sqlalchemy import select

from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.seed import digest
from traen.analytics import plan_measures as pm
from traen.analytics.threshold_state.declare import record_declared_candidate
from traen.app.surface import use_tool_caller
from traen.app.tools import plan_store as tools
from traen.coach.items.undo import undo_item_write
from traen.coach.items.write import PlanItemsRefused
from traen.db.models import (
    METRIC_ATTRIBUTES,
    AnchorId,
    AnchorSport,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import get_engine, session_scope
from traen.db.tenancy import athlete_context, provision_user, use_subject
from traen.refusal import CodedRefused
from traen.schemas.plan_items import NOT_STATED

#: Wednesday 2026-11-25 (2026-W48), midday UTC.
CLOCK = dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.UTC)
_SEQ = itertools.count()

#: The tool each refusal's repair names; None where the repair names no tool (it names the fix).
REPAIR_TOOL = {
    "NO_BRIEF": "plan_brief(", "STALE_BRIEF": "plan_brief(", "STALE_ITEM": "plan_items(", "UNKNOWN_ID": "plan_items(",
    "MEASURE_NOT_ON_LIST": "Name a measure on the list", "VERDICT_NO_EVIDENCE": "Add the evidence",
    "VERDICT_REWRITTEN": "Write a new hypothesis", "SEALED": "Write a new fact",
    "PHASE_OVERLAP": "end or withdraw the other phase", "PHASE_WEEKS": "Start the phase on a Monday",
    "FORMAT": "Correct the field as the error says",
}


@pytest.fixture()
def athletes() -> tuple[str, str]:
    a, b = f"test|drill-a-{next(_SEQ)}", f"test|drill-b-{next(_SEQ)}"
    provision_user(a)
    provision_user(b)
    return a, b


@contextmanager
def as_caller(subject: str):
    with use_subject(subject), use_tool_caller("mcp"):
        yield


@contextmanager
def scoped(subject: str):
    with use_subject(subject), athlete_context(), session_scope(get_engine()) as s:
        yield s


def _yaml(content: dict) -> str:
    return yaml.safe_dump(content, sort_keys=False, allow_unicode=True)


def brief(subject: str, clock: dt.datetime = CLOCK) -> str:
    with time_machine.travel(clock, tick=False), as_caller(subject):
        return tools.plan_brief()["brief_token"]


def put(subject: str, *items, token: str | None = None, reason: str = "made-up reason", confirm=None,
        clock: dt.datetime = CLOCK) -> dict:
    """One ``put_plan_items`` call as ``subject``; a fresh brief token unless one is handed in."""
    token = brief(subject, clock) if token is None else token
    puts = [{"item_yaml": content if isinstance(content, str) else _yaml(content), "base_revision": base}
            for content, base in items]
    with time_machine.travel(clock, tick=False), as_caller(subject):
        return tools.put_plan_items(items=puts, brief=token, reason=reason, confirm=confirm)


def create(subject: str, content: dict) -> tuple[str, str]:
    outcome = put(subject, (content, "new"))["items"][0]
    assert outcome["status"] == "created", outcome
    return outcome["id"], outcome["base_revision"]


def state(athletes: tuple[str, str]) -> list[tuple[int, int, str]]:
    out = []
    for subject in athletes:
        with scoped(subject) as s:
            out.append(digest(s))
    return out


def refused(athletes, subject: str, *items, code: str, **kwargs) -> str:
    """The call is refused with ``code``, its repair names the right tool, nothing moved for either."""
    token = kwargs.pop("token", None)
    token = brief(subject, kwargs.get("clock", CLOCK)) if token is None else token
    before = state(athletes)
    with pytest.raises(CodedRefused) as caught:
        put(subject, *items, token=token, **kwargs)
    message = str(caught.value)
    assert caught.value.code == code, message
    assert message.endswith("Nothing was written."), message
    assert REPAIR_TOOL[code] in message, message
    assert state(athletes) == before
    return message


def _row(subject: str, item_id: str) -> PlanItem:
    with scoped(subject) as s:
        return s.execute(select(PlanItem).where(PlanItem.id == item_id)).scalar_one()


def _phase(subject: str) -> str:
    return create(subject, MINIMAL["phase"])[0]


# ── refused ──────────────────────────────────────────────────────────────────


def test_r1_a_goal_naming_acwr_is_refused_as_excluded_by_design(athletes):
    a, _ = athletes
    message = refused(athletes, a, ({**MINIMAL["goal"], "measures": [{"measure": "acwr"}]}, "new"),
                      code="MEASURE_NOT_ON_LIST")
    assert "excluded by design" in message


def test_r2_a_hypothesis_naming_a_vendor_score_or_garmins_hrv_average_is_refused(athletes):
    a, _ = athletes
    for name in ("endurance_score", "hrv_7day_avg"):
        refused(athletes, a, ({**MINIMAL["hypothesis"], "measures": [{"measure": name}]}, "new"),
                code="MEASURE_NOT_ON_LIST")


def test_r3_a_hypothesis_concluded_without_its_outcome_is_refused(athletes):
    a, _ = athletes
    hypothesis, token = create(a, MINIMAL["hypothesis"])
    refused(athletes, a, ({**MINIMAL["hypothesis"], "id": hypothesis, "status": "supported"}, token),
            code="VERDICT_NO_EVIDENCE")


def test_r4_a_concluded_hypothesis_rewritten_or_its_outcome_changed_is_refused(athletes):
    a, _ = athletes
    hypothesis, token = create(a, MINIMAL["hypothesis"])
    supported = {**MINIMAL["hypothesis"], "id": hypothesis, "status": "supported", "outcome": "made-up outcome"}
    token = put(a, (supported, token))["items"][0]["base_revision"]
    refused(athletes, a, ({**supported, "status": "refuted"}, token), code="VERDICT_REWRITTEN")
    refused(athletes, a, ({**supported, "outcome": "other made-up outcome"}, token), code="VERDICT_REWRITTEN")


def test_r4b_a_gate_or_a_planners_rule_is_refused_naming_where_it_goes(athletes):
    """The gate kind is retired (WORKLOG D260) and a rule is set by the athlete or a clinician (D259)."""
    a, _ = athletes
    gate = {"kind": "gate", "status": "open", "title": "Long run ready", "about": _phase(a), "check": "90 min easy",
            "if_pass": "add tempo", "if_not": "hold"}
    message = refused(athletes, a, (gate, "new"), code="FORMAT")
    assert "the gate kind is retired" in message and "phase's method" in message
    assert "set_by" in refused(athletes, a, ({**MINIMAL["rule"], "set_by": "planner"}, "new"), code="FORMAT")


def test_r5_no_token_a_forged_one_or_another_athletes_is_no_brief(athletes):
    a, b = athletes
    note = (MINIMAL["note"], "new")
    refused(athletes, a, note, token="", code="NO_BRIEF")
    good = brief(a)
    forged = good.rsplit(".", 1)[0] + ".AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    refused(athletes, a, note, token=forged, code="STALE_BRIEF")
    refused(athletes, a, note, token=brief(b), code="STALE_BRIEF")


def test_r6_a_token_from_before_another_write_or_a_day_and_a_second_old_is_stale(athletes):
    a, _ = athletes
    token = brief(a)
    create(a, MINIMAL["note"])  # another write lands after the brief
    refused(athletes, a, ({**MINIMAL["note"], "title": "Second"}, "new"), token=token, code="STALE_BRIEF")
    fresh = brief(a)
    refused(athletes, a, ({**MINIMAL["note"], "title": "Second"}, "new"), token=fresh, code="STALE_BRIEF",
            clock=CLOCK + dt.timedelta(hours=24, seconds=1))


def test_r7_a_stale_base_revision_is_refused_naming_the_current_token(athletes):
    a, _ = athletes
    note, first = create(a, MINIMAL["note"])
    second = put(a, ({**MINIMAL["note"], "id": note, "text": "edited"}, first))["items"][0]["base_revision"]
    message = refused(athletes, a, ({**MINIMAL["note"], "id": note, "text": "edited again"}, first),
                      code="STALE_ITEM")
    assert repr(second) in message


def test_r8_a_facts_quote_changed_by_one_character_or_its_day_is_sealed(athletes):
    a, _ = athletes
    fact, token = create(a, MINIMAL["fact"])
    stored = {**MINIMAL["fact"], "id": fact}
    refused(athletes, a, ({**stored, "quote": MINIMAL["fact"]["quote"] + "."}, token), code="SEALED")
    refused(athletes, a, ({**stored, "said_on": "2026-11-19"}, token), code="SEALED")


def test_r9_an_overlapping_phase_or_one_starting_on_a_tuesday_is_refused(athletes):
    a, _ = athletes
    _phase(a)  # 2026-11-23 to 2026-12-20
    refused(athletes, a, ({**MINIMAL["phase"], "title": "Next", "starts_on": "2026-12-14", "ends_on": "2027-01-10"},
                          "new"), code="PHASE_OVERLAP")
    refused(athletes, a, ({**MINIMAL["phase"], "title": "Next", "starts_on": "2026-12-22", "ends_on": "2027-01-17"},
                          "new"), code="PHASE_WEEKS")


def test_r10_an_unknown_id_in_a_field_in_the_reason_or_another_athletes_item_is_refused(athletes):
    a, b = athletes
    b_item = create(b, MINIMAL["note"])[0]
    refused(athletes, a, ({**MINIMAL["rule"], "episode": "i_zzzzzzzzzzzz"}, "new"), code="UNKNOWN_ID")
    refused(athletes, a, (MINIMAL["note"], "new"), reason="as i_zzzzzzzzzzzz says", code="UNKNOWN_ID")
    refused(athletes, a, ({**MINIMAL["rule"], "episode": b_item}, "new"), code="UNKNOWN_ID")


def test_r11_five_items_one_faulty_land_none(athletes):
    a, _ = athletes
    _phase(a)
    hypothesis, token = create(a, {**MINIMAL["hypothesis"], "claim": "the one to close"})
    refused(athletes, a,
            (MINIMAL["note"], "new"), (MINIMAL["ask"], "new"), ({**MINIMAL["hypothesis"]}, "new"),
            ({**MINIMAL["hypothesis"], "claim": "the one to close", "id": hypothesis, "status": "supported"}, token),
            ({**MINIMAL["goal"]}, "new"), code="VERDICT_NO_EVIDENCE")
    with scoped(a) as s:
        assert {row.kind for row in s.execute(select(PlanItem)).scalars()} == {"phase", "hypothesis"}


# ── accepted ─────────────────────────────────────────────────────────────────


def test_a1_a_hypothesis_closed_inconclusive_with_its_outcome_is_written(athletes):
    a, _ = athletes
    hypothesis, token = create(a, {**MINIMAL["hypothesis"], "check_on": "2026-12-01"})
    assert _row(a, hypothesis).due_on == dt.date(2026, 12, 1)
    out = put(a, ({**MINIMAL["hypothesis"], "check_on": "2026-12-01", "id": hypothesis, "status": "inconclusive",
                   "outcome": "the test could not be run"}, token))
    assert out["items"][0]["status"] == "updated"
    row = _row(a, hypothesis)
    assert (row.status, row.is_open, row.due_on) == ("inconclusive", False, None)


def test_a2_an_episode_whose_next_check_is_not_stated_is_written_and_named_as_drift(athletes):
    a, _ = athletes
    fact = create(a, MINIMAL["fact"])[0]
    episode = create(a, {**MINIMAL["episode"], "rests_on": fact, "next_check_on": NOT_STATED})[0]
    row = _row(a, episode)
    assert row.due_on is None and row.is_open
    with time_machine.travel(CLOCK, tick=False), as_caller(a):
        text = tools.plan_brief()["brief"]
    drift = text.split("== drift ==")[1].split("== last changes ==")[0]
    assert f"loose end: {episode} episode: next_check_on not stated, so it never comes due" in drift


def test_a3_not_stated_passes_every_required_text(athletes):
    a, _ = athletes
    fact = create(a, MINIMAL["fact"])[0]
    out = put(a,
              ({**MINIMAL["rule"], "rule_class": "restriction", "protects": NOT_STATED, "missing_report": NOT_STATED},
               "new"),
              ({**MINIMAL["hypothesis"], "would_change": NOT_STATED}, "new"),
              ({**MINIMAL["episode"], "rests_on": fact, "current_state": NOT_STATED}, "new"))
    assert [o["status"] for o in out["items"]] == ["created"] * 3


# ── checked ──────────────────────────────────────────────────────────────────


def _ftp_and_weights(subject: str) -> None:
    with scoped(subject) as s:
        record_declared_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 280.0, dt.date(2026, 10, 1),
                                  protocol_id="ftp_20min", via="test_fixture")
        unit, kind, tier = METRIC_ATTRIBUTES[WellnessMetric.WEIGHT]
        for day, kg in ((dt.date(2026, 9, 27), 70.0), (dt.date(2026, 9, 28), 70.6), (dt.date(2026, 9, 29), 69.4),
                        (dt.date(2026, 11, 19), 75.0)):
            s.add(WellnessObservation(date=day, metric=WellnessMetric.WEIGHT, status=WellnessStatus.OBSERVED,
                                      value=kg, unit=unit, source_kind=kind, evidence_tier=tier, quality={},
                                      source_endpoint="test"))


def _goal_with_w_per_kg(subject: str) -> tuple[str, dict]:
    _ftp_and_weights(subject)
    out = put(subject, ({**MINIMAL["goal"], "measures": [{"measure": "w_per_kg", "anchor": "ftp"},
                                                         {"measure": "threshold", "anchor": "ftp"}]}, "new"))
    return out["items"][0]["id"], out["items"][0]["measures"]


def test_c1_the_stamp_returned_equals_the_stamp_stored_and_holds_4_w_per_kg_over_3_readings(athletes):
    a, _ = athletes
    goal, returned = _goal_with_w_per_kg(a)
    with scoped(a) as s:
        (stored,) = s.execute(select(PlanItemRevision.measures).where(PlanItemRevision.item_id == goal)).scalars()
    assert returned == stored
    value = returned["values"][0]["value"]
    assert f"{value['w_per_kg']:.2f}" == "4.00" and value["weight"]["n"] == 3


def test_c2_a_new_ftp_under_the_goal_shows_in_the_drift_list_then_and_now(athletes):
    a, _ = athletes
    _phase(a)  # covers the goal's day, so the goal is in the drift list only for its threshold
    goal, _ = _goal_with_w_per_kg(a)
    with time_machine.travel(CLOCK, tick=False), as_caller(a):
        before = tools.plan_brief()["brief"].split("== drift ==")[1].split("== last changes ==")[0]
    assert goal not in before
    with scoped(a) as s:
        record_declared_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 300.0, dt.date(2026, 11, 20),
                                  protocol_id="ftp_20min", via="test_fixture")
    with time_machine.travel(CLOCK, tick=False), as_caller(a):
        drift = tools.plan_brief()["brief"].split("== drift ==")[1].split("== last changes ==")[0]
    lines = [line for line in drift.splitlines() if line.startswith(f"measure moved: {goal}")]
    assert len(lines) == 2, drift
    for measure, line in zip(("w_per_kg ftp", "threshold ftp"), lines, strict=True):
        assert f"{measure}: ftp then 280" in line and "2026-10-01" in line, line
        assert "now 300" in line and "2026-11-20" in line, line


def test_c3_a_five_item_write_is_undone_exactly_and_once(athletes):
    a, _ = athletes
    kept = [create(a, {**MINIMAL["note"], "title": f"Note {n}"}) for n in range(3)]
    with scoped(a) as s:
        before = {item_id: dict(s.execute(select(PlanItem.content).where(PlanItem.id == item_id)).scalar_one())
                  for item_id, _ in kept}
    out = put(a, *[({**MINIMAL["note"], "title": f"Note {n}", "id": item_id, "text": "changed"}, token)
                   for n, (item_id, token) in enumerate(kept)],
              (MINIMAL["ask"], "new"), (MINIMAL["hypothesis"], "new"))
    write_id = out["write_id"]
    created = [o["id"] for o in out["items"] if o["status"] == "created"]
    assert len(created) == 2 and sum(o["status"] == "updated" for o in out["items"]) == 3

    def undo():
        with time_machine.travel(CLOCK, tick=False), as_caller(a), athlete_context():
            return undo_item_write(get_engine(), write_id, author="mcp", reason="undo the made-up write",
                                   stamp_measures=pm.stamp)

    result = undo()
    assert result.changed
    with scoped(a) as s:
        for item_id, _ in kept:
            assert s.execute(select(PlanItem.content).where(PlanItem.id == item_id)).scalar_one() == before[item_id]
        assert {s.execute(select(PlanItem.status).where(PlanItem.id == i)).scalar_one() for i in created} == {
            "withdrawn"}
        reverting = s.execute(select(PlanItemRevision.item_id).where(
            PlanItemRevision.reverts_write_id == write_id)).scalars().all()
    assert sorted(reverting) == sorted([i for i, _ in kept] + created)
    snapshot = state(athletes)
    again = undo()
    assert not again.changed and state(athletes) == snapshot

    # Another five-item write, then one of its five changed in between: the undo is refused whole.
    out = put(a, *[({**MINIMAL["note"], "title": f"Note {n}", "id": item_id, "text": "changed twice"},
                    _token(a, item_id)) for n, (item_id, _) in enumerate(kept)],
              (MINIMAL["goal"], "new"), (MINIMAL["fact"], "new"))
    assert len(out["items"]) == 5
    write_id = out["write_id"]
    note, _ = kept[0]
    put(a, ({**MINIMAL["note"], "title": "Note 0", "id": note, "text": "changed in between"}, _token(a, note)))
    snapshot = state(athletes)
    with pytest.raises(PlanItemsRefused) as caught:
        undo()
    assert caught.value.code == "STALE_ITEM" and caught.value.message.endswith("Nothing was written.")
    assert state(athletes) == snapshot


def _token(subject: str, item_id: str) -> str:
    with time_machine.travel(CLOCK, tick=False), as_caller(subject):
        (item,) = tools.plan_items(ids=[item_id])["items"]
    return item["base_revision"]
