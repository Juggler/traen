"""Step 3b: the analytics reads on an empty store, by direct tool calls under a provisioned
subject (the handler path is covered in ``tests/traen/llm``): each degrades gracefully. The
plan's read and write verbs are ``test_put_sessions.py``'s, ``test_plan_reads_dated.py``'s and
``test_plan_tool_trails.py``'s.
"""

from __future__ import annotations

from traen.app import tools
from traen.db.tenancy import provision_user, use_subject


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
