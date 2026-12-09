"""The tool names the plugin's surface is held to: the published core, the optional set, and the names
merged away or dropped, which no list may register again. ``test_tool_seam.py`` holds the lists to
them; a test that checks a name against the dropped ones imports them from here."""

from __future__ import annotations

#: The MCP pivot's surface (``wiki/architecture.md``, "The traen plugin and /mcp").
#: Published: the core 32; implemented, tested and unpublished: the optional 9 (``zone_distribution`` left
#: the core for them, WORKLOG D226).
CORE_TOOLS = frozenset({
    "plan_week", "plan_session", "put_sessions", "plan_revert", "plan_history", "plan_audit",
    "read_authoring_contract", "sync_status", "sync_now", "recent_activities", "activity_detail",
    "week_review", "training_load", "wellness", "training_forecast", "thresholds",
    "test_review", "declare_threshold", "log_activity", "record_session_report", "list_interactions",
    "create_check_in", "update_check_in", "answer_check_in", "athlete_overview", "session_context",
    "session_structure", "session_stats", "plan_brief", "plan_items", "put_plan_items", "query_training_data",
})
OPTIONAL_TOOLS = frozenset({
    "zone_distribution", "session_series", "session_kinetics", "session_compare", "session_history", "benchmarks",
    "duration_curve", "delete_logged_activity",
    "set_athlete_timezone",
})
#: The tools other tools absorbed (§3, "merged away"): never registered again, in either list.
MERGED_AWAY = frozenset({
    "plan_week_full", "plan_weeks", "plan_validate", "plan_compare", "put_week", "put_session",
    "delete_session", "list_questions", "create_question", "reschedule_question", "end_question",
    "session_recovery", "rehab_load_history",
})
#: The 72 dropped tools: never registered again, in either list.
DROPPED_TOOLS = frozenset({
    "session_brief", "session_assessments", "record_session_assessment",
    "plan_macro", "set_macro", "record_criterion_reading", "record_rule_outcome",
    "decline_test_result", "decide_retest", "capability_profile", "race_demands", "capability_gap",
    "capability_assessment_history", "dose_and_change_history", "record_capability_assessment", "evidence_plan",
    "race_debrief", "race_cycle", "record_race_result", "record_race_week_check", "record_race_plan",
    "record_race_debrief", "checkin_load_history",
    "health_screen_history", "illness_history", "record_health_screen", "record_illness_episode", "record_injury",
    "load_watch", "record_load_watch_verdict",
    "standing_commitments", "set_standing_commitment", "end_standing_commitment", "set_commitment_skip",
    "wiki_list", "wiki_read", "wiki_read_all", "wiki_lint", "wiki_coverage", "put_wiki_page", "edit_wiki_page",
    "update_coverage_queue", "record_claim", "confirm_claim", "contradict_claim", "retire_claim",
    "claims_worklist", "learning_digest", "coaching_record", "record_coaching_belief", "confirm_coaching_belief",
    "retire_coaching_belief", "dispose_beliefs",
    "ask_athlete", "question_register", "open_question", "coach_log", "open_decision", "list_decisions",
    "resolve_decision", "mark_decision_applied", "withdraw_decision", "signal_routine", "dispose_obligations",
    "add_routine_directive", "list_routine_directives", "remove_routine_directive", "send_athlete_message",
    "message_history", "read_skill", "read_procedure", "capability_state",
})
