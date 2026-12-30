"""The tool names the plugin's surface is held to: the published core and the optional set.
``test_tool_seam.py`` holds the lists to them. The names merged away or dropped, which no list may
register again, are ``scripts.harness.served_text.RETIRED_TOOL_NAMES``."""

from __future__ import annotations

#: The MCP pivot's surface (``wiki/architecture.md``, "The traen plugin and /mcp").
#: Published: the core 35; implemented, tested and unpublished: the optional 9 (``zone_distribution`` left
#: the core for them, WORKLOG D226).
CORE_TOOLS = frozenset({
    "plan_week", "plan_session", "put_sessions", "plan_revert", "plan_history", "plan_audit",
    "read_authoring_contract", "sync_status", "sync_now", "recent_activities", "activity_detail",
    "week_review", "training_load", "wellness", "training_forecast", "thresholds",
    "test_review", "declare_threshold", "log_activity", "record_session_report", "list_interactions",
    "create_check_in", "update_check_in", "answer_check_in", "athlete_overview", "session_context",
    "session_structure", "session_stats", "plan_brief", "plan_items", "put_plan_items", "query_training_data",
    "record_estimate", "ask_second_opinion", "second_opinion",
})
OPTIONAL_TOOLS = frozenset({
    "zone_distribution", "session_series", "session_kinetics", "session_compare", "session_history", "benchmarks",
    "duration_curve", "delete_logged_activity",
    "set_athlete_timezone",
})
