"""The training dose a session write answers with first (review items 1 and 1b, WORKLOG D198, D201).

``put_sessions`` answers ``dose`` before its sessions' statuses: first what this write changed
(``changed``), then the state, then for each ISO week the call named a session in the facts the
dated audit computes for that week as stored after the write, so the athlete's Claude sees what its
write did to amount, intensity, specificity and recovery while it can still revise. Code computes
and the model reads (agent-patterns E-A61); the reasons behind each choice are the science entries
named below.

**Facts only.** No verdict, advice or instruction text: the audit's flag messages and notes stay in
``plan_audit``, and a week names only its warnings' codes and dates (``audit_flags``, WORKLOG D231,
which amends D198's "no flag"). Never a week-over-week ratio (E-S20) and never planned ÷ 28-day average, the
acute:chronic ratio the audit refuses by design (E-S35). The table's two difference columns,
``vs_prev_week_min`` and ``vs_avg_28d_min``, are subtraction only, signed whole minutes of the
figures shown beside them, whose cells carry the basis word (``done``, ``projected``), said there
once (WORKLOG D232; the brief says a week's ``prev_week_min`` basis once, on its label, D237): an
additive difference avoids the ratio's artefacts (its dependence on direction and on the divisor's
variance), and predicts injury no better (E-S193), so it is a fact printed for a turn that does no
arithmetic across columns, and nothing more. ``audit-no-acwr`` reads this module with the audit's
and fails a ``wow_ratio``, a division by or of a 28-day or previous-week figure, or any division in
the functions that compute a difference (``_less``, ``_signed``, ``_sport_row``, ``_sport_change``),
here. The only percentages are the run spike's (:func:`_run_spike`), the longest planned run
against the 30-day longest by minutes and by distance (the farthest planned run's estimate, its
method, against the longest recorded distance, compared unrounded, shown to the tenth: WORKLOG
D229, E-S210), the basis the flag compared on first (``ramp.compared_on``), each rounded up as the
audit's warning is (``ramp.spike_percent``, E-S07), the word (over, under, equals) from the
comparison and no category word; on a week after today against the longest done too; with no
estimate, which run has none and why. Bike and swim show the pair alone (E-S92: the reference is
studied for running only).

**What this write changed, first** (:func:`changed_lines`): an identical block on every write gets
skimmed, so the answer opens with the differences, printed. Before is each session the write
changed as its transaction read it under the week locks (``SessionsResult.before``), after each as
it stored them (``after``), each laid over one read of the store after the commit, on one today
(``audit_read.build_write_audits``): an activity synced mid-write, or another writer's change to
another session, is on both sides, and another writer's change to a session this write changed is on
neither, so none is counted as the write's; the weeks below show the store as it is. One
line per week and sport a changed session was in, before or after, so a move counts in both weeks:
the planned minutes (the table's ``planned_min``, one definition) before → after with the signed
difference, the sessions, the longest, and each of the low, mid, high and unresolved minutes that
differs. Per week, the hard and quality sessions added, removed, moved or retyped, dated (one moved
to or from a week not shown says so, never added or removed), then the hard sessions' fewest days
apart, the seam included (Tuesday to Wednesday is 1, E-S22), the planned rest days and the training
days in a row into the week, each only where it reads differently and no week line where none does, so
an easy hour turned into threshold work, or a move that puts two hard days side by side, shows even
when the minutes do not (E-S188), and ``changed`` shows only what moved. The run spike before →
after, in :func:`_against`'s words, the reference labelled projected where it is (E-S137), whenever
the longest run or its reference changed (E-S07); with no reference on either side, that no run is
in the 30 days before the week. Then the changed weeks not shown, on one line, and
:data:`LATER_WEEKS`: what later weeks are measured against can move too, and ``plan_audit`` reads
them. Not load by basis: it mixes a change of dose with a change of basis, on estimates often at
low confidence. A write that changed nothing answers :data:`CHANGED_NOTHING` alone.

**One definition of each number.** Every week figure is the audit's (``build_dated_audit`` over
the weeks, no draft; for a write's answer ``build_write_audits``, the same audit after and before);
this module reads it and renders it, nothing more:

- **amount**, one TSV row per sport: sessions and planned minutes (commitments counted, as the
  ramp counts them, and named), the planned load with the bases it stands on and no cross-sport
  total (E-S100), the previous week as done (``baselines.previous_week``) and the 28-day weekly
  average, each with planned minus it beside it, the longest planned session and the 30-day
  longest, dated;
- **executed and projected kept apart** (E-S137): only executed values are called ``done``; for a
  week after today the average and the longest are labelled projected, the planned days counted on
  the week line's ``baseline``, and the executed longest through today shown beside them, dated;
- **intensity counted two ways** (E-S188, E-S149): planned minutes low/mid/high per sport
  (``planned_time_in_zone``, the domains said once, :data:`DOMAINS`) with the effort-fallback and unresolved
  minutes where there are any, and the sessions: hard ones and the
  quality that is not hard, dated, and the seam, the previous week's last hard session;
- **specificity as facts side by side** (E-S190): the week item's role and hours, the goal and
  the phase in ``state``, each sport's minutes and longest; no score; rehab on its own row, beside
  strength (``audit.common.REHAB_TYPES``, WORKLOG D223), here and in ``absorbed_28d``;
- **each day** (``days``, D223): first the planned rest days, how many held rehab only, an other
  session or a commitment, and the training days in a row into the week, done to yesterday,
  then planned, as the audit counts them (``audit.recovery``: one definition of a training day both
  sides of today, ``90+`` at its cap); then a line a day, Monday first, dated ISO, each session with
  its sport, planned minutes and effective class (``long`` where its own workout type says so), a
  strength session by its own workout type and authored difficulty (E-S209: no source sets a
  cut-off for "heavy"), rehab by its type alone, a past one ``done`` or ``missed``, the commitments
  named apart, then the day's minutes (their unit said on the week's first such line alone) and estimated
  load, ``≥`` where a session's duration is unresolved (``?`` for that session). A day from today on that
  falls outside the athlete's own week says so last (``WeekAudit.outside_own_week``; on the day that was
  written to, E-A104): the two numbers compared, where it holds more than their time, and a session's sport
  that is closed. A day within its time says nothing, since the time is no target.
  About the plan, not the recording; no class is invented from minutes;
- **the estimate**: how many sessions' load is estimated at low confidence, by reason, on the week
  line;
- **the audit's warnings** (``audit_flags``, D231), last: each warning code on the week once, with
  the dates of the sessions its flags name (``AuditFlag.dates``), ``none`` when there is none; the
  info-level flags left out. The write's answer only: the brief leaves it out (:func:`dose_lines`),
  and ``plan_audit`` holds the messages. It is there because the write already computed them and
  ``plan_audit`` is read before few writes (E-A104: the check answers where the write is read).

**State, once per answer** (E-S189), through the athlete's today: the 28 days to today done against
planned per sport (``plan_measures.done_of_planned_between``, light), the time in zone done in them
per sport by domain, with the anchors that zoned it (``traen.analytics.intensity_done``, E-S206: the
executed side beside the ``planned_time_in_zone``, never added to it), named alone where ``anchors``
holds them; ``anchors`` (D230): each sport's load anchors with value, own date, the pipeline's
status and its staleness band where not fresh (``audit.anchors.target_anchor_statuses``, never a
candidate read); in the brief alone, ``calibration``: recorded ÷ planned load over the runs done as
planned (``analytics.load_calibration``, E-S211), which moves with runs done and not with a write, and
reads the thresholds of each run's day, so a write's answer leaves it out; the
review items' deviations by cause, the latest readings as values (:func:`latest_line`: any recorded
illness, the HRV, resting HR and sleep against the athlete's own band, a late evening before their night (D237)
and the last sessions' RPE and feel, read by ``traen.analytics.latest_readings``, WORKLOG D232; in the brief
alone, as ``calibration`` and for its reason, the easy runs' HR at pace, ``traen.analytics.hr_at_pace``, D235)
and the check-in answer day, the next open goal
(and the next A goal when it differs) with the weeks to it, and the phase holding today.

**At most** ``MAX_AUDIT_WEEKS`` weeks, earliest first; more are named on one line that points to
``plan_audit``. :func:`read_dose` takes the caller's session: the tool (``traen.app.tools.plan``)
reads it after the write's transaction committed, outside its lock, and a read that raises leaves
the write standing and answers one line (:data:`DOSE_UNREADABLE`), its exception logged by type,
never by text. Within the state, ``anchors``, ``calibration`` and the easy runs' HR at pace are each contained
(:func:`_contained`): one that raises answers its own line and the rest of the dose stands.

**The brief opens with the same facts** (review item 2): :func:`brief_dose` reads this ISO week and
the next with :func:`read_dose` and lays them out as plain lines (:func:`dose_lines`), each field
under its name here, the TSV tables as rendered (the sports table's column names once, over the first
week), so the brief and the write answer print each number once, from here. The brief takes it
injected (``traen.coach.items.brief``: its package must not reach the commitments this module's reads
do).
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import get_args

import structlog
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from traen.analytics.audit.anchors import OF_TO_ANCHOR
from traen.analytics.audit.baselines import DistanceReference
from traen.analytics.audit.dated import MAX_AUDIT_WEEKS
from traen.analytics.audit.models import (
    DaySession,
    HardSessionRef,
    PlannedDay,
    PlannedRunDistance,
    RampSection,
    SportRamp,
    WeekAudit,
)
from traen.analytics.audit.ramp import compared_on, km_text, spike_percent
from traen.analytics.audit.recovery import STREAK_CAP_DAYS
from traen.analytics.evening_finish import Evening
from traen.analytics.intensity_done import SportIntensity, ZoningAnchor
from traen.analytics.latest_readings import LatestReadings, Rated, Reading, Since
from traen.analytics.load_calibration import CALIBRATION_DAYS, RunCalibration
from traen.analytics.plan_measures import DoneOfPlannedSport
from traen.analytics.threshold_state.models import AnchorId, StalenessBand
from traen.analytics.threshold_state.status import AnchorStanding, AnchorStatus
from traen.analytics.wellness_view import ROLLING_3D_DAYS
from traen.output import tsv_table
from traen.plan.dates import iso_week_of, session_date, week_monday, weekday_abbr
from traen.plan.items_read import IllnessSpan, phase_holding
from traen.schemas.own_week import DayOutside
from traen.schemas.plan_items import DeviationCause, GoalFormat, PhaseFormat, ReviewFormat, WeekFormat

_CFG = ConfigDict(extra="forbid")
log = structlog.get_logger(__name__)

#: The days ``state`` reads, today included.
STATE_DAYS = 28

#: What a write answers in place of ``dose`` when the dose read raised: the write stands.
DOSE_UNREADABLE = "the dose could not be read; the write stands as answered"
#: ``anchors`` and ``calibration`` when their read raised (:func:`_contained`): the rest of the dose stands.
ANCHORS_UNREADABLE = "the anchors could not be read"
CALIBRATION_UNREADABLE = "the run calibration could not be read"
#: ``changed``'s one line for a write in which every session matched the store.
CHANGED_NOTHING = "nothing: every session matched the store"
#: ``changed``'s last line: what the write can move beyond the weeks it names.
LATER_WEEKS = ("later weeks: what they are measured against (the previous week, the 28-day average, the 30-day "
               "longest, the seam and the training days in a row) can move with this write; plan_audit reads them")

#: The sports table's columns, in order: each difference beside the figure it is taken from.
SPORT_COLUMNS = [
    "sport", "sessions", "planned_min", "planned_load", "prev_week_min", "vs_prev_week_min", "avg_week_min_28d",
    "vs_avg_28d_min", "longest_planned_min", "longest_30d_min",
]
#: The 28-day state table's columns, in order.
ABSORBED_COLUMNS = [
    "sport", "sessions_done", "sessions_planned", "missed", "planned_min", "done_min", "unplanned_min",
    "commitment_min",
]


class DoseState(BaseModel):
    """What holds across the weeks: read once per answer, through the athlete's today."""

    model_config = _CFG
    #: First, so the goal frames the numbers that follow (agent-patterns E-A44, E-A106).
    goal: str
    phase: str
    #: TSV: the 28 days to today, done against planned per sport.
    absorbed_28d: str
    #: The time in zone done in the 28 days to today (:func:`intensity_done_line`); its rules are
    #: ``traen.analytics.intensity_done``'s (WORKLOG D224, E-S206).
    time_in_zone_28d: str
    #: Each sport's load anchors today with value, date, status and band (:func:`anchors_line`; WORKLOG D230).
    anchors: str
    #: The run's recorded load against its planned load (:func:`calibration_text`; WORKLOG D230): the brief's
    #: alone (the module docstring); None below its pairs.
    calibration: str | None = None
    deviations_28d: str
    #: The latest readings as values, each dated (:func:`latest_line`, WORKLOG D232); the brief's with the easy runs'
    #: HR at pace (D235).
    latest: str


