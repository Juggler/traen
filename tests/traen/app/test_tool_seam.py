"""Step 3a tracer bullet: the tool seam — identity → athlete → RLS-scoped core.

Proves the two things 3a exists to prove: (a) two authenticated subjects are
isolated (each sees only its own athlete's data), and (b) the write gate runs
server-side, fail-closed. Also checks the fail-closed auth guards and the tool
registry ``/mcp`` is built from. A write names its surface: these run under the
deleted coach chat's label (``use_tool_caller("chat")``), and a week they write lies
ahead of the clock (``_BEFORE_W28``), because a past session is closed to every writer.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.app.tool_sets import CORE_TOOLS, DROPPED_TOOLS, MERGED_AWAY, OPTIONAL_TOOLS
from tests.traen.plan_brief_token import current_brief
from tests.traen.plan_seed import seed_week
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.coach.write import PlanWriteError
from traen.db.context import use_athlete
from traen.db.tenancy import NoSubjectError, UnknownSubjectError, provision_user, resolve_athlete_id, use_subject
from traen.plan.session_read import CoachReadError

# A minimal, valid one-session week (round-trips the write's validator).
WEEK_YAML = """\
iso_week: "2026-W28"
notes: week notes
sessions:
  - id: s_aaaaaaaaaa
    day: tue
    sport: run
    title: "Easy Run"
    purpose: easy aerobic run
    export_to_garmin: true
    export_zwo: false
    prescription:
      description: easy run, quiet feet
      general_info:
        title: "Easy Run"
        purpose: easy aerobic run
        workout_type: easy
        estimated_duration_minutes: 40.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy run
          intent: work
          activity: run
          prescription:
            mode: time
            time_minutes: 32.0
"""

# A session whose interval pattern hides in prose — the STRUCTURE_IN_PROSE gate.
BAD_SESSION_YAML = """\
id: s_bbbbbbbbbb
day: wed
sport: run
title: "Intervals"
purpose: threshold
prescription:
  description: "6x400 with 90s rest"
  general_info:
    title: "Intervals"
    purpose: threshold
    workout_type: threshold
    estimated_duration_minutes: 45.0
    difficulty: 6
  session_structure:
    - type: segment
      name: Main set
      intent: work
      activity: run
      description: "6x400 hard then 4x200 fast, 90s jog recovery"
      prescription:
        mode: time
        time_minutes: 30.0
