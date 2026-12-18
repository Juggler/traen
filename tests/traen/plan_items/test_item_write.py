"""The item write (package 2, PR 5): every refusal by its code, every accepted case, the warnings, the lock.

``put_items`` checks a whole call before anything lands and refuses it whole on the first fault, with
a stable code, a message that names the item and the repair and ends "Nothing was written." Each
refused case here asserts the code, the repair's tool, and that neither table moved (a digest of
every row of both). The day is the athlete's, read by the write itself: the clock is moved, never
handed in. The measures stamp and the threshold read are the real ones, injected as the adapter will.
Made-up content only.
"""

from __future__ import annotations

import datetime as dt
import inspect
import json
import threading

import pytest
import time_machine
import yaml
from pydantic import ValidationError
from sqlalchemy import func, select, text, update

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_items.examples import MINIMAL, STORED_GATE
from tests.traen.plan_items.item_writes import (
    CLOCK,
    TODAY,
    create,
    item_row,
    new,
    put,
    refused,
    revisions,
    state,
    yaml_text,
)
from tests.traen.plan_items.measure_rows import seed_activity
from tests.traen.plan_items.seed import seed_gate, seed_item
from tests.traen.plan_seed import seed_week
from traen.analytics import execution
from traen.analytics import plan_measures as pm
from traen.analytics.threshold_state.declare import record_declared_candidate
from traen.coach.items import write as item_write
from traen.coach.items.write import PlanItemsRefused, put_items
from traen.db.coach_models import PlanSession
from traen.db.context import use_athlete
from traen.db.models import (
    METRIC_ATTRIBUTES,
    AnchorId,
    AnchorSport,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.plan_item_models import PlanItem
from traen.db.session import session_scope
from traen.db.tenancy import provision_user
from traen.memo import analytics_memo, bounded_reads
from traen.plan.items_read import item_token_for, revision_count
from traen.plan.revision import stale_reason
from traen.schemas.plan_items import (
    CONFIRM_MAX,
    ITEM_YAML_MAX_CHARS,
    ITEMS_MAX,
    NOT_STATED,
    REASON_MAX_CHARS,
    ItemPut,
)

OTHER = "github|plan-items-other"


def _fact(engine) -> str:
    return create(engine, MINIMAL["fact"])[0]


def _phase(engine, starts_on="2026-11-23", ends_on="2026-12-20") -> tuple[str, str]:
    return create(engine, {**MINIMAL["phase"], "starts_on": starts_on, "ends_on": ends_on})


# ── the write's shape ────────────────────────────────────────────────────────


def test_no_entry_point_takes_a_day_or_an_override():
    from traen.coach.items.undo import revert_item, undo_item_write

    for function in (put_items, undo_item_write, revert_item):
        names = set(inspect.signature(function).parameters)
        assert not names & {"today", "on", "as_of", "now", "allow_past_or_done", "allow", "force", "override"}, (
            function.__name__, names)


def test_a_create_lands_one_row_and_one_revision_with_its_envelope_author_reason_and_token(engine):
    result = put(engine, new(MINIMAL["goal"]), reason="first race of the season")
    (outcome,) = result.items
    assert outcome.status == "created" and outcome.kind == "goal"
    assert outcome.base_revision == f"i:{outcome.id}@1"
    row = item_row(engine, outcome.id)
    assert (row.kind, row.status, row.is_open, row.due_on, row.week_key, row.revision) == (
        "goal", "planned", True, dt.date(2026, 12, 6), None, 1)
    assert "id" not in row.content and row.content["title"] == "Autumn 10k"
    (rev,) = revisions(engine, outcome.id)
    assert (rev.author, rev.reason, rev.write_id, rev.content) == ("mcp", "first race of the season",
                                                                   result.write_id, row.content)
    assert rev.measures is None and outcome.measures is None  # names no measure
    assert result.stamp == 1
    with session_scope(engine) as s:
        assert item_token_for(s, outcome.id) == outcome.base_revision


def test_an_update_cuts_one_revision_and_an_equal_update_cuts_none(engine):
    goal_id, token = create(engine, MINIMAL["goal"])
    changed = {**MINIMAL["goal"], "id": goal_id, "target": "under 39 min"}
    result = put(engine, (changed, token))
    assert result.items[0].status == "updated" and result.items[0].base_revision == f"i:{goal_id}@2"
    again = put(engine, (changed, result.items[0].base_revision))
    assert again.items[0].status == "unchanged" and again.write_id is None
    assert len(revisions(engine, goal_id)) == 2


def test_the_item_token_kind_reads_as_a_token_this_store_issued():
    assert stale_reason("i:i_aaaaaaaaaaa1@2", "i:i_aaaaaaaaaaa1@2", what="x", reread="y") is None
    moved = stale_reason("i:i_aaaaaaaaaaa1@1", "i:i_aaaaaaaaaaa1@2", what="x", reread="y")
    assert "another writer changed it" in moved
    assert "different object" in stale_reason("s:s_aaaaaaaaaa@1", "i:i_aaaaaaaaaaa1@2", what="x", reread="y")


# ── refused: each code ───────────────────────────────────────────────────────


def test_format_refuses_a_value_outside_the_format_an_unreal_week_and_unreadable_yaml(engine):
    assert "status" in refused(engine, new({**MINIMAL["goal"], "status": "maybe"}), code="FORMAT")
    assert "2027-W53" in refused(engine, new({**MINIMAL["week"], "week": "2027-W53"}), code="FORMAT")
    refused(engine, ("kind: goal\n  status: [", "new"), code="FORMAT")
    refused(engine, ("- a list\n", "new"), code="FORMAT")
    assert "measures" in refused(engine, (yaml_text(MINIMAL["goal"]) + "measures: []\nmeasures: []\n", "new"),
                                  code="FORMAT")  # a repeated key


def test_format_refuses_a_create_with_a_token_and_a_kind_change(engine):
    goal_id, token = create(engine, MINIMAL["goal"])
    refused(engine, (MINIMAL["note"], token), code="FORMAT")
    refused(engine, ({**MINIMAL["note"], "id": goal_id}, token), code="FORMAT")


def test_stale_brief_when_the_items_moved_since_the_brief(engine):
    with session_scope(engine) as s:
        stamp = revision_count(s)
    create(engine, MINIMAL["note"])
    message = refused(engine, new(MINIMAL["ask"]), code="STALE_BRIEF", tool="plan_brief", expected_stamp=stamp)
    assert "0 item revisions then, 1 now" in message
    assert put(engine, new(MINIMAL["ask"]), expected_stamp=stamp + 1).items[0].status == "created"


def test_stale_item_names_the_current_token_and_the_reread(engine):
    goal_id, token = create(engine, MINIMAL["goal"])
    moved = put(engine, ({**MINIMAL["goal"], "id": goal_id, "target": "under 39 min"}, token))
    message = refused(engine, ({**MINIMAL["goal"], "id": goal_id, "target": "under 38 min"}, token),
                       code="STALE_ITEM", tool="plan_items")
    assert moved.items[0].base_revision in message


def test_stale_item_for_a_new_week_whose_week_another_item_holds(engine):
    week_id, _ = create(engine, MINIMAL["week"])
    message = refused(engine, new({**MINIMAL["week"], "intent": "another intent"}), code="STALE_ITEM",
                       tool="plan_items")
    assert week_id in message


def test_two_new_weeks_of_one_iso_week_in_one_call_are_a_format_fault(engine):
    message = refused(engine, new({**MINIMAL["week"], "week": "2026-W49"}),
                       new({**MINIMAL["week"], "week": "2026-W49", "intent": "other"}), code="FORMAT")
    assert "two week items for 2026-W49 in one call" in message and "i_" not in message


def test_a_week_moved_onto_another_week_of_the_same_call_is_a_format_fault(engine):
    """Every week item of the call counts, moved as well as new: two of one ISO week are a FORMAT fault, never a
    STALE_ITEM naming an id this call would only have minted, or a week as held that nothing stores."""
    held_id, held_token = create(engine, {**MINIMAL["week"], "week": "2026-W50"})
    other_id, other_token = create(engine, {**MINIMAL["week"], "week": "2026-W51", "intent": "other"})
    moved = ({**MINIMAL["week"], "id": held_id, "week": "2026-W49"}, held_token)
    for items in (
        (new({**MINIMAL["week"], "week": "2026-W49", "intent": "new"}), moved),
        (moved, new({**MINIMAL["week"], "week": "2026-W49", "intent": "new"})),
        (moved, ({**MINIMAL["week"], "id": other_id, "week": "2026-W49", "intent": "other"}, other_token)),
    ):
        message = refused(engine, *items, code="FORMAT")
        assert "two week items for 2026-W49 in one call" in message, message


def test_unknown_id_in_a_ref_the_reason_confirm_or_the_item_itself(engine):
    rule = {**MINIMAL["rule"], "episode": "i_zzzzzzzzzzzz"}
    refused(engine, new(rule), code="UNKNOWN_ID", tool="plan_items")
    refused(engine, new(MINIMAL["note"]), code="UNKNOWN_ID", reason="see i_zzzzzzzzzzzz")
    refused(engine, new(MINIMAL["note"]), code="UNKNOWN_ID", reason="moved s_zzzzzzzzzz")
    refused(engine, new(MINIMAL["note"]), code="UNKNOWN_ID", confirm=["i_zzzzzzzzzzzz"])
    refused(engine, ({**MINIMAL["note"], "id": "i_zzzzzzzzzzzz"}, "i:i_zzzzzzzzzzzz@1"), code="UNKNOWN_ID")
    refused(engine, new({**MINIMAL["review"], "deviations": [
        {"session": "s_zzzzzzzzzz", "cause": "fatigue", "note": "made-up"}]}), code="UNKNOWN_ID")


def test_another_athletes_real_item_is_unknown(engine):
    with use_athlete(provision_user(OTHER)):
        their_fact = _fact(engine)
    refused(engine, new({**MINIMAL["episode"], "rests_on": their_fact}), code="UNKNOWN_ID")
    refused(engine, ({**MINIMAL["fact"], "id": their_fact, "context": "x"}, f"i:{their_fact}@1"),
             code="UNKNOWN_ID")
    refused(engine, new(MINIMAL["note"]), code="UNKNOWN_ID", reason=f"after {their_fact}")


@pytest.mark.parametrize("measure, said", [
    ("acwr", "excluded by design"), ("endurance_score", "excluded by design"),
    ("hrv_7day_avg", "excluded by design"), ("overnight_hrv", "name hrv_7d"), ("watts_per_beat", "not on the list"),
])
def test_measure_not_on_the_list_is_named_before_the_format_reads_it(engine, measure, said):
    message = refused(engine, new({**MINIMAL["goal"], "measures": [{"measure": measure}]}),
                       code="MEASURE_NOT_ON_LIST")
    assert said in message and "load_model" in message  # the list is named


def test_a_test_result_with_no_review_rule_names_the_threshold(engine):
    for protocol in ("ftp_ramp", "lt1_power_talk"):
        ref = {"measure": "test_result", "protocol": protocol, "activity_key": "123"}
        message = refused(engine, new({**MINIMAL["goal"], "measures": [ref]}),
                           code="MEASURE_NOT_ON_LIST")
        assert "no review rule; name the anchor under threshold" in message


def test_phase_weeks_names_the_nearest_monday_and_sunday(engine):
    message = refused(engine, new({**MINIMAL["phase"], "starts_on": "2026-11-24"}), code="PHASE_WEEKS")
    assert "2026-11-23" in message and "2026-11-30" in message
    refused(engine, new({**MINIMAL["phase"], "ends_on": "2026-12-19"}), code="PHASE_WEEKS")
    refused(engine, new({**MINIMAL["phase"], "starts_on": "2026-12-21", "ends_on": "2026-12-20"}),
             code="PHASE_WEEKS")


def test_phase_overlap_by_one_week_names_the_other_phase(engine):
    phase_id, _ = _phase(engine)
    message = refused(engine, new({**MINIMAL["phase"], "starts_on": "2026-12-14", "ends_on": "2027-01-10"}),
                       code="PHASE_OVERLAP")
    assert phase_id in message and "2026-11-23 to 2026-12-20" in message
    # Two new phases sharing a week in one call.
    refused(engine, new({**MINIMAL["phase"], "starts_on": "2027-01-04", "ends_on": "2027-01-17"}),
             new({**MINIMAL["phase"], "starts_on": "2027-01-11", "ends_on": "2027-01-24"}), code="PHASE_OVERLAP")
    # Back to back, and over a withdrawn phase, is no overlap.
    assert put(engine, new({**MINIMAL["phase"], "starts_on": "2026-12-21", "ends_on": "2027-01-03"})).write_id


def test_sealed_refuses_a_facts_words_and_a_hypothesis_claim(engine):
    fact_id, token = create(engine, MINIMAL["fact"])
    refused(engine, ({**MINIMAL["fact"], "id": fact_id, "quote": "made-up wordS"}, token), code="SEALED")
    refused(engine, ({**MINIMAL["fact"], "id": fact_id, "said_on": "2026-11-21"}, token), code="SEALED")
    refused(engine, ({**MINIMAL["fact"], "id": fact_id, "relayed": True}, token), code="SEALED")
    hypothesis_id, token = create(engine, MINIMAL["hypothesis"])
    refused(engine, ({**MINIMAL["hypothesis"], "id": hypothesis_id, "claim": "another claim"}, token),
             code="SEALED")


def test_verdict_no_evidence(engine):
    hypothesis_id, token = create(engine, MINIMAL["hypothesis"])
    refused(engine, ({**MINIMAL["hypothesis"], "id": hypothesis_id, "status": "supported"}, token),
             code="VERDICT_NO_EVIDENCE")
    refused(engine, ({**MINIMAL["hypothesis"], "id": hypothesis_id, "status": "supported", "outcome": " "}, token),
             code="VERDICT_NO_EVIDENCE")


def test_verdict_rewritten(engine):
    hypothesis_id, _ = create(engine, {**MINIMAL["hypothesis"], "status": "supported", "outcome": "made-up"})
    token = f"i:{hypothesis_id}@1"
    base = {**MINIMAL["hypothesis"], "id": hypothesis_id}
    refused(engine, ({**base, "status": "refuted", "outcome": "made-up"}, token), code="VERDICT_REWRITTEN")
    refused(engine, ({**base, "status": "supported", "outcome": "other"}, token), code="VERDICT_REWRITTEN")
    refused(engine, ({**base, "status": "open"}, token), code="VERDICT_REWRITTEN")
    # Anything else of a closed hypothesis is frozen.
    refused(engine, ({**base, "status": "supported", "outcome": "made-up", "evidence": "x"}, token),
             code="FROZEN_PAST")


def test_a_withdrawn_hypothesis_is_no_verdict_so_its_status_is_frozen_not_rewritten(engine):
    hypothesis_id, token = create(engine, MINIMAL["hypothesis"])
    base = {**MINIMAL["hypothesis"], "id": hypothesis_id}
    token = put(engine, ({**base, "status": "withdrawn"}, token)).items[0].base_revision
    refused(engine, ({**base, "status": "open"}, token), code="FROZEN_PAST")
    refused(engine, ({**base, "status": "supported", "outcome": "made-up"}, token), code="FROZEN_PAST")


# ── the retired gate kind (WORKLOG D260) ─────────────────────────────────────


def _stored_gate(engine) -> str:
    with session_scope(engine) as s:
        seed_gate(s, "i_gatestored01", STORED_GATE, due_on=dt.date(2026, 12, 1))
    return "i_gatestored01"


def test_a_gate_is_neither_created_nor_changed_and_the_refusal_says_where_its_step_goes(engine):
    message = refused(engine, new({k: v for k, v in STORED_GATE.items() if k != "after_the_fact"}), code="FORMAT")
    assert "the gate kind is retired" in message and "week's intent" in message and "hypothesis" in message
    gate_id = _stored_gate(engine)
    for status in ("open", "withdrawn"):
        message = refused(engine, ({**STORED_GATE, "id": gate_id, "status": status}, f"i:{gate_id}@1"),
                          code="FORMAT")
        assert "the gate kind is retired" in message
    message = refused(engine, new(MINIMAL["note"]), code="FORMAT", confirm=[gate_id])
    assert "the gate kind is retired" in message and gate_id in message


def test_episode_no_fact(engine):
    episode = {k: v for k, v in MINIMAL["episode"].items() if k != "rests_on"}
    refused(engine, new(episode), code="EPISODE_NO_FACT")
    note_id, _ = create(engine, MINIMAL["note"])
    assert note_id in refused(engine, new({**MINIMAL["episode"], "rests_on": note_id}), code="EPISODE_NO_FACT")


def test_required_text(engine):
    refused(engine, new({**MINIMAL["rule"], "limit": ""}), code="REQUIRED_TEXT")
    restriction = {**MINIMAL["rule"], "rule_class": "restriction", "protects": "the calf"}
    assert "missing_report" in refused(engine, new(restriction), code="REQUIRED_TEXT")
    refused(engine, new(MINIMAL["note"]), code="REQUIRED_TEXT", reason="  ")


def test_text_cap(engine):
    message = refused(engine, new({**MINIMAL["goal"], "title": "x" * 121}), code="TEXT_CAP")
    assert "121 characters, over its cap of 120" in message


# ── refused: the frozen past ─────────────────────────────────────────────────


def test_a_past_week_or_an_ended_phase_is_created_only_after_the_fact(engine):
    past_week = {**MINIMAL["week"], "week": "2026-W46"}
    refused(engine, new(past_week), code="FROZEN_PAST")
    ended = {**MINIMAL["phase"], "starts_on": "2026-10-26", "ends_on": "2026-11-22"}
    refused(engine, new(ended), code="FROZEN_PAST")
    result = put(engine, new({**past_week, "after_the_fact": True}), new({**ended, "after_the_fact": True}))
    assert [o.status for o in result.items] == ["created", "created"]
    # This week, and a phase ending this Sunday, are not past.
    assert put(engine, new(MINIMAL["week"])).write_id


def test_a_past_week_and_an_ended_phase_change_in_nothing(engine):
    with session_scope(engine) as s:
        seed_item(s, "i_pastweek0001", {**MINIMAL["week"], "week": "2026-W46"})
        seed_item(s, "i_pastphase001", {**MINIMAL["phase"], "starts_on": "2026-10-26", "ends_on": "2026-11-22"})
    refused(engine, ({**MINIMAL["week"], "id": "i_pastweek0001", "week": "2026-W46", "intent": "x"},
                      "i:i_pastweek0001@1"), code="FROZEN_PAST")
    refused(engine, ({**MINIMAL["week"], "id": "i_pastweek0001", "week": "2026-W46", "status": "withdrawn"},
                      "i:i_pastweek0001@1"), code="FROZEN_PAST")
    refused(engine, ({**MINIMAL["phase"], "id": "i_pastphase001", "starts_on": "2026-10-26",
                       "ends_on": "2026-11-22", "purpose": "x"}, "i:i_pastphase001@1"), code="FROZEN_PAST")


def test_moving_the_clock_past_a_week_freezes_it(engine):
    week_id, token = create(engine, MINIMAL["week"])
    a_week_later = CLOCK + dt.timedelta(days=7)
    refused(engine, ({**MINIMAL["week"], "id": week_id, "intent": "x"}, token), code="FROZEN_PAST", clock=a_week_later)
    # Moving a current week item into the past is refused too.
    refused(engine, ({**MINIMAL["week"], "id": week_id, "week": "2026-W47"}, token), code="FROZEN_PAST")


def test_a_fact_changes_only_its_status_successor_and_context(engine):
    fact_id, token = create(engine, MINIMAL["fact"])
    window = {"starts_on": "2026-11-20", "sports_closed": ["run"]}
    refused(engine, ({**MINIMAL["fact"], "id": fact_id, "window": window}, token), code="FROZEN_PAST")
    successor, _ = create(engine, {**MINIMAL["fact"], "quote": "the corrected words"})
    result = put(engine, ({**MINIMAL["fact"], "id": fact_id, "status": "superseded", "superseded_by": successor,
                            "context": "corrected"}, token))
    assert result.items[0].status == "updated"
    refused(engine, ({**MINIMAL["fact"], "id": fact_id, "superseded_by": successor, "context": "corrected"},
                      result.items[0].base_revision), code="FROZEN_PAST")  # back to standing


def test_a_closed_hypothesis_and_a_review_change_in_nothing_but_a_review_may_be_withdrawn(engine):
    hypothesis = {**MINIMAL["hypothesis"], "status": "refuted", "outcome": "made-up outcome"}
    hypothesis_id, token = create(engine, hypothesis)
    refused(engine, ({**hypothesis, "id": hypothesis_id, "evidence": "more"}, token), code="FROZEN_PAST")
    review_id, token = create(engine, MINIMAL["review"])
    refused(engine, ({**MINIMAL["review"], "id": review_id, "what_happened": "x"}, token), code="FROZEN_PAST")
    assert put(engine, ({**MINIMAL["review"], "id": review_id, "status": "withdrawn"}, token)).write_id


def test_after_the_fact_is_fixed_at_creation(engine):
    goal_id, token = create(engine, MINIMAL["goal"])
    refused(engine, ({**MINIMAL["goal"], "id": goal_id, "after_the_fact": True}, token), code="FORMAT")


# ── one fault refuses the whole call ─────────────────────────────────────────


def test_five_items_with_one_fault_land_none(engine):
    hypothesis_id, token = create(engine, MINIMAL["hypothesis"])
    refused(engine, new(MINIMAL["note"]), new(MINIMAL["ask"]), new(MINIMAL["week"]),
             ({**MINIMAL["hypothesis"], "id": hypothesis_id, "status": "supported"}, token),
             new(MINIMAL["fact"]), code="VERDICT_NO_EVIDENCE")


# ── accepted ─────────────────────────────────────────────────────────────────


def test_a_hypothesis_closed_inconclusive_with_its_outcome(engine):
    hypothesis_id, token = create(engine, {**MINIMAL["hypothesis"], "check_on": "2026-11-30"})
    assert item_row(engine, hypothesis_id).due_on == dt.date(2026, 11, 30)
    put(engine, ({**MINIMAL["hypothesis"], "id": hypothesis_id, "check_on": "2026-11-30",
                   "status": "inconclusive", "outcome": "no test possible"}, token))
    row = item_row(engine, hypothesis_id)
    assert (row.status, row.is_open, row.due_on) == ("inconclusive", False, None)


def test_an_episode_whose_next_check_is_not_stated_has_no_due_day(engine):
    fact_id = _fact(engine)
    episode_id, _ = create(engine, {**MINIMAL["episode"], "rests_on": fact_id, "next_check_on": NOT_STATED})
    row = item_row(engine, episode_id)
    assert row.due_on is None and row.content["next_check_on"] == NOT_STATED


def test_not_stated_passes_every_required_text(engine):
    fact_id = _fact(engine)
    result = put(
        engine,
        new({**MINIMAL["rule"], "rule_class": "restriction", "protects": NOT_STATED, "missing_report": NOT_STATED}),
        new({**MINIMAL["hypothesis"], "would_change": NOT_STATED}),
        new({**MINIMAL["episode"], "rests_on": fact_id, "current_state": NOT_STATED}),
    )
    assert [o.status for o in result.items] == ["created"] * 3
    assert not [w for w in result.warnings if w.code == "DUPLICATE_TEXT"]


def test_a_repeated_create_answers_the_existing_item_and_writes_nothing(engine):
    goal_id, token = create(engine, MINIMAL["goal"])
    before = state(engine)
    result = put(engine, new(MINIMAL["goal"]))
    assert result.items[0].status == "existing" and result.items[0].id == goal_id
    assert result.items[0].base_revision == token and result.write_id is None
    assert state(engine) == before
    # Two equal creates in one call: one item.
    twice = put(engine, new(MINIMAL["ask"]), new(MINIMAL["ask"]))
    assert [o.status for o in twice.items] == ["created", "existing"] and twice.items[0].id == twice.items[1].id
    # Different content is a new item.
    assert put(engine, new({**MINIMAL["goal"], "target": "under 39 min"})).items[0].id != goal_id


def test_confirm_cuts_a_revision_with_unchanged_content_and_the_reason(engine):
    week_id, _ = create(engine, MINIMAL["week"])
    result = put(engine, new(MINIMAL["note"]), confirm=[week_id], reason="checked after the move")
    assert result.confirmed == [week_id]
    first, second = revisions(engine, week_id)
    assert second.content == first.content and second.reason == "checked after the move"
    assert second.write_id == result.write_id
    assert item_row(engine, week_id).revision == 2


def test_the_reason_links_items_and_sessions_in_order(engine):
    with time_machine.travel(CLOCK, tick=False):
        seed_week(week_yaml("2026-W48", [endurance_session(sport="run", day="thu", minutes=40, workout_type="easy",
                                                           sid="s_itemlink01", title="Easy")]))
    goal_id, _ = create(engine, MINIMAL["goal"])
    result = put(engine, new(MINIMAL["note"]), reason=f"after s_itemlink01 and {goal_id}, again {goal_id}")
    (rev,) = revisions(engine, result.items[0].id)
    assert rev.reason_links == [{"kind": "session", "id": "s_itemlink01"}, {"kind": "item", "id": goal_id}]


def test_the_reason_links_follow_each_ids_own_place_not_a_longer_word_that_holds_it(engine):
    """An id inside a longer word is not that id: the links follow where each id stands as a word."""
    with time_machine.travel(CLOCK, tick=False):
        seed_week(week_yaml("2026-W48", [endurance_session(sport="run", day="thu", minutes=40, workout_type="easy",
                                                           sid="s_itemlink02", title="Easy")]))
    goal_id, _ = create(engine, MINIMAL["goal"])
    result = put(engine, new(MINIMAL["note"]), reason=f"ref_{goal_id}; moved s_itemlink02 for {goal_id}")
    (rev,) = revisions(engine, result.items[0].id)
    assert rev.reason_links == [{"kind": "session", "id": "s_itemlink02"}, {"kind": "item", "id": goal_id}]


def test_a_moved_parent_lists_its_weeks_and_future_sessions(engine):
    with time_machine.travel(CLOCK, tick=False):
        seed_week(week_yaml("2026-W49", [endurance_session(sport="run", day="tue", minutes=40, workout_type="easy",
                                                           sid="s_itemdep001", title="Easy")]))
    week_id, _ = create(engine, {**MINIMAL["week"], "week": "2026-W49"})
    phase_id, token = _phase(engine)
    with session_scope(engine) as s:  # a stored gate about the phase is history: never a dependant
        seed_gate(s, "i_gatestored01", {**STORED_GATE, "about": phase_id})
    moved = put(engine, ({**MINIMAL["phase"], "id": phase_id, "ends_on": "2026-12-27"}, token))
    kinds = {(d.kind, d.id) for d in moved.dependants}
    assert {("week", week_id), ("session", "s_itemdep001")} <= kinds and {d.kind for d in moved.dependants} <= {
        "week", "session"}
    assert all(d.parent == phase_id for d in moved.dependants)
    # A change that moves no date lists none.
    assert put(engine, ({**MINIMAL["phase"], "id": phase_id, "ends_on": "2026-12-27", "purpose": "x"},
                         moved.items[0].base_revision)).dependants == []


def test_a_withdrawn_week_in_a_moved_parents_span_is_no_dependant(engine):
    """A withdrawn week says nothing about its week (it only keeps the key), so it is never one to re-confirm."""
    open_id, _ = create(engine, {**MINIMAL["week"], "week": "2026-W50"})
    withdrawn_id, token = create(engine, {**MINIMAL["week"], "week": "2026-W49"})
    put(engine, ({**MINIMAL["week"], "id": withdrawn_id, "week": "2026-W49", "status": "withdrawn"}, token))
    phase_id, token = _phase(engine)
    moved = put(engine, ({**MINIMAL["phase"], "id": phase_id, "ends_on": "2026-12-27"}, token))
    assert [d.id for d in moved.dependants if d.kind == "week"] == [open_id]


def test_a_stored_session_whose_day_reads_as_no_date_never_breaks_a_phase_edit(engine):
    """``day`` is free text in storage: one row no date can be read from is left out of the
    dependants (with a warning), never a ValueError that refuses the athlete's phase edit."""
    from structlog.testing import capture_logs

    with time_machine.travel(CLOCK, tick=False):
        seed_week(week_yaml("2026-W49", [
            endurance_session(sport="run", day="tue", minutes=40, workout_type="easy", sid="s_itemdep001",
                              title="Easy"),
            endurance_session(sport="run", day="thu", minutes=40, workout_type="easy", sid="s_itemdep002",
                              title="Easy"),
        ]))
    with session_scope(engine) as s:
        s.execute(update(PlanSession).where(PlanSession.id == "s_itemdep002").values(day="2026-13-45"))
    phase_id, token = _phase(engine)
    with capture_logs() as logs:
        moved = put(engine, ({**MINIMAL["phase"], "id": phase_id, "ends_on": "2026-12-27"}, token))
    sessions = {d.id for d in moved.dependants if d.kind == "session"}
    assert sessions == {"s_itemdep001"}
    assert [e["session_id"] for e in logs if e["event"] == "plan_items.session_day_unreadable"] == ["s_itemdep002"]


# ── warnings ─────────────────────────────────────────────────────────────────


def test_the_warnings_restated_threshold_interval_pattern_and_duplicate_text(engine):
    with session_scope(engine) as s:
        record_declared_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 280.0, dt.date(2026, 10, 1),
                                  protocol_id="ftp_20min", via="test_fixture")
    create(engine, {**MINIMAL["note"], "text": "a shared text"})
    result = put(engine, new({**MINIMAL["note"], "title": "Bike", "text": "ride at 282 W, then 6x400 rest 90 s"}),
                  new({**MINIMAL["ask"], "question": "a shared text"}))
    codes = {(w.code, w.index, w.path) for w in result.warnings}
    assert ("RESTATES_THRESHOLD", 0, "text") in codes
    assert ("INTERVAL_PATTERN", 0, "text") in codes
    assert ("DUPLICATE_TEXT", 1, "question") in codes
    assert all(o.status == "created" for o in result.items)  # warned, still written
    quiet = put(engine, new({**MINIMAL["note"], "title": "Bike 2", "text": "ride at 300 W, steady"}))
    assert quiet.warnings == []  # 300 W is not within 1 % of 280 W


