"""Step 3b: exercise a representative slice of the full tool surface end-to-end.

Direct tool calls under a provisioned subject (a tool call names its surface; the handler
path is covered in ``tests/traen/llm``). Proves the published plan read+write verbs
round-trip and the analytics reads degrade gracefully on an empty store, all
athlete-scoped.
"""

from __future__ import annotations

import datetime as dt

import time_machine
import yaml

from tests.traen.plan_brief_token import current_brief
from tests.traen.plan_seed import validate_stored_plan
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.tenancy import provision_user, use_subject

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
      description: easy
      general_info:
        title: "Easy Run"
        purpose: easy aerobic run
        workout_type: easy
        estimated_duration_minutes: 40.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy
          intent: work
          activity: run
          prescription:
            mode: time
            time_minutes: 32.0
"""


#: Before the fixture week (2026-W28): a past session is closed to every writer.
BEFORE_THE_WEEK = dt.datetime(2026, 7, 1, 12, 0, tzinfo=dt.timezone.utc)


def test_the_published_plan_read_write_lifecycle_via_tools():
    provision_user("github|alice")
    session_yaml = yaml.safe_dump({**yaml.safe_load(WEEK_YAML)["sessions"][0], "day": "2026-07-07"}, sort_keys=False)
    with use_subject("github|alice"), use_tool_caller("chat"), time_machine.travel(BEFORE_THE_WEEK, tick=True):
        # write a session by its date, then read it back at both altitudes
        put = tools.put_sessions(items=[{"session_yaml": session_yaml, "base_revision": "new"}],
                                 brief=current_brief(), reason="seed")
        (created,) = put["sessions"]
        assert (created["session_id"], created["date"], created["status"]) == ("s_aaaaaaaaaa", "2026-07-07", "created")
        compact = tools.plan_week(start="2026-07-06")
        assert "Easy Run" in compact["sessions"]
        assert (compact["first_planned"], compact["last_planned"]) == ("2026-07-07", "2026-07-07")
        (item,) = tools.plan_week(start="2026-07-06", full=True)["sessions"]
        assert yaml.safe_load(item["session_yaml"])["id"] == "s_aaaaaaaaaa"
        assert item["base_revision"] == created["base_revision"]
        session = tools.plan_session("s_aaaaaaaaaa")
        assert "Easy Run" in session["session_yaml"]

        # validate passes; history records the write
        assert validate_stored_plan()["stored_plan_ok"] is True
        hist = tools.plan_history("s_aaaaaaaaaa")["revisions"]
        assert hist and hist[0]["revision"] == 1 and hist[0]["date"] == "2026-07-07"

        # a removal tombstones the session (recoverable), the container week stays
        tools.put_sessions(remove=[{"session_id": "s_aaaaaaaaaa", "base_revision": session["base_revision"]}],
                           brief=current_brief(), reason="drop it")
        read = tools.plan_week(start="2026-07-06")
        assert "s_aaaaaaaaaa" not in read["sessions"]
        # The week's drift since it was first written names what went (#358).
        (removed,) = read["weeks"][0]["since_authored"]["removed"]
        assert removed.startswith("s_aaaaaaaaaa (Easy Run, ")


def test_analytics_reads_degrade_gracefully_on_empty_store():
    provision_user("github|alice")
    with use_subject("github|alice"):
        assert isinstance(tools.training_load(), dict)
        assert isinstance(tools.wellness(), dict)
        assert isinstance(tools.zone_distribution(), dict)
        # `hr_sensor` is a header on the empty store and the note is absent —
        # a sensor-mix sentence over zero sessions would be noise (gap 8).
        assert tools.recent_activities() == {
            "activities": (
                "activity_key\tdate\tstart\tsport\ttitle\tsession_id\tduration_min\tdistance_km\tload_score\t"
                "data_tier\tintervals\trpe\trpe_source\thas_notes\tmay_double_count\thr_sensor"
            )
        }
        assert isinstance(tools.benchmarks("run"), dict)
        assert isinstance(tools.thresholds_state(), dict)
