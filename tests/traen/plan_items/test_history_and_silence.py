"""History and silence: what the formats take for the import (package 4, C; E-S106).

A fact's ``said_on`` and a resolved episode's ``closed_on`` may say "not stated": kept as such,
printed "date not stated", sorted last, counted, never a substituted day, and dated later only as a
new fact (``SEALED``). ``after_the_fact`` is also accepted on the create of a decided gate or
hypothesis, a goal over and dated before today, and a review dated before today: such an item never
gets a stamp and never reopens, and a live item cannot take the flag. Invented text only.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.item_writes import CLOCK, TODAY, create, item_row, new, put, refused, revisions
from tests.traen.plan_items.seed import seed_item
from traen.analytics import plan_measures as pm
from traen.coach.block import brief_block
from traen.coach.dose import brief_dose
from traen.coach.items.brief import build_brief
from traen.coach.items.undo import revert_item, undo_item_write
from traen.coach.items.write import PlanItemsRefused
from traen.db.session import session_scope
from traen.schemas.plan_items import NOT_STATED, parse_item

MEASURES = [{"measure": "w_per_kg", "anchor": "ftp"}]


def _brief(engine) -> str:
    with time_machine.travel(CLOCK, tick=False), session_scope(engine) as s:
        return build_brief(s, today=TODAY, measure_reader=pm.print_measure, dose_reader=brief_dose,
                           block_reader=brief_block).text


def _revert(engine, item_id: str, revision: int):
    with time_machine.travel(CLOCK, tick=False):
        return revert_item(engine, item_id, revision, author="mcp", reason="back", stamp_measures=pm.stamp)


def _undo(engine, write_id: str):
    with time_machine.travel(CLOCK, tick=False):
        return undo_item_write(engine, write_id, author="mcp", reason="undo", stamp_measures=pm.stamp)


def _history(engine, kind: str) -> dict:
    """One historical item of ``kind``, each with a measure where its format takes one."""
    if kind == "gate":
        goal = create(engine, {**MINIMAL["goal"], "title": "The gate's goal"})[0]
        return {**MINIMAL["gate"], "about": goal, "status": "passed", "evidence": NOT_STATED, "measures": MEASURES}
    if kind == "hypothesis":
        return {**MINIMAL["hypothesis"], "status": "refuted", "outcome": NOT_STATED, "measures": MEASURES}
    if kind == "goal":
        return {**MINIMAL["goal"], "status": "done", "on": "2026-05-03", "measures": MEASURES}
    return {**MINIMAL["review"], "about": "2026-W40", "on": "2026-10-05"}


# ── undated statements ───────────────────────────────────────────────────────


def test_said_on_and_closed_on_take_not_stated_and_nothing_else_that_is_no_day():
    assert parse_item({**MINIMAL["fact"], "said_on": NOT_STATED}).said_on == NOT_STATED
    closed = {**MINIMAL["episode"], "status": "resolved", "closed_on": NOT_STATED}
    assert parse_item(closed).closed_on == NOT_STATED
    for bad in ("unknown", "2026", "2026-05", "Not stated"):
        with pytest.raises(ValueError):
            parse_item({**MINIMAL["fact"], "said_on": bad})
        with pytest.raises(ValueError):
            parse_item({**closed, "closed_on": bad})


def test_an_undated_fact_round_trips_and_prints_and_is_never_given_a_day(engine):
    content = {**MINIMAL["fact"], "said_on": NOT_STATED,
               "window": {"starts_on": "2026-11-24", "sports_closed": ["run"]}}
    fact, token = create(engine, content)
    assert item_row(engine, fact).content["said_on"] == NOT_STATED
    assert put(engine, ({**content, "id": fact}, token)).items[0].status == "unchanged"
    line = next(line for line in _brief(engine).split("\n") if f"{fact} fact" in line)
    said = line.split(f"{fact} fact, ", 1)[1]
    assert said.startswith("athlete, date not stated: ")
    assert "2026-11-25" not in said and "2026-11-24" not in said  # neither the write day nor the window's start


def test_an_undated_fact_sorts_after_the_dated_ones(engine):
    window = {"starts_on": "2026-11-24", "sports_closed": ["run"]}
    with session_scope(engine) as s:
        seed_item(s, "i_aaaaaaaaaaaa", {**MINIMAL["fact"], "said_on": NOT_STATED, "window": window})
        seed_item(s, "i_zzzzzzzzzzzz", {**MINIMAL["fact"], "quote": "dated words", "window": window})
    text = _brief(engine)
    assert text.index("i_zzzzzzzzzzzz fact") < text.index("i_aaaaaaaaaaaa fact")


def test_an_undated_fact_outside_a_window_is_neither_recent_nor_lapsed(engine):
    fact, _ = create(engine, {**MINIMAL["fact"], "said_on": NOT_STATED})
    lines = [line for line in _brief(engine).split("\n") if line.startswith(f"{fact} fact")]
    assert lines == [f"{fact} fact standing · made-up words"]  # the index's line, like any standing fact's


def test_an_undated_closing_round_trips_prints_and_is_no_drift(engine):
    fact = create(engine, MINIMAL["fact"])[0]
    content = {**MINIMAL["episode"], "rests_on": fact, "status": "resolved", "closed_on": NOT_STATED,
               "next_check_on": "2026-11-20"}
    episode, token = create(engine, content)
    assert item_row(engine, episode).content["closed_on"] == NOT_STATED and item_row(engine, episode).due_on is None
    assert put(engine, ({**content, "id": episode}, token)).items[0].status == "unchanged"
    assert "closed_on" not in _brief(engine).split("== drift ==")[1]  # sealed: no write dates it


@pytest.mark.parametrize("status", ["active", "monitoring"])
def test_an_open_episode_takes_no_undated_closing(engine, status):
    content = {**MINIMAL["episode"], "status": status, "closed_on": NOT_STATED}
    with pytest.raises(ValueError, match="resolved or withdrawn"):
        parse_item(content)
    fact = create(engine, MINIMAL["fact"])[0]
    refused(engine, new({**content, "rests_on": fact}), code="FORMAT")


def test_an_active_episode_resolves_with_a_day(engine):
    fact = create(engine, MINIMAL["fact"])[0]
    content = {**MINIMAL["episode"], "rests_on": fact}
    episode, token = create(engine, content)
    closing = {**content, "id": episode, "status": "resolved", "closed_on": "2026-11-24"}
    assert put(engine, (closing, token)).items[0].status == "updated"


def test_a_stated_closing_day_is_never_replaced_by_not_stated(engine):
    fact = create(engine, MINIMAL["fact"])[0]
    content = {**MINIMAL["episode"], "rests_on": fact, "status": "resolved", "closed_on": "2026-11-20"}
    episode, token = create(engine, content)
    message = refused(engine, ({**content, "id": episode, "closed_on": NOT_STATED}, token), code="FORMAT")
    assert "never replaces" in message
    assert item_row(engine, episode).content["closed_on"] == "2026-11-20"


def test_an_undated_closing_may_be_withdrawn(engine):
    content = {**MINIMAL["episode"], "status": "withdrawn", "closed_on": NOT_STATED}
    assert parse_item(content).closed_on == NOT_STATED


def test_a_lifted_rules_closed_note_gives_no_drift_line(engine):
    rule = create(engine, {**MINIMAL["rule"], "status": "lifted", "review_on": NOT_STATED})[0]
    note = create(engine, {**MINIMAL["note"], "status": "closed", "about": rule})[0]
    assert f"{note} note links" not in _brief(engine)


def test_a_rule_reviewed_on_an_event_round_trips_with_the_event_in_its_reason(engine):
    content = {**MINIMAL["rule"], "review_on": NOT_STATED, "reason": "made up. Review when: the pool opens",
               "lifts_when": "the athlete says so"}
    rule, token = create(engine, content)
    stored = item_row(engine, rule).content
    assert (stored["reason"], stored["review_on"], stored["lifts_when"]) == (
        content["reason"], NOT_STATED, content["lifts_when"])
    assert put(engine, ({**content, "id": rule}, token)).items[0].status == "unchanged"
    in_full = _brief(engine).split("== rules in force and open episodes ==")[1].split("\n\n")[0]
    assert f"why: {content['reason']}" in in_full


def test_an_undated_fact_is_no_drift_since_no_write_can_date_it(engine):
    create(engine, {**MINIMAL["fact"], "said_on": NOT_STATED})
    assert "said_on" not in _brief(engine).split("== drift ==")[1]


def test_dating_either_later_is_sealed(engine):
    fact, token = create(engine, {**MINIMAL["fact"], "said_on": NOT_STATED})
    assert "new fact" in refused(engine, ({**MINIMAL["fact"], "id": fact}, token), code="SEALED")
    content = {**MINIMAL["episode"], "rests_on": fact, "status": "resolved", "closed_on": NOT_STATED}
    episode, token = create(engine, content)
    message = refused(engine, ({**content, "id": episode, "closed_on": "2026-11-20"}, token), code="SEALED")
    assert "new fact" in message
    # Nor in two steps: taking "not stated" out is the first half of dating it.
    open_again = {**MINIMAL["episode"], "id": episode, "rests_on": fact}
    refused(engine, (open_again, token), code="SEALED")


def test_dating_an_undated_closing_by_a_revert_is_sealed(engine):
    fact = create(engine, MINIMAL["fact"])[0]
    episode, token = create(engine, {**MINIMAL["episode"], "rests_on": fact})
    closing = {**MINIMAL["episode"], "id": episode, "rests_on": fact, "status": "resolved", "closed_on": NOT_STATED}
    put(engine, (closing, token))
    with pytest.raises(PlanItemsRefused) as caught:
        _revert(engine, episode, 1)
    assert caught.value.code == "SEALED"


def test_the_undo_of_the_write_that_closed_undated_puts_it_back(engine):
    fact = create(engine, MINIMAL["fact"])[0]
    episode, token = create(engine, {**MINIMAL["episode"], "rests_on": fact})
    closing = {**MINIMAL["episode"], "id": episode, "rests_on": fact, "status": "resolved", "closed_on": NOT_STATED}
    closed = put(engine, (closing, token))
    assert _undo(engine, closed.write_id).items[0].status == "restored"
    assert item_row(engine, episode).content["closed_on"] is None


# ── history goes in closed and unstamped ─────────────────────────────────────


@pytest.mark.parametrize("kind", ["gate", "hypothesis", "goal", "review"])
def test_a_historical_item_is_created_without_a_stamp(engine, kind):
    result = put(engine, new({**_history(engine, kind), "after_the_fact": True}))
    assert result.items[0].status == "created" and result.items[0].measures is None
    (revision,) = revisions(engine, result.items[0].id)
    assert revision.measures is None and revision.content["after_the_fact"] is True


@pytest.mark.parametrize("kind, fields", [
    ("gate", {"status": "not_assessable", "evidence": NOT_STATED}),
    ("gate", {"status": "waived", "evidence": NOT_STATED}),
    ("gate", {"status": "failed", "evidence": NOT_STATED}),
    ("hypothesis", {"status": "supported", "outcome": NOT_STATED}),
    ("hypothesis", {"status": "inconclusive", "outcome": NOT_STATED}),
    ("goal", {"status": "did_not_finish", "on": "2026-11-24"}),
    ("goal", {"status": "did_not_start", "on": "2026-11-24"}),
])
def test_every_decided_status_takes_the_flag(engine, kind, fields):
    content = _history(engine, kind)
    content = {**content, **fields, "after_the_fact": True}
    assert put(engine, new(content)).items[0].status == "created"


@pytest.mark.parametrize("kind, fields", [
    ("gate", {"status": "open", "evidence": None}),
    ("gate", {"status": "withdrawn"}),
    ("hypothesis", {"status": "open"}),
    ("hypothesis", {"status": "withdrawn"}),
    ("goal", {"status": "planned", "on": "2026-05-03"}),
    ("goal", {"status": "dropped"}),
    ("goal", {"status": "done", "on": "2026-11-25"}),  # today is not before today
    ("review", {"on": "2026-11-25"}),
])
def test_a_live_item_cannot_take_the_flag(engine, kind, fields):
    content = {**_history(engine, kind), **fields, "after_the_fact": True}
    content = {name: value for name, value in content.items() if value is not None}
    assert "leave the flag out" in refused(engine, new(content), code="FORMAT")


def test_an_open_item_cannot_take_the_flag_when_it_closes(engine):
    hypothesis, token = create(engine, MINIMAL["hypothesis"])
    closing = {**MINIMAL["hypothesis"], "id": hypothesis, "status": "refuted", "outcome": NOT_STATED,
               "after_the_fact": True}
    assert "never changes" in refused(engine, (closing, token), code="FORMAT")


@pytest.mark.parametrize("kind, fields, code", [
    ("gate", {"status": "open", "evidence": None}, "VERDICT_REWRITTEN"),
    ("hypothesis", {"status": "open"}, "VERDICT_REWRITTEN"),
    ("goal", {"status": "planned"}, "FROZEN_PAST"),
    ("goal", {"on": (TODAY + dt.timedelta(days=30)).isoformat()}, "FROZEN_PAST"),
])
def test_a_historical_item_never_reopens(engine, kind, fields, code):
    content = {**_history(engine, kind), "after_the_fact": True}
    item, token = create(engine, content)
    changed = {name: value for name, value in {**content, **fields, "id": item}.items() if value is not None}
    refused(engine, (changed, token), code=code)


def test_a_withdrawn_historical_goal_does_not_come_back_open(engine):
    content = {**_history(engine, "goal"), "after_the_fact": True}
    goal, token = create(engine, content)
    token = put(engine, ({**content, "id": goal, "status": "withdrawn"}, token)).items[0].base_revision
    refused(engine, ({**content, "id": goal, "status": "planned"}, token), code="FROZEN_PAST")


def test_the_undo_of_a_historical_batch_withdraws_it(engine):
    batch = put(engine, new({**_history(engine, "goal"), "after_the_fact": True}),
                 new({**_history(engine, "review"), "after_the_fact": True}))
    assert {item.status for item in _undo(engine, batch.write_id).items} == {"withdrawn"}
