"""The tool surface — thin, athlete-scoped wrappers over the core.

Every tool resolves the caller to its athlete and calls a core function unchanged,
returning the same view the CLI ``--json`` emits. Reads and write-verbs are grouped by
domain (reads / plan / thresholds / interactions); ``iter_tools`` is the registry ``/mcp``
(the traen plugin for the athlete's own Claude) publishes, through
``traen.app.mcp.toolspec.build_specs``. Names are re-exported here so ``tools.<name>`` works
directly.

One registry, two lists:

- ``ALL_TOOLS`` is what ``iter_tools`` yields: the published surface.
- ``OPTIONAL_TOOLS`` are implemented, tested and schema-valid, but unpublished
  (``iter_optional_tools``); enabling one means moving it into ``ALL_TOOLS``.

Registering a tool: put it in one of the two lists and in exactly one of ``_READ_ONLY`` and
``_WRITES`` (only a read runs under ``traen tool``). A write is destructive unless it is in
``_ADDITIVE_WRITES``, idempotent only in ``_IDEMPOTENT_WRITES``, open-world only in ``_OPEN_WORLD``.
Name it in ``tests/traen/app/tool_sets.py`` (``CORE_TOOLS`` or ``OPTIONAL_TOOLS``; a name in
``scripts/harness/served_text.py``'s ``RETIRED_TOOL_NAMES`` never returns) and give it its four hints in ``ANNOTATIONS``
(``tests/traen/app/test_tool_seam.py``). Publishing an optional tool moves that tool alone; the
counts move with it (``.claude/rules/athlete-claude.md``, this file's comments, ``test_tool_seam.py``), and its text
names only published tools (``prompt-tool-refs``) within its cap (``mcp-tool-budget``). Its body
enters its work through ``traen.app.tools.entry``, which says which request memo it takes.

A result is JSON text (``toolspec``'s handler serialises the return value); a read that can run
long says how to narrow it. A result describes the numbers, never the athlete's state.
"""

from __future__ import annotations

from traen.app.tools import (
    activities,
    athlete,
    interactions,
    opinions,
    overview,
    plan,
    plan_store,
    query,
    reads,
    session_analysis,
    skills,
    sync,
    thresholds,
)

# ── read tools ──────────────────────────────────────────────────────────────
# The plan above the sessions, as one brief: the first opening read, whose token the two plan
# writes need (``traen.app.tools.plan_gate``).
plan_brief = plan_store.plan_brief
plan_items = plan_store.plan_items
# Everything measured about the athlete in one bounded brief: the opening read of a
# conversation that starts knowing nothing; measured data only.
athlete_overview = overview.athlete_overview
week_review = reads.week_review
training_load = reads.training_load
zone_distribution = reads.zone_distribution
wellness = reads.wellness
benchmarks = reads.benchmarks
recent_activities = reads.recent_activities
activity_detail = reads.activity_detail
thresholds_state = reads.thresholds
duration_curve = reads.duration_curve
training_forecast = reads.training_forecast
sync_status = reads.sync_status
# Pull the athlete's Garmin data now, the way the dashboard's refresh button does.
sync_now = sync.sync_now
# The athlete's calendar zone (audit §2.14) — a fact about where they live and train.
set_athlete_timezone = athlete.set_athlete_timezone
# General data access: one read-only SQLite query over a snapshot of the athlete's own rows
# (WORKLOG D206).
query_training_data = query.query_training_data

# plan reads
plan_week = plan.plan_week
plan_session = plan.plan_session
plan_audit = plan.plan_audit

# ── write tools ─────────────────────────────────────────────────────────────
log_activity = activities.log_activity
# The ONE way an athlete's own RPE reaches a device-synced session: the
# activity row's rpe is re-derived from the raw payload, and a Garmin raw
# has no place for it.
record_session_report = activities.record_session_report
delete_logged_activity = activities.delete_logged_activity
# The session write: creates, changes, moves and removes sessions in one transaction.
put_sessions = plan.put_sessions
put_plan_items = plan_store.put_plan_items
plan_history = plan.plan_history
plan_revert = plan.plan_revert
declare_threshold = thresholds.declare_threshold
# What an AI agent estimates of the curve and the zones: stored and shown, never evidence (WORKLOG D318).
record_estimate = thresholds.record_estimate
test_review = thresholds.test_review
# A second reader's view of a block, a taper or a return, before it is written (``traen.opinion``).
ask_second_opinion = opinions.ask_second_opinion
second_opinion = opinions.second_opinion