class DoseWeek(BaseModel):
    """One ISO week's dose, as stored after the write."""

    model_config = _CFG
    iso_week: str
    #: The week item, the hours planned, the baseline and the load estimates (:func:`week_line`).
    week: str
    #: TSV, one row per sport (:data:`SPORT_COLUMNS`).
    sports: str
    #: How the ``prev_week_min`` cells read the week before (``RampSection.prev_week_basis``: ``done``,
    #: ``done+planned`` or ``planned``), the word each of them carries; the brief says it once per week instead
    #: (:func:`dose_lines`). Not in the write's answer, whose cells say it.
    prev_week_basis: str | None = Field(default=None, exclude=True)
    run_spike: str | None = None
    #: Planned minutes per sport by domain (:func:`_intensity_text`), done or not: the stored plan's.
    planned_time_in_zone: str
    hard: str
    #: The rest days and the training days in a row, then a line per day (:func:`day_lines`).
    days: list[str]
    #: The dated audit's warnings on the week, each code with the dates it names (:func:`audit_flags_line`;
    #: WORKLOG D231). Not in the brief, which reads no write.
    audit_flags: str


class Dose(BaseModel):
    """``put_sessions``' ``dose``: what the write changed, then the state, then each week, then how many
    more it named. The brief's reads it without ``changed``, which belongs to a write's answer."""

    model_config = _CFG
    #: First (agent-patterns E-A44, E-A106): one line per change (:func:`changed_lines`), or the one
    #: line :data:`CHANGED_NOTHING`.
    changed: list[str] | None = None
    state: DoseState
    weeks: list[DoseWeek]
    more: str | None = None


# ── the numbers as text ──────────────────────────────────────────────────────


def _n(value: float | None) -> str:
    """Minutes or load as a whole number; ``-`` for none."""
    return "-" if value is None else f"{value:.0f}"


def _signed(value: int) -> str:
    """A difference in whole minutes with its sign: ``+15``, ``-60``, ``0``."""
    return f"{value:+d}" if value else "0"


def _less(planned: float, other: float) -> str:
    """Planned minus ``other``, as the two whole numbers shown beside it subtract (``_n``), so the
    difference is always the figures' own."""
    return _signed(round(planned) - round(other))


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _projected(row: SportRamp) -> bool:
    """Whether the sport's baseline holds a planned day. A week after today whose 28 days hold none
    (it starts tomorrow, nothing left to do today) has an executed baseline: 0 is not projected."""
    return bool(row.baseline_planned_days)


def planned_min_text(row: SportRamp) -> str:
    """The planned minutes, the commitments' share named: ``370 (310 commitment)``."""
    commitment = f" ({_n(row.commitment_minutes)} commitment)" if row.commitment_minutes else ""
    return _n(row.planned_minutes) + commitment


def load_text(row: SportRamp) -> str:
    """The planned load with the bases it stands on, largest first (E-S100): ``190 (pace 150, rpe
    40)``, ``240 (power)``."""
    mix = sorted(((b, v) for b, v in row.planned_load_by_basis.items() if v >= 0.5), key=lambda bv: (-bv[1], bv[0]))
    if not mix:
        return _n(row.planned_tss)
    if len(mix) == 1:
        return f"{_n(row.planned_tss)} ({mix[0][0]})"
    return f"{_n(row.planned_tss)} ({', '.join(f'{b} {_n(v)}' for b, v in mix)})"


def _longest_text(row: SportRamp) -> str:
    """The 30-day longest, executed and dated (``80 done 2027-02-21``); on a week after today the
    projected reference first and the executed longest through today beside it (E-S137)."""
    done = (
        f"{_n(row.longest_executed_minutes_30d)} done {row.longest_executed_day_30d.isoformat()}"
        if row.longest_executed_minutes_30d is not None and row.longest_executed_day_30d is not None
        else "none done"
    )
    if not _projected(row):
        return done if row.longest_minutes_30d is not None else "none in 30 days"
    if row.longest_minutes_30d is None:
        return "none in 30 days, projected"
    planned = (
        f" (planned {row.longest_planned_day_30d.isoformat()})"
        if row.longest_planned_day_30d is not None and row.longest_planned_minutes_30d == row.longest_minutes_30d
        else ""
    )
    return f"{_n(row.longest_minutes_30d)} projected{planned}; {done}"


def _sport_row(row: SportRamp, *, prev_basis: str | None) -> dict:
    endurance = row.baseline_weekly_minutes_28d is not None
    average = _n(row.baseline_weekly_minutes_28d)
    vs_average = "-" if not endurance else _less(row.planned_minutes, row.baseline_weekly_minutes_28d)
    if endurance and _projected(row):
        average += " projected"
    return {
        "sport": row.sport,
        "sessions": str(row.session_count) + (
            f" ({row.commitment_occurrence_count} commitment)" if row.commitment_occurrence_count else ""),
        "planned_min": planned_min_text(row),
        "planned_load": load_text(row),
        "prev_week_min": (
            "-" if row.prev_week_done_minutes is None else f"{_n(row.prev_week_done_minutes)} {prev_basis}"),
        "vs_prev_week_min": (
            "-" if row.prev_week_done_minutes is None else _less(row.planned_minutes, row.prev_week_done_minutes)),
        "avg_week_min_28d": average,
        "vs_avg_28d_min": vs_average,
        "longest_planned_min": _n(row.longest_planned_minutes),
        "longest_30d_min": _longest_text(row) if endurance else "-",
    }


def _against(planned: float, reference: float) -> str:
    """``10 % over``, ``25 % under`` or ``equals``: the word from the comparison itself, the
    percent rounded up either side (``ramp.spike_percent``), so a run just past or short of the
    reference never prints as equal to it."""
    if planned > reference:
        return f"{spike_percent(planned, reference) - 100} % over"
    if planned < reference:
        return f"{math.ceil(round((reference - planned) / reference * 100, 6))} % under"
    return "equals"


def _minutes_spike(run: SportRamp) -> str:
    """The spike by minutes against the 30-day longest, labelled projected where it is, and, on a week after
    today, against the longest done as well, since the projected reference can hold a run still only planned
    (E-S137) and the source measured runs done. The reference's minutes and day are the run row's
    ``longest_30d_min`` (:func:`_longest_text`), said there once."""
    planned = run.longest_planned_minutes
    line = f"by minutes: {_against(planned, run.longest_minutes_30d)} the 30d longest" + (
        ", projected" if _projected(run) else "")
    done = run.longest_executed_minutes_30d
    if _projected(run) and done != run.longest_minutes_30d:
        line += f"; {_against(planned, done)} the longest done" if done else "; no run done in the 30 days"
    return line


