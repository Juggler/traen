"""The plan audit over dates: what ``plan_audit`` publishes (the MCP pivot, WP3b).

The ISO weeks holding a date range, read from the stored sessions with an optional draft
laid over them (``traen.coach.draft``: ``put_sessions``' payload without its tokens), are
audited week by week against the athlete's executed history, and every session in them is
put through the checks a write runs:

- **each week's computed numbers**, from the same section builders as the week audit:
  per-sport planned volume beside the previous week and the 28-day executed average, the
  longest run beside the longest of the last 30 days, planned time in zone, each run,
  bike and swim session's prescription analysis, the hard sessions (the seam included),
  rest and easy days, the hard, quality and VO2max counts, and planned monotony;
- **the flags** (``FlagCode``, D4): the running spike, a declared ``workout_type`` its
  structure contradicts, heart rate targeted on short reps or above threshold, and targets
  hung off a stale anchor;
- **the session checks** ``plan_validate`` ran over the store (``SESSION_CHECKS``): an
  error is a refusal the write raises (``submission_blockers``, beside the submission-only
  guards and a drafted ``effective_intensity``), and a warning is advisory (``warnings``).

What the week audit read from the season plan is gone with it: no block and no phase, no
availability budget, no race targets, no key-session links, no stated acceptances and no
declared week structure. The standing commitments stay (the owner's D1, option B): they are
counted on the ramp's side of the comparison as before, because the 28-day executed baseline
already holds every commute (``exposure_scope``). A sport the athlete's own week closes on a day
suppresses that day's occurrences of it (``traen.analytics.commitment_view``).

**The athlete's own week** (``traen.plan.my_week``) is no budget: a day from today on that holds more than
they say it does is listed with both numbers, and one with a session of a closed sport names it
(``outside_own_week``). Nothing is flagged, summed over the week or said of the time that is left (E-S343).

**Two clocks**, as in the week audit (issue #226): the audited weeks frame every number,
and ``evidence_date`` — the athlete's today, resolved by the boundary — is what an anchor's
staleness is judged against. It also splits a week's baseline windows (E-S137, D175): for a
week after today, the days after it read the plan (the overlaid sessions and the
commitments' occurrences, so the plan is read from today, or 30 days before the first
audited Monday if later), and the days up to it the executed history.

**A session is read on the anchors of its own date** (E-S185): a session on the read day on the set
before that day's activities when the caller hands one (``day_inputs``, ``zones_view.day_inputs``),
every other on the threshold now, as the write stores each (``AnchorSnapshot.for_day``): its load,
its analysis and derived intensity, its zone minutes, its heart-rate flag and, with a ``speed_book``
(``forecast.distance.speed_book_reader``, which reads the laps at the first run estimated), a run's
estimated distance, which the running spike reads beside its minutes (``ramp``, WORKLOG D229) and a
projected baseline counts after today.

``assemble_dated_audit`` is pure. Its DB-backed entry, which lays the draft over the stored
sessions with the write's own parse, sits above the analytics
(``traen.coach.audit_read.build_dated_audit``); the tool calls it inside the athlete's scope.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping, Sequence

from traen.analytics.audit.anchors import build_anchor_flags
from traen.analytics.audit.baselines import PlannedExposure, SportBaselines, compute_baselines, previous_week
from traen.analytics.audit.common import SessionInputs, is_rehab, row_sport, session_minutes, unresolved_duration
from traen.analytics.audit.constants import ENDURANCE_SPORTS
from traen.analytics.audit.distribution import build_distribution_section
from traen.analytics.audit.models import (
    DatedAudit,
    DraftSummary,
    SessionWarning,
    WeekAudit,
)
from traen.analytics.audit.prescription import analyses_for, build_prescription_section
from traen.analytics.audit.ramp import build_ramp_section
from traen.analytics.audit.recovery import (
    ActivityKinds,
    build_recovery_section,
    is_training_session,
    recorded_training,
)
from traen.analytics.audit.spacing import build_spacing_section
from traen.analytics.forecast.distance import DistanceEstimate, SpeedBookReader, estimate_distance
from traen.analytics.forecast.estimator import estimate_session_tss
from traen.analytics.prediction.snapshot import DayInputs, ResolverInputs
from traen.analytics.prescription.derive import derive_week
from traen.analytics.threshold_state.status import AnchorUse
from traen.db.models import ActivityResult
from traen.plan.commitments import CommitmentOccurrence
from traen.plan.dates import iso_week_of, iso_weeks_between, session_date, week_monday, week_span
from traen.plan.items_read import STORE_NOT_READ
from traen.plan.my_week import NOTHING_SAID, OwnWeek, Planned, days_outside
from traen.plan.overlay import OverlaidSession, PlanOverlay
from traen.plan.schema import PlannedSession, WeekFile
from traen.plan.validation import (
    SubmissionBlocker,
    Violation,
    authored_intensity_blockers,
    run_session_checks,
    submission_blockers,
)
from traen.refusal import Refused
from traen.schemas.plan_sessions import PlanDraft

#: What the audit does with an anchor a session target may name, by whether its status is
#: ``current``: only a current anchor reaches the estimates and zone shares (the profile is
#: the targeting read's), so the others' targets are estimated coarsely, at low confidence.
AUDIT_USE: dict[bool, str] = {
    True: "the audit's load estimates and zone shares use it",
    False: "not used: sessions targeting it are estimated coarsely, at low confidence",
}

#: The same for CSS: a swim's estimate is a flat rate on its minutes (``traen/swim_load.py``).
AUDIT_CSS_USE: dict[bool, str] = {
    True: "the audit's zone shares and swim classes use it; a swim's load is a flat rate on its minutes",
    False: "not used: a swim targeting it has coarse zone shares; its load is a flat rate on its minutes",
}

#: The most ISO weeks one audit reads (each is a few thousand characters of numbers).
MAX_AUDIT_WEEKS = 4

#: How far back the executed history is read: the 52-week series the ramp ranks against,
#: and the week before it.
HISTORY_WEEKS = 53

#: How far before an audited Monday its baseline windows reach (the 30-day longest run).
WINDOW_DAYS = 30


def audit_weeks(
    start: dt.date | None, end: dt.date | None, *, today: dt.date, touched: Sequence[dt.date] = ()
) -> list[str]:
    """The ISO weeks an audit covers: those holding ``start`` … ``end`` (a lone ``start`` is
    its own week, as is a lone ``end``); with neither, the weeks a draft touches
    (``touched``), else ``today``'s. Refused past :data:`MAX_AUDIT_WEEKS`."""
    if start is None and end is None:
        start, end = (min(touched), max(touched)) if touched else (today, today)
    start, end = start or end, end or start
    if end < start:
        raise Refused(f"end ({end.isoformat()}) is before start ({start.isoformat()})")
    weeks = iso_weeks_between(start, end)
    if len(weeks) > MAX_AUDIT_WEEKS:
        raise Refused(
            f"{start.isoformat()} to {end.isoformat()} spans {len(weeks)} ISO weeks ({weeks[0]} to {weeks[-1]}); "
            f"an audit reads at most {MAX_AUDIT_WEEKS} — narrow the range"
        )
    return weeks