def test_a_threshold_in_a_unit_of_its_own_is_restated_only_in_that_unit():
    """A unit with no pattern of its own (D' in m) matches only as a whole word: 180 min and 180 ml are not 180 m."""
    from traen.coach.items.checks import AnchorShown, restates_threshold
    from traen.schemas.plan_items import parse_item

    anchors = [AnchorShown(anchor="d_prime", display_value="180", display_unit="m")]
    for words in ("an easy 180 min run", "drink 180 ml an hour"):
        assert restates_threshold(parse_item({**MINIMAL["note"], "text": words}), anchors) == [], words
    (warning,) = restates_threshold(parse_item({**MINIMAL["note"], "text": "a reserve of 180 m"}), anchors)
    assert warning.code == "RESTATES_THRESHOLD" and warning.path == "text"


# ── the measures stamp (C1) ──────────────────────────────────────────────────


def test_the_stamp_returned_equals_the_stamp_stored(engine):
    with session_scope(engine) as s:
        record_declared_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 280.0, dt.date(2026, 10, 1),
                                  protocol_id="ftp_20min", via="test_fixture")
        unit, kind, tier = METRIC_ATTRIBUTES[WellnessMetric.WEIGHT]
        for day, kg in ((dt.date(2026, 9, 27), 70.0), (dt.date(2026, 9, 28), 70.6), (dt.date(2026, 9, 29), 69.4),
                        (dt.date(2026, 11, 19), 75.0)):
            s.add(WellnessObservation(date=day, metric=WellnessMetric.WEIGHT, status=WellnessStatus.OBSERVED,
                                      value=kg, unit=unit, source_kind=kind, evidence_tier=tier, quality={},
                                      source_endpoint="test"))
    result = put(engine, new({**MINIMAL["goal"], "measures": [{"measure": "w_per_kg", "anchor": "ftp"}]}))
    returned = result.items[0].measures
    (rev,) = revisions(engine, result.items[0].id)
    assert returned == rev.measures
    value = returned["values"][0]["value"]
    assert value["w_per_kg"] == 4.0 and value["weight"]["n"] == 3
    assert returned["athlete_today"] == TODAY.isoformat()


