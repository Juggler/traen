"""Read tools — the athlete's training state, agent-optimized (step 3b).

Each mirrors a `traen` read command's core call, returns the same agent view the
CLI `--json` emits, and enters through ``traen.app.tools.entry`` so RLS scopes it.

Signatures carry the full input contract (Literal vocabularies, bounds, per-
parameter descriptions) — ``traen.app.mcp.toolspec`` publishes them as the tool
schema, so an agent discovers valid values without failing first.
"""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING, Annotated, Literal, get_args

import structlog
from pydantic import Field, WithJsonSchema

from traen.app.tools.entry import tool_entry
from traen.enums import SportName, SportWord
from traen.output import tsv_table
from traen.plan.dates import monday_of
from traen.refusal import Refused
from traen.schemas.plan_sessions import PlanDraft

if TYPE_CHECKING:
    from traen.plan.items_read import IllnessWindow

log = structlog.get_logger(__name__)

_GRANULARITIES = ("day", "week", "month")


def _anchor_horizon(day: dt.date) -> dt.datetime:
    """The athlete-local ``day``, as the naive-UTC instant that ENDS it — what a
    pipeline horizon over ``started_at`` must actually bind.

    The threshold pipeline's ``as_of`` is a filter bound compared against
    ``UTCDateTime`` columns (naive UTC, #209), while the day handed to it here is
    a day on the ATHLETE'S calendar. ``normalise_as_of`` bridges a bare date by
    stamping ``time.max`` onto it, which reads that local day-number as a UTC
    one: for a NEGATIVE offset that lands the horizon |offset| hours before the
    athlete's local midnight, so an anchor derived from their own evening session
    is invisible until the next UTC day (America/New_York: every read between
    20:00 and midnight local). Converting through the zone puts the bound where
    the athlete's day actually ends, on either side of UTC and across a DST
    change, because each date converts with its own offset."""
    from traen.timezone import utc_bounds_for_local_days

    _, upper = utc_bounds_for_local_days(day, day)
    # Aware UTC in, naive UTC out — the shape `normalise_as_of` passes through
    # untouched and the columns compare against.
    return upper.replace(tzinfo=None)


def _anchor_as_of(when: dt.date, today: dt.date) -> str:
    """How the anchorless line dates itself. The anchor state is a snapshot at
    one day's scoring horizon (E-S185), never a property of the window's rows — a
    transform selects each activity's anchors as of its OWN day — so the line says
    which instant it speaks for: the start of today, or of a closed week's last day.
    A first test today is not in it, though ``thresholds`` already shows it."""
    return "as of the start of today" if when >= today else f"as of the start of {when.isoformat()}"


def _periods_covering(days: int, granularity: str, today: dt.date) -> int:
    """How many calendar periods, the running one included, ``training_load`` needs so
    its window holds the ``days`` whole days before ``today`` — rounded up to whole
    periods, with today's partial day on top.

    The rows are calendar periods ending with the running one, so ``days // 7`` weeks
    was ONE week for ``days=7``: on a Monday, a single day of data (BH-76). The window
    now reaches back to ``today - days`` at least: last week and this one on any day."""
    first = today - dt.timedelta(days=days)
    if granularity == "day":
        return days + 1
    if granularity == "week":
        return (monday_of(today) - monday_of(first)).days // 7 + 1
    return (today.year - first.year) * 12 + today.month - first.month + 1


_LOAD_TSV_COLUMNS = [
    ("period", "period"),
    ("load", "load_score"),
    ("hours", "duration_h"),
    ("session_count_per_sport", "session_count_by_sport"),
    ("ctl", "ctl"),
    ("atl", "atl"),
    ("tsb", "tsb"),
    ("monotony", "monotony"),
    ("strain", "strain"),
    ("session_intent_distribution", "session_count_by_intent"),
]

_ACTIVITY_TSV_COLUMNS = [
    # The durable handle, and the only one: every activity read and write takes it,
    # and it survives a retransform. The analytics row's id, which every transform
    # re-mints, is published by no tool (activity_detail stopped echoing it with the
    # toolkit evaluation's #1); only the CLI prints it.
    "activity_key",
    "date",
    "start",
    "sport",
    "title",
    "session_id",
    "duration_min",
    "distance_km",
    "load_score",
    "data_tier",
    "intervals",
    "rpe",
    "rpe_source",
    "has_notes",
    "may_double_count",
    "hr_sensor",
]

Sport = SportWord
ActivitySport = SportName
WellnessMetricName = Literal[
    "overnight_hrv",
    "hrv_7day_avg",
    "resting_hr",
    "sleep_duration",
    "sleep_efficiency",
    "sleep_score",
    "stress_score",
    "body_battery_high",
    "body_battery_low",
    "weight",
    "endurance_score",
]


def _filter(schema: dict, description: str) -> WithJsonSchema:
    """One of recent_activities' optional filters as ``/mcp`` publishes it: one object of its
    plain type, without null, as every optional top-level parameter defaulting to None is
    published (``toolspec._omitted_not_null``, WORKLOG D203): an explicit null and an omitted
    filter make the same call. The annotation's own type validates the call, and still takes
    an explicit null. The
    description goes inside: beside ``WithJsonSchema``, a ``Field`` description reaches the
    tool's input model but not Pydantic's own rendering of the signature, which
    ``test_tool_contract`` holds the two to."""
    return WithJsonSchema({**schema, "description": description})