def _distance_reference(ref: DistanceReference) -> str:
    """The 30-day longest by distance, ``11.5 km done 2026-11-20`` or ``12.0 km projected (planned
    2026-11-29)`` (E-S137)."""
    if ref.planned:
        return f"{km_text(ref.km)} projected (planned {ref.day.isoformat()})"
    return f"{km_text(ref.km)} done {ref.day.isoformat()}"


def _estimate(planned: PlannedRunDistance) -> str:
    """``est. 14.2 km (pace target)``, ``est. 17.3 km (all laps, 90d)``: the farthest planned run's
    estimate and how it was made (``forecast.distance``'s rungs, the speed book's window where laps were
    read), dated when it is not the week's longest run by minutes."""
    day = "" if planned.longest_by_minutes else f" on {planned.date.isoformat()}"
    window = f", {planned.window_days}d" if planned.window_days else ""
    return f"est. {km_text(planned.km)}{day} ({planned.method}{window})"


def _distance_spike(run: SportRamp) -> str | None:
    """The spike by distance (E-S07's construct, E-S210): the week's farthest planned run by its estimate
    (:func:`_estimate`) against the 30-day longest by distance, compared unrounded and shown to the tenth;
    on a projected reference the longest done as well; the window's runs with no distance counted. Without
    a planned distance, which run has none and why (enough to say why nothing is compared, so the reference
    side is not said too, as ``plan_audit`` says it). None when the audit read no distances."""
    d = run.spike_distance
    if d is None:
        return None
    if d.planned is None:
        return f"by distance: {d.missing}" if d.missing else None
    ref, planned = d.reference, d.planned
    if ref.km is None:
        return f"by distance: {_estimate(planned)}; no run in the 30 days before the week recorded a distance"
    line = f"by distance: {_estimate(planned)}, {_against(planned.km, ref.km)} {_distance_reference(ref)}"
    if ref.planned and ref.done_km != ref.km:
        line += (f"; {_against(planned.km, ref.done_km)} {km_text(ref.done_km)} done {ref.done_day.isoformat()}"
                 if ref.done_km else "; no run done in the 30 days recorded a distance")
    if ref.without_distance:
        line += f"; {_plural(ref.without_distance, 'run')} in the 30 days with no distance"
    if ref.without_estimate:
        line += f"; {_plural(ref.without_estimate, 'planned run')} in them with no estimate"
    return line


def _run_spike(rows: Sequence[SportRamp]) -> str | None:
    """The longest planned run against the 30-day longest, by minutes and by distance (E-S07, E-S210), first
    the basis the audit's flag compared on (``ramp.compared_on``: ``constants.LONG_RUN_SPIKE_BASIS``, minutes
    when a side has no distance); with no run in the 30 days before the week, the planned run alone, with its
    estimate or why it has none. None with no planned run."""
    run = next((r for r in rows if r.sport == "run"), None)
    if run is None or not run.longest_planned_minutes:
        return None
    d = run.spike_distance
    if not run.longest_minutes_30d:
        alone = f"longest planned run {_n(run.longest_planned_minutes)} min"
        if d is not None and (d.planned is not None or d.missing):
            alone += f", {_estimate(d.planned)}" if d.planned is not None else f", {d.missing}"
        return alone + "; no run in the 30 days before the week"
    distance = _distance_spike(run)
    parts = [_minutes_spike(run), *([distance] if distance else [])]
    return "; ".join(reversed(parts) if compared_on(d) == "distance" else parts)


def _intensity_text(week: WeekAudit) -> str:
    """Planned minutes per sport by domain, the unit said once after the last sport with minutes, then what fell
    back or did not resolve (E-S188, E-S149), each left out at 0, as the rest days' counts are
    (:func:`day_lines`)."""
    parts: list[str] = []
    last_read = -1  # the last sport with minutes: the unit is said once, after it
    for sport in week.distribution.sports:
        bands = [(name, minutes) for name, minutes in (
            ("low", sport.low_minutes), ("mid", sport.mid_minutes), ("high", sport.high_minutes)) if minutes >= 0.5]
        if bands:
            last_read = len(parts)
        parts.append(f"{sport.sport} " + (" · ".join(f"{name} {_n(m)}" for name, m in bands)
                                          if bands else "none resolved"))
    if not parts:
        return "no run, ride or swim planned"
    if last_read >= 0:
        parts[last_read] += " min"
    fallback = sum(s.fallback_minutes for s in week.distribution.sports)
    unresolved = sum(s.unresolved_minutes for s in week.distribution.sports)
    rest = [f"{_n(minutes)} min {words}" for minutes, words in (
        (fallback, "by RPE or open default"), (unresolved, "unresolved")) if minutes >= 0.5]
    return "; ".join([*parts, *rest])


def _dated(refs: Sequence[HardSessionRef]) -> str:
    return ", ".join(f"{r.sport} {r.date.isoformat()} {r.workout_type}" for r in refs) or "none"


def _hard_text(week: WeekAudit) -> str:
    """The week's hard sessions, its quality that is not hard (``quality, not hard:``), and the seam, each dated
    with its own workout type: the classes are traen's spacing ones, not a session goal by zone (E-S188)."""
    hard = [r for r in week.spacing.hard_sessions if not r.from_previous_week]
    before = [r for r in week.spacing.hard_sessions if r.from_previous_week]
    if not week.spacing.seam_considered:
        seam = "no session planned the week before"
    else:
        seam = _dated(before[-1:])
    return f"{_dated(hard)} · quality, not hard: {_dated(week.spacing.quality_sessions)} · seam: {seam}"


def _baseline(week: WeekAudit, today: dt.date) -> str:
    """``done`` (the 28 days are executed), or ``projected: N of its 28d planned`` for a week after today: of the
    28 days before the week, those read from the plan as if done as written (``baseline_planned_days``, E-S137)."""
    if week_monday(week.iso_week) > today:
        days = [r.baseline_planned_days for r in week.ramp.sports if r.baseline_planned_days]
        return f"projected: {max(days)} of its 28d planned" if days else "done"
    return "done"


def week_line(item: WeekFormat | None, week: WeekAudit, *, today: dt.date) -> str:
    """The week item's id, role and hours (``min``-``max``), or "no week item", the hours planned,
    the baseline (:func:`_baseline`) and the load estimates (:func:`_estimates_text`)."""
    ramp = week.ramp
    planned = f"planned {ramp.total_planned_minutes / 60:.1f} h" + (
        f" ({ramp.total_commitment_minutes / 60:.1f} h commitments)" if ramp.total_commitment_minutes else "")
    facts = f"{planned} · baseline {_baseline(week, today)} · {_estimates_text(ramp)}"
    if item is None:
        return f"no week item · {facts}"
    hours = f" · {item.hours.min:g}-{item.hours.max:g} h" if item.hours is not None else ""
    return f"{item.id} {item.role}{hours} · {facts}"


def render_week(week: WeekAudit, *, item: WeekFormat | None, today: dt.date) -> DoseWeek:
    """One audited week as the write's answer shows it."""
    ramp = week.ramp
    return DoseWeek(
        iso_week=week.iso_week,
        week=week_line(item, week, today=today),
        sports=tsv_table([_sport_row(r, prev_basis=ramp.prev_week_basis) for r in ramp.sports], columns=SPORT_COLUMNS),
        prev_week_basis=ramp.prev_week_basis,
        run_spike=_run_spike(ramp.sports),
        planned_time_in_zone=_intensity_text(week),
        hard=_hard_text(week),
        days=day_lines(week),
        audit_flags=audit_flags_line(week),
    )


def audit_flags_line(week: WeekAudit) -> str:
    """The dated audit's warnings on the week (``plan_audit``'s flags; WORKLOG D231): each code once, in the
    audit's order, with the dates of the sessions its flags name (``AuditFlag.dates``), ``LONG_RUN_SPIKE
    2026-12-13 · STALE_ANCHOR_TARGETS 2026-12-09, 2026-12-11``; ``none`` when there is none. Info-level
    flags are left out: they compare nothing (no reference) or note what a session cannot measure."""
    found: dict[str, set[dt.date]] = {}
    for flag in week.flags:
        if flag.severity == "warning":
            found.setdefault(flag.code, set()).update(flag.dates)
    if not found:
        return "none"
    return " · ".join(" ".join([code, ", ".join(d.isoformat() for d in sorted(days))]).rstrip()
                      for code, days in found.items())


#: Said after the flat-rate swims (:func:`_estimates_text`), and after the training days in a row
#: (:func:`day_lines`): what each count is, which the brief says on its first week alone (:func:`dose_lines`).
FLAT_RATE_APART = ", not in that count"
STREAK_SCOPE = " (done to yesterday, then planned)"


def _estimates_text(ramp: RampSection) -> str:
    """How many authored sessions' load is estimated at low confidence, by reason, and the swims
    whose only reason is the flat rate, counted apart (``SessionEstimate.doubtful``, :data:`FLAT_RATE_APART`)."""
    text = f"load at low confidence: {ramp.low_confidence_sessions} of {_plural(ramp.authored_sessions, 'session')}"
    if ramp.low_confidence_reasons:
        text += " (" + ", ".join(f"{r} {n}" for r, n in sorted(ramp.low_confidence_reasons.items())) + ")"
    if ramp.flat_rate_swims:
        text += f", {_plural(ramp.flat_rate_swims, 'swim')} on the flat rate only{FLAT_RATE_APART}"
    return text