def _week_audit(
    *,
    week: WeekFile,
    derived: WeekFile,
    prev_week: WeekFile,
    derived_prev: WeekFile,
    activities: Sequence[ActivityResult],
    profile: dict,
    zone_sets: dict,
    anchor_staleness: dict[str, str],
    occurrences: Sequence[CommitmentOccurrence],
    estimates: list,
    analyses: dict,
    today: dt.date,
    inputs_of: SessionInputs,
    training_days: frozenset[dt.date],
    rehab_ids: frozenset[str],
    done: Mapping[str, dt.date],
    planned: Sequence[PlannedExposure] = (),
    executed_now: dict[str, SportBaselines] | None = None,
    speed_book: SpeedBookReader | None = None,
    own_week: OwnWeek = NOTHING_SAID,
) -> WeekAudit:
    """One week's numbers and flags, from the week audit's own builders, each session read on
    ``inputs_of(session)``. ``planned`` is what a projected baseline counts after ``today``
    (:func:`planned_exposures`); ``executed_now`` is the executed history alone as of ``today``,
    which a projected week's ramp prints beside the projected 28-day average; ``training_days``,
    ``rehab_ids``, ``done`` and ``own_week`` are :func:`assemble_dated_audit`'s."""
    monday, sunday = week_span(week.iso_week)
    in_week = [o for o in occurrences if monday <= o.day <= sunday]
    in_prev = [o for o in occurrences if monday - dt.timedelta(days=7) <= o.day < monday]

    end = monday - dt.timedelta(days=1)
    baselines = compute_baselines(activities, end_date=end, sports=ENDURANCE_SPORTS, today=today, planned=planned)
    daily_tss: dict[dt.date, float] = {}
    for s, est in estimates:
        day = session_date(week.iso_week, s.day)
        daily_tss[day] = daily_tss.get(day, 0.0) + est.tss

    run_distances = None if speed_book is None else [
        (s, _run_distance(s, speed_book, inputs_of)) for s in week.sessions if s.sport == "run"
    ]
    ramp, ramp_flags = build_ramp_section(
        week=week, prev_week=prev_week, baselines=baselines, estimates=estimates,
        occurrences=in_week, prev_occurrences=in_prev, executed_now=executed_now if today <= end else None,
        prev_done=previous_week(activities, end_date=end, today=today, planned=planned, rehab_ids=rehab_ids),
        run_distances=run_distances,
    )
    distribution = build_distribution_section(week=week, profile=profile, zone_sets=zone_sets, inputs_of=inputs_of)
    vo2_by_structure = frozenset(
        id(d) for s, d in zip(week.sessions, derived.sessions)
        if (a := analyses.get(id(s))) is not None and a.structure_counts and a.computed_class == "vo2max"
    )
    prescription, prescription_flags = build_prescription_section(
        week=week, profile=profile, zone_sets=zone_sets, analyses=analyses, derived=derived, inputs_of=inputs_of,
    )
    spacing = build_spacing_section(
        week=derived, prev_week=derived_prev, occurrences=[*in_prev, *in_week],
    )
    # The sessions whose estimate left work untimed (``no_duration``), as ``derived`` holds them: the day
    # lines print their minutes unresolved, not the partial sum the write stored.
    untimed = frozenset(id(d) for (_s, est), d in zip(estimates, derived.sessions, strict=True) if est.untimed)
    recovery = build_recovery_section(
        week=derived, vo2_by_structure=vo2_by_structure, untimed=untimed,
        daily_tss=daily_tss, occurrences=in_week, training_days=training_days, today=today, done=done,
    )
    anchor_flags = build_anchor_flags(week=week, anchor_staleness=anchor_staleness)

    notes: list[str] = []
    # A session whose duration could not be derived counts as 0 min (`session_minutes`),
    # so the totals below it are a lower bound; said once, at the week.
    unresolved = sorted(s.title for s in week.sessions if unresolved_duration(s))
    if unresolved:
        notes.append(
            f"DURATION_UNRESOLVED: {len(unresolved)} session(s) have no derivable duration and count as 0 min — "
            "planned volume is a LOWER BOUND, so the ramp, recovery and spacing figures are incomplete: "
            + ", ".join(unresolved)
        )
    low = sorted({f"{e.title} ({e.reason})" for _, e in estimates if e.doubtful})
    if low:
        notes.append(f"{len(low)} session(s) load-estimated at low confidence: " + ", ".join(low))

    outside = days_outside(
        own_week, [Planned(session_date(week.iso_week, s.day), s.sport, session_minutes(s), is_rehab(s))
                   for s in week.sessions], in_week, today=today)
    return WeekAudit(
        iso_week=week.iso_week, ramp=ramp, distribution=distribution, prescription=prescription,
        spacing=spacing, recovery=recovery,
        outside_own_week=outside or None,
        flags=[*ramp_flags, *prescription_flags, *anchor_flags],
        notes=notes,
    )


