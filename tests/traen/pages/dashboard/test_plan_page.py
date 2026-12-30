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

from tests.traen.plan_items.examples import MINIMAL, ONGOING_GOAL, STORED_GATE
from tests.traen.plan_items.seed import seed_gate, seed_item
from traen.analytics import plan_measures as pm
from traen.coach.items import brief
from traen.coach.items.write import envelope_for
from traen.db.coach_models import new_write_id
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import session_scope
from traen.pages.dashboard import build_today_payload, plan_due
from traen.pages.dashboard.plan_page import build_plan_page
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

#: Text planted in what the screen leaves out: none of it may reach the page.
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
    assert page.due[5].label == "Week 50, 2026"  # a week by its number and year
    assert (page.due[-1].gap_from, page.due[-1].gap_to) == (dt.date(2026, 12, 21), dt.date(2026, 12, 27))

    # Season: the set phases (the withdrawn one left out), the current one with its purpose.
    # A goal is its name and day here; what it aims at is the Profile's (``test_goals``).
    season = page.season
    assert [(p.title, p.current, p.weeks) for p in season.phases] == [("Base 2", True, 5), ("Build 1", False, 7)]
    assert season.phases[0].purpose == "Raise the aerobic floor on the bike." and season.phases[1].purpose is None
    assert [(g.id, g.title) for g in season.goals] == [(G_B, "10 km road race"), (G_A, "Half-distance triathlon")]
    assert "78 to 80 %" not in season.model_dump_json()
    assert (season.starts_on, season.ends_on) == (dt.date(2026, 11, 16), dt.date(2027, 6, 13))
    assert page.current_phase == "Base 2"

    # Weeks of the current phase: W47 to W51, the withdrawn W50 read as no role.
    assert [(w.iso_week, w.number, w.role, w.current) for w in page.weeks] == [
        ("2026-W47", 1, "step", False), ("2026-W48", 2, "hold", True), ("2026-W49", 3, "step", False),
        ("2026-W50", 4, None, False), ("2026-W51", 5, None, False)]
    assert (page.weeks[2].hours_min, page.weeks[2].hours_max) == (8, 9.5)

    # Rules: the restriction first, each its title and what it says; superseded and lifted ones left out, the
    # broken one skipped.
    assert [(r.id, r.limit) for r in page.rules] == [
        (R_RESTRICT, "flat routes"), (R_PLAN, "flat routes"), (R_UNSHAPED, "flat routes")]


def test_an_ongoing_goal_follows_the_events_and_never_stands_on_the_seasons_line(engine):
    """It has a review and no race day: due by its review, after every event, no phase asked to cover it, and the
    line's span is the events' and the phases' alone."""
    with session_scope(engine) as s:
        seed_plan(s)
        seed_item(s, "i_goalhabit001", {**ONGOING_GOAL, "review_on": "2026-12-01"})
        seed_item(s, "i_goalhabit002", {**ONGOING_GOAL, "goal_type": "maintenance", "review_on": "2028-01-05"})
    page = _page(engine)
    goals = [(g.id, g.goal_type, str(g.on), g.priority, str(g.review_on)) for g in page.season.goals]
    assert goals == [
        (G_B, "event", "2026-12-06", "B", "None"), (G_A, "event", "2027-06-13", "A", "None"),
        ("i_goalhabit001", "habit", "None", None, "2026-12-01"),
        ("i_goalhabit002", "maintenance", "None", None, "2028-01-05")]
    assert page.season.ends_on == dt.date(2027, 6, 13)
    assert [(d.kind, d.state, d.label, d.days) for d in page.due if (d.item_id or "").startswith("i_goalhabit")] == [
        ("goal_review", "soon", "Train three days a week", 6)]


def test_a_plan_of_ongoing_goals_alone_has_no_event_to_draw(engine):
    with session_scope(engine) as s:
        seed_item(s, "i_goalhabit001", ONGOING_GOAL)
    season = _page(engine).season
    assert (season.starts_on, season.ends_on, season.phases) == (TODAY, TODAY, [])
    assert [g.goal_type for g in season.goals] == ["habit"]


def test_no_text_of_a_kind_the_screen_leaves_out_reaches_the_page(engine):
    """Facts, episodes' text, reviews, notes and asks are never read, and a closed or withdrawn item is not
    shown: Memory is where those are."""
    with session_scope(engine) as s:
        seed_plan(s)
    shown = _page(engine).model_dump_json()
    for name, text in SENTINELS.items():
        assert text not in shown, name


def test_a_text_that_cites_an_id_reads_it_in_words(engine):
    """A shown item by its title, a kind the screen leaves out by its kind's word alone, never an id."""
    from traen.pages.dashboard.cited import ID_TOKEN

    with session_scope(engine) as s:
        seed_plan(s)
        seed_item(s, "i_rulecites001", {**MINIMAL["rule"], "title": "Cites",
                                        "limit": f"As {P_BASE} says, after {NOTE}."})
        seed_item(s, "i_week51cites1", {**MINIMAL["week"], "week": "2026-W51", "intent": f"Rests on {G_A}."})
    page = _page(engine)
    assert next(r.limit for r in page.rules if r.title == "Cites") == "As “Base 2” says, after a note."
    assert next(w.intent for w in page.weeks if w.iso_week == "2026-W51") == "Rests on “Half-distance triathlon”."
    texts = [*(r.limit for r in page.rules), *(w.intent for w in page.weeks)]
    assert not any(ID_TOKEN.search(text or "") for text in texts)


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
    assert (page.due, page.season, page.weeks, page.rules) == ([], None, [], [])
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
        assert mine.json()["has_plan"] is True and mine.json()["rules"][0]["id"] == R_RESTRICT
        assert client.get("/api/today").json()["has_plan"] is True
        monkeypatch.setenv("DEV_SUBJECT", "bob-plan@example.com")
        theirs = client.get("/api/plan").json()
        assert theirs["has_plan"] is False and theirs["rules"] == []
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
        seed_item(s, "i_goalhabit001", {**ONGOING_GOAL, "review_on": "2026-12-01"})  # no phase covers it, no gap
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