# What the published description leaves to the payload, which states it where it applies:
#
# - The order (D245): week and dates, totals, execution_flags, efficiency, wellness_flags,
#   illnesses, then planned, then days (`_in_review_order`), detail or not: what comes first
#   draws a reader's attention (E-A44, E-A106).
# - Activities are named by their durable `activity_key` and planned sessions by their
#   `s_` id; the transient ActivityResult id is not published (`WeekSummary.review_view`).
#   Each planned session is listed once, with its effective intensity (easy, quality, hard:
#   `plan.validation.effective_intensity`) and its status off the execution report, partial
#   or modified as every screen shows it, detail or not (D297).
# - Each run, ride and swim carries, only when present, its own time in zone on its one basis
#   (as the per-sport column prints it), the athlete's rpe and feel (`efficiency.resolve_effort`:
#   the record, a self-report's log, the watch), `hr_sensor` (`wrist` for wrist optical HR; the
#   minutes a run's strap measured, when too few for an average) and
#   `hr_finding`, the HR detector's stored findings with their minutes
#   (`traen.coach.week_sports.session_facts`, D245). Facts, no verdict (E-S187).
# - efficiency: EF against a trailing 8-week baseline over steady aerobic sessions only
#   (continuous, >= 30 min, aerobic band; fewer than 3 on a side reads
#   insufficient_steady_sessions; higher, lower or stable, each side's RPE, feel, ratio and
#   minutes beside it), the 21-day RPE-vs-output trend (overreach reads above_expected,
#   headroom below_expected; both need corroboration), and the easy runs' HR at pace to the
#   week's end (`traen.analytics.hr_at_pace`, D235) when a side holds an easy run, none for a
#   week not begun, "could not be read" where its read raised. Each said in the block's
#   `definitions`.
# - execution_flags: the 28-day roll-up (overreach_candidate / headroom_candidate /
#   anchor_stale_low / neutral) with the evidence rows behind each flag.
# - totals.by_sport: one TSV row per sport, planned (the dose's audit: sessions and commitments, load
#   with its bases) beside done (every activity: minutes, load, sessions, distance) and the time in
#   zone through today (`intensity_done`'s one rule), and the time in zone of the sessions done for an
#   easy-intent plan with how many prescribe reps, carry an HR finding or were on a wrist sensor (D245),
#   rehab on its own row, a part whose read did not
#   answer (the read-only role's planned side among them) "not read"; `by_sport_legend` says so once
#   (`traen.coach.week_sports`, D232). It replaced the done totals per sport, which it holds.
#   detail's roll-up keeps the recorded forecasts' planned load, the comparison's own.
# - totals.load_basis_mix: the share of load and the session count per basis.
#   totals.load_basis_note appears when part of the load is on the duration basis (every
#   swim is), a plan's estimate or not derived yet, and says in the same sentence when a
#   sport has no usable anchor, no LTHR for its summary-only sessions, or rests on the
#   pipeline's provisional LTHR.
# - detail=true lays the execution report over the planned sessions
#   (`traen.analytics.execution.with_execution_detail`): deltas, zones, sets and bouts, the
#   prediction and `hr_vs_expected`, the strength and fuelling records and the athlete's own
#   `report` (RPE, feel, notes), and the week's planned-vs-actual roll-up. A strength
#   session's sets and a swim's reps are one line each (D249,
#   `traen.analytics.execution_lines`); activity_detail has every set. The report's separate
#   unplanned list is not repeated; a standing commitment's leg is labelled on its day (the
#   commute stays operator configuration, runbook §1.5).
def week_review(
    iso_week: Annotated[
        str | None,
        Field(description='"YYYY-Www", or "last" for the last complete week. Omit for this week.'),
    ] = None,
    detail: Annotated[
        bool,
        Field(description="true adds each session's planned-vs-done match and the week's roll-up."),
    ] = False,
) -> dict:
    """A week, totals first: per sport planned and done minutes, load, time in zone
    (planned-easy apart), execution_flags, efficiency, wellness flags; each planned session
    once (intensity, status, adherence); each day's activities by activity_key, a run, ride
    or swim with its time in zone, RPE, feel, HR caveats. detail=true adds, for each done
    session, the facts of its key part (key_part) and its assessment, deltas, zones, sets
    and the athlete's report. activity_detail reads one."""
    from traen.analytics.execution import athlete_words, with_execution_detail
    from traen.analytics.execution_flags import build_execution_flags, flags_first_day, illness_reach_start
    from traen.analytics.load_basis import anchorless_note, load_notes_paragraph, provisional_anchor_note
    from traen.analytics.week import activity_keys, current_iso_week, get_week_summary, last_complete_iso_week
    from traen.analytics.wellness_view import METRIC_CFG
    from traen.analytics.zones_view import load_anchor_state, scoring_horizon
    from traen.coach.assessments import assessments_for
    from traen.coach.week_sports import LEGEND as WEEK_SPORTS_LEGEND
    from traen.coach.week_sports import session_facts, week_sports
    from traen.plan.dates import week_span
    from traen.plan.items_read import STORE_NOT_READ, illness_window
    from traen.timezone import athlete_today

    with tool_entry(memo="bounded") as session:
        # WHICH week "this week" is, resolved INSIDE the scope: both helpers
        # anchor on `athlete_today()`, and outside the scope that falls through
        # to the process zone — so a Sunday-evening read for an athlete already
        # into Monday reviewed the week they had just left.
        if iso_week is None:
            iso_week = current_iso_week()
        elif iso_week == "last":
            iso_week = last_complete_iso_week()
        today = athlete_today()
        # The recorded illnesses, read here and handed in (D221): the week's and the 28-day
        # window's wellness references leave their days out, and every evidence row inside one
        # is marked. None on the read-only role, which cannot read the plan store: the review
        # is then the one it always was, and says so. A label that names no week is the
        # summary's own error, raised below.
        try:
            monday, sunday = week_span(iso_week.strip())
        except ValueError:
            illness = None
        else:
            illness = illness_window(session, illness_reach_start(min(sunday, today)), sunday, today=today)
        ill = dict(illness.days) if illness is not None else None
        summary = get_week_summary(session, iso_week, ill_days=ill)
        keys = activity_keys(session, [a.activity_id for day in summary.days for a in day.activities])
        report = _execution_report(session, summary.week, today=today, detail=detail)
        # Each session's own facts (D245): read once for the week, each part in a savepoint.
        facts = session_facts(session, summary, today=today)
        payload = summary.review_view(keys=keys, today=today, report=report, ill_days=ill,
                                      activity_facts=facts.activities, intensities=facts.intensities)
        # The easy runs' HR at pace to the week's end, or today while it runs: tool-layer, as the flags and
        # the anchors below, so the dashboard's week summaries never pay its pipeline read (D235). A week not
        # begun has none: read to today, it would be the weeks before it.
        if summary.start_date <= today:
            payload["efficiency"] = _hr_at_pace(session, payload["efficiency"], as_of=min(summary.end_date, today))
        # Per sport, planned beside done and the time in zone, first in the totals (D232).
        payload["totals"] = {"by_sport": week_sports(session, summary, today=today, facts=facts),
                             "by_sport_legend": WEEK_SPORTS_LEGEND, **payload["totals"]}
        if detail:
            judged = assessments_for(session, {
                r.session_id: keys.get(r.matched_activity_id) for r in report.sessions if r.key_part is not None
            })
            payload = with_execution_detail(payload, report, keys, words=athlete_words(session, report),
                                            assessments={ref: a.view() for ref, a in (judged or {}).items()})
            if judged is None:
                payload["planned"]["assessments_note"] = STORE_NOT_READ
        # Chronic roll-up over the trailing window ending with this week, or today while
        # the week is still running: the builder reads a later day as the athlete's today
        # (BH-22). Tool-layer assembly: the builder reads memoized week summaries.
        payload["execution_flags"] = build_execution_flags(
            session, as_of=summary.end_date, ill_days=ill
        ).agent_view()
        # The illnesses of the week and of the reach the 28-day window's references read, each once.
        payload |= _illnesses(
            illness, flags_first_day(min(summary.end_date, today)), list(METRIC_CFG), summary.end_date, today
        )
        # The anchor state the week's load was costed under (audit §2.5) —
        # tool-layer like the flags above, and as of the same week end, so the
        # dashboard's per-week summaries never pay a pipeline pass each. The
        # CURRENT week's end_date is up to six days ahead, and the pipeline's
        # `as_of` is a horizon, not a label: asking it about next Sunday reads
        # forward. Clamped to the athlete's today, and read at that day's scoring
        # horizon (E-S185), as its own activities were costed: a first pace test
        # today leaves the week's runs, the test among them, costed without it.
        as_of = min(summary.end_date, today)
        anchors = load_anchor_state(session, as_of=scoring_horizon(as_of))
    notes = (
        anchorless_note(
            summary.totals.by_sport, anchors.anchorless, no_lthr=anchors.no_lthr, when=_anchor_as_of(as_of, today)
        ),
        provisional_anchor_note(summary.totals.by_sport, anchors.provisional),
    )
    if any(notes):
        totals = payload["totals"]
        totals["load_basis_note"] = load_notes_paragraph(totals.get("load_basis_note"), *notes)
    return _in_review_order(payload)