def test_after_the_fact_is_refused_on_an_item_not_past_at_creation(engine):
    """The flag marks a record of history (no stamp); on a live item it would escape its stamp for good."""
    goal = {**MINIMAL["goal"], "title": "Late", "after_the_fact": True,
            "measures": [{"measure": "w_per_kg", "anchor": "ftp"}]}
    assert "leave the flag out" in refused(engine, new(goal), code="FORMAT")
    refused(engine, new({**MINIMAL["week"], "after_the_fact": True}), code="FORMAT")  # this week
    refused(engine, new({**MINIMAL["phase"], "after_the_fact": True}), code="FORMAT")  # ends 12-20
    refused(engine, new({**MINIMAL["note"], "after_the_fact": True}), code="FORMAT")
    past = put(engine, new({**MINIMAL["week"], "week": "2026-W46", "after_the_fact": True}))
    assert past.items[0].status == "created" and past.items[0].measures is None


# ── the lock ─────────────────────────────────────────────────────────────────


def _in_thread(engine, subject: str | None = None) -> tuple[threading.Thread, threading.Event, list]:
    """One note written in its own thread (as ``subject``'s athlete, else the default one)."""
    done, errors = threading.Event(), []
    other = provision_user(subject) if subject else None

    def write():
        try:
            if other is None:
                put(engine, new(MINIMAL["note"]))
            else:
                with use_athlete(other):
                    put(engine, new(MINIMAL["note"]))
        except BaseException as exc:  # noqa: BLE001 - handed to the test thread
            errors.append(exc)
        finally:
            done.set()

    thread = threading.Thread(target=write)
    thread.start()
    return thread, done, errors