def _streak(days: int) -> str:
    """Training days in a row, ``90+`` at the count's cap (``recovery.STREAK_CAP_DAYS``)."""
    return f"{STREAK_CAP_DAYS}+" if days >= STREAK_CAP_DAYS else str(days)


def _session_words(session: DaySession) -> str:
    """``run 60 easy long``, ``strength lower 22 d7``, ``rehab 20``, ``swim 45 hard missed``."""
    minutes = "?" if session.minutes is None else _n(session.minutes)
    if session.rehab:
        words = [session.workout_type, minutes]
    elif session.sport == "strength":
        words = ["strength", session.workout_type, minutes,
                 None if session.difficulty is None else f"d{session.difficulty}"]
    else:
        words = [session.sport, minutes, session.intensity, "long" if session.workout_type == "long" else None]
    return " ".join(word for word in (*words, session.status) if word)


def _at_least(value: float, lower_bound: bool) -> str:
    """A day's minutes or load: ``≥N`` when it is a lower bound (``PlannedDay.lower_bound``), ``?`` when
    nothing of it resolved."""
    if not lower_bound:
        return _n(value)
    return f"≥{_n(value)}" if round(value) else "?"


#: The unit of a day line's minutes, said on the week's first line with a total alone (:func:`day_lines`), as a
#: session's minutes carry none; the brief says it on the first week that prints it alone (:func:`dose_lines`).
DAY_UNIT = " min"
#: What follows a day line's minutes: its load.
_DAY_LOAD = ", load "
#: A day line that says :data:`DAY_UNIT` holds this.
_UNIT_SAID = f"{DAY_UNIT}{_DAY_LOAD}"


#: The most of a name the athlete gave that a day line prints: it is cut nowhere else, and a line a day repeats it.
NAME_MAX = 40


def _outside(day: DayOutside, *, lower_bound: bool) -> str:
    """What a day outside the athlete's own week says at the end of its line: `` · counts 80 min, over the athlete's
    usual 60 min``, `` · swim is closed to the athlete``. The count stands apart from the day's minutes, which hold a
    commitment outside the athlete's time too; it names what it holds that is not planned (``counts 135 min with Rowing
    club 75 not planned``) and the stretch of days whose time it is over (``over the 45 min of Cabin week``), each by
    its first :data:`NAME_MAX` characters."""
    def name(title: str) -> str:
        return title if len(title) <= NAME_MAX else title[:NAME_MAX - 1] + "…"

    said = ""
    if day.counted_min is not None:
        said = f" · counts {_at_least(day.counted_min, lower_bound)} min"
        if day.not_planned:
            said += f" with {' and '.join(f'{name(e.title)} {e.minutes}' for e in day.not_planned)} not planned"
        said += ", over " + (f"the athlete's usual {day.time_min} min" if day.stretch is None
                             else f"the {day.time_min} min of {name(day.stretch)}")
    if day.closed:
        said += f" · {' and '.join(day.closed)} {'is' if len(day.closed) == 1 else 'are'} closed to the athlete"
    return said


def _day_line(day: PlannedDay, *, unit: bool = True, outside: DayOutside | None = None) -> str:
    """``Mon 2026-12-07 swim 60 easy · rehab 20 = 80 min, load 52``, the unit left out unless ``unit``
    (``= 80, load 52``); a rest day opens with ``rest``; a session whose duration is unresolved prints ``?`` and
    the day's figures ``≥`` (:func:`_at_least`); last, where it falls outside the athlete's own week
    (:func:`_outside`)."""
    held = [*(_session_words(s) for s in day.sessions),
            *(f"{c.sport} {_n(c.minutes)} commitment" for c in day.commitments)]
    total = (f" = {_at_least(day.minutes, day.lower_bound)}{DAY_UNIT if unit else ''}{_DAY_LOAD}"
             f"{_at_least(day.load, day.lower_bound)}" if held else "")
    if outside is not None:
        total += _outside(outside, lower_bound=day.lower_bound)
    return f"{weekday_abbr(day.date)} {day.date.isoformat()} " + " · ".join(["rest"] * day.rest + held) + total


def day_lines(week: WeekAudit) -> list[str]:
    """The planned rest days, what they held (each count left out at 0) and the training days in a row
    into the week, by its scope (``RecoverySection.max_consecutive_training_days_scope``); then a line a
    day (:func:`_day_line`), the minutes' unit (:data:`DAY_UNIT`) on the first with a total alone."""
    recovery, outside = week.recovery, {day.date: day for day in week.outside_own_week or ()}
    held = ", ".join(f"{n} {words}" for n, words in (
        (recovery.rest_days_rehab_only, "with rehab only"), (recovery.rest_days_other, "with an other session"),
        (recovery.rest_days_with_commitments, "with a commitment")) if n)
    lines = [f"planned rest days {recovery.rest_days}" + (f" ({held})" if held else "")
             + f" · training days in a row{STREAK_SCOPE}: " + _streak(recovery.max_consecutive_training_days)]
    said = False
    for day in recovery.days:
        lines.append(_day_line(day, unit=not said, outside=outside.get(day.date)))
        said = said or bool(day.sessions or day.commitments)
    return lines


def _says_unit(days: Sequence[str]) -> bool:
    """Whether a week's day lines say :data:`DAY_UNIT`: none does when no day holds a total (:func:`day_lines`)."""
    return any(_UNIT_SAID in line for line in days)


def _unit_unsaid(days: Sequence[str]) -> list[str]:
    """A week's day lines with :data:`DAY_UNIT` taken off the one line that says it (:func:`day_lines`)."""
    at = next((n for n, line in enumerate(days) if _UNIT_SAID in line), None)
    if at is None:
        return list(days)
    head, _, load = days[at].rpartition(_UNIT_SAID)
    return [*days[:at], f"{head}{_DAY_LOAD}{load}", *days[at + 1:]]


# ── what the write changed ───────────────────────────────────────────────────


def _ramp_row(week: WeekAudit, sport: str) -> SportRamp | None:
    return next((r for r in week.ramp.sports if r.sport == sport), None)


#: The intensity figures a sport's line compares, in order: the domains, then what did not resolve.
_BANDS = ("low", "mid", "high", "unresolved")


def _bands(week: WeekAudit, sport: str) -> tuple[float, float, float, float]:
    row = next((s for s in week.distribution.sports if s.sport == sport), None)
    if row is None:
        return (0.0, 0.0, 0.0, 0.0)
    return (row.low_minutes, row.mid_minutes, row.high_minutes, row.unresolved_minutes)


def _sport_change(iso: str, sport: str, before: WeekAudit, after: WeekAudit) -> str | None:
    """One sport's line: planned minutes (the table's ``planned_min``) with the difference, sessions and
    longest before → after, then each of low, mid, high and unresolved whose whole minutes differ.
    None for a sport with no row and no minutes on either side: every number would be 0."""
    was, now = _ramp_row(before, sport), _ramp_row(after, sport)
    bands = list(zip(_BANDS, _bands(before, sport), _bands(after, sport), strict=True))
    if was is None and now is None and not any(round(old) or round(new) for _, old, new in bands):
        return None
    planned = (was.planned_minutes if was else 0.0, now.planned_minutes if now else 0.0)
    longest = [None if r is None else r.longest_planned_minutes for r in (was, now)]
    parts = [
        f"planned {_n(planned[0])} → {_n(planned[1])} min ({_less(planned[1], planned[0])})",
        f"sessions {was.session_count if was else 0} → {now.session_count if now else 0}",
        f"longest {_n(longest[0])} → {_n(longest[1])} min" if None not in longest
        else "longest " + " → ".join("none" if m is None else f"{_n(m)} min" for m in longest),
    ]
    parts += [f"{name} {_n(old)} → {_n(new)} min" for name, old, new in bands if round(old) != round(new)]
    return f"{iso} {sport}: " + " · ".join(parts)


def _spike_side(run: SportRamp | None, *, reference: bool) -> str:
    """One side of the run spike, the reference labelled projected where it is (E-S137) and its minutes
    named when ``reference``."""
    if run is None or not run.longest_planned_minutes:
        return "no run planned"
    if not run.longest_minutes_30d:
        return "no run in the 30 days before the week"
    words = f"{_against(run.longest_planned_minutes, run.longest_minutes_30d)} the 30d longest"
    projected = ", projected" if _projected(run) else ""
    return words + (f" ({_n(run.longest_minutes_30d)} min{projected})" if reference else projected)


def _spike_change(iso: str, before: WeekAudit, after: WeekAudit) -> str | None:
    """The run spike before → after (E-S07), whenever the longest planned run or its reference moved
    and a run is planned on either side: each side whole, its reference labelled projected where it
    is (E-S137), its minutes named when the reference is what moved; one phrase for both sides when
    both are percentages of one executed reference. With no reference on either side, the one fact
    there is: no run in the 30 days before the week."""
    was, now = _ramp_row(before, "run"), _ramp_row(after, "run")
    sides = [(None, None) if r is None else (r.longest_planned_minutes or None, r.longest_minutes_30d or None)
             for r in (was, now)]
    if sides[0] == sides[1] or (sides[0][0] is None and sides[1][0] is None):
        return None
    if sides[0][1] is None and sides[1][1] is None:
        return f"{iso} run spike: no run in the 30 days before the week"
    moved = sides[0][1] != sides[1][1]
    executed = not any(r is not None and _projected(r) for r in (was, now))
    if all(planned and reference for planned, reference in sides) and not moved and executed:
        return f"{iso} run spike: {_against(*sides[0])} → {_against(*sides[1])} the 30d longest, by minutes"
    return (f"{iso} run spike: {_spike_side(was, reference=moved)} → {_spike_side(now, reference=moved)}"
            ", by minutes")