def _run_distance(
    session: PlannedSession, book: SpeedBookReader, inputs_of: SessionInputs
) -> DistanceEstimate | None:
    """A planned run's estimated distance (``forecast.distance.estimate_distance``) on its own inputs."""
    return estimate_distance(session, book(), *inputs_of(session))


#: The blocker an id-less drafted session earns when a live session already holds its date,
#: sport and title with other content, or an earlier id-less item of the draft does
#: (``put_sessions``' duplicate guard).
DUPLICATE_CODE = "DUPLICATE_SESSION"


def _session_findings(
    sessions: Sequence[OverlaidSession],
) -> tuple[list[SessionWarning], list[SubmissionBlocker]]:
    """The session checks and the write's refusals, session by session: an error-severity
    check and every submission-only guard are blockers (``put_sessions`` refuses them), a
    drafted session carrying the derived ``effective_intensity`` is one too, and so is an
    id-less drafted copy of a live session holding other content (or of an earlier draft item);
    every other check is a warning — never both for one finding. A drafted session is judged as
    sent (``OverlaidSession.judged``), as the write's guards judge it."""
    warnings: list[SessionWarning] = []
    blockers: list[SubmissionBlocker] = []
    for o in sessions:
        where = f"items[{o.item}] {o.date.isoformat()}" if o.drafted else o.date.isoformat()
        session = o.judged
        week = WeekFile(iso_week=o.iso_week, sessions=[session])
        refused = [
            *submission_blockers([session], where=where),
            *(authored_intensity_blockers([session], where=where) if o.drafted else ()),
        ]
        if o.refused:
            refused.append(SubmissionBlocker(
                code=DUPLICATE_CODE, message=o.refused, location=f"{where}/session:{session.title}",
            ))
        refused_codes = {b.code for b in refused}
        checks: list[Violation] = run_session_checks([week])
        for v in checks:
            if v.severity == "error":
                refused.append(SubmissionBlocker(
                    code=v.code, message=v.message, location=f"{where}/session:{session.title}",
                    session_id=session.id or None,
                ))
            elif v.code not in refused_codes:
                warnings.append(SessionWarning(session_id=session.id, date=o.date, code=v.code, message=v.message))
        blockers += refused
    return warnings, blockers