def test_a_write_waits_for_the_athletes_item_lock(engine):
    """Holding the athlete's advisory lock in another transaction holds the write until it ends: two
    writes of one athlete never interleave between their checks and their rows. Another athlete's
    write does not wait: the lock is keyed on the athlete."""
    with session_scope(engine) as holder:
        item_write.lock_items(holder)
        theirs, their_done, their_errors = _in_thread(engine, OTHER)
        assert their_done.wait(30) and not their_errors, "another athlete's write waited for this one's lock"
        mine, done, errors = _in_thread(engine)
        assert not done.wait(1.5), "the write did not wait for the lock"
        assert holder.execute(select(func.count()).select_from(PlanItem)).scalar_one() == 0
    assert done.wait(30) and not errors, errors
    mine.join()
    theirs.join()


def _item_lock_free(engine) -> bool:
    """Whether another transaction of the athlete could take the item lock now (it lets it go at once)."""
    key = func.hashtextextended(func.concat("traen.plan_items:", func.current_setting("app.athlete_id")), 0)
    with session_scope(engine) as probe:
        return probe.execute(select(func.pg_try_advisory_xact_lock(key))).scalar_one()


def _run_done(engine, day: dt.date, session_id: str) -> None:
    with session_scope(engine) as s:
        seed_activity(s, day=day, minutes=44, planned_session_id=session_id)