#: ``week_review``'s keys in the order it returns them (D245): the week's totals and flags first, then each
#: planned session, then each day. What a reader meets first draws its attention (E-A44, E-A106): the totals
#: used to sit after every day and session. A key not named here keeps its place before ``planned``.
_REVIEW_HEAD = ("week", "start_date", "end_date", "note", "totals", "execution_flags", "efficiency",
                "wellness_flags", "illnesses", "illnesses_note")
_REVIEW_TAIL = ("planned", "days")


def _in_review_order(payload: dict) -> dict:
    """``payload`` with its keys in :data:`_REVIEW_HEAD` order, the rest, then :data:`_REVIEW_TAIL`."""
    named = (*_REVIEW_HEAD, *_REVIEW_TAIL)
    order = [*_REVIEW_HEAD, *(k for k in payload if k not in named), *_REVIEW_TAIL]
    return {k: payload[k] for k in order if k in payload}


def _hr_at_pace(session, efficiency: dict | None, *, as_of: dt.date) -> dict | None:
    """``efficiency`` with the easy runs' HR at pace to ``as_of`` (:func:`_with_hr_at_pace`), read in a savepoint:
    a read that raises, a database error too, costs this line alone, which says so (``hr_at_pace.UNREADABLE``),
    its exception logged by type alone (its text can quote stored content), as ``week_sports``' parts are."""
    from traen.analytics.hr_at_pace import UNREADABLE, read_hr_at_pace

    try:
        with session.begin_nested():
            reading = read_hr_at_pace(session, as_of=as_of)
    except Exception as exc:  # noqa: BLE001 - week_review stands without this line
        log.warning("week_review hr at pace read failed", error_type=type(exc).__name__)
        return {**(efficiency or {}), "hr_at_pace": UNREADABLE}
    return _with_hr_at_pace(efficiency, reading)


def _with_hr_at_pace(efficiency: dict | None, reading) -> dict | None:
    """``week_review``'s efficiency block with the easy runs' HR at pace and its definition, when a side holds
    an easy run (``hr_at_pace.hr_at_pace_text``, ``DEFINITION``); the block unchanged otherwise, None staying
    None (nothing derivable)."""
    from traen.analytics.hr_at_pace import DEFINITION, hr_at_pace_text

    if reading is None or not (reading.current.runs or reading.reference.runs):
        return efficiency
    block = dict(efficiency or {})
    block["hr_at_pace"] = hr_at_pace_text(reading)
    block["definitions"] = {**block.get("definitions", {}), "hr_at_pace": DEFINITION}
    return block


def _execution_report(session, iso_week: str, *, today: dt.date, detail: bool):
    """``iso_week``'s execution report, read as of the athlete's ``today``: each matched
    session judged on the anchors and zones in force on its own day, as
    ``session_structure`` and the activity page judge it (bug hunt BH-24). Every review
    takes its sessions' adherence from it; ``detail`` builds it whole, with a missed or
    coming session read on today's anchors, the reading the ``plan_compare`` tool pinned
    before it merged into ``week_review`` (``builtin_reads.plan_compare``), and laid over
    the review (``with_execution_detail``). The report itself is the core of the
    dashboard's too."""
    from traen.analytics.execution import build_week_execution_report, week_summary_report
    from traen.analytics.zones_view import build_threshold_dict, get_current_training_zones, to_resolver_dict
    from traen.interactions.store import latest_comments

    if not detail:
        # The summary report: the live adherence of each matched session, nothing read for the
        # rest; the one build the flags behind the review read too.
        return week_summary_report(session, iso_week, as_of=today)
    return build_week_execution_report(
        session,
        iso_week,
        as_of=today,
        metrics=build_threshold_dict(session, as_of=today),
        zone_sets=to_resolver_dict(get_current_training_zones(session, as_of=today)),
        comments=latest_comments,
    )