def planned_exposures(
    sessions: Sequence[OverlaidSession],
    occurrences: Sequence[CommitmentOccurrence],
    *,
    today: dt.date,
    profile: dict,
    zone_sets: dict,
    done: Mapping[str, dt.date] | None = None,
    day_inputs: DayInputs | None = None,
    speed_book: SpeedBookReader | None = None,
) -> list[PlannedExposure]:
    """What a projected baseline counts (E-S137): every overlaid session from ``today`` on
    that no activity has matched yet (``done`` holds the ids that have one: their activity
    is the executed side's, today's or one done ahead of its day), and every commitment
    occurrence after today. A commitment occurrence today is not counted: its ride is the
    executed history's once it syncs. Before today nothing is. Each session's load, and with
    ``speed_book`` a run's distance, is estimated on ``day_inputs.on(its date)`` when given."""
    on, done = _on_day(day_inputs, profile, zone_sets), done or {}

    def km(o: OverlaidSession) -> float | None:
        if speed_book is None or o.session.sport != "run":
            return None
        estimate = estimate_distance(o.session, speed_book(), *on(o.date))
        return None if estimate is None or estimate.metres is None else estimate.metres / 1000.0

    out = [
        PlannedExposure(
            day=o.date, sport=row_sport(o.session), minutes=session_minutes(o.session),
            load=estimate_session_tss(o.session, *on(o.date)).tss, authored=True, km=km(o),
        )
        for o in sessions
        if o.date >= today and not (o.session.id and o.session.id in done)
    ]
    out += [
        PlannedExposure(
            day=occ.day, sport=occ.sport, minutes=occ.duration_minutes, load=occ.estimated_load or 0.0,
            authored=False,
        )
        for occ in occurrences
        if occ.day > today
    ]
    return out


