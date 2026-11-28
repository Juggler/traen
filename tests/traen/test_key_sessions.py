"""A session is key when its block names it (2026-09-28, a follow-up to the agent design's
G6 and G17).

G17 says every key session carries a progression policy: an upward and a downward rule, or
"no upward step" with a reason. The code decides what counts as key, and it used to count only
a hard workout type, a test, or difficulty 7 or more. A block names its key sessions as prose
(``PlanBlock.key_sessions``) and no session pointed at one, so a base block's key sessions (the
sweet-spot ride, the long run) were never key, and G17 never bound their progression.

Now a session carries its block's key session by name, ``general_info.key_session``, and a
linked session is key whatever its difficulty. There is one definition
(``is_key_session``), and the execution report, the dashboard and the analyst's context all
read it. No tool authors a link (``put_sessions`` carries a stored one as stored). A stored
link that the block no longer names never blocks an edit (its ``KEY_SESSION_UNRESOLVED``
warning left with the season row in plan-store package 5, D168).
"""

from __future__ import annotations

import contextlib
import datetime as dt
from types import SimpleNamespace

import pytest
import time_machine

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_seed import seed_macro, seed_week, validate_stored_plan, write_session
from traen.analytics.execution import build_week_execution_report
from traen.analytics.session_analysis.context import _planned_section
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.context import use_athlete
from traen.db.scoped import get_plan_session
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.pages.dashboard.plan_view import build_plan_payload
from traen.plan.loader import load_week_file
from traen.schemas.plan_vocabulary import KEY_SESSION_RULE, is_key_session

SUBJECT = "keysessions@example.com"
UTC = dt.timezone.utc
#: Monday 2026-09-21: this week is 2026-W39, and the weekly author writes 2026-W40 (Mon 09-28 .. Sun 10-04).
CLOCK = dt.datetime(2026, 9, 21, 12, 0, tzinfo=UTC)
#: Monday 2026-09-28: 2026-W40 has come round, and its sessions are the daily's.
IN_WEEK = dt.datetime(2026, 9, 28, 7, 0, tzinfo=UTC)
NEXT_WEEK = "2026-W40"
EASY, RIDE, LONG, PLAIN, HARD = "s_keys000001", "s_keys000002", "s_keys000003", "s_keys000004", "s_keys000005"
#: A session only its structure makes hard (session stimulus W1b, decision D1).
STRUCT = "s_keys000006"

#: A base block that names its key sessions.
MACRO_YAML = """\
athlete_profile:
  name: "Test Athlete"
goal_races:
  - name: "Autumn 10k"
    date: "2026-11-15"
    priority: A
    sport: running
blocks:
  - name: "Base"
    start_date: "2026-09-21"
    end_date: "2026-10-18"
    focus: aerobic_base
    purpose: "aerobic durability on the bike and on the long run"
    key_sessions: ["Sweet spot ride", "Long run"]
  - name: "Build"
    start_date: "2026-10-19"
    end_date: "2026-11-15"
    focus: threshold_build
    purpose: "threshold durability"
weekly_availability: {mon: 3.0, tue: 3.0, wed: 3.0, thu: 3.0, fri: 3.0, sat: 4.0, sun: 4.0}
"""

#: The ride's progression (G17): a step up on Thursday when the morning's HRV is good, and a
#: step down when Tuesday's easy run felt hard.
RULES = f"""\
readiness_rules:
  - id: ride-hrv-up
    target: {RIDE}
    condition: {{read: wellness, stat: overnight_hrv, relation: ">=", value: 60, of: 2026-10-01}}
    action: {{rung: extend_time_in_zone, magnitude: "+5 min at sweet spot"}}
    evaluate_on: 2026-10-01
    expires: 2026-10-01
    when_missing: skip
  - id: ride-rpe-down
    target: {RIDE}
    condition: {{read: session_report, stat: session_rpe, relation: ">", value: 7, of: {EASY}}}
    action: {{rung: trim_volume, magnitude: "-20% volume"}}
    evaluate_on: 2026-09-30
    expires: 2026-10-01
    when_missing: skip
"""


def _easy() -> str:
    return endurance_session(sport="run", day="tue", minutes=45, workout_type="easy", sid=EASY, title="Easy run",
                             difficulty=3)