# Every row is aggregated over a calendar period but modelled through today: the newest
# week or month is normally still running, so `partial_period` names it and how deep its
# evidence goes (`observed_through`, `observed_days` of `period_days`). A part-week is a
# smaller sample, not a lighter week. `coverage` is a different claim: how many periods hold
# any activity at all.
#
# load_basis_mix is the share of load and the session count per basis (power = NP/FTP,
# power_curve = NP over the FTP the power curve settled,
# hr = HR TRIMP, pace = run speed/threshold speed, css = a swim on the retired pace rule, rpe /
# planned / explicit = the self-report ladder, duration = a flat per-hour rate: every swim, and
# a session with nothing measured, not_derived = transformed before the basis existed).
# `notes` says in words when a share is on the duration basis or not derived yet.
#
# `anchors` (the toolkit evaluation's item 9): for each sport in the window, each anchor its
# load can be scored on (bike ftp and lthr_bike, run threshold_pace and lthr_run), and a swim's
# css, said to be no load anchor, with its one status today (``threshold_state.status``:
# current, provisional, stale,
# unsupported — the word thresholds, plan_audit, training_forecast and athlete_overview state
# it in) and what the load model does with it (``status.LOAD_USE``, from the sync transform's
# own anchor set): a stale test it still scores with says so ("load uses it as a fallback"),
# and a sport with no anchor at all says its load is duration-based. A transform costs each
# activity against the anchors of ITS OWN day, so older rows in the window may have been
# costed under another anchor state: the statement is today's. Such a window's CTL is not a
# measured load where the basis mix says duration.
def training_load(
    days: Annotated[int, Field(ge=1, le=730, description="Lookback in days.")] = 90,
    granularity: Annotated[
        Literal["day", "week", "month"],
        Field(description="Row period. Elapsed weekly rows add monotony and strain."),
    ] = "week",
    sports: Annotated[
        list[ActivitySport] | None,
        Field(description="Only these sports, in every column. Omit for all."),
    ] = None,
) -> dict:
    """CTL, ATL, TSB, monotony and strain per period, newest first, as a table with a
    definitions block. The newest period is usually still running
    (`partial_period`). `load_basis_mix`, `notes` and `anchors` (each load anchor's status
    and what the load does with it) say how much of the load is measured. Model outputs for
    context, never readiness thresholds on their own."""
    from traen.analytics.load import get_load_history
    from traen.analytics.threshold_state.status import anchor_statuses
    from traen.analytics.zones_view import transform_anchors
    from traen.timezone import athlete_today

    if granularity not in _GRANULARITIES:  # direct-call guard; the schema enforces it on the wire
        raise Refused(f"unknown granularity {granularity!r} (choose day, week, or month)")
    # One request memo: the anchor status and the transform's anchor set are four pipeline
    # passes over one horizon, now (today's own activities in), so they share their candidate
    # reads and their workout scans, and a test done today is in both: its status and what the
    # next session's load does with it. A session already stored today was scored before it (E-S185).
    with tool_entry(memo="whole") as session:
        periods = _periods_covering(days, granularity, athlete_today())
        result = get_load_history(session, granularity=granularity, periods=periods, sports=sports)
        if result is not None:
            # The window ends today, so this is the pipeline's day-granular as_of: the
            # threshold now, which the next session is scored on.
            horizon = _anchor_horizon(athlete_today())
            statuses = anchor_statuses(session, as_of=horizon)
            scored_with = transform_anchors(session, as_of=horizon)
    columns = [output for _, output in _LOAD_TSV_COLUMNS]
    if result is None:
        return {"rows": tsv_table([], columns=columns), "note": "no activities in the requested window"}
    payload = result.agent_view()
    payload["rows"] = tsv_table(
        [{output: row.get(source) for source, output in _LOAD_TSV_COLUMNS} for row in payload["rows"]],
        columns=columns,
    )
    # The window's sports, as the rows saw them (LOAD_COLUMNS' own key — the
    # TSV column is renamed on the way out).
    present = {sport for row in result.rows for sport in (row.get("session_count_per_sport") or {})}
    anchors = _load_anchor_uses(present, statuses, scored_with)
    if anchors:
        payload["anchors"] = anchors
    return payload


def _load_anchor_uses(present, statuses, scored_with) -> list[dict]:
    """Each load anchor of the window's sports, as ``training_load`` states it: the anchor's
    one status and what the load does with it (``status.LOAD_USE``, read off the transform's
    own anchor set ``scored_with``)."""
    from traen.analytics.threshold_state.status import LOAD_USE, SWIM_LOAD_USE
    from traen.analytics.zones_view import RESOLVER_TO_ANCHOR, SESSION_ANCHOR_FIELDS_BY_SPORT

    uses: list[dict] = []
    for sport in ("bike", "run", "swim"):
        if sport not in present:
            continue
        fields = SESSION_ANCHOR_FIELDS_BY_SPORT[sport]
        anchorless = not any(field in scored_with for field in fields)
        for field in fields:
            standing = statuses.get(RESOLVER_TO_ANCHOR[field][1])
            if standing is None:
                continue
            transform = scored_with.get(field)
            use = LOAD_USE[transform.status if transform is not None else None]
            if sport == "swim":
                use = SWIM_LOAD_USE
            elif anchorless:
                use += f"; no {sport} anchor scores load, so {sport} load is duration-based"
            uses.append(standing.use(use).model_dump(mode="json", exclude_none=True))
    return uses


def zone_distribution(
    lookback: Annotated[
        int,
        Field(ge=1, le=52, description="Periods to cover: 8 with week is 8 weeks, with month 8 months."),
    ] = 8,
    aggregation: Annotated[Literal["week", "month"], Field(description="Period size.")] = "week",
    sports: Annotated[list[ActivitySport] | None, Field(description="Only these sports. Omit for all.")] = None,
) -> dict:
    """Executed intensity by sport: HR-zone and power-zone minutes per week or month,
    with session-intent counts. How easy or hard the training actually was; it reads no
    plan."""
    from traen.analytics.distribution import get_training_distribution

    with tool_entry(memo="bounded") as session:
        result = get_training_distribution(session, sports=sports, lookback=lookback, aggregation=aggregation)
    return result.agent_view() if result else {"periods": [], "note": "no activities in the requested window"}


# `hrv_trend` is the HRV signal: the 7-day ln-HRV trend against a non-overlapping prior
# 28-day reference. A read that names no metric reads the overnight readings and weight
# (`wellness_view.DEFAULT_METRICS`, D234); Garmin's composites are served when named, and
# its `hrv_7day_avg` row (the figure on the athlete's watch) is context for what they saw,
# never a second HRV signal. `flags` holds multi-night readings alone: each persistent
# channel's 7-day mean beyond its band against the 28 nights before its seven (one night
# never flags, E-S218). The second signal a candidate needs comes from another source than
# the overnight recording: HRV and resting HR are one recording (E-S183, E-S215).
# `unobserved` is each hole's RECORDED sync reason (not worn / worn, no signal / not
# available in source / unknown): what the sync wrote, never a fact about the athlete.
# `illnesses` (after the readings, also when the window has none) lists each recorded
# illness falling in the window or in the reach its 28-day references read, which leave its
# days out (`wellness_view.reference_reach`), by id, first and last day, no text: what keeps
# a recently closed illness visible after the brief drops it (D221). Each detail day inside
# one carries its `illness_id`. On a role that cannot read the plan store it is empty and
# `illnesses_note` says so (`_illnesses`).
def wellness(
    days: Annotated[int, Field(ge=1, le=365, description="Lookback in days.")] = 28,
    metrics: Annotated[
        list[WellnessMetricName] | None, Field(description="Only these metrics.")
    ] = None,
    detail: Annotated[
        bool,
        Field(description="true: every day's values and baselines instead of the summary."),
    ] = False,
) -> dict:
    """HRV, resting HR, sleep and weight against the athlete's own baselines; name other metrics in
    `metrics`. Returns the 7-day HRV trend against the 28 days before it, a row per metric, and flags on
    7-day means. An HRV state of concern_candidate or alarm_candidate is not a finding yet: it needs a
    second sign from another source, such as sessions, feel or check-ins. Resting HR does not count, because
    it comes from the same night's recording. `unobserved` explains gaps."""
    from traen.analytics.wellness_view import DEFAULT_METRICS, context_days, get_wellness_view
    from traen.plan.items_read import illness_window
    from traen.timezone import athlete_today

    with tool_entry() as session:
        today = athlete_today()
        first = today - dt.timedelta(days=days - 1)
        names = list(metrics) if metrics else [m.value for m in DEFAULT_METRICS]
        # The recorded illnesses over the window and the reach its references read (D221), handed
        # in: None on the read-only role, which cannot read the plan store.
        illness = illness_window(session, first - dt.timedelta(days=context_days(names, ill=True)), today, today=today)
        result = get_wellness_view(
            session, days=days, metrics=metrics, today=today, ill_days=dict(illness.days) if illness else None,
        )
    if not result:
        payload: dict = {"days": days, "note": "no wellness observations in the window"}
    else:
        payload = result.agent_view() if detail else result.summary_view()
    return payload | _illnesses(illness, first, names, today, today)