def _key(ref: HardSessionRef) -> object:
    return ref.session_id or (ref.sport, ref.date, ref.title)


def _ref(ref: HardSessionRef) -> str:
    return f"{ref.sport} {ref.date.isoformat()} {ref.workout_type}"


def _ref_change(old: HardSessionRef, new: HardSessionRef) -> str:
    """``run 2027-03-10 → 2027-03-12 threshold``; ``run 2027-03-10 threshold → vo2max``; or both whole."""
    if (old.sport, old.workout_type) == (new.sport, new.workout_type):
        return f"{new.sport} {old.date.isoformat()} → {new.date.isoformat()} {new.workout_type}"
    if (old.sport, old.date) == (new.sport, new.date):
        return f"{new.sport} {new.date.isoformat()} {old.workout_type} → {new.workout_type}"
    return f"{_ref(old)} → {_ref(new)}"


#: Where each session a write changed was and where the write put it: ``(iso_week, date)``, or None
#: where it was not (a create) or is not (a removal).
Places = Mapping[object, tuple[tuple[str, dt.date] | None, tuple[str, dt.date] | None]]


def _unshown(key: object, places: Places, shown: Iterable[str], side: int) -> dt.date | None:
    """The date a changed session was on (``side`` 0) or was moved to (1), when its week is not shown."""
    place = places.get(key, (None, None))[side]
    return place[1] if place is not None and place[0] not in shown else None


def _class_changes(
    label: str, before: Sequence[HardSessionRef], after: Sequence[HardSessionRef],
    anywhere_before: Mapping[object, HardSessionRef], anywhere_after: Mapping[object, HardSessionRef],
    places: Places, shown: Iterable[str],
) -> list[str]:
    """One week's sessions of one class (hard, or quality that is not hard) added, removed, moved or
    retyped. A session that left the class here and is in it in another shown week moved, so a move
    reads ``moved`` in both weeks; one the write moved to or from a week not shown reads ``moved to``
    or ``from`` that date, ``not shown``, never added or removed."""
    was, now = {_key(r): r for r in before}, {_key(r): r for r in after}
    found: dict[str, list[str]] = {"added": [], "removed": [], "moved": [], "retyped": []}
    for key, ref in now.items():
        old = was.get(key) or anywhere_before.get(key)
        if old is None:
            came = _unshown(key, places, shown, 0)
            if came is None:
                found["added"].append(_ref(ref))
            else:
                found["moved"].append(f"{_ref(ref)} from {came.isoformat()}, not shown")
        elif old.date != ref.date:
            found["moved"].append(_ref_change(old, ref))
        elif (old.sport, old.workout_type) != (ref.sport, ref.workout_type):
            found["retyped"].append(_ref_change(old, ref))
    for key, ref in was.items():
        if key in now:
            continue
        new = anywhere_after.get(key)
        if new is not None:
            found["moved"].append(_ref_change(ref, new))
        elif (went := _unshown(key, places, shown, 1)) is not None:
            found["moved"].append(f"{_ref(ref)} to {went.isoformat()}, not shown")
        else:
            found["removed"].append(_ref(ref))
    return [f"{label} {verb} {', '.join(refs)}" for verb, refs in found.items() if refs]


def _own(refs: Sequence[HardSessionRef]) -> list[HardSessionRef]:
    """The week's own sessions: not the seam, the previous week's last hard one."""
    return [r for r in refs if not r.from_previous_week]


def _gap(week: WeekAudit) -> str:
    days = week.spacing.min_hard_gap_days
    return "none" if days is None else str(days)


def _week_change(iso: str, before: WeekAudit, after: WeekAudit, hard: tuple[dict, dict],
                 quality: tuple[dict, dict], places: Places, shown: Iterable[str]) -> str | None:
    """One week's line: its hard and quality sessions that changed, then each figure that reads
    differently before → after: hard sessions, fewest days apart (seam included)
    (``SpacingSection.min_hard_gap_days``, E-S22), the planned rest days and the training days in a row into
    the week (the audit's count, run on from the week before) (E-S188). A figure that reads the same
    is left out, as the intensity minutes are, and a week where nothing on the line differs has no
    line: an identical block gets skimmed."""
    parts = [
        *_class_changes("hard", _own(before.spacing.hard_sessions), _own(after.spacing.hard_sessions), *hard,
                        places, shown),
        *_class_changes("quality (not hard)", before.spacing.quality_sessions, after.spacing.quality_sessions,
                        *quality, places, shown),
    ]
    was, now = before.recovery, after.recovery
    figures = (
        ("hard sessions, fewest days apart (seam included)", _gap(before), _gap(after)),
        ("planned rest days", was.rest_days, now.rest_days),
        ("training days in a row", _streak(was.max_consecutive_training_days),
         _streak(now.max_consecutive_training_days)),
    )
    parts += [f"{label} {old} → {new}" for label, old, new in figures if old != new]
    return f"{iso}: " + " · ".join(parts) if parts else None


def _sport_order(before: WeekAudit, after: WeekAudit, sports: Iterable[str]) -> list[str]:
    """``sports`` in the audit's own order, after the write's first; any it lists in neither last."""
    order = [r.sport for r in after.ramp.sports] + [r.sport for r in before.ramp.sports]
    wanted = set(sports)
    return [s for s in dict.fromkeys(order) if s in wanted] + sorted(wanted - set(order))


def changed_lines(
    before: Mapping[str, WeekAudit], after: Mapping[str, WeekAudit], touched: Iterable[tuple[str, str]], *,
    places: Places | None = None,
) -> list[str]:
    """``changed``: for each week in ``touched`` (``(iso_week, sport)`` of each session the write
    changed, before and after) and in both audits, earliest first, a line per touched sport
    (:func:`_sport_change`), the run spike when it moved (:func:`_spike_change`) and the week's line
    when something on it differs (:func:`_week_change`); then the weeks ``places`` holds that are not
    shown, on one line, and :data:`LATER_WEEKS`. ``places``: where each changed session was and is,
    by its id."""
    touched, places, shown = set(touched), places or {}, set(after)
    hard = tuple({_key(r): r for week in audits.values() for r in _own(week.spacing.hard_sessions)}
                 for audits in (before, after))
    quality = tuple({_key(r): r for week in audits.values() for r in week.spacing.quality_sessions}
                    for audits in (before, after))
    lines: list[str] = []
    for iso in sorted({iso for iso, _ in touched if iso in before and iso in after}):
        was, now = before[iso], after[iso]
        lines += [line for sport in _sport_order(was, now, (s for w, s in touched if w == iso))
                  if (line := _sport_change(iso, sport, was, now)) is not None]
        if (spike := _spike_change(iso, was, now)) is not None:
            lines.append(spike)
        if (week := _week_change(iso, was, now, hard, quality, places, shown)) is not None:
            lines.append(week)
    unshown = sorted({place[0] for pair in places.values() for place in pair if place is not None} - shown)
    if unshown:
        lines.append(f"also changed, not shown: {', '.join(unshown)}; plan_audit reads them")
    return [*lines, LATER_WEEKS]


# ── state ────────────────────────────────────────────────────────────────────


def absorbed_table(by_sport: dict[str, DoneOfPlannedSport], *, today: dt.date) -> str:
    """Done against planned per sport over the 28 days to today (``done_of_planned_between``)."""
    if not by_sport:
        return f"nothing planned or done in the {STATE_DAYS} days to {today.isoformat()}"
    return tsv_table([
        {"sport": sport, "sessions_done": row.completed_sessions, "sessions_planned": row.planned_sessions,
         "missed": row.missed_sessions, "planned_min": _n(row.planned_minutes), "done_min": _n(row.done_minutes),
         "unplanned_min": row.unplanned_minutes, "commitment_min": row.commitment_minutes}
        for sport, row in by_sport.items()
    ], columns=ABSORBED_COLUMNS)


#: ``deviations_28d`` when no review item was written in the 28 days: nothing is known of the deviations then.
NO_REVIEW = "no review written"


def deviations_line(reviews: Sequence[ReviewFormat]) -> str:
    """The deviations the reviews of the 28 days recorded, counted by cause, every cause named; :data:`NO_REVIEW`,
    the key naming the days (``deviations_28d``)."""
    if not reviews:
        return NO_REVIEW
    counts = {cause: 0 for cause in get_args(DeviationCause)}
    for review in reviews:
        for deviation in review.deviations:
            counts[deviation.cause] += 1
    return f"{_plural(len(reviews), 'review')}: " + " · ".join(f"{cause} {n}" for cause, n in counts.items())


def _zoning_anchor(anchor: ZoningAnchor, today: Mapping[str, AnchorStanding]) -> str:
    """An anchor that zoned the minutes, by name when it is the one ``anchors`` names today (its value, date and
    status said there, once: WORKLOG D230); any other, such as one that zoned minutes before a change, as the
    transform's set held it on the last day it zoned, with its band and its admission when not fresh
    (``ftp 240 W 2026-10-20 fresh``, ``lthr_run 171 bpm 2025-09-01 stale stale_admitted``)."""
    standing = today.get(anchor.name)
    held = standing.anchor if standing is not None else None
    if (held is not None and held.value is not None and held.source_date == anchor.source_date
            and round(held.value) == round(anchor.value)):
        return anchor.name
    day = anchor.source_date.isoformat() if anchor.source_date is not None else "undated"
    words = [w for w in (anchor.band, None if anchor.status == "fresh" else anchor.status) if w]
    return " ".join([anchor.name, f"{anchor.value:.0f}", anchor.unit, day, *words])


