"""Step 3a tracer bullet: the tool seam — identity → athlete → RLS-scoped core.

Two authenticated subjects are isolated (each sees only its own athlete's data), the auth
guards fail closed, and the tool registry ``/mcp`` is built from is the reviewed one: its
lists and each tool's hints (``ANNOTATIONS``). The write gate's own tests are
``test_put_sessions.py``'s.
"""

from __future__ import annotations

import pytest

from scripts.harness.served_text import RETIRED_TOOL_NAMES
from tests.traen.app.tool_sets import CORE_TOOLS, OPTIONAL_TOOLS
from tests.traen.plan_seed import seed_week
from traen.app import tools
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


def test_the_published_and_optional_lists_are_exactly_the_pivots_surface():
    """``ALL_TOOLS`` is the core 35 and ``OPTIONAL_TOOLS`` the optional 9, exactly, each
    name once: enabling an optional tool is moving it from one list to the other, and
    this test is where that decision is made. No dropped or merged-away name is
    registered in either list."""
    assert len(CORE_TOOLS) == 35 and len(OPTIONAL_TOOLS) == 9
    published = [name for name, _ in tools.iter_tools()]
    optional = [name for name, _ in tools.iter_optional_tools()]
    assert len(published) == len(set(published)) and len(optional) == len(set(optional))
    assert set(published) == CORE_TOOLS, (sorted(set(published) - CORE_TOOLS), sorted(CORE_TOOLS - set(published)))
    assert set(optional) == OPTIONAL_TOOLS, (sorted(set(optional) - OPTIONAL_TOOLS),
                                             sorted(OPTIONAL_TOOLS - set(optional)))
    assert not RETIRED_TOOL_NAMES & (set(published) | set(optional))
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
    "record_estimate": (False, True, True, False),          # replaces the agent's earlier estimate of that day
    "create_check_in": (False, False, True, False),         # a new check-in; a repeat returns the first
    "log_activity": (False, False, False, False),           # a new activity; allow_duplicate stores another
    "put_sessions": (False, True, False, False),            # replaces and removes; a retry is a stale token
    "put_plan_items": (False, True, False, False),          # replaces items whole; a retry is a stale brief
    "plan_revert": (False, True, True, False),              # replaces a session or item with an older revision
    "record_session_report": (False, True, True, False),    # an explicit null clears a field
    "update_check_in": (False, True, True, False),          # moves or ends a window
    "answer_check_in": (False, True, True, False),          # replaces the day's earlier answer
    "ask_second_opinion": (False, False, True, False),      # a new reading; the same question gets the one it has
    "second_opinion": (False, False, True, False),          # adds an answer beside the earlier ones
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


def test_read_authoring_contract_serves_the_put_input_contract():
    """``/mcp`` publishes tools only — without this tool the athlete's Claude would
    author against a contract it cannot read (it is given no resource reader)."""
    provision_user("github|alice")
    with use_subject("github|alice"):
        text = tools.read_authoring_contract()["text"]
        assert "STRUCTURE_IN_PROSE" in text and "session_structure" in text


