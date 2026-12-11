"""The Plan screen's page (``/api/plan``, P3-SPEC PR B): every section on invented items, what it
leaves out, and its due and gap rules held equal to the brief's.

Made-up items only. ``TODAY`` is Wednesday 2026-11-25 (2026-W48), inside the current phase "Base 2"
(16 Nov to 20 Dec); "Build 1" starts 28 Dec, so 21 to 27 Dec has no phase.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
from sqlalchemy import select

from tests.traen.plan_items.examples import MINIMAL, STORED_GATE
from tests.traen.plan_items.seed import seed_gate, seed_item
from traen.analytics import plan_measures as pm
from traen.analytics.threshold_state.declare import declare_threshold_value
from traen.coach.items import brief
from traen.coach.items.write import envelope_for
from traen.db.coach_models import new_write_id
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import session_scope
from traen.pages.dashboard import build_today_payload, plan_due
from traen.pages.dashboard.plan_page import CHANGES_CARRIED, build_plan_page
from traen.plan.dates import iso_weeks_between
from traen.plan.items_read import has_plan_items
from traen.schemas.plan_items import canonical, parse_item

TODAY = dt.date(2026, 11, 25)
NOW = dt.datetime(2026, 11, 25, 9, 0, tzinfo=dt.UTC)

P_BASE, P_BUILD, P_OLD = "i_phasebase002", "i_phasebuild01", "i_phaseold0001"
W47, W48, W49, W50X = "i_week47000000", "i_week48000000", "i_week49000000", "i_week50withdr"
G_A, G_B, G_DROP = "i_goalhalf0001", "i_goal10k00001", "i_goaldropped1"
H_EXIT, H_SUPPORTED, GATE = "i_hypbase2ex01", "i_hypsupport01", "i_gatebase2ex1"
R_RESTRICT, R_PLAN, R_SUPER, R_LIFTED = "i_rulerestrict", "i_ruleplan0001", "i_rulesuperse1", "i_rulelifted01"
H_SOON, H_FAR, H_REFUTED = "i_hypsoon00001", "i_hypfar000001", "i_hyprefuted01"
EPISODE, FACT, REVIEW = "i_episode00001", "i_fact00000001", "i_review000001"
NOTE, ASK = "i_note00000001", "i_ask000000001"
BROKEN = "i_brokenrule01"
R_UNSHAPED, H_UNSHAPED = "i_ruleunshape1", "i_hypunshape01"

#: Text planted in the kinds the screen never shows: none of it may reach the page.
SENTINELS = {
    "fact": "SENTINEL fact quote", "fact_context": "SENTINEL fact context", "episode_site": "SENTINEL episode site",
    "episode_state": "SENTINEL episode state", "review": "SENTINEL review text", "note": "SENTINEL note text",
    "note_title": "SENTINEL note title", "ask": "SENTINEL ask question", "superseded": "SENTINEL superseded rule",
    "refuted": "SENTINEL refuted claim", "supported": "SENTINEL supported claim", "dropped": "SENTINEL dropped goal",
    "withdrawn_week": "SENTINEL withdrawn week",
}


def _revision(session, item_id: str, content: dict, *, revision: int, ts: dt.datetime, reason: str,
              author: str = "mcp", measures: dict | None = None) -> None:
    stored = canonical(parse_item({**content, "id": item_id}))
    session.add(PlanItemRevision(item_id=item_id, revision=revision, content=stored, author=author, reason=reason,
                                 write_id=new_write_id(), ts=ts, measures=measures))
    session.flush()


def _stamp(anchor: str, display: str, unit: str, on: str) -> dict:
    return {"stamped_at": f"{on}T08:00:00+00:00", "athlete_today": on, "values": [{
        "ref": {"measure": "threshold", "anchor": anchor},
        "value": {"available": True, "measure": "threshold", "anchor": anchor, "standing": "current",
                  "value": 1.0, "display_value": display, "display_unit": unit, "source_date": on},
    }, {
        "ref": {"measure": "longest_session", "sport": "bike"},
        "value": {"available": True, "measure": "longest_session", "sport": "bike", "starts_on": on, "ends_on": on,
                  "primary": "duration", "by_duration": {"day": on, "minutes": 125}},
    }]}


def seed_plan(session) -> None:
    """Every shown kind, each closed status the screen leaves out, the kinds it never reads, a row
    that no longer parses, and a week whose role changed in a second revision."""
    base = {**MINIMAL["phase"], "title": "Base 2", "starts_on": "2026-11-16", "ends_on": "2026-12-20",
            "purpose": "Raise the aerobic floor on the bike."}
    seed_item(session, P_BASE, base)
    seed_item(session, P_BUILD, {**MINIMAL["phase"], "title": "Build 1", "starts_on": "2026-12-28",
                                 "ends_on": "2027-02-14"})
    seed_item(session, P_OLD, {**MINIMAL["phase"], "status": "withdrawn", "title": "Old base",
                               "starts_on": "2026-10-05", "ends_on": "2026-11-15"})
    seed_item(session, W47, {**MINIMAL["week"], "week": "2026-W47", "role": "step", "intent": "More bike time."})
    seed_item(session, W49, {**MINIMAL["week"], "week": "2026-W49", "role": "step", "intent": "Long ride to 3:30 h.",
                             "hours": {"min": 8, "max": 9.5}})
    seed_item(session, W50X, {**MINIMAL["week"], "status": "withdrawn", "week": "2026-W50", "role": "unload",
                              "intent": SENTINELS["withdrawn_week"]})
    # W48: a step, then a hold, in a second revision with its reason.
    first = {**MINIMAL["week"], "week": "2026-W48", "role": "step", "intent": "Raise the long ride."}
    second = {**MINIMAL["week"], "week": "2026-W48", "role": "hold", "intent": "Travel: the step is held back."}
    seed_item(session, W48, second, revision=2, reason="Travel cuts two sessions.")
    _revision(session, W48, first, revision=1, ts=NOW - dt.timedelta(days=5), reason="New week.")
    seed_item(session, G_A, {**MINIMAL["goal"], "title": "Half-distance triathlon", "on": "2027-06-13",
                             "target": "Bike at 78 to 80 % of FTP.",
                             "measures": [{"measure": "threshold", "anchor": "ftp"}]})
    seed_item(session, G_B, {**MINIMAL["goal"], "title": "10 km road race", "on": "2026-12-06", "priority": "B"})
    seed_item(session, G_DROP, {**MINIMAL["goal"], "status": "dropped", "title": SENTINELS["dropped"]})
    seed_item(session, H_EXIT, {
        **MINIMAL["hypothesis"], "claim": "Base 2 exit", "check_on": "2026-11-20",
        "would_change": "CSS slower than 1:20 /100 m: one more week.",
        "measures": [{"measure": "threshold", "anchor": "css"}, {"measure": "longest_session", "sport": "bike"}]})
    session.execute(PlanItemRevision.__table__.update().where(PlanItemRevision.item_id == H_EXIT)
                    .values(measures=_stamp("css", "1:22", "min/100m", "2026-11-12")))
    # A hypothesis opened, then supported in a second revision with its outcome.
    supported = {**MINIMAL["hypothesis"], "status": "supported", "claim": SENTINELS["supported"], "outcome": "made up"}
    seed_item(session, H_SUPPORTED, supported, revision=2, reason="The test was run.")
    _revision(session, H_SUPPORTED, {**supported, "status": "open", "outcome": None}, revision=1,
              ts=NOW - dt.timedelta(days=9), reason="New hypothesis.")
    # A gate stored before the kind was retired (D260): history the page never reads.
    seed_gate(session, GATE, {**STORED_GATE, "title": "Base 2 gate", "about": P_BASE}, due_on=dt.date(2026, 11, 20))
    # Every field that may say "not stated" does: the notes go in unshaped (package 4).
    seed_item(session, R_UNSHAPED, {**MINIMAL["rule"], "title": "An unshaped rule", "set_by": "not stated",
                                    "sports": "not stated", "review_on": "not stated"})
    seed_item(session, H_UNSHAPED, {**MINIMAL["hypothesis"], "claim": "An unshaped claim.", "check_on": "not stated"})
    seed_item(session, R_RESTRICT, {
        **MINIMAL["rule"], "title": "No downhill run repeats", "rule_class": "restriction", "set_by": "clinician",
        "review_on": "2026-11-25", "lifts_when": "Two weeks of hill runs without pain.", "protects": "made up",
        "missing_report": "made up"})
    seed_item(session, R_PLAN, {**MINIMAL["rule"], "title": "Key sessions never on consecutive days",
                                "sports": "all", "review_on": "standing", "phase": P_BASE})
    seed_item(session, R_SUPER, {**MINIMAL["rule"], "status": "superseded", "title": SENTINELS["superseded"]})
    seed_item(session, R_LIFTED, {**MINIMAL["rule"], "status": "lifted", "title": "Lifted rule"})
    seed_item(session, H_SOON, {**MINIMAL["hypothesis"], "claim": "Two swims a week hold CSS.",
                                "check_on": "2026-12-09", "would_change": "CSS slower than 1:24 on a test."})
    seed_item(session, H_FAR, {**MINIMAL["hypothesis"], "claim": "The lower saddle helps.", "check_on": "2026-12-10"})
    seed_item(session, H_REFUTED, {**MINIMAL["hypothesis"], "status": "refuted", "claim": SENTINELS["refuted"],
                                   "outcome": "made up"})
    seed_item(session, FACT, {**MINIMAL["fact"], "quote": SENTINELS["fact"], "context": SENTINELS["fact_context"]})
    seed_item(session, EPISODE, {**MINIMAL["episode"], "site": SENTINELS["episode_site"], "rests_on": FACT,
                                 "next_check_on": "2026-11-24", "current_state": SENTINELS["episode_state"]})
    seed_item(session, REVIEW, {**MINIMAL["review"], "what_happened": SENTINELS["review"]})
    seed_item(session, NOTE, {**MINIMAL["note"], "title": SENTINELS["note_title"], "text": SENTINELS["note"]})
    seed_item(session, ASK, {**MINIMAL["ask"], "question": SENTINELS["ask"], "due_on": "2026-11-23"})
    # A rule whose stored content no longer parses (a field the format has since dropped).
    session.add(PlanItem(id=BROKEN, kind="rule", status="in_force", is_open=True, due_on=None, week_key=None,
                         revision=1, content={**MINIMAL["rule"], "retired_field": "x"}))
    session.flush()


def _page(engine, today: dt.date = TODAY):
    with session_scope(engine) as s:
        return build_plan_page(s, as_of=today, generated_at=NOW)


def test_every_section_on_invented_items(engine):
    with session_scope(engine) as s:
        seed_plan(s)
    page = _page(engine)
    assert page.has_plan and page.unreadable == 1

    # Due and open: oldest first, then the gaps.
    due = [(d.kind, d.state, d.item_id or d.iso_week or str(d.gap_from), d.days) for d in page.due]
    assert due == [
        ("hypothesis", "overdue", H_EXIT, -5),
        ("episode", "overdue", EPISODE, -1),
        ("rule", "today", R_RESTRICT, 0),
        ("goal", "soon", G_B, 11),
        ("hypothesis", "soon", H_SOON, 14),
        ("week", "gap", "2026-W50", None),
        ("week", "gap", "2026-W51", None),
        ("uncovered", "gap", G_A, None),
        ("phase_gap", "gap", "2026-12-21", None),
    ]
    assert page.due[1].label == "Injury"  # an episode by its type alone
    assert page.due[5].label == "Week 50, 2026"  # a week by its number and year, as in Changes
    assert (page.due[-1].gap_from, page.due[-1].gap_to) == (dt.date(2026, 12, 21), dt.date(2026, 12, 27))

    # Season: the set phases (the withdrawn one left out), the current one with its purpose.
    season = page.season
    assert [(p.title, p.current, p.weeks) for p in season.phases] == [("Base 2", True, 5), ("Build 1", False, 7)]
    assert season.phases[0].purpose == "Raise the aerobic floor on the bike." and season.phases[1].purpose is None
    assert [g.id for g in season.goals] == [G_B, G_A]
    assert (season.starts_on, season.ends_on) == (dt.date(2026, 11, 16), dt.date(2027, 6, 13))
    assert page.current_phase == "Base 2"

    # Weeks of the current phase: W47 to W51, the withdrawn W50 read as no role.
    assert [(w.iso_week, w.number, w.role, w.current) for w in page.weeks] == [
        ("2026-W47", 1, "step", False), ("2026-W48", 2, "hold", True), ("2026-W49", 3, "step", False),
        ("2026-W50", 4, None, False), ("2026-W51", 5, None, False)]
    assert (page.weeks[2].hours_min, page.weeks[2].hours_max) == (8, 9.5)

    # In force: the restriction first; superseded and lifted rules left out; the broken one skipped.
    assert [(r.id, r.rule_class, r.review) for r in page.rules] == [
        (R_RESTRICT, "restriction", "date"), (R_PLAN, "plan", "standing"), (R_UNSHAPED, "plan", "not stated")]
    unshaped = page.rules[2]
    assert (unshaped.set_by, unshaped.sports, unshaped.all_sports, unshaped.review_on) == (
        "not stated", [], False, None)
    assert page.rules[1].all_sports and page.rules[1].phase_title == "Base 2"
    assert page.rules[0].set_by == "clinician" and page.rules[0].lifts_when.startswith("Two weeks")

    # Open hypotheses only; the first with its measures as stamped and (a threshold only) today.
    assert [h.id for h in page.hypotheses] == [H_EXIT, H_SOON, H_FAR, H_UNSHAPED]
    assert page.hypotheses[3].check_on is None
    css, longest = page.hypotheses[0].measures
    assert (css.label, css.then, css.then_on, css.today) == ("CSS", "1:22 /100 m", dt.date(2026, 11, 12), None)
    assert (longest.label, longest.then, longest.today) == ("Longest session, bike", "2:05 h", None)

    # Changes: newest first; W48's second revision names its role and intent before and after.
    assert page.changes_total == len(page.changes)
    w48 = [c for c in page.changes if c.item_id == W48]
    assert [c.created for c in w48] == [False, True]
    assert w48[0].label == "Week 48, 2026" and w48[0].reason == "Travel cuts two sessions."
    # The athlete's Claude (``mcp``) by name; an author the screen cannot name, neutrally.
    assert (w48[1].author, w48[0].author) == ("Your Claude", "Other source")
    assert {(f.field, f.before, f.after) for f in w48[0].fields} == {
        ("Role", "step", "hold"), ("Intent", "Raise the long ride.", "Travel: the step is held back.")}
    assert page.changes[0].on >= page.changes[-1].on
    assert not any(c.kind in ("fact", "episode", "review", "note", "ask") for c in page.changes)
    # A hypothesis closed: its status in words, its outcome added; an item it names by its title, never an id.
    (closed,) = [c for c in page.changes if c.item_id == H_SUPPORTED and not c.created]
    assert {(f.field, f.before, f.after) for f in closed.fields} == {
        ("Status", "open", "supported"), ("Outcome", None, "made up")}
    assert not any(c.item_id == GATE for c in page.changes)
    values = [v for c in page.changes for f in c.fields for v in (f.before, f.after)]
    assert not any(v.startswith("i_") for v in values if v)


def test_no_text_of_a_kind_the_screen_leaves_out_reaches_the_page(engine):
    """Facts, episodes' text, reviews, notes and asks are never read; closed and withdrawn items
    are shown only in Changes, as the athlete's own history (a withdrawn one marked), so their own
    texts are allowed there only."""
    with session_scope(engine) as s:
        seed_plan(s)
    page = _page(engine)
    dumped = page.model_dump(mode="json")
    changes = json.dumps(dumped.pop("changes"))
    rest = json.dumps(dumped)
    for name, text in SENTINELS.items():
        assert text not in rest, name
    for name in ("fact", "fact_context", "episode_site", "episode_state", "review", "note", "note_title", "ask"):
        assert SENTINELS[name] not in changes, name
    withdrawn = [c for c in page.changes if c.item_id in (W50X, P_OLD)]
    assert withdrawn and all(c.withdrawn for c in withdrawn)
    assert not any(c.withdrawn for c in page.changes if c.item_id not in (W50X, P_OLD))


def test_a_changes_reason_names_what_it_cites_in_words(engine):
    """Claude's reason cites the store's ids (49 of production's 50 changes did, 2026-12-03): a bracketed
    citation goes, a shown item reads as its handle, a session as its title, a hidden kind as its kind's
    word alone (its text never read), and a session the plan no longer holds as a removed one."""
    from traen.db.coach_models import PlanSession, PlanWeek
    from traen.pages.dashboard.cited import ID_TOKEN

    with session_scope(engine) as s:
        seed_plan(s)
        s.add(PlanWeek(iso_week="2026-W48", revision=1))
        s.flush()
        s.add(PlanSession(id="s_ride000001", iso_week="2026-W48", ordinal=0, title="Long  ride",
                          prescription={}, revision=1))
        reason = (f"Note {NOTE} gains; {FACT} rested on {H_EXIT} (phase {P_BASE}; s_gone000001). "
                  f"s_ride000001 moves to Thursday; session s_gone000001 is gone; gate {GATE} is history.")
        week = {**MINIMAL["week"], "week": "2026-W47", "role": "hold",
                "intent": f"More bike time (fact {FACT}), after {H_EXIT}."}
        _revision(s, W47, week, revision=2, ts=NOW, reason=reason)
    page = _page(engine)
    change = next(c for c in page.changes if c.item_id == W47 and c.reason.startswith("A note"))
    # A retired gate is named by its title, as it was shown before the kind was retired (D260).
    assert change.reason == ("A note gains; a fact rested on “Base 2 exit”. “Long ride” moves to Thursday; "
                             "a removed session is gone; gate “Base 2 gate” is history.")
    # A field's value cites ids too (11 of production's did): read alike.
    intent = next(f for f in change.fields if f.after and f.after.startswith("More bike time"))
    assert intent.after == "More bike time, after “Base 2 exit”."
    shown = " ".join([change.reason, *(f"{f.before} {f.after}" for f in change.fields)])
    assert not ID_TOKEN.search(shown)
    for name in ("fact", "note", "note_title"):
        assert SENTINELS[name] not in shown


def test_a_planners_rule_in_history_reads_in_words(engine):
    """A rule revision written before WORKLOG D259 says ``set_by: planner``; the migration's revision says not
    stated: the change reads "Your Claude" before and nothing after, never the stored word."""
    with session_scope(engine) as s:
        rule = {**MINIMAL["rule"], "title": "Old rule", "set_by": "not stated"}
        seed_item(s, "i_ruleplanner1", rule, revision=2, reason="Who set it now reads not stated.")
        stored = canonical(parse_item({**rule, "id": "i_ruleplanner1"}))
        s.add(PlanItemRevision(item_id="i_ruleplanner1", revision=1, content={**stored, "set_by": "planner"},
                               author="mcp", reason="New rule.", write_id=new_write_id(),
                               ts=NOW - dt.timedelta(days=2)))
    (change,) = [c for c in _page(engine).changes if c.item_id == "i_ruleplanner1" and not c.created]
    assert [(f.field, f.before, f.after) for f in change.fields] == [("Set by", "Your Claude", None)]


def test_a_threshold_reads_today_through_the_pipeline(engine):
    with session_scope(engine) as s:
        seed_plan(s)
        declare_threshold_value(s, sport="swim", anchor="css", value="1:21/100m", declared_date=TODAY, via="test")
    css = _page(engine).hypotheses[0].measures[0]
    assert (css.then, css.today, css.today_on) == ("1:22 /100 m", "1:21 /100 m", TODAY)


def test_today_and_the_stamp_print_a_stale_threshold_by_one_rule(engine):
    """A threshold whose only test is old (stale): the stamp the write would store
    (``plan_measures.print_threshold``) and the page's today read it the same way on the same day,
    so the two columns agree."""
    from traen.analytics import plan_measures as printers
    from traen.schemas.plan_items import ThresholdMeasure

    old = TODAY - dt.timedelta(days=200)
    with session_scope(engine) as s:
        seed_plan(s)
        declare_threshold_value(s, sport="swim", anchor="css", value="1:30/100m", declared_date=old, via="test")
    with session_scope(engine) as s:
        printed = printers.print_threshold(s, ThresholdMeasure(measure="threshold", anchor="css"), on=TODAY)
        assert printed.standing == "stale" and printed.value is not None
        stamp = {"stamped_at": f"{TODAY}T08:00:00+00:00", "athlete_today": TODAY.isoformat(), "values": [
            {"ref": {"measure": "threshold", "anchor": "css"}, "value": printed.model_dump(mode="json")}]}
        s.execute(PlanItemRevision.__table__.update().where(PlanItemRevision.item_id == H_EXIT)
                  .values(measures=stamp))
    css = _page(engine).hypotheses[0].measures[0]
    assert css.then == css.today == "1:30 /100 m"


def test_a_failed_threshold_read_leaves_today_empty_and_a_database_failure_surfaces(engine, monkeypatch):
    """As the Profile's (m003 ARCH-005): the page still answers, with no value today; a database
    failure is never swallowed."""
    from sqlalchemy.exc import OperationalError

    from traen.analytics.threshold_state import status
    from traen.pages.dashboard._text import THRESHOLDS_UNREADABLE

    with session_scope(engine) as s:
        seed_plan(s)

    def broken(*_, **__):
        raise RuntimeError("made-up pipeline failure")

    monkeypatch.setattr(status, "anchor_statuses", broken)
    page = _page(engine)
    css = page.hypotheses[0].measures[0]
    assert (css.then, css.today) == ("1:22 /100 m", None)
    assert page.thresholds_note == THRESHOLDS_UNREADABLE

    def db_down(*_, **__):
        raise OperationalError("select 1", {}, Exception("made up"))

    monkeypatch.setattr(status, "anchor_statuses", db_down)
    with pytest.raises(OperationalError):
        _page(engine)


def test_a_change_is_compared_as_shown_and_a_broken_predecessor_is_passed_over(engine):
    """A field that reads the same before and after (a "not stated" text now left out) is no change
    on screen; a predecessor whose stored content is no JSON object reads as none, never a 500."""
    with session_scope(engine) as s:
        phase = {**MINIMAL["phase"], "title": "Quiet change"}
        seed_item(s, "i_phasequiet01", phase, revision=2, reason="Rhythm reworded.")
        _revision(s, "i_phasequiet01", {**phase, "rhythm": "4 up, 1 down", "fuelling": "not stated"}, revision=1,
                  ts=NOW - dt.timedelta(days=2), reason="New phase.")
        seed_item(s, "i_rulebroken01", {**MINIMAL["rule"], "title": "Odd history"}, revision=2, reason="Fixed.")
        s.add(PlanItemRevision(item_id="i_rulebroken01", revision=1, content=[1, 2], author="mcp", reason="Old.",
                               write_id=new_write_id(), ts=NOW - dt.timedelta(days=3)))
        s.flush()
    page = _page(engine)
    (quiet,) = [c for c in page.changes if c.item_id == "i_phasequiet01" and not c.created]
    assert [(f.field, f.before, f.after) for f in quiet.fields] == [("Rhythm", "4 up, 1 down", "3 up, 1 down")]
    (odd,) = [c for c in page.changes if c.item_id == "i_rulebroken01" and not c.created]
    assert odd.fields == []


def test_hours_round_a_half_minute_up_as_the_client_does():
    """Python rounds a half to even; the screens' ``Math.round`` rounds it up: the server follows."""
    from traen.pages.dashboard.plan_page import _hours, _hours_range

    assert _hours(2.5) == "0:03 h" and _hours(120) == "2 h" and _hours(125) == "2:05 h"
    assert _hours_range(8, 9.5) == "8–9:30 h" and _hours_range(7.999, 8) == "8 h"


def test_today_skips_an_anchor_with_no_value_to_show(monkeypatch):
    """No today's day without today's value."""
    from types import SimpleNamespace

    from traen.analytics.threshold_state import status
    from traen.pages.dashboard.plan_page import _Thresholds

    def standings(*_, **__):
        def anchor(shown, unit):
            return SimpleNamespace(value=1.0, display_value=shown, display_unit=unit, source_date=TODAY)

        from traen.db.models import AnchorId

        return {AnchorId.CSS: SimpleNamespace(anchor=anchor("", "min/100m")),
                AnchorId.FTP: SimpleNamespace(anchor=anchor("268", "W"))}

    monkeypatch.setattr(status, "anchor_statuses", standings)
    thresholds = _Thresholds(None, TODAY)
    assert thresholds.get("css") == (None, None)
    assert thresholds.get("ftp") == ("268 W", TODAY)


@pytest.mark.parametrize(("value", "shown"), [
    ({"available": True, "measure": "load_model", "day": "2026-11-25", "ctl": 54.2, "atl": 60.4, "tsb": -6.2},
     "fitness 54, fatigue 60, form -6"),
    ({"available": True, "measure": "done_of_planned", "by_sport": {
        "run": {"planned_minutes": 240, "done_minutes": 185}, "bike": {"planned_minutes": 270, "done_minutes": None}}},
     "planned 8:30 h, done 3:05 h"),
    ({"available": True, "measure": "week_volume", "total": {"minutes": 370, "sessions": 6}}, "6:10 h"),
    ({"available": True, "measure": "session_rpe", "entries": [{"day": "2026-11-20", "rpe": 6}]}, "RPE 6"),
    ({"available": True, "measure": "efficiency_factor", "week_ef_median": 1.4234}, "1.42"),
    ({"available": True, "measure": "threshold", "display_value": "4:18", "display_unit": "min/km"}, "4:18 /km"),
    ({"available": True, "measure": "longest_session", "primary": "duration", "by_duration": {"minutes": 120}}, "2 h"),
    ({"available": True, "measure": "checkin_answers", "answers": []}, None),
    # A zero is a value; a model output rounds to "0", never "-0".
    ({"available": True, "measure": "week_volume", "total": {"minutes": 0, "sessions": 0}}, "0 h"),
    ({"available": True, "measure": "done_of_planned", "by_sport": {"run": {"planned_minutes": None,
                                                                            "done_minutes": None}}},
     "planned 0 h, done 0 h"),
    ({"available": True, "measure": "load_model", "day": "2026-11-25", "ctl": 0.4, "atl": 0.5, "tsb": -0.4},
     "fitness 0, fatigue 1, form 0"),
])
def test_a_stamped_value_prints_where_it_is_one_plain_figure(value, shown):
    from traen.pages.dashboard.plan_page import _value_text

    assert _value_text(value) == shown


@pytest.mark.fail_closed  # through the server (tests/traen/conftest.py, runs_fail_closed)
def test_a_failed_plan_build_logs_its_type_alone(engine, monkeypatch):
    """As Today's: the 500 names no exception text, and neither does its log line."""
    import structlog
    from fastapi.testclient import TestClient

    from traen.app.server import build_app
    from traen.db.tenancy import provision_user
    from traen.pages.dashboard import plan_page

    provision_user("plan-fail@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "plan-fail@example.com")

    def fail(*_, **__):
        raise RuntimeError("private plan words")

    monkeypatch.setattr(plan_page, "build_plan_page", fail)
    captured: list[dict] = []

    def processor(_logger, name, event_dict):
        captured.append(dict(event_dict))
        raise structlog.DropEvent

    with TestClient(build_app()) as client:
        structlog.configure(processors=[structlog.contextvars.merge_contextvars, processor])
        try:
            response = client.get("/api/plan")
        finally:
            structlog.reset_defaults()
    assert response.status_code == 500 and "private" not in response.text
    (failed,) = [e for e in captured if e.get("event") == "plan_build_failed"]
    assert failed["error_type"] == "RuntimeError"
    assert "private plan words" not in json.dumps(captured, default=str)


def test_an_athlete_with_no_item_has_no_plan(engine):
    page = _page(engine)
    assert not page.has_plan
    assert (page.due, page.season, page.weeks, page.rules, page.hypotheses, page.changes) == (
        [], None, [], [], [], [])
    assert page.thresholds_note is None
    with session_scope(engine) as s:
        assert not build_today_payload(s, as_of=TODAY, generated_at=NOW).has_plan


@pytest.mark.parametrize("kind", ["fact", "note", "ask", "hypothesis", "review", "gate"])
def test_only_a_goal_phase_week_or_rule_shows_the_tab(engine, kind):
    """A stored gate (a retired kind, D260) is history: alone, it shows no tab."""
    with session_scope(engine) as s:
        if kind == "gate":
            seed_gate(s, "i_onlyone00001", STORED_GATE)
        else:
            seed_item(s, "i_onlyone00001", MINIMAL[kind])
        assert not has_plan_items(s)
        assert not build_today_payload(s, as_of=TODAY, generated_at=NOW).has_plan
    assert not _page(engine).has_plan


@pytest.mark.parametrize("kind", ["goal", "phase", "week", "rule"])
@pytest.mark.parametrize("closed", [False, True])
def test_any_goal_phase_week_or_rule_shows_the_tab_in_any_status(engine, kind, closed):
    content = {**MINIMAL[kind], "status": "withdrawn"} if closed else MINIMAL[kind]
    with session_scope(engine) as s:
        seed_item(s, "i_onlyone00001", content)
        assert build_today_payload(s, as_of=TODAY, generated_at=NOW).has_plan
    assert _page(engine).has_plan


def test_the_changes_carry_fifty_and_count_the_rest(engine):
    with session_scope(engine) as s:
        for n in range(CHANGES_CARRIED + 7):
            seed_item(s, f"i_rule{n:08d}", {**MINIMAL["rule"], "title": f"Rule {n}"})
    page = _page(engine)
    assert len(page.changes) == CHANGES_CARRIED and page.changes_total == CHANGES_CARRIED + 7


@pytest.mark.parametrize(("stored", "label"), [
    ("mcp", "Your Claude"), ("operator", "By hand"), ("chatgpt", "Another assistant"), ("test_seed", "Other source"),
])
def test_each_stored_author_reads_as_a_sessions_changes_name_it(engine, stored, label):
    """F-2: the Plan page names a change's author by the session page's one table. It printed the
    raw value, so the D166 carry-over's items read "Operator" here and "By hand" on a session."""
    with session_scope(engine) as s:
        seed_item(s, "i_ruleauthor01", MINIMAL["rule"])
        s.execute(select(PlanItemRevision)).scalar_one().author = stored
    assert [c.author for c in _page(engine).changes] == [label]


@pytest.mark.fail_closed  # through the server (tests/traen/conftest.py, runs_fail_closed)
def test_the_route_serves_the_athletes_own_page(engine, monkeypatch):
    """``/api/plan`` serves the page through the cache, as the athlete the caller is: Alice's items
    are not Bob's plan, on the Plan page or Today's flag."""
    from fastapi.testclient import TestClient

    from traen.app.server import build_app
    from traen.db.context import use_athlete
    from traen.db.tenancy import provision_user

    alice = provision_user("alice-plan@example.com")
    provision_user("bob-plan@example.com")
    with use_athlete(alice), session_scope(engine) as s:
        seed_plan(s)
    with TestClient(build_app()) as client:
        monkeypatch.setenv("DEV_SUBJECT", "alice-plan@example.com")
        mine = client.get("/api/plan")
        assert mine.status_code == 200 and "plan_build;dur=" in mine.headers["server-timing"]
        assert mine.json()["has_plan"] is True and mine.json()["hypotheses"][0]["id"] == H_EXIT
        assert client.get("/api/today").json()["has_plan"] is True
        monkeypatch.setenv("DEV_SUBJECT", "bob-plan@example.com")
        theirs = client.get("/api/plan").json()
        assert theirs["has_plan"] is False and theirs["hypotheses"] == [] and theirs["changes"] == []
        assert client.get("/api/today").json()["has_plan"] is False


# ── parity with the brief ────────────────────────────────────────────────────


def _brief_context(session, today: dt.date):
    return brief._Context(session, today, measure_reader=pm.print_measure)


@pytest.mark.parametrize("today", [
    TODAY,                       # the fixture's day
    dt.date(2026, 11, 20),       # the exit hypothesis due today
    dt.date(2026, 11, 22),       # the hypothesis 17 days off: neither due nor coming
    dt.date(2026, 11, 26),       # the hypothesis 13 days off; the restriction overdue by one
    dt.date(2026, 12, 20),       # the last day of the phase: the gap after it starts tomorrow
    dt.date(2026, 12, 21),       # the first day of the gap
    dt.date(2026, 12, 27),       # its last day: still listed
    dt.date(2026, 12, 28),       # the next phase's first day: gone
])
def test_the_due_and_gap_rules_equal_the_briefs(engine, today):
    """What the brief prints as due on or before today (part 2) and as coming due within 14 days
    (part 7) is what the page marks overdue or due today, and soon; the goals no phase covers and
    the gaps between phases are the same. By design the page lists no ask and no check-in, and its
    week gaps are the current phase's coming weeks, not the brief's four weeks ahead."""
    with session_scope(engine) as s:
        seed_plan(s)
        seed_item(s, "i_phaseend0001", {**MINIMAL["phase"], "title": "One-day gap", "starts_on": "2027-02-16",
                                        "ends_on": "2027-02-28"})  # a gap of one day after Build 1 (15 Feb)
        seed_item(s, "i_goalphase001", {**MINIMAL["goal"], "title": "On a phase's last day", "on": "2026-12-20"})
    page = _page(engine, today)
    with session_scope(engine) as s:
        ctx = _brief_context(s, today)
        brief_due = [line.split()[1] for line in brief.due_lines(ctx) if line.split()[1].startswith("i_")]
        asks = {e.id for e in ctx.of_kind("ask", open_only=True)}
        brief_coming = [e.id for e in brief._coming_due(ctx)]
        gaps = brief.drift_gaps(ctx)
    page_due = [d.item_id for d in page.due if d.state in ("overdue", "today")]
    page_soon = [d.item_id for d in page.due if d.state == "soon"]
    assert page_due == [i for i in brief_due if i not in asks]
    assert page_soon == brief_coming
    assert plan_due.COMING_DAYS == brief.COMING_DAYS
    uncovered = sorted(line.split()[0] for line in gaps if "lies in no phase" in line)
    assert sorted(d.item_id for d in page.due if d.kind == "uncovered") == uncovered
    brief_gaps = [line for line in gaps if line.startswith("no phase from ")]
    assert [(str(d.gap_from), str(d.gap_to)) for d in page.due if d.kind == "phase_gap"] == [
        tuple(line.removeprefix("no phase from ").split(",")[0].split(" to ")) for line in brief_gaps]
    # A gap stays listed until its last day has passed: on its first day too, never vacuously.
    shown = [(d.gap_from, d.gap_to) for d in page.due if d.kind == "phase_gap"]
    if today <= dt.date(2026, 12, 27):
        assert (dt.date(2026, 12, 21), dt.date(2026, 12, 27)) in shown
    else:
        assert (dt.date(2026, 12, 21), dt.date(2026, 12, 27)) not in shown
    assert (dt.date(2027, 2, 15), dt.date(2027, 2, 15)) in shown
    # The page's week gaps: the current phase's coming weeks without a set week item, never the
    # brief's four weeks ahead when no phase holds today.
    weeks = [d.iso_week for d in page.due if d.kind == "week"]
    if page.current_phase is None:
        assert weeks == []
    else:
        phase = next(p for p in page.season.phases if p.current)
        with session_scope(engine) as s:
            seeded = {row.week_key for row in s.execute(select(PlanItem).where(
                PlanItem.kind == "week", PlanItem.status == "set")).scalars()}
        assert weeks == [w for w in iso_weeks_between(max(today, phase.starts_on), phase.ends_on)
                         if w not in seeded]
        # Where both look, they agree: a week the brief names as without a week item, among the
        # phase's coming weeks, is one the page names.
        brief_weeks = {line.split(":")[0] for line in gaps if line.endswith(": no week item")}
        assert brief_weeks & set(iso_weeks_between(today, phase.ends_on)) <= set(weeks)


@pytest.mark.parametrize(("today", "listed"), [
    (dt.date(2026, 12, 20), True), (dt.date(2026, 12, 21), True), (dt.date(2026, 12, 27), True),
    (dt.date(2026, 12, 28), False),
])
def test_the_brief_lists_a_gap_between_phases_until_its_last_day_has_passed(engine, today, listed):
    """The brief alone (``drift_gaps``): a gap stays listed on its own days, not only before them."""
    with session_scope(engine) as s:
        seed_plan(s)
    with session_scope(engine) as s:
        gaps = brief.drift_gaps(_brief_context(s, today))
    assert any("no phase from 2026-12-21 to 2026-12-27" in line for line in gaps) is listed


def test_a_w_per_kg_reads_as_the_profile_prints_it():
    """F-11: one wording for a W/kg, two decimals, on the Plan page and the Profile
    (``test_profile.py::test_the_ftp_ratio_is_over_the_measured_week_to_the_test_when_there_is_one``)."""
    from traen.pages.dashboard.plan_page import _value_text

    assert _value_text({"available": True, "measure": "w_per_kg", "w_per_kg": 4.07}) == "4.07 W/kg"
    assert _value_text({"available": True, "measure": "w_per_kg", "w_per_kg": 3.8}) == "3.80 W/kg"


def test_the_page_imports_neither_the_brief_nor_the_printers():
    """``page-cache-reads`` holds the closure; this names the two modules a reader might reach for."""
    import ast
    from pathlib import Path

    import traen.pages.dashboard.plan_due as due_module
    import traen.pages.dashboard.plan_page as page_module

    for module in (page_module, due_module):
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        names = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert not names & {"traen.coach.items.brief", "traen.analytics.plan_measures"}, module.__name__


def test_a_row_written_directly_is_read_as_the_write_would(engine):
    """The seeds go around the write; the envelope they derive is the write's own."""
    with session_scope(engine) as s:
        seed_plan(s)
        row = s.execute(select(PlanItem).where(PlanItem.id == R_RESTRICT)).scalar_one()
        assert row.due_on == envelope_for(parse_item({**row.content, "id": row.id})).due_on == TODAY