def _reviewed_phase(engine) -> dict:
    """A set phase of three past weeks, two runs planned in it and one done; a review of it, as a call sends it."""
    with session_scope(engine) as s:
        seed_item(s, "i_lockphase001", {"kind": "phase", "status": "set", "title": "Base", "starts_on": "2026-11-02",
                                        "ends_on": "2026-11-22", "purpose": "made-up", "rhythm": "made-up",
                                        "method": {"all": "made-up"}})
    with time_machine.travel(CLOCK, tick=False):
        seed_week(week_yaml("2026-W46", [
            endurance_session(sport="run", day=day, minutes=45, workout_type="easy", sid=sid, title="Easy run")
            for day, sid in (("mon", "s_lockrv0001"), ("wed", "s_lockrv0002"))]))
    _run_done(engine, dt.date(2026, 11, 9), "s_lockrv0001")
    return {"kind": "review", "status": "written", "about": "i_lockphase001", "on": "2026-11-23",
            "what_happened": "made-up"}


def _runs_done(result) -> int:
    return result.items[0].measures["review"]["done_of_planned"]["run"]["completed_sessions"]


def test_a_reviews_numbers_are_read_before_the_item_lock(engine, monkeypatch):
    """A review's numbers, one week report per ISO week of its span, are read before the write takes the
    athlete's item lock when the caller's memo carries them in, as the tool's does (``put_plan_items``): the
    lock holds the checks and the rows. Read under it, 50 reviews of a two-year phase held the lock for minutes,
    and every other write of the athlete stopped waiting at the bound."""
    review = _reviewed_phase(engine)
    lock_free: list[bool] = []
    real = execution.build_week_execution_report

    def probed(*args, **kwargs):
        lock_free.append(_item_lock_free(engine))
        return real(*args, **kwargs)

    monkeypatch.setattr(execution, "build_week_execution_report", probed)
    with analytics_memo(), bounded_reads():
        result = put(engine, new(review))
    assert lock_free and all(lock_free), lock_free
    assert _runs_done(result) == 1