def _illnesses(
    illness: IllnessWindow | None, first: dt.date, metrics: list[str], end: dt.date, today: dt.date,
) -> dict:
    """The ``illnesses`` a wellness read answers with (``wellness``, ``week_review``): each recorded
    illness, once, from the oldest day the 28-day references of ``metrics`` over a window from
    ``first`` may read (``wellness_view.reference_reach``) through ``end``. A list always: on a role
    that cannot read the plan store it is empty and ``illnesses_note`` says illness was not read,
    never that there was none."""
    from traen.analytics.wellness_view import reference_reach
    from traen.plan.items_read import STORE_NOT_READ

    if illness is None:
        return {"illnesses": [], "illnesses_note": STORE_NOT_READ}
    return {"illnesses": illness.listed(reference_reach(first, metrics, illness.days.keys()), end, today)}


# Needs intent-classified sessions (the sync transform classifies them against the
# sport's anchors): `notes` says when the sport has no usable anchor, which is why
# nothing was classified, no LTHR, which leaves its summary-only sessions unclassified, or
# when its intents rest on the pipeline's provisional LTHR. That explains the stored
# classification, so it is read at today's scoring horizon (E-S185), as today's own
# activities were classified: a first test today leaves every stored session, the test
# among them, classified without it.
def benchmarks(
    sport: Annotated[Sport, Field(description="The sport to profile.")],
) -> dict:
    """Typical outputs per training intent (recovery, endurance, tempo, threshold, vo2max,
    sprint): median power, pace and HR with quartiles, count, confidence and recency.
    Answers whether today's number is normal for this athlete."""
    from traen.analytics.benchmarks import get_benchmarks
    from traen.analytics.load_basis import anchorless_note, provisional_anchor_note
    from traen.analytics.zones_view import load_anchor_state, scoring_horizon
    from traen.timezone import athlete_today

    with tool_entry(memo="bounded") as session:
        payload = get_benchmarks(session, sport=sport).agent_view()
        today = athlete_today()
        anchors = load_anchor_state(session, as_of=scoring_horizon(today))
    added = [
        note
        for note in (
            anchorless_note([sport], anchors.anchorless, no_lthr=anchors.no_lthr, when=_anchor_as_of(today, today)),
            provisional_anchor_note([sport], anchors.provisional),
        )
        if note is not None
    ]
    if added:
        payload["notes"] = [*payload.get("notes", []), *added]
    return payload


# `activity_key` is a Garmin activity id or a `man_…` key: the handle every activity read and
# write takes, and the one that survives a retransform. `date` is the session's day on the
# ATHLETE'S calendar (the one week_review, the load days and plan matching use), not the UTC
# date of its start, and `start` its start on that clock (HH:MM), blank for a self-report
# given no clock time. `session_id` is the planned session the row completes, by the
# completion rule as week_review applies it, one ISO week at a time (D263: the stored link,
# else the same-day inference; D276), blank when it completes none. `rpe` is 1-10, from the
# first of the athlete's post-session record (`rpe_source` athlete), a self-reported
# activity's own log, also as carried onto the recording that superseded it while no record
# exists (athlete_log), and the watch's prompt (watch) — `efficiency.resolve_effort`;
# `has_notes` is set by notes on the row or in the record. `may_double_count` is the
# activity_key of the row this one may count twice with: a self-report and a watch recording
# of its sport that both stand, because nothing said they were one session (WP8's
# supersession rule); both rows name each other, and sync_status's MANUAL_OVERLAP_KEPT lists
# the recent pairs to ask the athlete about. Blank on every other row. `hr_sensor` is
# paired_sensor / wrist_optical / unknown / unclassified, blank only without heart rate;
# `hr_sensor_note` appears when more than one sensor is listed, because their HR readings are
# not interchangeable (gap 8).
#
# The filters (the toolkit evaluation's gap: finding a 19 August FTP test took 130 rows) run in
# the query, before `limit`, and combine: `since` / `until` are days on the athlete's calendar,
# inclusive (the days the `date` column prints), `sport` the sport words the table prints, and
# `title` a case-insensitive part of the title, its % and _ matched as written.
def recent_activities(
    limit: Annotated[int, Field(ge=1, le=200, description="Rows, newest first.")] = 20,
    since: Annotated[dt.date | None, _filter({"format": "date", "type": "string"}, "From this day.")] = None,
    until: Annotated[dt.date | None, _filter({"format": "date", "type": "string"}, "To this day.")] = None,
    sport: Annotated[
        ActivitySport | None,
        _filter({"enum": [*get_args(ActivitySport)], "type": "string"}, "Only this sport."),
    ] = None,
    title: Annotated[str | None, _filter({"type": "string"}, "Part of the title, any case.")] = None,
) -> dict:
    """The athlete's activities as a table, newest first: activity_key (the handle the other
    activity tools take; activity_detail reads one), local date and start, sport, title, session_id
    (the planned session it completed), minutes, km, load, rpe, has_notes and may_double_count.
    since and until are the athlete's days, inclusive. `hr_sensor_note` appears when rows used HR
    sensors that are not comparable."""
    from traen.analytics.activity_view import hr_sensor_note, list_recent_activities

    if since is not None and until is not None and since > until:
        raise Refused(f"since {since.isoformat()} is after until {until.isoformat()}: no day is in between")
    # Under one memo, its reads bounded: the session column hands the completion rule one ISO week at a
    # time, and each week with an activity left to infer reads the standing commitments, once here.
    with tool_entry(memo="bounded") as session:
        rows = list_recent_activities(session, limit, since=since, until=until, sport=sport, title=title)
    table_rows = [
        {
            "activity_key": row.activity_key,
            "date": row.date,
            "start": row.start,
            "sport": row.sport,
            "title": row.title,
            "session_id": row.session_id,
            "duration_min": row.minutes,
            "distance_km": row.km,
            "load_score": row.load,
            "data_tier": row.tier,
            "intervals": row.intervals,
            # 3, not 3.0: the scale is 1-10 and a whole rating reads as one.
            "rpe": f"{row.rpe:g}" if row.rpe is not None else None,
            "rpe_source": row.rpe_source,
            "has_notes": row.has_notes or "",
            "may_double_count": row.may_double_count,
            "hr_sensor": (
                (row.hr_source.value if row.hr_source else "unclassified")
                if row.has_hr else ""
            ),
        }
        for row in rows
    ]
    out = {"activities": tsv_table(table_rows, columns=_ACTIVITY_TSV_COLUMNS)}
    # Only when it says something — see hr_source_mix. This is the sentence that
    # stops a cross-session HR comparison being made silently (gap 8).
    if (note := hr_sensor_note(rows)) is not None:
        out["hr_sensor_note"] = note
    return out