def _on_day(day_inputs: DayInputs | None, profile: dict, zone_sets: dict) -> Callable[[dt.date], ResolverInputs]:
    """The inputs a session dated a day is read on: ``day_inputs.on``, or ``profile`` and
    ``zone_sets`` for every day."""
    if day_inputs is not None:
        return day_inputs.on

    def every_day(_day: dt.date) -> ResolverInputs:
        return profile, zone_sets

    return every_day


def assemble_dated_audit(
    *,
    plan: PlanOverlay,
    weeks: Sequence[str],
    evidence_date: dt.date,
    activities: Sequence[ActivityResult],
    profile: dict,
    zone_sets: dict,
    anchor_staleness: dict[str, str] | None = None,
    occurrences: Sequence[CommitmentOccurrence] = (),
    draft: PlanDraft | None = None,
    anchors: Sequence[AnchorUse] = (),
    done: Mapping[str, dt.date] | None = None,
    day_inputs: DayInputs | None = None,
    activity_kinds: ActivityKinds | None = None,
    speed_book: SpeedBookReader | None = None,
    own_week: OwnWeek | None = NOTHING_SAID,
) -> DatedAudit:
    """Audit ``weeks`` (consecutive ISO weeks) of ``plan``, the overlaid sessions, which
    must span the week before the first one too: its sessions are each first week's
    neighbour. ``occurrences`` are the standing commitments' over the same span. For a week
    after ``evidence_date``, ``plan`` and ``occurrences`` must also cover each day from it
    (or from :data:`recovery.STREAK_CAP_DAYS` days before the first audited Monday, if later) to the
    last audited Monday: the projected baseline and the training days in a row read them.
    ``activities`` must reach the day before ``evidence_date`` (or the last audited Sunday, if
    earlier): the training days before today are recorded ones (``recovery.recorded_training``, each
    activity's kind read through ``activity_kinds``; without it, by its sport alone). ``done``
    holds the ids of the sessions an activity already matched, those of the audited weeks and those
    from today on, each with its activity's athlete day: the day a done session counts as a training
    day on (``recovery``). ``day_inputs`` reads each session on the inputs of its own date (``profile`` and
    ``zone_sets`` being its ``later``); without it every session is read on ``profile`` and
    ``zone_sets``. ``speed_book`` (the athlete's laps, read when first called:
    ``forecast.distance.speed_book_reader``) lets the running spike read each planned run's estimated
    distance; without it the spike reads minutes alone. ``own_week`` is what the athlete can do when
    (``items_read.own_week``), None where the connection's role could not read it, which a note says.

    ``evidence_date`` is required, as on the week audit: an anchor's staleness is judged on
    the athlete's today, never on the audited weeks (#226)."""
    first_monday, done = week_monday(weeks[0]), done or {}
    last_monday, last_sunday = week_span(weeks[-1])
    prev_iso = iso_week_of(first_monday - dt.timedelta(days=7))
    files = {iso: plan.week(iso) for iso in (prev_iso, *weeks)}
    on = _on_day(day_inputs, profile, zone_sets)

    def inputs_of(iso: str) -> SessionInputs:
        return lambda s: on(session_date(iso, s.day))

    derived = {
        prev_iso: derive_week(files[prev_iso], profile, zone_sets, analyses=analyses_for(
            files[prev_iso], profile, zone_sets, inputs_of=inputs_of(prev_iso))),
    }

    # Only a week after today has a projected baseline; the others read no plan for it. Its windows
    # reach 30 days before the first audited Monday; the plan can reach further (the streak reads it).
    window = first_monday - dt.timedelta(days=WINDOW_DAYS)
    planned = planned_exposures(
        [o for o in plan.sessions if o.date >= window], [o for o in occurrences if o.day >= window],
        today=evidence_date, profile=profile, zone_sets=zone_sets, done=done, day_inputs=day_inputs,
        speed_book=speed_book,
    ) if evidence_date < last_monday else []
    # The executed history alone as of today, which each projected week's ramp prints (``_week_audit``).
    executed_now = (
        compute_baselines(activities, end_date=evidence_date, sports=ENDURANCE_SPORTS)
        if evidence_date < last_monday else None
    )
    # From today the plan's training days, a done session on its activity's day: today's, or before
    # today and so the recorded side's (``recovery``), never its own date as well.
    authored = {
        evidence_date if o.session.id in done else o.date for o in plan.sessions
        if o.date >= evidence_date and is_training_session(o.session)
        and done.get(o.session.id, evidence_date) == evidence_date
    }
    recorded = recorded_training(
        activities, activity_kinds or (lambda _iso: {}), first_monday=first_monday,
        last_day=last_sunday, today=evidence_date, authored=authored,
    )
    training_days = recorded.days | authored
    audits: list[WeekAudit] = []
    for index, iso in enumerate(weeks):
        week = files[iso]
        of = inputs_of(iso)
        estimates = [(s, estimate_session_tss(s, *of(s))) for s in week.sessions]
        analyses = analyses_for(week, profile, zone_sets, estimates, inputs_of=of)
        derived[iso] = derive_week(week, profile, zone_sets, analyses=analyses)
        prev = prev_iso if index == 0 else weeks[index - 1]
        audits.append(_week_audit(
            week=week, derived=derived[iso], prev_week=files[prev], derived_prev=derived[prev],
            activities=activities, profile=profile, zone_sets=zone_sets,
            anchor_staleness=anchor_staleness or {}, occurrences=occurrences, estimates=estimates,
            analyses=analyses, today=evidence_date, inputs_of=of, planned=planned, training_days=training_days,
            rehab_ids=recorded.rehab_ids, done=done, executed_now=executed_now, speed_book=speed_book,
            own_week=own_week or NOTHING_SAID,
        ))

    in_weeks = set(weeks)
    audited = [o for o in plan.sessions if o.iso_week in in_weeks]
    # A drafted item the write would answer with a live session is that session, which is
    # checked where it is on record; it is no session of its own.
    outside = [o for o in plan.drafted if o.iso_week not in in_weeks and o.existing is None]
    warnings, blockers = _session_findings([*audited, *outside])

    # Which anchors the estimates used is `anchors`: each with its one status (item 9).
    notes: list[str] = [] if own_week is not None else [f"outside_own_week {STORE_NOT_READ}"]
    for o in plan.drafted:
        if o.existing is not None:
            notes.append(
                f"items[{o.item}] {o.date.isoformat()} is already on record as {o.existing} (the same date, sport, "
                "title and content): put_sessions would answer `existing` and create nothing, so it is counted once."
            )
    if outside:
        notes.append(
            "draft sessions outside the audited weeks are checked but not in the weeks' numbers: "
            + ", ".join(f"items[{o.item}] {o.date.isoformat()}" for o in outside)
        )
    summary = None
    if draft is not None and (draft.items or draft.remove):
        summary = DraftSummary(items=len(draft.items or []), removed=sorted(plan.removed))
    return DatedAudit(
        start=first_monday, end=last_sunday, evidence_date=evidence_date,
        draft=summary, weeks=audits, warnings=warnings, submission_blockers=blockers, anchors=list(anchors),
        notes=notes,
    )
