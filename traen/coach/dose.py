"""The training dose a session write answers with first (review item 1, WORKLOG D198).

``put_sessions`` answers ``dose`` before its sessions' statuses: for each ISO week the call named a
session in, the facts the dated audit computes for that week as stored after the write, so the
athlete's Claude sees what its write did to amount, intensity, specificity and recovery while it can
still revise. Code computes and the model reads (agent-patterns E-A61); the reasons behind each
choice are the science entries named below.

**Facts only.** No verdict, flag, advice or instruction text: the audit's flags and notes stay in
``plan_audit``. Never a week-over-week ratio (E-S20) and never planned ÷ 28-day average, the
acute:chronic ratio the audit refuses by design (E-S35): the two numbers sit side by side.
``audit-no-acwr`` reads this module with the audit's and fails a ``wow_ratio``, or a division by a
28-day or previous-week figure, here. The one percentage is the run spike, the longest planned run
against the 30-day longest by minutes, rounded up as the audit's warning is (``ramp.spike_percent``,
E-S07), the word (over, under, equal to) from the comparison and no category word; on a week after
today against the longest done too. Bike and swim show the pair alone (E-S92: the reference is
studied for running only).

**One definition of each number.** Every week figure is the audit's (``build_dated_audit`` over
the weeks, no draft); this module reads it and renders it, nothing more:

- **amount**, one TSV row per sport: sessions and planned minutes (commitments counted, as the
  ramp counts them, and named), the planned load with the bases it stands on and no cross-sport
  total (E-S100), the previous week as done (``baselines.previous_week``), the 28-day weekly
  average, the longest planned session and the 30-day longest, dated;
- **executed and projected kept apart** (E-S137): only executed values are called ``done``; for a
  week after today the average and the longest are labelled projected, the planned days counted on
  the ``baseline`` line, and the executed longest through today shown beside them, dated;
- **intensity counted two ways** (E-S188, E-S149): minutes low/mid/high per sport with the
  effort-fallback and unresolved minutes, and the sessions: hard ones and the quality that is not
  hard, dated, and the seam, the previous week's last hard session;
- **specificity as facts side by side** (E-S190): the week item's role and hours, the goal and
  the phase in ``state``, each sport's minutes and longest; no score;
- **rest (planned)**: rest days and the longest run of training days, as the audit counts them.

**State, once per answer** (E-S189), through the athlete's today: the 28 days to today done against
planned per sport (``plan_measures.done_of_planned_between``, light), the review items' deviations
by cause, the latest session-RPE day and check-in answer day, the next open goal (and the next A
goal when it differs) with the weeks to it, and the phase holding today.

**At most** ``MAX_AUDIT_WEEKS`` weeks, earliest first; more are named on one line that points to
``plan_audit``. :func:`read_dose` takes the caller's session: the tool (``traen.app.tools.plan``)
reads it after the write's transaction committed, outside its lock, and a read that raises leaves
the write standing and answers one line (:data:`DOSE_UNREADABLE`), its exception logged by type,
never by text.

**The brief opens with the same facts** (review item 2): :func:`brief_dose` reads this ISO week and
the next with :func:`read_dose` and lays them out as plain lines (:func:`dose_lines`), each field
under its name here, the TSV tables as rendered, so the brief and the write answer print each number
once, from here. The brief takes it injected (``traen.coach.items.brief``: its package must not reach
the commitments this module's reads do).
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Sequence
from typing import get_args

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from traen.analytics.audit.dated import MAX_AUDIT_WEEKS
from traen.analytics.audit.models import HardSessionRef, RampSection, SportRamp, WeekAudit
from traen.analytics.audit.ramp import spike_percent
from traen.analytics.plan_measures import DoneOfPlannedSport
from traen.output import tsv_table
from traen.plan.dates import iso_week_of, week_monday
from traen.schemas.plan_items import DeviationCause, GoalFormat, PhaseFormat, ReviewFormat, WeekFormat

_CFG = ConfigDict(extra="forbid")

#: The days ``state`` reads, today included.
STATE_DAYS = 28

#: What a write answers in place of ``dose`` when the dose read raised: the write stands.
DOSE_UNREADABLE = "the dose could not be read; the write stands as answered"

#: The sports table's columns, in order.
SPORT_COLUMNS = [
    "sport", "sessions", "planned_min", "planned_load", "prev_week_min", "avg_week_min_28d",
    "longest_planned_min", "longest_30d_min",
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
    deviations_28d: str
    latest: str


class DoseWeek(BaseModel):
    """One ISO week's dose, as stored after the write."""

    model_config = _CFG
    iso_week: str
    week: str
    baseline: str
    #: TSV, one row per sport (:data:`SPORT_COLUMNS`).
    sports: str
    run_spike: str | None = None
    intensity: str
    hard: str
    rest_planned: str
    estimates: str


