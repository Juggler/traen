"""What the athlete says of themselves in the brief (``brief.their_limits``, ``brief.their_preferences_and_equipment``):
how each entry reads and where, the day it carries, what a silence reads as, and what is counted. And a rule of theirs
from before it had a kind, in the drift list. The size on the fullest day is ``test_brief``'s. Invented content only."""

from __future__ import annotations

import datetime as dt

import time_machine
from sqlalchemy import select

from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.seed import seed_item
from traen.analytics import plan_measures as pm
from traen.coach.items.brief import (
    OWN_PROFILE_CHARS,
    OWN_PROFILE_HEADING,
    OWN_WEEK_HEADING,
    STANDING_HEADING,
    build_brief,
)
from traen.db.coach_models import new_write_id
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import session_scope

TODAY = dt.date(2026, 11, 25)
#: When the first entry is stored, in UTC; each next one a day later.
START = dt.datetime(2026, 11, 2, 9, 0, tzinfo=dt.UTC)
NO_DUSK = {**MINIMAL["profile"], "title": "No open water after dusk"}


def _said(profile_type: str, title: str, note: str | None = None, **more) -> dict:
    return {"kind": "profile", "status": "standing", "profile_type": profile_type, "title": title, "note": note, **more}


def _sections(engine, *entries: dict) -> dict[str, list[str]]:
    """The brief's sections as lines, by heading, with ``entries`` stored a day apart, the first ``i_entry0000001``."""
    for n, entry in enumerate(entries):
        with time_machine.travel(START + dt.timedelta(days=n), tick=False), session_scope(engine) as s:
            seed_item(s, f"i_entry{n + 1:07d}", entry)
    with session_scope(engine) as s:
        text = build_brief(s, today=TODAY, measure_reader=pm.print_measure, dose_reader=lambda *_, **__: [],
                           block_reader=lambda *_, **__: [], key_reader=lambda *_, **__: []).text
    heads = [part.split(" ==\n", 1) for part in text.split("\n\n== ")[1:]]
    return {head: body.splitlines() for head, body in heads}


def test_a_limit_stands_by_the_week_before_the_rules_and_the_rest_after_them(engine):
    """What bounds the plan is read before how it is carried out, and with what."""
    sections = _sections(
        engine,
        _said("equipment", "Rowing machine", "At the club,\nnot at home."),
        _said("preference", "Long runs on trails"),
        _said("limit", "No open water alone", "Until I have done the course."),
        _said("equipment", "No power meter"),
        _said("limit", "Overhead press at most 30 kg"),
        _said("preference", "Ended long ago", status="ended"),
    )
    assert sections[OWN_WEEK_HEADING] == [
        "each day: not stated",
        "i_entry0000003 limit, written 2026-11-04: No open water alone · Until I have done the course.",
        "i_entry0000005 limit, written 2026-11-06: Overhead press at most 30 kg",
    ]
    assert sections[OWN_PROFILE_HEADING] == [
        "i_entry0000002 preference, written 2026-11-03: Long runs on trails",
        "i_entry0000001 equipment, written 2026-11-02: Rowing machine · At the club, not at home.",
        "i_entry0000004 equipment, written 2026-11-05: No power meter",
    ]
    order = list(sections)
    assert order.index(OWN_WEEK_HEADING) < order.index(STANDING_HEADING) < order.index(OWN_PROFILE_HEADING)
    assert not any("i_entry" in line for line in sections["index"])


def test_what_they_have_said_nothing_of_is_said_to_be_so(engine):
    """A silence is not "no limit" and no lack of equipment: what is not listed is unknown (E-S346)."""
    sections = _sections(engine)
    assert sections[OWN_WEEK_HEADING] == ["each day: not stated", "not stated: limits"]
    assert sections[OWN_PROFILE_HEADING] == ["not stated: preferences, equipment"]


def test_the_day_is_when_it_first_said_what_it_says_never_its_last_write(engine):
    """A limit confirmed, or taken out and brought back, this week is as old as the athlete's words are (E-S127)."""
    with time_machine.travel(START, tick=False), session_scope(engine) as s:
        seed_item(s, "i_entry0000001", NO_DUSK)
    for revision, status in ((2, "ended"), (3, "standing")):
        ts = START + dt.timedelta(days=20 + revision)
        with session_scope(engine) as s:
            row = s.scalars(select(PlanItem).filter_by(id="i_entry0000001")).one()
            first = s.scalars(select(PlanItemRevision).filter_by(item_id=row.id, revision=1)).one()
            row.revision, row.updated_at = revision, ts
            s.add(PlanItemRevision(item_id=row.id, revision=revision, content={**first.content, "status": status},
                                   author="dashboard", reason="seed", write_id=new_write_id(), ts=ts))
    assert _sections(engine)[OWN_WEEK_HEADING][1] == (
        "i_entry0000001 limit, written 2026-11-02: No open water after dusk")


def test_every_limit_prints_and_the_rest_end_at_their_mark_with_the_others_counted(engine):
    """An entry left out is counted with where to read it, so it never reads as not listed."""
    note = "made-up words " * 20
    limits = [_said("limit", f"Limit {n}", note) for n in range(8)]
    sections = _sections(engine, *limits, *(_said("equipment", f"Thing {n}", note) for n in range(8)))
    assert len([line for line in sections[OWN_WEEK_HEADING] if " limit, written " in line]) == 8
    *shown, more, silent = sections[OWN_PROFILE_HEADING]
    assert OWN_PROFILE_CHARS - 400 < sum(len(line) + 1 for line in shown) <= OWN_PROFILE_CHARS
    assert more == f"{8 - len(shown)} more: plan_items, kind profile" and silent == "not stated: preferences"
    assert [line.split(" · ")[-1] for line in sections["index"]] == [f"Thing {n}" for n in range(len(shown), 8)]


def _loose_ends(engine, *entries: dict) -> list[str]:
    return [line for line in _sections(engine, *entries).get("drift", []) if line.startswith("loose end: ")]


def test_a_rule_the_athlete_set_for_themselves_is_a_loose_end_and_one_nobody_is_known_to_have_set_is_not(engine):
    own = {**MINIMAL["rule"], "set_by": "athlete"}
    assert _loose_ends(
        engine, {**own, "title": "No treadmill"}, {**own, "title": "Unknown", "set_by": "not stated"},
        {**own, "title": "Theirs", "set_by": "clinician"}, {**own, "title": "Lifted", "status": "lifted"},
        MINIMAL["fact"], {**MINIMAL["episode"], "rests_on": "i_entry0000005", "next_check_on": "2026-12-20"},
        {**own, "title": "The injury's", "episode": "i_entry0000006"},
    ) == ["loose end: i_entry0000001 rule: set by the athlete, no episode"]


def test_a_superseded_fact_is_loose_only_where_what_replaced_it_was_withdrawn(engine):
    """Words moved to an entry of the athlete's own, which they have ended since, went as things go."""
    moved = {**MINIMAL["fact"], "status": "superseded"}
    assert _loose_ends(
        engine,
        {**moved, "quote": "one", "superseded_by": "i_entry0000004"},
        {**moved, "quote": "two", "superseded_by": "i_entry0000005"},
        {**moved, "quote": "three", "superseded_by": "i_entry0000006"},
        {**NO_DUSK, "status": "ended"},
        {**NO_DUSK, "status": "withdrawn"},
        {**moved, "quote": "four", "superseded_by": "i_entry0000004"},
    ) == ["loose end: i_entry0000002 fact links i_entry0000005 profile, which is withdrawn"]