# interaction channel: the athlete's input, and the check-in verbs the athlete's own
# Claude schedules, moves, ends and answers a check-in with.
list_interactions = interactions.list_interactions
create_check_in = interactions.create_check_in
update_check_in = interactions.update_check_in
answer_check_in = interactions.answer_check_in

# The authoring contract — the one document the plan writes are held to, served as a
# tool so every surface that writes a plan can read it before a put.
read_authoring_contract = skills.read_authoring_contract
# The session toolkit I: composable, deterministic reads over ONE executed activity —
# the context around it, the segment map that addresses its parts (rep:3, rest:3,
# warmup, …), bounded channel arrays over a window, and a closed vocabulary of
# statistics per segment × channel. Every result carries the stream's coverage block.
session_context = session_analysis.session_context
session_structure = session_analysis.session_structure
session_series = session_analysis.session_series
session_stats = session_analysis.session_stats
# The session toolkit II: the shapes a reader takes off a chart, deterministically —
# within-rep kinetics with a printed verdict rule (and, on a rest's HR, what it
# recovered), segment-against-segment (and session-against-session) comparison, and
# the comparable past sessions by structure signature.
session_kinetics = session_analysis.session_kinetics
session_compare = session_analysis.session_compare
session_history = session_analysis.session_history

# Registration order = display order. (name, callable) — name is the tool id.
# The published surface: the core 35, grouped by area, the opening reads first. Every definition
# costs its description and schema in each conversation the athlete's Claude holds, so
# the set is held to a character budget (``traen.app.mcp.budget``, the harness's
# ``mcp-tool-budget``); a tool joins it from ``OPTIONAL_TOOLS`` when a real conversation
# needs one, within that budget.
ALL_TOOLS: list = [
    # the opening reads
    plan_brief,
    athlete_overview,
    # sync and activities
    sync_status,
    sync_now,
    recent_activities,
    activity_detail,
    week_review,
    # load and wellness
    training_load,
    wellness,
    training_forecast,
    # thresholds
    thresholds_state,
    test_review,
    declare_threshold,
    record_estimate,
    # one session, analysed
    session_context,
    session_structure,
    session_stats,
    # many sessions or days at once
    query_training_data,
    # the plan
    plan_items,
    put_plan_items,
    plan_week,
    plan_session,
    plan_audit,
    ask_second_opinion,
    second_opinion,
    put_sessions,
    plan_history,
    plan_revert,
    read_authoring_contract,
    # the athlete's input
    log_activity,
    record_session_report,
    list_interactions,
    create_check_in,
    update_check_in,
    answer_check_in,
]

# Implemented, tested and schema-valid, but unpublished: ``iter_tools`` never yields
# them, so /mcp never publishes one. Enabling one means moving it into ``ALL_TOOLS``.
OPTIONAL_TOOLS: list = [
    # Retired from the published set (WORKLOG D226): the time in zone done reaches every brief and
    # session write (the dose's ``time_in_zone_28d``), and its history query_training_data's ``zones``.
    zone_distribution,
    session_series,
    session_kinetics,
    session_compare,
    session_history,
    benchmarks,
    duration_curve,
    delete_logged_activity,
    set_athlete_timezone,
]

# ``thresholds_state`` is the read tool; publish it as "thresholds".
_TOOL_NAMES = {reads.thresholds: "thresholds"}

# Pure reads: a call changes no stored state.
_READ_ONLY = {
    plan_brief, plan_items, athlete_overview,
    week_review, training_load, zone_distribution, wellness, benchmarks,
    recent_activities, activity_detail, thresholds_state, duration_curve,
    training_forecast,
    sync_status, plan_week, plan_session,
    plan_audit,
    session_context, session_structure, session_series, session_stats,
    session_kinetics, session_compare, session_history,
    plan_history, list_interactions, read_authoring_contract, test_review,
    query_training_data,
}