"""


#: A clock before the fixture's week (2026-W28 is 6–12 July 2026): the write is a
#: session that lies ahead, as it is in production. A past one is refused to every
#: writer (``traen/coach/past_guard.py``).
_BEFORE_W28 = dt.datetime(2026, 7, 1, 12, 0, tzinfo=dt.timezone.utc)


def _seed_week(athlete_id) -> None:
    with use_athlete(athlete_id):
        seed_week(WEEK_YAML, author="test", reason="seed")


def test_provision_and_resolve():
    aid = provision_user("github|alice", email="alice@example.com", name="Alice")
    assert resolve_athlete_id("github|alice") == aid
    # idempotent on subject
    assert provision_user("github|alice") == aid
    with pytest.raises(UnknownSubjectError):
        resolve_athlete_id("github|nobody")


def test_no_subject_is_refused():
    with pytest.raises(NoSubjectError):
        tools.plan_week()


def test_tools_are_isolated_per_subject():
    alice = provision_user("github|alice")
    bob = provision_user("github|bob")
    assert alice != bob
    _seed_week(alice)  # only Alice has a planned 2026-W28

    with use_subject("github|alice"):
        read = tools.plan_week(start="2026-07-06")
        assert "Easy Run" in read["sessions"]

    # Bob is a different tenant — Alice's week is invisible (RLS): his read finds
    # nothing planned at all, rather than leaking her data.
    with use_subject("github|bob"):
        read = tools.plan_week(start="2026-07-06")
    assert "Easy Run" not in str(read) and read["note"] == "nothing is planned at all"
    assert "first_planned" not in read and read["weeks"] == []
    with use_subject("github|bob"), pytest.raises(CoachReadError):
        tools.plan_session("s_aaaaaaaaaa")


def test_plan_reads_default_to_the_current_week():
    # A caller reads `plan_week()` bare for "the week we are in", the way week_review
    # reads; a required argument made each of those a schema error plus a retry.
    from traen.analytics.week import current_iso_week
    from traen.plan.dates import week_monday

    alice = provision_user("github|alice")
    this_week = current_iso_week()
    with use_athlete(alice):
        seed_week(WEEK_YAML.replace("2026-W28", this_week), author="test", reason="seed")

    with use_subject("github|alice"):
        assert "Easy Run" in tools.plan_week()["sessions"]
        assert tools.plan_week() == tools.plan_week(start=week_monday(this_week).isoformat())
        assert [item["session_yaml"].startswith("id: s_aaaaaaaaaa\n")
                for item in tools.plan_week(full=True)["sessions"]] == [True]
        assert tools.week_review(detail=True)["week"] == this_week


def test_put_sessions_gate_fails_closed():
    provision_user("github|alice")
    alice = resolve_athlete_id("github|alice")
    _seed_week(alice)

    with use_subject("github|alice"), use_tool_caller("chat"), time_machine.travel(_BEFORE_W28, tick=False), \
            pytest.raises(PlanWriteError) as exc:
        tools.put_sessions(items=[{"session_yaml": BAD_SESSION_YAML.replace("day: wed", "day: 2026-07-08"),
                                   "base_revision": "new"}], brief=current_brief(), reason="try to sneak prose")
    assert "STRUCTURE_IN_PROSE" in str(exc.value)


def test_put_sessions_write_through_tool():
    provision_user("github|alice")
    alice = resolve_athlete_id("github|alice")
    _seed_week(alice)

    with use_subject("github|alice"), use_tool_caller("chat"), time_machine.travel(_BEFORE_W28, tick=False):
        current = tools.plan_session("s_aaaaaaaaaa")
        result = tools.put_sessions(items=[{
            "session_yaml": current["session_yaml"].replace("Easy Run", "Easy Run v2"),
            "base_revision": current["base_revision"],
        }], brief=current_brief(), reason="rename")
        (written,) = result["sessions"]
        assert (written["session_id"], written["status"], written["date"]) == ("s_aaaaaaaaaa", "updated", "2026-07-07")
        assert result["changed"] is True
        assert "Easy Run v2" in tools.plan_week(start="2026-07-06")["sessions"]


def test_the_published_and_optional_lists_are_exactly_the_pivots_surface():
    """``ALL_TOOLS`` is the core 33 and ``OPTIONAL_TOOLS`` the optional 8, exactly, each
    name once: enabling an optional tool is moving it from one list to the other, and
    this test is where that decision is made. No dropped or merged-away name is
    registered in either list."""
    assert len(DROPPED_TOOLS) == 72 and len(CORE_TOOLS) == 33 and len(OPTIONAL_TOOLS) == 8
    published = [name for name, _ in tools.iter_tools()]
    optional = [name for name, _ in tools.iter_optional_tools()]
    assert len(published) == len(set(published)) and len(optional) == len(set(optional))
    assert set(published) == CORE_TOOLS, (sorted(set(published) - CORE_TOOLS), sorted(CORE_TOOLS - set(published)))
    assert set(optional) == OPTIONAL_TOOLS, (sorted(set(optional) - OPTIONAL_TOOLS),
                                             sorted(OPTIONAL_TOOLS - set(optional)))
    assert not (DROPPED_TOOLS | MERGED_AWAY) & (set(published) | set(optional))
    # The opening reads come first, the brief before the rest: Claude reads tools/list in this order.
    assert published[:2] == ["plan_brief", "athlete_overview"]


#: Every published and optional tool's MCP hints, reviewed one by one (WP7):
#: (readOnlyHint, destructiveHint, idempotentHint, openWorldHint). A write is destructive
#: when it can replace, clear, end or remove what is there; idempotent when a repeat with
#: the same input leaves the state as the first call did; open-world when it reaches a
#: service outside traen.
READ = (True, False, True, False)
ANNOTATIONS = {
    **dict.fromkeys((
        "athlete_overview", "sync_status", "recent_activities", "activity_detail", "week_review", "training_load",
        "wellness", "zone_distribution", "training_forecast", "thresholds", "test_review", "session_context",
        "session_structure", "session_stats", "plan_week", "plan_session", "plan_audit", "plan_history",
        "read_authoring_contract", "list_interactions", "session_series", "session_kinetics", "session_compare",
        "session_history", "benchmarks", "duration_curve", "plan_brief", "plan_items", "query_training_data",
    ), READ),
    # Pulls from Garmin Connect: adds what is new and refreshes the mirror, a cache; it
    # deletes nothing the athlete entered (a self-report a device session overlaps is kept,
    # marked superseded).
    "sync_now": (False, False, True, True),
    "declare_threshold": (False, False, True, False),       # a new candidate row; a replay is recognised
    "create_check_in": (False, False, True, False),         # a new check-in; a repeat returns the first
    "log_activity": (False, False, False, False),           # a new activity; allow_duplicate stores another
    "put_sessions": (False, True, False, False),            # replaces and removes; a retry is a stale token
    "put_plan_items": (False, True, False, False),          # replaces items whole; a retry is a stale brief
    "plan_revert": (False, True, True, False),              # replaces a session or item with an older revision
    "record_session_report": (False, True, True, False),    # an explicit null clears a field
    "update_check_in": (False, True, True, False),          # moves or ends a window
    "answer_check_in": (False, True, True, False),          # replaces the day's earlier answer
    "delete_logged_activity": (False, True, True, False),   # removes the self-report
    "set_athlete_timezone": (False, True, True, False),     # replaces the athlete's zone
}


def test_every_published_and_optional_tool_carries_its_reviewed_hints():
    assert set(ANNOTATIONS) == CORE_TOOLS | OPTIONAL_TOOLS
    for name, fn in [*tools.iter_tools(), *tools.iter_optional_tools()]:
        hints = tools.tool_annotations(fn)
        got = (hints["readOnlyHint"], hints["destructiveHint"], hints["idempotentHint"], hints["openWorldHint"])
        assert got == ANNOTATIONS[name], name
    published_writes = {name for name, fn in tools.iter_tools() if not tools.tool_annotations(fn)["readOnlyHint"]}
    assert published_writes == {name for name in CORE_TOOLS if ANNOTATIONS[name] != READ}


def test_every_tool_is_a_read_or_a_write_and_never_both():
    """``traen tool`` runs what ``is_read_only`` calls a read. Every registered tool is in exactly
    one of the registry's two classes, so a new tool cannot fall between them and run unclassified."""
    from traen.app.tools import _READ_ONLY, _WRITES

    for name, fn in [*tools.iter_tools(), *tools.iter_optional_tools()]:
        assert (fn in _READ_ONLY) != (fn in _WRITES), name
        assert tools.is_read_only(fn) is (ANNOTATIONS[name] == READ), name
    assert _READ_ONLY | _WRITES == set(tools.ALL_TOOLS) | set(tools.OPTIONAL_TOOLS)