def test_a_run_landing_before_the_item_lock_is_in_the_reviews_numbers(engine, monkeypatch):
    """The near miss: a run lands between the read ahead and the lock. The athlete's data version moved, so the
    numbers read ahead are dropped and read again under the lock, with the run."""
    review = _reviewed_phase(engine)
    real = item_write.lock_items

    def a_run_lands_first(session) -> None:
        _run_done(engine, dt.date(2026, 11, 11), "s_lockrv0002")
        real(session)

    monkeypatch.setattr(item_write, "lock_items", a_run_lands_first)
    with analytics_memo(), bounded_reads():
        result = put(engine, new(review))
    assert _runs_done(result) == 2


# ── fix round 1: matching, the confirm read, caps, echoes ────────────────────


def test_a_create_is_never_matched_to_content_the_call_replaces(engine):
    goal_id, token = create(engine, MINIMAL["goal"])
    result = put(engine, ({**MINIMAL["goal"], "id": goal_id, "target": "under 39 min"}, token),
                  new(MINIMAL["goal"]))
    assert [o.status for o in result.items] == ["updated", "created"]
    assert result.items[1].id != goal_id


def test_a_confirmed_item_that_no_longer_parses_is_format_naming_its_failing_fields_only(engine):
    """The refusal names the fields that fail (here the note's missing ``text``), never the stored text."""
    with session_scope(engine) as s:
        s.execute(text(
            "INSERT INTO plan_items (id, kind, status, is_open, revision, content) "
            "VALUES ('i_brokennote01', 'note', 'open', true, 1, CAST(:c AS jsonb))"),
            {"c": json.dumps({"kind": "note", "status": "open", "title": "made-up secret words"})})
    message = refused(engine, new(MINIMAL["ask"]), code="FORMAT", confirm=["i_brokennote01"])
    assert "no longer reads as its format (fields: text)" in message and "secret" not in message