# The hints /mcp publishes to the athlete's own Claude (``tool_annotations``), which
# decide whether it asks before a call: a read runs freely, a destructive write always
# asks. A write is DESTRUCTIVE unless it is listed here as only adding — a row, a
# revision, a check-in — and never replacing, clearing, closing or superseding what is
# there, so a newly registered write asks until it is shown to be additive. Replacing
# content is destructive even when history makes it recoverable: put_sessions replaces and
# removes sessions, put_plan_items replaces items whole, update_check_in moves or ends
# a check-in, answer_check_in replaces the day's earlier answer, and record_estimate an agent's
# earlier estimate of the day. A second opinion's answer is added after an earlier one, which stays.
_ADDITIVE_WRITES = {
    log_activity, declare_threshold, create_check_in, sync_now, ask_second_opinion, second_opinion,
}
# Writes whose repeat with identical input converges to the same state. A replacement verb
# (put_sessions, put_plan_items) refuses a repeat of its own success as a stale revision (an
# item write's as a stale brief), and log_activity
# with allow_duplicate stores a second activity, so neither may promise a side-effect-free
# retry. A repeated create_check_in returns the check-in the first call made, a repeated
# end keeps the end the first set, a repeated answer or session report writes the values
# already there (as does a repeated estimate), a repeated revert finds the session already restored and cuts no
# revision (a repeated undo of a whole write answers the undo already in force, under the
# write's locks, and writes nothing), a repeated declaration is recognised as a replay, a
# repeated delete finds nothing left to delete, a repeated sync_now pulls nothing new, the same
# question asked again gets the opinion it has, and an answer already recorded is not added twice.
_IDEMPOTENT_WRITES = {
    create_check_in, update_check_in, answer_check_in, record_session_report, plan_revert,
    set_athlete_timezone, declare_threshold, record_estimate, delete_logged_activity, sync_now,
    ask_second_opinion, second_opinion,
}
# Tools that reach outside traen. sync_now alone: it calls Garmin Connect, a third-party
# service traen does not control (its answers, its rate limits, its outages), on the
# athlete's own account. Every other tool reads or writes only the athlete's traen record.
_OPEN_WORLD = {sync_now}


def tool_annotations(fn) -> dict:
    """The MCP behaviour hints for one registered tool, as ``/mcp`` publishes them
    (``traen.app.mcp``): a read is read-only and idempotent; a write says whether it
    is destructive (see ``_ADDITIVE_WRITES``) and idempotent. A tool is open-world when
    it reaches a service outside traen (``_OPEN_WORLD``: ``sync_now``, which pulls from
    the athlete's Garmin Connect account); every other tool stays inside the athlete's
    own traen record. The web push some writes send after they commit (``put_sessions``,
    ``put_plan_items``, ``plan_revert``, ``create_check_in``, ``update_check_in``: ``notify_later``)
    goes to the athlete's own devices through their browser's push service; it changes nothing
    outside traen, so it does not make a tool open-world."""
    open_world = fn in _OPEN_WORLD
    if fn in _READ_ONLY:
        return {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": open_world}
    return {
        "readOnlyHint": False,
        "destructiveHint": fn not in _ADDITIVE_WRITES,
        "idempotentHint": fn in _IDEMPOTENT_WRITES,
        "openWorldHint": open_world,
    }


# Writes: a call changes stored state (or, for sync_now, pulls new state in). Every registered
# tool is in exactly one of ``_READ_ONLY`` and ``_WRITES`` (``tests/traen/app/test_tool_seam.py``),
# so a new tool cannot fall between them; ``is_read_only`` is the one question callers ask.
_WRITES = {
    sync_now, declare_threshold, record_estimate, put_sessions, put_plan_items, plan_revert, log_activity,
    record_session_report, create_check_in, update_check_in, answer_check_in, delete_logged_activity,
    set_athlete_timezone, ask_second_opinion, second_opinion,
}


def is_read_only(fn) -> bool:
    """Whether a registered tool only reads: what ``traen tool`` may run (``_READ_ONLY``)."""
    return fn in _READ_ONLY


def tool_name(fn) -> str:
    """The id a tool is published under: its callable's name, unless ``_TOOL_NAMES``
    renames it."""
    return _TOOL_NAMES.get(fn) or fn.__name__


def iter_tools():
    """Yield ``(tool_name, callable)`` for every published tool — the one shared surface,
    which ``traen.app.mcp.toolspec.build_specs`` builds ``/mcp``'s handlers from."""
    for fn in ALL_TOOLS:
        yield (tool_name(fn), fn)


def iter_optional_tools():
    """Yield ``(tool_name, callable)`` for every optional tool: implemented and valid,
    never published (``OPTIONAL_TOOLS``)."""
    for fn in OPTIONAL_TOOLS:
        yield (tool_name(fn), fn)