def zoned_parts(row: SportIntensity) -> list[str]:
    """Each basis's low, mid and high minutes (``hr low 30 · mid 6 min``; a domain under half a minute left out),
    then the summary-only minutes when half a minute or more: the zoned part of :func:`sport_intensity`, and the
    whole of one activity's in ``week_review`` (``week_sports.session_facts``)."""
    parts = []
    for basis, domains in row.domains.items():
        bands = [f"{name} {_n(minutes)}" for name, minutes in domains.items() if minutes >= 0.5]
        parts.append(f"{basis} " + (" · ".join(bands) if bands else "0") + " min")
    if row.average_hr_only >= 0.5:
        parts.append(f"{_n(row.average_hr_only)} min by avg HR only")
    return parts


def sport_intensity(row: SportIntensity, held: Mapping[str, AnchorStanding] | None = None) -> str:
    """One sport's time in zone: each basis's low, mid and high minutes (a domain under half a minute left
    out, as the planned line leaves it), the summary-only minutes apart and the unzoned minutes (each left out
    under half a minute, WORKLOG D235, but the unzoned count kept where nothing else would follow the sport), then
    the anchors that zoned them (:func:`_zoning_anchor`; one ``held`` holds, as the dose's ``anchors`` line prints
    it, named alone; ``week_review``, with no such line, passes none) and the minutes zoned on an anchor the
    day's set no longer holds."""
    parts = zoned_parts(row)
    if row.unzoned >= 0.5 or not parts:
        parts.append(f"{_n(row.unzoned)} min unzoned")
    text = f"{row.sport} " + ", ".join(parts)
    gone = [f"{_n(row.anchor_gone)} min on {ANCHOR_GONE}"] if row.anchor_gone >= 0.5 else []
    if row.anchors:
        named = dict.fromkeys(_zoning_anchor(a, held or {}) for a in row.anchors)
        text += " (zoned on " + ", ".join([*named, *gone]) + ")"
    elif gone:
        text += f" ({_n(row.anchor_gone)} min zoned on {ANCHOR_GONE})"
    return text


#: How the time in zone done is counted, said short in ``time_in_zone_28d``'s head and in ``week_review``'s legend
#: (``week_sports.LEGEND``): heart rate lags short work and drifts up on long work, one basis per activity (the
#: one statement, with its sources, is ``traen.analytics.intensity_done``'s docstring; WORKLOG D250).
INTENSITY_DONE_RULE = "one basis per activity; HR lags short reps, drifts up on long work"
#: The three domains by zone of the served zone system (``traen.intensity_domains``' one table): Coggan's and Friel's
#: Z1-Z2 low, Z3-Z4 mid, Z5 and above high (Friel's Z5a too); a CSS set's named zones by rank, Recovery and Endurance
#: low, Tempo and Threshold mid (the one swim referent said), VO2max and Sprint high. The mid/high edge is a zone
#: number's, not a measured threshold's, so bike mid and swim Threshold hold some severe-domain minutes (E-S255).
#: Said once, at the head of ``time_in_zone_28d``, for its minutes and each week's ``planned_time_in_zone``.
DOMAINS = "low Z1-2, mid Z3-4 (swim Tempo-Threshold), high Z5+"
#: What ``time_in_zone_28d`` opens with.
INTENSITY_DONE_HEAD = f"{DOMAINS}; {INTENSITY_DONE_RULE}: "
#: The anchor that zoned minutes the day's set no longer holds (``intensity_done.name_anchors``).
ANCHOR_GONE = "an anchor no longer selected"


def intensity_done_line(
    rows: Sequence[SportIntensity], *, today: dt.date, anchors: Mapping[str, AnchorStanding] | None = None,
) -> str:
    """``time_in_zone_28d``: the time in zone of the 28 days to today per sport (``intensity_done``), or that no
    run, ride or swim was done, after :data:`DOMAINS` either way. ``anchors``: today's standings by published name,
    as :func:`anchors_line` prints them; a zoning anchor one of them holds is named alone."""
    if not rows:
        return f"{DOMAINS}; no run, ride or swim in the {STATE_DAYS} days to {today.isoformat()}"
    return INTENSITY_DONE_HEAD + "; ".join(sport_intensity(row, anchors) for row in rows)


#: The load anchors ``anchors`` names, in order: ``audit.anchors.OF_TO_ANCHOR``'s five, run, bike and swim.
LOAD_ANCHORS: tuple[AnchorId, ...] = tuple(OF_TO_ANCHOR.values())
#: The recorded and the planned bases :func:`calibration_text` names on each side, the rest counted together.
SHOWN_BASES = 2


def _standing(standing: AnchorStanding | None, name: str) -> str:
    """``lthr_run 171 bpm 2026-05-01 current aging``: the value the status names, its own date, the pipeline's
    status word (``threshold_state.status``) and the evidence's staleness band where it is not fresh and says
    more than the status (``stale very_stale``); ``css unsupported`` when the pipeline selects nothing."""
    if standing is None or standing.anchor is None or standing.display is None:
        return f"{name} {AnchorStatus.UNSUPPORTED.value}"
    anchor = standing.anchor
    day = anchor.source_date.isoformat() if anchor.source_date is not None else "undated"
    band = anchor.staleness_band
    words = [standing.status.value, *([band.value] if band not in (None, StalenessBand.FRESH)
                                       and band.value != standing.status.value else [])]
    return " ".join([name, _compact(standing.display), day, *words])


def _compact(display: str) -> str:
    """A pace as ``4:16/km`` or ``1:23/100m``, the ``min`` before the slash left out (WORKLOG D250); any other
    display as it is."""
    return display.replace(" min/", "/")


def _bases(counts: Mapping[str, int]) -> str:
    """``pace 12, hr 6``, largest first; past :data:`SHOWN_BASES` the rest's pairs counted together, ``+3 other``."""
    rest = sum(list(counts.values())[SHOWN_BASES:])
    shown = [f"{basis} {n}" for basis, n in list(counts.items())[:SHOWN_BASES]]
    return ", ".join([*shown, *([f"+{rest} other"] if rest else [])])


def calibration_text(calibration: RunCalibration) -> str:
    """``recorded run load median 0.87 of planned, 60d (n 18, IQR 0.80-0.95; recorded pace 12, hr 6; planned
    rpe 14, pace 4)``: recorded ÷ planned, its spread and each side's bases (:func:`_bases`;
    ``analytics.load_calibration``, E-S211)."""
    return (f"recorded run load median {calibration.median:.2f} of planned, {CALIBRATION_DAYS}d "
            f"(n {calibration.n}, IQR {calibration.q1:.2f}-{calibration.q3:.2f}; "
            f"recorded {_bases(calibration.recorded_bases)}; planned {_bases(calibration.planned_bases)})")


def _lt1(standing: AnchorStanding | None) -> str | None:
    """``lt1 186 W talk``: a current LT1, compact beside its upper anchor (WORKLOG D250): its value and where it
    came from (``threshold_state.view.lt1_source``); its date and stage are ``thresholds``'."""
    from traen.analytics.threshold_state.view import lt1_source

    if standing is None or standing.status is not AnchorStatus.CURRENT or standing.display is None:
        return None
    return f"lt1 {_compact(standing.display)} {lt1_source(standing)}"


def anchors_line(statuses: Mapping[AnchorId, AnchorStanding]) -> str:
    """``anchors``: each sport's load anchors today (:data:`LOAD_ANCHORS`), read through the pipeline only
    (``audit.anchors.target_anchor_statuses``, ``get_threshold_state``), each with value, date, status and band
    (:func:`_standing`), and a current LT1 beside the FTP and the threshold pace (:func:`_lt1`, read with
    :data:`audit.anchors.LT1_ANCHORS`); the names say the sport."""
    from traen.analytics.threshold_state.view import LT1_OF
    from traen.analytics.threshold_state.vocabulary import anchor_name

    parts: list[str] = []
    for a in LOAD_ANCHORS:
        name = anchor_name(a)
        parts.append(_standing(statuses.get(a), name))
        if name in LT1_OF and (lt1 := _lt1(statuses.get(LT1_OF[name][0]))) is not None:
            parts.append(lt1)
    return ", ".join(parts)


def _contained[T](read: Callable[[], T], fallback: T, event: str) -> T:
    """``read()``, or ``fallback`` when it raises: one line of the state, so the rest of the dose stands. Logged
    by the exception's type alone (its text can quote stored content). A database error is not contained: it
    leaves the session unusable, and the whole read answers :data:`DOSE_UNREADABLE`."""
    try:
        return read()
    except SQLAlchemyError:
        raise
    except Exception as exc:  # noqa: BLE001 - one line of the state never breaks the dose
        log.warning(event, error_type=type(exc).__name__)
        return fallback


#: Each reading's name, unit and how its values print (``latest_readings.READ_METRICS``): sleep is named the
#: watch's estimate where it is read (E-S212).
_READING_TEXT: dict[str, tuple[str, str, str]] = {
    "overnight_hrv": ("HRV", "ms", ".0f"), "resting_hr": ("resting HR", "bpm", ".1f"),
    "sleep_duration": ("sleep (watch estimate)", "min", ".0f"),
}
#: What the readings' figures are, said once before them: the 7-day mean against the median of the 28 nights
#: before its seven, the reference the band's word after it is scored against (E-S217), then the last three
#: nights' mean (E-S218; E-S183); days as ``Nd``, as the easy runs' line counts them (WORKLOG D235).
READINGS_HEAD = "7d mean (n) vs 28d before (n), 3d mean"