def test_the_boundary_caps(engine):
    with pytest.raises(ValidationError):
        ItemPut(item_yaml="x" * (ITEM_YAML_MAX_CHARS + 1), base_revision="new")
    big = ItemPut.model_construct(item_yaml=yaml_text(MINIMAL["note"]) + "#" * ITEM_YAML_MAX_CHARS, base_revision="new")
    before = state(engine)
    with pytest.raises(PlanItemsRefused) as caught, time_machine.travel(CLOCK, tick=False):
        put_items(engine, [big], reason="r", author="mcp", stamp_measures=pm.stamp, print_measure=pm.print_measure)
    assert caught.value.code == "FORMAT" and "over the cap of 65536" in caught.value.message
    assert state(engine) == before
    refused(engine, new(MINIMAL["note"]), code="FORMAT", reason="r" * (REASON_MAX_CHARS + 1))
    refused(engine, *[new({**MINIMAL["note"], "title": f"n{i}"}) for i in range(ITEMS_MAX + 1)], code="FORMAT")
    refused(engine, new(MINIMAL["note"]), code="FORMAT", confirm=[f"i_{i:012d}" for i in range(CONFIRM_MAX + 1)])
    # At the caps, a call is not refused for its size.
    assert put(engine, new(MINIMAL["note"]), reason="r" * REASON_MAX_CHARS).write_id