# What the published description leaves to the payload, field by field:
#
# - `lengths`: a pool swim's FIT lengths (`length` swum, `length_idle` rest at the wall),
#   the rows that make a rep addressable when the swim has one lap.
# - `stream`: for every channel the 5 s stream can carry, whether it is present, derived at
#   read, carried_empty or not_carried. not_carried means no sensor, not zero.
# - The athlete's ratings: `rpe` 1-10 and `feel` 1-5, each with its source (athlete = the
#   post-session record, athlete_log = a self-reported activity's own log, carried onto
#   the recording that superseded it while no record exists, watch = the watch's prompt;
#   `efficiency.resolve_effort`), and `watch_rpe` beside `rpe` when the
#   watch said something else. The raw device encodings (workout_rpe 10-100, feel 0-100)
#   are not served. `pace_unit` is the unit of every lap `avg_pace`.
# - efficiency: EF on the basis `ef_basis` names (a ride's weighted power, a run's
#   grade-adjusted speed when Garmin stored one, else raw speed over moving time), with
#   ef_trend_eligible (whether week_review's trend uses this session: one continuous
#   effort, >= 30 min, aerobic band); hr_pace_decoupling only for one continuous run
#   (speed_hr, grade-blind: read grade_context) or ride (power_hr), and a ride figure
#   without a basis is a pre-change value, retransform pending; rpe_delta is reported
#   minus expected effort, positive overreach-side, negative headroom-side, and present only
#   on an NP ratio (`efficiency.intensity_ratio_basis`, E-S168): not on average power, HR, a
#   run's speed ratio or an unknown basis.
# - `planned_session`: the planned session the activity completed (`activity_view._planned_session`,
#   D276), by the matching week_review reads: its id, day, title and purpose, the status ladder's
#   word (completed, partial or modified), and the duration delta and flags of its report; the
#   comparator's score and verdict are `interval_adherence`'s. Absent when it completed none.
# - Interval adherence compares each bout on the anchor its prescription names, and only
#   where the plan prescribed repetitions to count (two or more work steps, a repeat, or a
#   declared test); its `_pct` deltas are percents (5.0 is 5 % over). One continuous
#   effort reads applicable=false / continuous_prescription, a statement and not missing
#   data. A declared graded test is judged stage by stage on the activity's own laps.
# - load_basis: power (NP/FTP), power_curve (NP over the FTP the power curve settled, D311), hr (HR TRIMP),
#   pace (run speed/threshold speed;
#   load_basis_note says when Garmin's grade-adjusted speed was the input), css (a swim on
#   the retired pace rule), rpe / planned / explicit (self-report), duration (a flat per-hour
#   rate: every swim, and a fallback elsewhere); absent is not derived yet. A run is scored
#   pace-first; hr_load_score is its HR load beside it, never in CTL, and run_load_gap reads the two against each other.
#   hr_load_model names the TRIMP behind any HR figure (1 h at LTHR = 100).
# - intensity_ratio is whole-session, warm-up included; session_intent.work_intensity_ratio
#   is the main set's, and session_intent.label_source names the reader that gave the label.
# - One handle and one load (the toolkit evaluation's #1 and #6, `activity_view.published_detail`):
#   `activity_key` is the only identifier served, never the analytics row's uuid; `load` is
#   traen's load and `zone_distribution` / `power_zone_distribution` its zones, with Garmin's
#   own training load and time in its own zones left out (they stay stored, and the dashboard
#   shows them). Garmin's training effect has no traen counterpart and is served as
#   `garmin_training_effect` (aerobic, anaerobic, label and the two messages).
def activity_detail(
    activity_key: Annotated[
        str,
        Field(description="The activity_key from recent_activities or week_review."),
    ],
) -> dict:
    """What was measured in one activity. Start here for a question about how one session went: zones,
    intervals and adherence to its planned session (`planned_session`, with the facts of its key part and
    its assessment), efficiency (EF, heart-rate drift as
    decoupling, rpe_delta), load and its basis, Garmin's summary stats, laps (`splits`), pool lengths, a
    run's shoe, the athlete's RPE and notes, and stream channels (`stream`: not_carried means no sensor). An
    absent field was not observed or not derived."""
    from traen.analytics.session_analysis.builtin_reads import activity_detail as read_detail
    from traen.coach.assessments import assessments_for
    from traen.plan.items_read import STORE_NOT_READ

    # Under one memo, its reads bounded: the adherence reads the week's matching and the day's anchors.
    with tool_entry(memo="bounded") as session:
        # The CLI keeps an explicit-null, fixed-shape contract, while this surface
        # serves presence = observed / derived.
        detail = read_detail(session, activity_key=activity_key)
        planned = detail.get("planned_session")
        if planned is not None:
            judged = assessments_for(session, {planned["session_id"]: detail["activity_key"]})
            if judged is None:
                planned["assessment_note"] = STORE_NOT_READ
            elif planned["session_id"] in judged:
                planned["assessment"] = judged[planned["session_id"]].view()
    return detail