#: The draft's own Monday, midday UTC. `plan_audit` reads the WALL CLOCK (the
#: evidence date an anchor's staleness is judged on), so a test that inspects its
#: report pins it. Midday so a Copenhagen box and a UTC runner read the same day.
AUDIT_CLOCK = dt.datetime(2026, 7, 13, 12, 0, tzinfo=dt.timezone.utc)

#: The stored session of WEEK_YAML as a new session one week on: a `put_sessions`
#: item, `day` its ISO date.
_DRAFT_ITEM = """\
id: s_draft00001
day: '2026-07-14'
sport: run
title: "Easy Run"
purpose: easy aerobic run
prescription:
  description: easy run, quiet feet
  general_info:
    title: "Easy Run"
    purpose: easy aerobic run
    workout_type: easy
    estimated_duration_minutes: 40.0
    difficulty: 3
  session_structure:
    - type: segment
      name: Easy run
      intent: work
      activity: run
      prescription:
        mode: time
        time_minutes: 32.0
"""


def test_plan_audit_audits_a_draft_and_writes_nothing():
    """The audit-then-put order needs a draft path on the tool — previously the only way
    to audit was to commit first. The draft is laid over the stored sessions as
    put_sessions would leave them, and the audit needs no season plan (the MCP pivot)."""
    provision_user("github|alice")
    alice = resolve_athlete_id("github|alice")
    _seed_week(alice)

    with use_subject("github|alice"):
        with time_machine.travel(AUDIT_CLOCK, tick=False):
            report = tools.plan_audit(draft={"items": [_DRAFT_ITEM]})

    assert [w["iso_week"] for w in report["weeks"]] == ["2026-W29"]  # the draft's own week
    assert report["draft"] == {"items": 1, "removed": []}
    (run,) = report["weeks"][0]["ramp"]["sports"]
    assert run["authored_minutes"] == 32.0  # derived from the structure, as the write derives it
    # And the draft was NOT committed.
    with use_subject("github|alice"):
        assert tools.plan_week(start="2026-07-13")["note"] == "no sessions planned in this range"


def test_read_authoring_contract_serves_the_put_input_contract():
    """``/mcp`` publishes tools only — without this tool the athlete's Claude would
    author against a contract it cannot read (it is given no resource reader)."""
    provision_user("github|alice")
    with use_subject("github|alice"):
        text = tools.read_authoring_contract()["text"]
        assert "STRUCTURE_IN_PROSE" in text and "session_structure" in text