class Dose(BaseModel):
    """``put_sessions``' ``dose``: the state, then each week, then how many more it named."""

    model_config = _CFG
    state: DoseState
    weeks: list[DoseWeek]
    more: str | None = None


# ── the numbers as text ──────────────────────────────────────────────────────


def _n(value: float | None) -> str:
    """Minutes or load as a whole number; ``-`` for none."""
    return "-" if value is None else f"{value:.0f}"


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _projected(row: SportRamp) -> bool:
    """Whether the sport's baseline holds a planned day. A week after today whose 28 days hold none
    (it starts tomorrow, nothing left to do today) has an executed baseline: 0 is not projected."""
    return bool(row.baseline_planned_days)


def _load_text(row: SportRamp) -> str:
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
    if endurance and _projected(row):
        average += " projected"
    return {
        "sport": row.sport,
        "sessions": str(row.session_count) + (
            f" ({row.commitment_occurrence_count} commitment)" if row.commitment_occurrence_count else ""),
        "planned_min": _n(row.planned_minutes) + (
            f" ({_n(row.commitment_minutes)} commitment)" if row.commitment_minutes else ""),
        "planned_load": _load_text(row),
        "prev_week_min": (
            "-" if row.prev_week_done_minutes is None else f"{_n(row.prev_week_done_minutes)} {prev_basis}"),
        "avg_week_min_28d": average,
        "longest_planned_min": _n(row.longest_planned_minutes),
        "longest_30d_min": _longest_text(row) if endurance else "-",
    }


def _against(planned: float, reference: float) -> str:
    """``10 % over``, ``25 % under`` or ``equal to``: the word from the comparison itself, the
    percent rounded up either side (``ramp.spike_percent``), so a run just past or short of the
    reference never prints as equal to it."""
    if planned > reference:
        return f"{spike_percent(planned, reference) - 100} % over"
    if planned < reference:
        return f"{math.ceil(round((reference - planned) / reference * 100, 6))} % under"
    return "equal to"


def _run_spike(rows: Sequence[SportRamp]) -> str | None:
    """The longest planned run against the 30-day longest, in percent by minutes (E-S07); on a
    week after today the longest done as well, since the projected reference can hold a run still
    only planned (E-S137) and the source measured runs done. None with no planned run."""
    run = next((r for r in rows if r.sport == "run"), None)
    if run is None or not run.longest_planned_minutes:
        return None
    planned = run.longest_planned_minutes
    if not run.longest_minutes_30d:
        return f"longest planned run {_n(planned)} min; no run in the 30 days before the week"
    line = f"{_against(planned, run.longest_minutes_30d)} the 30-day longest ({_longest_text(run)})"
    done = run.longest_executed_minutes_30d
    if _projected(run) and done != run.longest_minutes_30d:
        line += f"; {_against(planned, done)} the longest done" if done else "; no run done in the 30 days"
    return line + ", by minutes"


def _intensity_text(week: WeekAudit) -> str:
    """Planned minutes per sport by domain, then what fell back or did not resolve (E-S188, E-S149)."""
    parts: list[str] = []
    for sport in week.distribution.sports:
        bands = [(name, minutes) for name, minutes in (
            ("low", sport.low_minutes), ("mid", sport.mid_minutes), ("high", sport.high_minutes)) if minutes >= 0.5]
        parts.append(f"{sport.sport} " + (" · ".join(f"{name} {_n(m)}" for name, m in bands) + " min"
                                          if bands else "none resolved"))
    if not parts:
        return "no run, ride or swim planned"
    fallback = sum(s.fallback_minutes for s in week.distribution.sports)
    unresolved = sum(s.unresolved_minutes for s in week.distribution.sports)
    return "; ".join(parts) + f"; {_n(fallback)} min by RPE or open default, {_n(unresolved)} unresolved"


def _dated(refs: Sequence[HardSessionRef]) -> str:
    return ", ".join(f"{r.sport} {r.date.isoformat()} {r.workout_type}" for r in refs) or "none"


def _hard_text(week: WeekAudit) -> str:
    """The week's hard sessions, its quality that is not hard, and the seam, each dated with its own
    workout type: the classes are traen's spacing ones, not a session goal by zone (E-S188)."""
    hard = [r for r in week.spacing.hard_sessions if not r.from_previous_week]
    before = [r for r in week.spacing.hard_sessions if r.from_previous_week]
    if not week.spacing.seam_considered:
        seam = "no session planned the week before"
    else:
        seam = _dated(before[-1:])
    return f"{_dated(hard)} · quality, not hard: {_dated(week.spacing.quality_sessions)} · seam: {seam}"