def _ride(sid: str = RIDE, *, link: str | None = "sweet spot ride", minutes: float = 75, day: str = "thu",
          title: str = "Sweet spot ride") -> str:
    """A sweet-spot ride at difficulty 6. It is not hard by type or by difficulty, so it is
    key only when it is linked. The link is written in the block's words, but in lower case."""
    return endurance_session(sport="bike", day=day, minutes=minutes, workout_type="sweet_spot", sid=sid,
                             title=title, percent=90.0, difficulty=6, key_session=link)


def _long(link: str | None = "Long  run") -> str:
    """The long run, linked with the block's words in a different spacing."""
    return endurance_session(sport="run", day="sun", minutes=100, workout_type="long", sid=LONG,
                             title="Long run", percent=70.0, difficulty=5, key_session=link)


def _fartlek(sid: str = STRUCT, *, day: str = "wed") -> str:
    """A fartlek at difficulty 5, unlinked: 3 x 10 min at threshold pace. Its label is not
    hard, so before W1b it was never key; its structure reads threshold, so its derived
    effective intensity is hard and it is key (D1)."""
    reps = (
        "        - type: repeat\n"
        "          name: reps\n"
        "          repeat: {count: 3}\n"
        "          children:\n"
        "            - type: segment\n"
        "              intent: work\n"
        "              name: rep\n"
        "              prescription: {mode: time, time_minutes: 10}\n"
        "              targets: {intensity: {percent: 100, of: threshold_pace}}\n"
        "            - type: segment\n"
        "              intent: recovery\n"
        "              name: jog\n"
        "              prescription: {mode: time, time_minutes: 3}\n"
    )
    return endurance_session(sport="run", day=day, minutes=None, workout_type="fartlek", sid=sid,
                             title="Fartlek", difficulty=5, structure_yaml=reps)


@pytest.fixture
def aid():
    athlete = provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_macro(MACRO_YAML, reason="seed the season")
    return athlete


@contextlib.contextmanager
def _as(caller: str | None, clock: dt.datetime = CLOCK):
    with time_machine.travel(clock, tick=False), use_subject(SUBJECT), use_tool_caller(caller):
        yield


def _put(sessions: list[str], *, rules: str = "", caller: str = "routine:weekly") -> dict:
    """Seed 2026-W40, its links and rules as stored (no tool authors a link: ``put_sessions``
    carries one as stored)."""
    with _as(caller):
        return seed_week(week_yaml(NEXT_WEEK, sessions) + rules, reason="weekly: next week")


# ── one definition ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("sport", "info", "key"), [
    # The block names it: key whatever its type and its difficulty.
    ("bike", {"workout_type": "sweet_spot", "difficulty": 6, "key_session": "Sweet spot ride"}, True),
    ("run", {"workout_type": "long", "difficulty": 4, "key_session": "long run"}, True),
    ("swim", {"workout_type": "aerobic_endurance", "difficulty": 3, "key_session": "CSS set"}, True),
    ("strength", {"workout_type": "lower", "difficulty": 5, "key_session": "Heavy lower"}, True),
    # Not linked and not hard: not key.
    ("bike", {"workout_type": "sweet_spot", "difficulty": 6}, False),
    ("run", {"workout_type": "long", "difficulty": 6, "key_session": None}, False),
    ("run", {"workout_type": "easy", "difficulty": 3, "key_session": "   "}, False),  # a blank link is none
    ("run", {"workout_type": "sprint", "difficulty": 5}, False),  # a hard type for the bike, not the run
    ("run", {"workout_type": "easy", "difficulty": 6}, False),
    ("run", {}, False),
    ("other", None, False),
    # Hard, as before: a hard workout type for the sport, a test, or difficulty 7 or more.
    ("bike", {"workout_type": "threshold", "difficulty": 5}, True),
    ("swim", {"workout_type": "threshold_css", "difficulty": 4}, True),
    ("run", {"workout_type": "test", "difficulty": 3}, True),
    ("run", {"workout_type": "easy", "difficulty": 7}, True),
])
def test_is_key_session_is_linked_or_hard(sport, info, key):
    assert is_key_session(sport, info) is key


def test_the_rule_is_worded_once_and_every_read_schema_says_it():
    from traen.schemas.dashboard import SessionView
    from traen.schemas.execution import SessionExecutionReport
    from traen.schemas.session_analysis import ContextPlanned

    assert "block names" in KEY_SESSION_RULE and "difficulty 7 or more" in KEY_SESSION_RULE
    for model in (SessionExecutionReport, SessionView, ContextPlanned):
        assert KEY_SESSION_RULE in (model.model_fields["key"].description or ""), model.__name__