def thresholds(
    sport: Annotated[Sport | None, Field(description="bike, run or swim; omit for all three.")] = None,
) -> dict:
    """Actions due (retest, promote, data gap); the zones a session target names, with bounds
    and, for bike and run, where a current LT1 sits; each threshold anchor's status (current,
    provisional, stale, unsupported), value, source, confidence, repeat_error and whether it
    sets zones. `ai_estimates` is what AI agents estimated last (each number the median of their
    week), beside the day of the latest real test: they are not tests and set nothing. Read it
    before writing intensity targets. declare_threshold records a new value (test_review first
    for a recorded test)."""
    # Never assume a threshold: this is the one read of the selection pipeline's answer, in
    # the order of use (WORKLOG D247): what is due, the zones a target names, then the anchors.
    # `status` is the anchor's one status (``threshold_state.status``), from the targeting pass
    # and the stale-inclusive one below, the same word training_load, plan_audit,
    # training_forecast and athlete_overview state it in; a stale anchor's row names the stale
    # evidence and sets nothing. Anchors and sports are the plan's words (lthr_bike, bike).
    # `zones` is the SERVED zone system — the names put_sessions validates a target's zone
    # against (TARGET_ZONE_UNKNOWN) and the bounds its minutes and load are derived from,
    # through zones_view — never the pipeline's own zone schemas, whose names differ.
    # A bike or run system names a current LT1 (`lt1`) with its source and the heart rate of the
    # stage it was declared from (`analytics.lt1_stage`), beside the zones and never a bound of
    # them. `repeat_error: unmeasured` stands where no measured test-retest error exists; only a
    # measured one earns a `measurement` line (`view._measurement_block`).
    # `actions` are the pipeline's action flags, which it always computed and this read
    # used to drop; `hold_anchor` is left out because it asks for nothing. The three
    # pipeline passes share one request memo, so the candidate reads and the 90-day
    # workout scan run once.
    # `ai_estimates` stands last and apart (`analytics.ai_estimates`, WORKLOG D318).
    from traen.analytics.ai_estimates import POINTS, latest_estimates
    from traen.analytics.lt1_stage import stage_hr
    from traen.analytics.threshold_state.models import AnchorStatus
    from traen.analytics.threshold_state.service import get_threshold_state
    from traen.analytics.threshold_state.status import standings as anchor_standings
    from traen.analytics.threshold_state.view import LT1_OF, action_flag_rows, served_zone_rows
    from traen.analytics.threshold_state.view import agent_view as threshold_agent_view
    from traen.analytics.threshold_state.vocabulary import SPORT_WORDS, sport_for
    from traen.analytics.zones_view import get_current_training_zones, normalise_as_of

    if sport is not None and sport not in SPORT_WORDS.values():  # direct-call guard
        raise Refused(f"unknown sport {sport!r} (choose bike, run, or swim)")
    sports_filter = [sport_for(sport)] if sport else None
    lt1_ids = [lt1 for lt1, _ in LT1_OF.values()]

    with tool_entry(memo="bounded") as session:
        # End of today, the same day-granular `as_of` every other consumer of the
        # pipeline gets (zones_view, the CLI, the dashboard). A bare `datetime.now()`
        # was a microsecond-unique memo key: the request memo's (sport, as_of) entries
        # for the stored-candidate read and the 90-day workout scan could never hit.
        as_of = normalise_as_of(None)
        result = get_threshold_state(
            sports=sports_filter,
            anchor_ids=None,
            anchor_families=None,
            as_of=as_of,
            # Candidates feed the view's `newer_candidates` transparency notes
            # (a fresher non-selected value must never vanish silently); the
            # view emits only newer-than-selected ones, so the cost is tiny.
            include_candidates=True,
            max_candidates_per_anchor=5,
            include_stale_candidates=False,
            session=session,
        )
        # An anchor whose best evidence has gone stale leaves the read above (unsupported, or
        # provisional on a bare number), and with it the retest it is due; this pass finds
        # those (`action_flag_rows`) and is the stale half of every anchor's status.
        stale = get_threshold_state(
            sports=sports_filter,
            anchor_ids=None,
            anchor_families=None,
            as_of=as_of,
            include_candidates=False,
            max_candidates_per_anchor=5,
            include_stale_candidates=True,
            session=session,
            include_execution_flags=False,
        )
        # The same instant, not a second `normalise_as_of(None)`: across the athlete's
        # midnight the two would bound two different days.
        served = get_current_training_zones(session, sport=sport, as_of=as_of)
        standings = anchor_standings(result, stale)
        # A current LT1's stage heart rate, off its talk test's own laps (D247).
        stage = {
            anchor_id: stage_hr(session, anchor_id, standing.anchor.value, standing.anchor.source_date,
                                standing.anchor.protocol_id)
            for anchor_id in lt1_ids
            if (standing := standings.get(anchor_id)) is not None and standing.status is AnchorStatus.CURRENT
            and standing.anchor is not None
        }
        estimated = {word: view for word in ([sport] if sport else SPORT_WORDS.values()) if word in POINTS
                     and (view := latest_estimates(session, word, as_of)) is not None}
    actions = action_flag_rows(result, stale)
    return {
        **({"actions": actions} if actions else {}),
        "zones": served_zone_rows(served, [sport] if sport else list(SPORT_WORDS.values()), standings, stage),
        **threshold_agent_view(result, standings),
        **({"ai_estimates": estimated} if estimated else {}),
    }


def duration_curve(
    sport: Annotated[
        Literal["bike", "run"],
        Field(description="bike (power over durations) or run (time over distances). No swim."),
    ],
    lookback_weeks: Annotated[int, Field(ge=1, le=104, description="Weeks of history to scan.")] = 12,
) -> dict:
    """Best observed efforts at standard anchors (bike: 5 s to 60 min power; run: 400 m to
    10 km time), as a table with the date of each. Observed maxima for setting interval
    targets and reading fitness trends, not modelled capabilities."""
    from traen.analytics.duration_curve import get_duration_curve

    if sport not in ("bike", "run"):  # direct-call guard
        raise Refused(f"unknown sport {sport!r} (choose bike or run; swim is not supported)")
    with tool_entry() as session:
        result = get_duration_curve(session, sport=sport, lookback_weeks=lookback_weeks)
    return result.agent_view() if result else {"sport": sport, "rows": "", "note": "no peak-effort data in the window"}