def week_line(item: WeekFormat | None, week: WeekAudit) -> str:
    """The week item's id, role and hours (``min``-``max``), or "no week item", and the hours planned."""
    ramp = week.ramp
    planned = f"planned {ramp.total_planned_minutes / 60:.1f} h" + (
        f" ({ramp.total_commitment_minutes / 60:.1f} h commitments)" if ramp.total_commitment_minutes else "")
    if item is None:
        return f"no week item · {planned}"
    hours = f" · {item.hours.min:g}-{item.hours.max:g} h" if item.hours is not None else ""
    return f"{item.id} {item.role}{hours} · {planned}"


def render_week(week: WeekAudit, *, item: WeekFormat | None, today: dt.date) -> DoseWeek:
    """One audited week as the write's answer shows it."""
    ramp = week.ramp
    if week_monday(week.iso_week) > today:
        days = [r.baseline_planned_days for r in ramp.sports if r.baseline_planned_days]
        baseline = f"projected, {max(days)} of 28 days planned" if days else "executed"
    else:
        baseline = "executed"
    rec = week.recovery
    return DoseWeek(
        iso_week=week.iso_week,
        week=week_line(item, week),
        baseline=baseline,
        sports=tsv_table([_sport_row(r, prev_basis=ramp.prev_week_basis) for r in ramp.sports], columns=SPORT_COLUMNS),
        run_spike=_run_spike(ramp.sports),
        intensity=_intensity_text(week),
        hard=_hard_text(week),
        rest_planned=(
            f"{_plural(rec.rest_days, 'rest day')} ({rec.rest_days_with_commitments} with a commitment) · at most "
            f"{_plural(rec.max_consecutive_training_days, 'training day')} in a row"
        ),
        estimates=_estimates_text(ramp),
    )


def _estimates_text(ramp: RampSection) -> str:
    """How many authored sessions' load is estimated at low confidence, by reason, and the swims
    whose only reason is the flat rate, counted apart (``SessionEstimate.doubtful``)."""
    noun = "session's" if ramp.authored_sessions == 1 else "sessions'"
    text = f"{ramp.low_confidence_sessions} of {ramp.authored_sessions} {noun} load at low confidence"
    if ramp.low_confidence_reasons:
        text += " (" + ", ".join(f"{r} {n}" for r, n in sorted(ramp.low_confidence_reasons.items())) + ")"
    if ramp.flat_rate_swims:
        text += f"; {_plural(ramp.flat_rate_swims, 'swim')} on the flat rate alone, not counted"
    return text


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


def deviations_line(reviews: Sequence[ReviewFormat]) -> str:
    """The deviations the reviews of the 28 days recorded, counted by cause, every cause named."""
    if not reviews:
        return f"no review in {STATE_DAYS} days"
    counts = {cause: 0 for cause in get_args(DeviationCause)}
    for review in reviews:
        for deviation in review.deviations:
            counts[deviation.cause] += 1
    return f"{_plural(len(reviews), 'review')}: " + " · ".join(f"{cause} {n}" for cause, n in counts.items())


def latest_line(rpe_day: dt.date | None, answer_day: dt.date | None) -> str:
    none = f"none in {STATE_DAYS} days"
    return (f"session RPE {rpe_day.isoformat() if rpe_day else none} · check-in answer "
            f"{answer_day.isoformat() if answer_day else none}")


def _weeks_to(day: dt.date, today: dt.date) -> str:
    days = (day - today).days
    weeks, rest = divmod(days, 7)
    return _plural(weeks, "week") + (f" {_plural(rest, 'day')}" if rest else "")


def _goal_text(goal: GoalFormat, today: dt.date) -> str:
    title = " ".join(goal.title.split())
    return f"{goal.id} {goal.priority} {goal.on.isoformat()} {title} ({_weeks_to(goal.on, today)})"


def goal_line(goals: Sequence[GoalFormat], today: dt.date) -> str:
    """The next open goal on or after today, and the next A goal when it is another one."""
    ahead = sorted((g for g in goals if g.on >= today), key=lambda g: (g.on, g.id or ""))
    if not ahead:
        return "no open goal ahead"
    line = _goal_text(ahead[0], today)
    a_goal = next((g for g in ahead if g.priority == "A"), None)
    if a_goal is not None and a_goal is not ahead[0]:
        line += f"; next A: {_goal_text(a_goal, today)}"
    return line


def phase_line(phases: Sequence[PhaseFormat], today: dt.date) -> str:
    """The set phase whose ``starts_on`` … ``ends_on`` holds today, its title and end."""
    phase = next((p for p in phases if p.starts_on <= today <= p.ends_on), None)
    if phase is None:
        return "no phase holds today"
    return f"{phase.id} {' '.join(phase.title.split())}, to {phase.ends_on.isoformat()}"