def test_a_refusal_never_echoes_the_callers_text_at_length(engine):
    long = "z" * 200
    for items, kwargs in [
        ((new({**MINIMAL["goal"], "measures": [{"measure": long}]}),), {}),
        ((new({**MINIMAL["goal"],
                "measures": [{"measure": "test_result", "protocol": long, "activity_key": "1"}]}),), {}),
        ((new({**MINIMAL["note"], long: 1}),), {}),
        ((new({**MINIMAL["note"], "kind": long}),), {}),  # the format's own message quotes the tag
        ((new({**MINIMAL["goal"], "measures": [{"measure": "threshold", "anchor": long}]}),), {}),
        (((yaml_text(MINIMAL["note"]) + f"{long}: 1\n{long}: 2\n", "new"),), {}),
        (((yaml_text({**MINIMAL["note"], "id": long}), "new"),), {}),
        ((new(MINIMAL["note"]),), {"confirm": [long]}),
    ]:
        before = state(engine)
        with pytest.raises(PlanItemsRefused) as caught:
            put(engine, *items, **kwargs)
        assert "z" * 41 not in caught.value.message, caught.value.message
        assert state(engine) == before
    goal_id, _ = create(engine, MINIMAL["goal"])
    stale = ItemPut.model_construct(item_yaml=yaml_text({**MINIMAL["goal"], "id": goal_id, "target": "x"}),
                                    base_revision="i:" + long)
    with pytest.raises(PlanItemsRefused) as caught, time_machine.travel(CLOCK, tick=False):
        put_items(engine, [stale], reason="r", author="mcp", stamp_measures=pm.stamp, print_measure=pm.print_measure)
    assert caught.value.code == "STALE_ITEM" and "z" * 41 not in caught.value.message


def test_a_duplicate_key_with_quotes_in_it_is_clipped(engine):
    for key in ("o'" + "z" * 200, "o'" + "z" * 100 + '"' + "z" * 100):
        text = yaml_text(MINIMAL["note"]) + f"{json.dumps(key)}: 1\n{json.dumps(key)}: 2\n"
        message = refused(engine, (text, "new"), code="FORMAT")
        assert "z" * 41 not in message and "duplicate key" in message


def test_off_list_measures_are_named_at_most_five_times_and_the_list_once(engine):
    goal = {**MINIMAL["goal"], "measures": [{"measure": f"made_up_{i}"} for i in range(9)]}
    message = refused(engine, new(goal), code="MEASURE_NOT_ON_LIST")
    assert message.count("made_up_") == 5 and "4 more" in message
    assert message.count("load_model") == 1


def test_deeply_nested_yaml_is_a_format_fault(engine):
    message = refused(engine, ("x: " + "[" * 5000 + "]" * 5000 + "\n", "new"), code="FORMAT")
    assert "nested too deeply" in message


def test_a_double_quoted_run_is_clipped_too():
    clipped = item_write._clip_quoted("found \"" + "z" * 100 + "\" and '" + "y" * 100 + "'")
    assert "z" * 41 not in clipped and "y" * 41 not in clipped


def test_a_long_yaml_problem_is_cut_to_200_with_an_ellipsis():
    problem = item_write._yaml_problem(yaml.MarkedYAMLError(problem="x " * 300))
    assert len(problem) == 200 and problem.endswith("…")
    assert item_write._yaml_problem(yaml.MarkedYAMLError(problem="short")) == "short"