def test_a_blank_link_is_no_link_and_the_schema_refuses_it():
    """A blank link is refused at the boundary rather than stored as an empty name."""
    from tests.traen.plan_rows import parse_week_text
    from traen.plan.file_io import PlanLoadError

    with pytest.raises(PlanLoadError, match="leave it out rather than blank"):
        parse_week_text(week_yaml("2026-W41", [_ride("s_keys000008", link="  ")]))


# ── a stale link never blocks an edit ─────────────────────────────────────────


def test_a_stale_link_keeps_its_key_status_and_a_daily_easing_of_that_session_still_lands(aid):
    _put([_easy(), _ride()], rules=RULES)
    # The block re-words the entry the ride is linked to while the block runs.
    with _as("routine:block"):
        seed_macro(MACRO_YAML.replace('key_sessions: ["Sweet spot ride", "Long run"]',
                                      'key_sessions: ["Sweet spot intervals", "Long run"]'),
                   reason="block: the ride is intervals now")
    # (The KEY_SESSION_UNRESOLVED advisory over the season row left in plan-store package 5, D168.)
    with _as(None):
        assert validate_stored_plan()["stored_plan_ok"] is True
    # The session keeps its link, and with it its key status.
    with use_athlete(aid), open_session() as s:
        info = get_plan_session(s, RIDE).prescription["general_info"]
    assert info["key_session"] == "sweet spot ride" and is_key_session("bike", info)

    # The week comes round. The daily eases the ride and carries the link as it is stored.
    with _as("routine:daily", IN_WEEK):
        base = tools.plan_session(RIDE)["base_revision"]
        eased = write_session(_ride(minutes=60), base_revision=base, reason="daily: HRV low, ride eased")
    assert eased["changed"] is True
    # Another surface's edit lands the same way.
    with _as("chat", IN_WEEK):
        base = tools.plan_session(RIDE)["base_revision"]
        assert write_session(_ride(minutes=50), base_revision=base,
                             reason="the athlete asked for less")["changed"] is True


# ── every reader calls the same sessions key ──────────────────────────────────


def test_the_execution_report_the_dashboard_and_the_analyst_agree(aid):
    """The readers of ``is_key_session``, each through its own code path, over one week:
    a linked ride and a linked long run (neither is hard), the same ride unlinked, a
    threshold run (hard, and not linked), and a fartlek only its structure makes hard (the
    derived field every write stores, session stimulus W1b). (Premise tracking and the
    session brief read it too, until they went with the in-app agents on 2026-10-29.)"""
    hard = endurance_session(sport="run", day="sat", minutes=60, workout_type="threshold", sid=HARD,
                             title="Threshold run", percent=98.0, difficulty=7)
    with use_subject(SUBJECT), time_machine.travel(CLOCK, tick=False):
        seed_week(week_yaml(NEXT_WEEK, [_ride(PLAIN, link=None, day="tue", title="Plain sweet spot"), _ride(),
                                        hard, _long(), _fartlek(day="thu")]), base_revision="new")
    expected = {PLAIN: False, RIDE: True, HARD: True, LONG: True, STRUCT: True}
    as_of = CLOCK.date()

    with time_machine.travel(CLOCK, tick=False), use_athlete(aid), open_session() as s:
        week = load_week_file(NEXT_WEEK)
        # 1. The execution report, which week_review and the CLI read.
        execution_view = {r.session_id: r.key for r in build_week_execution_report(s, NEXT_WEEK, as_of=as_of).sessions}
        # 2. The dashboard: the KEY tag, the Today hero and the week's key count.
        payload = build_plan_payload(s, as_of=as_of, requested_weeks=[NEXT_WEEK])
        (week_view,) = [w for w in payload.weeks if w.iso_week == NEXT_WEEK]
        dashboard_view = {v.id: v.key for v in week_view.sessions}
        assert week_view.rollup.key_count == 4
        # 3. The analyst's context for an activity matched to each session.
        analyst_view: dict[str, bool] = {}
        for ps in week.sessions:
            entry = SimpleNamespace(id=ps.id, date=dt.date(2026, 9, 28), match_inferred=False, duration_minutes=None)
            planned, _note, _prov = _planned_section(
                SimpleNamespace(entry=entry, planned=ps, iso_week=NEXT_WEEK, session_revision=1), as_of)
            analyst_view[ps.id] = planned.key
    assert execution_view == expected
    assert dashboard_view == expected
    assert analyst_view == expected