def _latest_rpe_day(session: Session, start: dt.date, end: dt.date) -> dt.date | None:
    """The latest athlete day in ``start`` … ``end`` with a session RPE, through the one resolution
    (``efficiency.resolve_effort``, its reports loaded first)."""
    from traen.analytics.activity_history import activities_on_days
    from traen.analytics.efficiency import resolve_effort
    from traen.interactions.session_report import reports_by_raw_id
    from traen.timezone import athlete_day

    activities = activities_on_days(session, start, end)
    reports = reports_by_raw_id(session, [a.raw_activity_id for a in activities])
    rated = [athlete_day(a.started_at) for a in activities
             if resolve_effort(a, reports.get(a.raw_activity_id)).rpe is not None]
    return max(rated, default=None)


def read_state(session: Session, *, today: dt.date) -> DoseState:
    """The state block, read in the caller's athlete scope."""
    from traen.analytics.plan_measures import done_of_planned_between
    from traen.interactions.store import latest_answer_day
    from traen.plan import items_read

    start = today - dt.timedelta(days=STATE_DAYS - 1)
    absorbed, _ = done_of_planned_between(session, start, today, as_of=today, light=True)
    return DoseState(
        goal=goal_line(items_read.open_goals(session), today),
        phase=phase_line(items_read.set_phases(session), today),
        absorbed_28d=absorbed_table(absorbed, today=today),
        deviations_28d=deviations_line(items_read.reviews_between(session, start, today)),
        latest=latest_line(_latest_rpe_day(session, start, today), latest_answer_day(session, start, today)),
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


def read_dose(session: Session, iso_weeks: Sequence[str], *, today: dt.date) -> Dose:
    """The dose of ``iso_weeks`` (any order, repeats allowed) as stored now: the first
    ``MAX_AUDIT_WEEKS`` of them, earliest first, each from the dated audit, and the state."""
    from traen.coach.audit_read import build_dated_audit
    from traen.plan import items_read

    weeks = sorted(set(iso_weeks))
    shown, rest = weeks[:MAX_AUDIT_WEEKS], weeks[MAX_AUDIT_WEEKS:]
    audited: dict[str, WeekAudit] = {}
    for span in _spans(shown):
        report = build_dated_audit(
            session, start=week_monday(span[0]), end=week_monday(span[-1]), evidence_date=today,
        )
        audited.update({w.iso_week: w for w in report.weeks if w.iso_week in span})
    items = items_read.set_weeks(session, shown)
    more = None
    if rest:
        more = (f"{_plural(len(rest), 'more ISO week')} this write named, not shown here: {', '.join(rest)}; "
                "plan_audit reads them")
    return Dose(
        state=read_state(session, today=today),
        weeks=[render_week(audited[iso], item=items.get(iso), today=today) for iso in shown],
        more=more,
    )


# ── the brief's part ─────────────────────────────────────────────────────────


def _labelled(label: str, value: str) -> list[str]:
    """A field on its own line; a TSV table below its label, as rendered."""
    return [f"{label}:", *value.splitlines()] if "\t" in value else [f"{label}: {value}"]


def dose_lines(dose: Dose, *, names: dict[str, str] | None = None) -> list[str]:
    """A dose as plain lines, each field under the name ``put_sessions``' ``dose`` gives it: the
    state, then each week headed by its ISO week (and its name in ``names``) and its ``week`` line."""
    names = names or {}
    state = dose.state
    lines = [f"goal: {state.goal}", f"phase: {state.phase}", *_labelled("absorbed_28d", state.absorbed_28d),
             f"deviations_28d: {state.deviations_28d}", f"latest: {state.latest}"]
    for week in dose.weeks:
        name = f" {names[week.iso_week]}" if week.iso_week in names else ""
        lines += [f"{week.iso_week}{name}: {week.week}", f"baseline: {week.baseline}",
                  *_labelled("sports", week.sports)]
        if week.run_spike is not None:
            lines.append(f"run_spike: {week.run_spike}")
        lines += [f"intensity: {week.intensity}", f"hard: {week.hard}", f"rest_planned: {week.rest_planned}",
                  f"estimates: {week.estimates}"]
    if dose.more is not None:
        lines.append(dose.more)
    return lines


def brief_dose(session: Session, *, today: dt.date) -> list[str]:
    """The brief's training dose (``traen.coach.items.brief``, which takes it injected): the state and
    this ISO week's and the next's dose, as :func:`read_dose` reads them, as :func:`dose_lines`."""
    this, following = iso_week_of(today), iso_week_of(today + dt.timedelta(days=7))
    dose = read_dose(session, [this, following], today=today)
    return dose_lines(dose, names={this: "this week", following: "next week"})