def _value(value: float | None, spec: str) -> str:
    """A reading's figure, ``-`` for none; a tenth only where it is not whole (``48.3``, ``47``)."""
    return "-" if value is None else f"{value:{spec}}".removesuffix(".0")


def _three_nights(reading: Reading) -> str:
    """The last three nights' mean, whole; on fewer than three observed, the mean of those it holds with their
    count, ``49 (2)``, never read as a 3-night mean (E-S218)."""
    figure = _value(reading.mean_3n, ".0f")
    return figure if reading.nights_3n == ROLLING_3D_DAYS else f"{figure} ({reading.nights_3n})"


#: Said beside a reference's nights when it left a recorded illness's nights out and reached back for 28 outside
#: it (E-S200), after the illness the line opens with: on that reading alone, so the head, printed on every dose,
#: does not grow, and in two words; once, in the head (:data:`READINGS_HEAD_ILL`), when every reading's
#: reference left them out, as at the dose's largest (``DOSE_MARK_CHARS``, WORKLOG D235).
ILL_LEFT_OUT = "ill out"
#: :data:`READINGS_HEAD` when every reading's reference left ill nights out.
READINGS_HEAD_ILL = f"7d mean (n) vs 28d before (n, {ILL_LEFT_OUT}), 3d mean"


def _reading(reading: Reading | None, metric: str, newest: dt.date, *, ill_in_head: bool = False) -> str:
    """``HRV 52 ms (6) vs 55 (27) low_outside, 49``: the 7-day mean and its nights against the median and nights
    of the 28 nights before its seven (``(27, ill out)`` when that reference left ill nights out,
    :data:`ILL_LEFT_OUT`, unless the head says it for every reading), the view's word, then the last three
    nights' mean (:func:`_three_nights`); its night named only when it is not ``newest``, the night the head
    names."""
    name, unit, spec = _READING_TEXT[metric]
    if reading is None:
        return f"{name} none in {STATE_DAYS}d"
    day = "" if reading.night == newest else f" {reading.night.isoformat()}"
    ill = reading.ill_28d and not ill_in_head
    nights = f"{reading.nights_28d}, {ILL_LEFT_OUT}" if ill else f"{reading.nights_28d}"
    return (f"{name}{day} {_value(reading.mean_7d, spec)} {unit} ({reading.nights_7d}) vs "
            f"{_value(reading.median_28d, spec)} ({nights}) {reading.word}, {_three_nights(reading)}")


def evening_text(evening: Evening) -> str:
    """``after bike endurance 150 min to 22:40, habitual onset 23:40``: the evening's last finish, its sport, the
    linked session's workout type, its minutes and its end on the athlete's clock, then the night's habitual onset
    (``evening_finish.habitual_onset`` says how it is had; WORKLOG D237)."""
    finish = evening.finish
    if finish is None:
        return ""
    onset = evening.onset_clock()
    return " ".join(w for w in ("after", finish.sport, finish.workout_type, f"{finish.minutes} min",
                                f"to {finish.clock()}") if w) + (f", habitual onset {onset}" if onset else "")


def _readings_text(readings: dict[str, Reading | None], evening: Evening | None = None) -> str:
    """The readings under :data:`READINGS_HEAD` (:data:`READINGS_HEAD_ILL` when every reading's reference left ill
    nights out), headed by the newest of their nights, each other night named on its reading alone; then, when the
    evening before that night ended late (``evening_finish.Evening.late``), its last finish and the night's onset
    (:func:`evening_text`)."""
    present = [r for r in readings.values() if r is not None]
    if not present:
        return f"HRV, resting HR and sleep none in {STATE_DAYS}d"
    newest = max(r.night for r in present)
    ill = all(r.ill_28d for r in present)
    return (f"to {newest.isoformat()}, {READINGS_HEAD_ILL if ill else READINGS_HEAD}: "
            + "; ".join([*(_reading(r, metric, newest, ill_in_head=ill) for metric, r in readings.items()),
                         *([evening_text(evening)] if evening is not None and evening.finish else [])]))


def _illness_text(spans: Sequence[IllnessSpan] | None, since: Mapping[str, Since] | None = None) -> str:
    """The open illnesses by id and first day and the closed ones by id and days (``IllnessSpan.agent_view``),
    each closed on a dated day with the days since and the activities recorded after it (``latest_readings.Since``:
    ``4d ago, 2 activities since``), or that illness was not read."""
    from traen.plan.items_read import STORE_NOT_READ

    if spans is None:
        return f"illness {STORE_NOT_READ}"
    if not spans:
        return f"no illness in {STATE_DAYS}d"

    def closed(span: IllnessSpan, view: dict) -> str:
        after = (since or {}).get(span.id)
        return f"{view['id']} {view['first_day']} to {view['last_day']}" + (
            f", {after.days}d ago, {after.activities} {'activity' if after.activities == 1 else 'activities'} since"
            if after is not None else "")

    return "illness " + ", ".join(
        f"{v['id']} open since {v['first_day']}" if span.is_open else closed(span, v)
        for span, v in ((span, span.agent_view()) for span in spans))


#: The feel's scale, said once, after the label that first names it (WORKLOG D235).
FEEL_SCALE = "(feel 1 very weak, 5 very strong)"


def _rated_text(rated: Sequence[Rated]) -> str:
    """``RPE/feel (feel 1 very weak, 5 very strong) 4/3 run long 95 min 2026-11-28, …``: each session's rating
    and its feel (``-`` for none) with its sport, the linked session's workout type and the minutes, newest
    first; the feel's scale said once (:data:`FEEL_SCALE`)."""
    if not rated:
        return f"RPE none in {STATE_DAYS}d"
    return f"RPE/feel {FEEL_SCALE} " + ", ".join(
        " ".join(w for w in (f"{_value(r.rpe, '.1f')}/{_value(r.feel, '.0f')}", r.sport, r.workout_type,
                             f"{r.minutes} min", r.day.isoformat()) if w)
        for r in rated)


def latest_line(latest: LatestReadings, answer_day: dt.date | None, hr_at_pace: str | None = None) -> str:
    """``latest``: any recorded illness first (a closed one with the days and activities since it, D237), then the
    readings against the athlete's own band and a late evening before their night with its onset (D237), the last
    session RPEs and feels, in the brief the easy runs' HR at pace (``hr_at_pace``, as
    ``hr_at_pace.hr_at_pace_text`` prints it, WORKLOG D235; None in a write's answer) and the check-in answer
    day, each dated
    (``traen.analytics.latest_readings``, WORKLOG D232). Values and the view's own words, no verdict."""
    answer = answer_day.isoformat() if answer_day else f"none in {STATE_DAYS}d"
    return " · ".join([_illness_text(latest.illnesses, latest.since), _readings_text(latest.readings, latest.evening),
                       _rated_text(latest.rated), *([hr_at_pace] if hr_at_pace is not None else []),
                       f"check-in answer {answer}"])


def _weeks_to(day: dt.date, today: dt.date) -> str:
    """``3w``, ``3w 2d``, ``5d``: weeks and days to a goal, counted as the dose counts days (WORKLOG D250)."""
    weeks, rest = divmod((day - today).days, 7)
    return " ".join([*([f"{weeks}w"] if weeks else []), *([f"{rest}d"] if rest or not weeks else [])])


def _goal_text(goal: GoalFormat, today: dt.date, *, priority: bool = True) -> str:
    title = " ".join(goal.title.split())
    return " ".join([goal.id, *([goal.priority] if priority else []), goal.on.isoformat(), title,
                     f"({_weeks_to(goal.on, today)})"])


#: The ongoing goals the dose names; the rest are counted.
ONGOING_SHOWN = 3


def _ongoing_text(goals: Sequence[GoalFormat], *, titles: bool) -> str:
    """The ongoing goals by id and type, and by title where no event is ahead to plan for."""
    named = ", ".join(" ".join([g.id or "", g.goal_type, *([" ".join(g.title.split())] if titles else [])])
                      for g in goals[:ONGOING_SHOWN])
    return f"ongoing: {named}" + (f" +{len(goals) - ONGOING_SHOWN}" if len(goals) > ONGOING_SHOWN else "")


def goal_line(goals: Sequence[GoalFormat], today: dt.date) -> str:
    """The next open event on or after today, and the next A goal when it is another one (its priority said by its
    label, ``next A:``, once); then the ongoing goals (:func:`_ongoing_text`)."""
    ongoing = [g for g in goals if g.goal_type != "event"]
    ahead = sorted((g for g in goals if g.goal_type == "event" and g.on >= today), key=lambda g: (g.on, g.id or ""))
    if not ahead:
        return f"no event ahead; {_ongoing_text(ongoing, titles=True)}" if ongoing else "no open goal ahead"
    line = _goal_text(ahead[0], today)
    a_goal = next((g for g in ahead if g.priority == "A"), None)
    if a_goal is not None and a_goal is not ahead[0]:
        line += f"; next A: {_goal_text(a_goal, today, priority=False)}"
    return f"{line}; {_ongoing_text(ongoing, titles=False)}" if ongoing else line


def phase_line(phases: Sequence[PhaseFormat], today: dt.date) -> str:
    """The set phase holding today (``items_read.phase_holding``), its title and end."""
    phase = phase_holding(phases, today)
    if phase is None:
        return "no phase holds today"
    return f"{phase.id} {' '.join(phase.title.split())}, to {phase.ends_on.isoformat()}"