# Read before trusting an empty-looking window: it tells "the athlete did nothing" from
# "the data never arrived". `ok` is sync health only (the toolkit evaluation's #10,
# `sync_health.ADHERENCE_CODES`): it was false for a skipped session, which is adherence.
#
# `findings`, the sync's: SILENT_SYNC (wellness fetched with nothing observed: do not read
# those days as rested), MIRROR_STALE / SYNC_FAILING (the pull is not completing: recent days
# are missing, not empty), TRANSFORM_BACKLOG (ingested but absent from every read), and two at
# information level, which leave `ok` true because they are the sync pipeline working:
# RESCORE_QUEUED (activities a threshold declaration or a retransform queued to be re-scored;
# every read serves their current results until a sync re-derives them) and LATE_ARRIVAL
# (uploads the listing lookback rescued days late).
#
# `adherence`, the athlete's sessions, apart and never in `ok`: PLANNED_NOT_RECORDED (a planned
# session with no activity past the upload lag: skipped or never uploaded, so ask) and
# MANUAL_OVERLAP_KEPT (a self-report and a watch recording of its sport that both stand in the
# last two weeks, both counted in load: the pairs by day and both keys, so Claude asks the
# athlete whether each was one session; recent_activities marks the rows `may_double_count`).
#
# The description has room for the sync's warning codes and the pointer to sync_now only (394
# of its 400 characters), so a finding it does not name says what it means, and what to do, in
# its own `detail`. `latest_wellness` is the newest day a WATCH channel was observed at a real
# value (`sync_health.watch_reading`), the readings SILENT_SYNC counts, so the two cannot
# disagree. An empty `findings` with `ok: true` means the mirror is believed complete. `today`,
# `iso_week` and `timezone` are the athlete's calendar, the one every read keys its days on.
#
# The last sync is `sync_health.last_sync`, as every surface states it, each attempt once:
# `last_sync_completed_at` and `last_sync_window_end` are the last sync that finished, with
# `last_sync_degraded` (its nonzero `fit_failures` / `transform_failed`) when it was degraded, and
# `last_sync_attempt` (`at`, `status`) is a newer attempt that failed. The first two were read over
# every attempt, failed ones included, so a failed attempt passed for the last sync, and a degraded
# one went unsaid (an outside review, D265).
def sync_status() -> dict:
    """The athlete's today, ISO week and timezone; the last sync; the newest activity and
    wellness days. `ok` and `findings` are sync health: SILENT_SYNC (no watch data), MIRROR_STALE
    or SYNC_FAILING (recent days missing, not empty), TRANSFORM_BACKLOG. `adherence`: sessions to
    ask about, planned but unrecorded or maybe counted twice. Read it before trusting an empty
    window; sync_now pulls new data."""
    from sqlalchemy import func, select

    from traen.analytics.sync_health import check_sync_health, last_sync, watch_reading
    from traen.analytics.week import current_iso_week
    from traen.coach.athlete import read_athlete_timezone
    from traen.db.models import ActivityResult, WellnessObservation
    from traen.timezone import athlete_day, athlete_local, athlete_today

    with tool_entry() as session:
        # The athlete's calendar, resolved inside their scope like every other read:
        # what "today" and "this week" mean in every date this surface hands back.
        calendar = {
            "today": athlete_today().isoformat(),
            "iso_week": current_iso_week(),
            "timezone": read_athlete_timezone(session).effective_zone,
        }
        runs = last_sync(session)
        activity_count, latest_activity = session.execute(
            select(func.count(ActivityResult.id), func.max(ActivityResult.started_at))
        ).one()
        # The newest day the watch OBSERVED a value on. The sync writes a row per metric
        # for every day it fetches, observed or not, so the newest row of any status is
        # the newest day fetched: a watch left in a drawer read "current" beside the
        # SILENT_SYNC finding below saying it had recorded nothing (BH-23). And only the
        # watch's channels at a real value, the readings SILENT_SYNC counts
        # (`watch_reading`): a morning weigh-in on the scale read today as current beside
        # "SILENT_SYNC: 6 days", and so did a legacy stress row at the -1 sentinel.
        wellness_latest = session.execute(
            select(func.max(WellnessObservation.date)).where(watch_reading())
        ).scalar()
        # No `as_of`: the core anchors on `athlete_today()` (#198), and it is
        # inside this scope that the athlete's zone is known. Passing a date
        # computed out here was the defect — a host-local anchor overriding an
        # athlete-local default, so `checked_on` and every staleness window in
        # it named the server's day (issue #206).
        health = check_sync_health(session, runs=runs)
        # The newest activity's day on the ATHLETE'S calendar, not the UTC
        # instant's: a 23:00-local session is "yesterday" in UTC, and this
        # figure is read beside `latest_wellness`, which is already a local
        # calendar date.
        latest_activity_day = athlete_day(latest_activity) if latest_activity else None
        # The last sync that finished, on the athlete's clock WITH its offset, inside the
        # scope that knows their zone. The column reads back naive UTC, and an ISO time
        # without an offset asserts local time, so every sync read 1-2 hours early
        # (BH-38). The same instant, stated whole.
        finished, failed = runs.finished, runs.failed_attempt
        last_completed_at = athlete_local(finished.completed_at).isoformat() if finished else None
        degraded = finished.failures() if finished else None
        # A newer attempt that failed, beside the last that finished, never passing for it.
        attempt = {"at": athlete_local(failed.completed_at).isoformat(), "status": failed.status} if failed else None

    payload: dict = {**calendar, "activities": activity_count}
    if runs.window_end:
        payload["last_sync_window_end"] = runs.window_end.isoformat()
    if last_completed_at:
        payload["last_sync_completed_at"] = last_completed_at
    if degraded:
        payload["last_sync_degraded"] = degraded
    if attempt:
        payload["last_sync_attempt"] = attempt
    if latest_activity_day:
        payload["latest_activity"] = latest_activity_day.isoformat()
    if wellness_latest:
        payload["latest_wellness"] = wellness_latest.isoformat()
    if latest_activity is None and wellness_latest is None:
        payload["note"] = "no data has ever synced for this athlete — do not coach off an empty mirror"
    payload.update(health.agent_view())
    return payload


# The load projection (the MCP pivot, WP3b; ``traen.analytics.forecast.projection``): from
# the athlete's today to the last planned session, stored or drafted, with the standing
# commitments' expected load beside the sessions' (D1, option B). It needs no season plan,
# and blocks and races decorate nothing. CTL, ATL and TSB are numbers, never flags, and no
# ratio against a baseline is printed (``forecast/models.py``, WORKLOG D227).
def training_forecast(
    draft: Annotated[
        PlanDraft | None,
        Field(description="Sessions to project as put_sessions would leave them; nothing is written."),
    ] = None,
) -> dict:
    """Projects CTL, ATL and TSB week by week from today to the last planned session, in
    total and per sport, from each session's estimated load and the standing commitments'
    expected load, with per-session estimate confidence. Pass draft to see a change before
    put_sessions writes it. CTL, ATL and TSB describe the load; they are not targets."""
    from traen.analytics.forecast.models import SPORT_COLUMNS
    from traen.coach.forecast_read import build_forecast
    from traen.timezone import athlete_today

    # One request memo: the estimates' anchor read and the anchors' status read are four
    # pipeline passes over one day, which then share their candidate reads and workout scans.
    with tool_entry(memo="bounded") as session:
        # Today on the athlete's calendar, resolved inside the scope that knows their zone.
        result = build_forecast(
            session, anchor_date=athlete_today(), draft=None if draft is None else PlanDraft.model_validate(draft),
        )
    payload = result.model_dump(mode="json", exclude_none=True)
    # One TSV row per week and sport (``SportWeekProjection``), after the weeks they split.
    if payload["sports"]:
        payload["sports"] = tsv_table(payload["sports"], columns=SPORT_COLUMNS)
    else:
        del payload["sports"]
    return payload