def read_state(session: Session, *, today: dt.date, brief: bool = False) -> DoseState:
    """The state block, read in the caller's athlete scope; ``brief``: with the brief's own reads, ``calibration``
    and the easy runs' HR at pace, which a write cannot move (the module docstring)."""
    from traen.analytics import hr_at_pace
    from traen.analytics.audit.anchors import target_anchor_statuses
    from traen.analytics.intensity_done import intensity_done
    from traen.analytics.latest_readings import read_latest
    from traen.analytics.load_calibration import run_load_calibration
    from traen.analytics.plan_measures import done_of_planned_between
    from traen.analytics.threshold_state.vocabulary import anchor_name
    from traen.interactions.store import latest_answer_day
    from traen.plan import items_read

    start = today - dt.timedelta(days=STATE_DAYS - 1)
    absorbed, _ = done_of_planned_between(session, start, today, as_of=today, light=True, rehab_apart=True)

    def standings() -> tuple[dict[AnchorId, AnchorStanding], str]:
        found = target_anchor_statuses(session, evidence_date=today)
        return found, anchors_line(found)

    statuses, anchors = _contained(standings, ({}, ANCHORS_UNREADABLE), "dose anchors read failed")
    by_name = {anchor_name(anchor_id): standing for anchor_id, standing in statuses.items()}

    def calibrated() -> str | None:
        found = run_load_calibration(session, today=today)
        return calibration_text(found) if found is not None else None

    def at_pace() -> str:
        return hr_at_pace.hr_at_pace_text(hr_at_pace.read_hr_at_pace(session, as_of=today))

    at_pace_line = _contained(at_pace, hr_at_pace.UNREADABLE, "dose hr at pace read failed") if brief else None
    return DoseState(
        goal=goal_line(items_read.open_goals(session), today),
        phase=phase_line(items_read.set_phases(session), today),
        absorbed_28d=absorbed_table(absorbed, today=today),
        time_in_zone_28d=intensity_done_line(intensity_done(session, start=start, end=today), today=today,
                                          anchors=by_name),
        anchors=anchors,
        calibration=(_contained(calibrated, CALIBRATION_UNREADABLE, "dose calibration read failed")
                     if brief else None),
        deviations_28d=deviations_line(items_read.reviews_between(session, start, today)),
        latest=latest_line(read_latest(session, first=start, today=today), latest_answer_day(session, start, today),
                           at_pace_line),
    )


# ── the weeks ────────────────────────────────────────────────────────────────


def _spans(weeks: Sequence[str]) -> list[list[str]]:
    """The weeks, earliest first, in runs one audit can read: each run's last week at most
    ``MAX_AUDIT_WEEKS - 1`` weeks after its first."""
    spans: list[list[str]] = []
    for iso in weeks:
        if spans and (week_monday(iso) - week_monday(spans[-1][0])).days < 7 * MAX_AUDIT_WEEKS:
            spans[-1].append(iso)
        else:
            spans.append([iso])
    return spans


def _place(content: dict | None) -> tuple[str, dt.date] | None:
    return None if content is None else (content["iso_week"], session_date(content["iso_week"], str(content["day"])))


def read_dose(
    session: Session, iso_weeks: Sequence[str], *, today: dt.date, before: Mapping[str, dict | None] | None = None,
    after: Mapping[str, dict | None] | None = None, brief: bool = False,
) -> Dose:
    """The dose of ``iso_weeks`` (any order, repeats allowed) as stored now: the first
    ``MAX_AUDIT_WEEKS`` of them, earliest first, each from the dated audit, and the state.

    ``before`` and ``after`` are a committed write's ``SessionsResult.before`` and ``after``, given for
    that write's answer only: ``changed`` then opens the dose, :data:`CHANGED_NOTHING` alone when
    they are empty, else the weeks as the write found them against the weeks as it left them, read in
    one pass with the weeks as stored (``audit_read.build_write_audits``). ``brief``: with the brief's own
    reads (:func:`read_state`)."""
    from traen.coach.audit_read import build_dated_audit, build_write_audits
    from traen.plan import items_read

    weeks = sorted(set(iso_weeks))
    shown, rest = weeks[:MAX_AUDIT_WEEKS], weeks[MAX_AUDIT_WEEKS:]
    audited: dict[str, WeekAudit] = {}
    prior: dict[str, WeekAudit] = {}
    written: dict[str, WeekAudit] = {}
    touched: set[tuple[str, str]] = set()
    after = after or {}
    for span in _spans(shown):
        start, end = week_monday(span[0]), week_monday(span[-1])
        if before:
            audits = build_write_audits(session, start=start, end=end, evidence_date=today, before=before, after=after)
            report = audits.stored
            prior.update({w.iso_week: w for w in audits.before.weeks if w.iso_week in span})
            written.update({w.iso_week: w for w in audits.after.weeks if w.iso_week in span})
            touched |= audits.touched
        else:
            report = build_dated_audit(session, start=start, end=end, evidence_date=today)
        audited.update({w.iso_week: w for w in report.weeks if w.iso_week in span})
    items = items_read.set_weeks(session, shown)
    more = None
    if rest:
        more = (f"{_plural(len(rest), 'more ISO week')} this write named, not shown here: {', '.join(rest)}; "
                "plan_audit reads them")
    changed = None
    if before is not None:
        places = {sid: (_place(before.get(sid)), _place(after.get(sid))) for sid in {*before, *after}}
        changed = changed_lines(prior, written, touched, places=places) if before else [CHANGED_NOTHING]
    return Dose(
        changed=changed,
        state=read_state(session, today=today, brief=brief),
        weeks=[render_week(audited[iso], item=items.get(iso), today=today) for iso in shown],
        more=more,
    )


# ── the brief's part ─────────────────────────────────────────────────────────


def _labelled(label: str, value: str) -> list[str]:
    """A field on its own line; a TSV table below its label, as rendered."""
    return [f"{label}:", *value.splitlines()] if "\t" in value else [f"{label}: {value}"]


def _basis_once(sports: str, basis: str | None) -> tuple[str, str | None]:
    """``sports`` with the basis word taken off its ``prev_week_min`` cells, and ``prev week <basis>`` for the
    label that says it once; ``sports`` as it is and None when no cell carries it (every one ``-``). One basis
    per week (``RampSection.prev_week_basis``), so the word said once is the word each cell said."""
    lines = sports.split("\n")
    columns = lines[0].split("\t")
    if basis is None or "prev_week_min" not in columns:
        return sports, None
    at, suffix, said = columns.index("prev_week_min"), f" {basis}", False
    for n, row in enumerate(lines[1:], start=1):
        cells = row.split("\t")
        if cells[at].endswith(suffix):
            cells[at], said = cells[at].removesuffix(suffix), True
            lines[n] = "\t".join(cells)
    return ("\n".join(lines), f"prev week {basis}") if said else (sports, None)


def dose_lines(dose: Dose, *, names: dict[str, str] | None = None) -> list[str]:
    """A dose as plain lines, each field under the name ``put_sessions``' ``dose`` gives it: the
    state, then each week headed by its ISO week (and its name in ``names``) and its ``week`` line. The
    sports tables' column names are said once, over the first week's, and a later week's rows sit under
    ``sports (columns above)``; each week's ``prev_week_min`` basis is said once, on its label
    (:func:`_basis_once`, WORKLOG D237); and what the flat-rate swims and the training days in a row count
    (:data:`FLAT_RATE_APART`, :data:`STREAK_SCOPE`) is said on the first week that prints it alone (WORKLOG
    D235), as the day lines' unit is (:data:`DAY_UNIT`; a week with no day's total prints none). No ``changed`` and
    no ``audit_flags``: the brief reads no write (WORKLOG D231)."""
    names = names or {}
    state = dose.state
    lines = [f"goal: {state.goal}", f"phase: {state.phase}", *_labelled("absorbed_28d", state.absorbed_28d),
             f"time_in_zone_28d: {state.time_in_zone_28d}", f"anchors: {state.anchors}",
             *([f"calibration: {state.calibration}"] if state.calibration is not None else []),
             f"deviations_28d: {state.deviations_28d}", f"latest: {state.latest}"]
    headed = apart_said = unit_said = False
    for index, week in enumerate(dose.weeks):
        name = f" {names[week.iso_week]}" if week.iso_week in names else ""
        line = week.week.replace(FLAT_RATE_APART, "") if apart_said else week.week
        apart_said = apart_said or FLAT_RATE_APART in week.week
        days = week.days[0].replace(STREAK_SCOPE, "", 1) if index else week.days[0]
        lines.append(f"{week.iso_week}{name}: {line}")
        sports, basis = _basis_once(week.sports, week.prev_week_basis)
        header, _, rows = sports.partition("\n")
        if headed and header == "\t".join(SPORT_COLUMNS) and rows:
            lines += [f"sports (columns above{f', {basis}' if basis else ''}):", *rows.splitlines()]
        else:
            lines += _labelled(f"sports ({basis})" if basis else "sports", sports)
            headed = True
        if week.run_spike is not None:
            lines.append(f"run_spike: {week.run_spike}")
        lines += [f"planned_time_in_zone: {week.planned_time_in_zone}", f"hard: {week.hard}", f"days: {days}",
                  *(_unit_unsaid(week.days[1:]) if unit_said else week.days[1:])]
        unit_said = unit_said or _says_unit(week.days[1:])
    if dose.more is not None:
        lines.append(dose.more)
    return lines


def brief_dose(session: Session, *, today: dt.date) -> list[str]:
    """The brief's training dose (``traen.coach.items.brief``, which takes it injected): the state with its
    ``calibration`` and the easy runs' HR at pace, and this ISO week's and the next's dose, as :func:`read_dose`
    reads them, as :func:`dose_lines`."""
    this, following = iso_week_of(today), iso_week_of(today + dt.timedelta(days=7))
    dose = read_dose(session, [this, following], today=today, brief=True)
    return dose_lines(dose, names={this: "this week", following: "next week"})
