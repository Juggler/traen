"""Ramp section — per-sport planned load vs the athlete's own history.

This is the check `training_forecast` cannot do: it projects load, so a
run spike hidden inside a flat load is invisible. Each sport's planned minutes
are shown beside the previous stored week's and the sport's 28-day executed
weekly average, each a number and never a ratio against the planned week (E-S20,
E-S35; WORKLOG D227), and running gets the single-session spike rule: the longest planned run
against the longest run of the last 30 days (Frandsen et al. 2025), the one
load-change check the evidence supports (the agent design's card 14, G5). The source measured
recorded distance, so the spike is read twice: by minutes, and by distance (WORKLOG D229,
E-S210): the week's farthest planned run by its estimate (``forecast.distance``, handed in as
``run_distances``) against the 30-day longest recorded distance (``baselines.DistanceReference``),
compared unrounded. The flag compares on ``constants.LONG_RUN_SPIKE_BASIS`` and its message
names that basis and prints the other beside it.
Constants and rationale: constants.py. A rehab session is counted on its own row, ``rehab``, beside
``strength`` (``common.row_sport``), as the previous week's rehab-linked recordings are
(``baselines.previous_week``); the totals over all rows are unchanged.

For a week after today the baselines are projected (``baselines.py``, E-S137): the section
says how many of the 28 days are planned, adds an info when the spike check holds only
because a planned run raises the reference, gives each sport's executed 28-day average as of
today beside the projected one, and reads the 52-week rank on executed history alone.
The section states facts and no instruction: no minutes line marks a return from a break, and
with no run in the 30 days the spike's info names the last run on record (WORKLOG D243, E-S231).
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, replace
from typing import Iterable, Sequence

from traen.analytics.audit.baselines import DistanceReference, PreviousWeek, SportBaselines
from traen.analytics.audit.common import REHAB, row_sport, session_minutes
from traen.analytics.audit.constants import (
    LONG_RUN_SPIKE_BASIS,
    LONG_RUN_SPIKE_SEVERE,
    LONG_RUN_SPIKE_SMALL,
    SpikeBasis,
)
from traen.analytics.audit.models import AuditFlag, PlannedRunDistance, RampSection, SpikeDistance, SportRamp
from traen.analytics.forecast.distance import DistanceEstimate
from traen.analytics.forecast.models import SWIM_FLAT_RATE, SessionEstimate
from traen.plan.commitments import CommitmentOccurrence
from traen.plan.dates import session_date, week_monday
from traen.plan.schema import PlannedSession, WeekFile

#: The rows, in order: rehab apart from strength (``common.REHAB_TYPES``, WORKLOG D223).
_SPORT_ORDER = ("run", "bike", "swim", "strength", REHAB, "other")


@dataclass(frozen=True)
class _Split:
    """One sport's minutes, kept as the two halves that make them up.

    The TOTAL is what this section compares with the previous week and the 28-day
    average — that has not changed and must not (gap 22). The halves exist because the total alone
    cannot explain itself: one authored ride plus ten commute occurrences is
    eleven exposures and several hundred minutes, and a reader with only the
    total has no way to see which (issue #268).
    """

    authored: float = 0.0
    commitment: float = 0.0
    #: The part of `commitment` the athlete declared inside the training-time budget
    #: (``CommitmentOccurrence.consumes_availability``).
    commitment_on_budget: float = 0.0

    @property
    def total(self) -> float:
        return self.authored + self.commitment


def _minutes_by_sport(week: WeekFile, occurrences: Sequence[CommitmentOccurrence] = ()) -> dict[str, _Split]:
    """Planned minutes per sport, INCLUDING standing commitments (gap 22).

    They have to be included, and the reason is the context this section shows:
    planned volume beside a 28-day EXECUTED baseline, whose executed side already
    contains every commute ride — they sync from the device like any other
    activity. Counting them on one side only made every week read as a volume
    drop against the athlete's own history, in proportion to how much of their
    riding is commuting.

    The longest-session rule deliberately does NOT see them: a commitment is never
    the week's long run, and letting a 30-minute commute participate in a spike
    ratio would compare a fixed daily exposure against a progression.
    """
    out: dict[str, _Split] = {}
    for s in week.sessions:
        cur = out.get(row_sport(s), _Split())
        out[row_sport(s)] = replace(cur, authored=cur.authored + session_minutes(s))
    for occ in occurrences:
        cur = out.get(occ.sport, _Split())
        out[occ.sport] = replace(
            cur,
            commitment=cur.commitment + occ.duration_minutes,
            commitment_on_budget=cur.commitment_on_budget
            + (occ.duration_minutes if occ.consumes_availability else 0.0),
        )
    return out


def _longest_by_sport(week: WeekFile) -> dict[str, float]:
    out: dict[str, float] = {}
    for s in week.sessions:
        out[row_sport(s)] = max(out.get(row_sport(s), 0.0), session_minutes(s))
    return out


def build_ramp_section(
    *,
    week: WeekFile,
    prev_week: WeekFile,
    baselines: dict[str, SportBaselines],
    estimates: list[tuple[PlannedSession, SessionEstimate]],
    occurrences: Sequence[CommitmentOccurrence] = (),
    prev_occurrences: Sequence[CommitmentOccurrence] = (),
    executed_now: dict[str, SportBaselines] | None = None,
    prev_done: PreviousWeek | None = None,
    run_distances: Sequence[tuple[PlannedSession, DistanceEstimate | None]] | None = None,
    spike_basis: SpikeBasis = LONG_RUN_SPIKE_BASIS,
) -> tuple[RampSection, list[AuditFlag]]:
    """The ramp section and its flags. ``executed_now`` is the executed history alone as of the audit's today
    (``dated._week_audit``), handed in with a projected ``baselines``: each sport's
    ``executed_weekly_minutes_28d``. ``prev_done`` is the previous week as done (``baselines.previous_week``),
    which the session write's answer reads beside the stored plan's ``prev_week_minutes``. ``run_distances``
    holds each authored run of the week with its estimated distance (``forecast.distance.estimate_distance``);
    without it the spike is read by minutes alone. ``spike_basis`` is the flag's
    (:data:`constants.LONG_RUN_SPIKE_BASIS`).

    A ``prev_week`` holding no stored session has no planned figures at all (BH-87): its
    total and every sport's minutes and splits are None, never the
    commitments that fall in it alone, which read as a ramp from a commute-only week."""
    minutes = _minutes_by_sport(week, occurrences)
    # The previous week gets the same treatment, or the week-over-week comparison reads
    # a step change on whichever week the commitment was declared in.
    prev_planned = bool(prev_week.sessions)
    prev_minutes = _minutes_by_sport(prev_week, prev_occurrences) if prev_planned else {}
    longest = _longest_by_sport(week)
    run = longest_run(week)
    tss_by_sport: dict[str, float] = {}
    by_basis: dict[str, dict[str, float]] = {}
    authored_count: dict[str, int] = {}
    occurrence_count: dict[str, int] = {}
    # Authored sessions are counted from the WEEK, not from `estimates`: how many
    # sessions the coach wrote is a fact about the week, and making it depend on
    # whether a load estimate came back conflates two different questions.
    for s in week.sessions:
        authored_count[row_sport(s)] = authored_count.get(row_sport(s), 0) + 1
    for s, est in estimates:
        tss_by_sport[row_sport(s)] = tss_by_sport.get(row_sport(s), 0.0) + est.tss
        for basis, load in est.load_by_basis.items():
            mix = by_basis.setdefault(row_sport(s), {})
            mix[basis] = mix.get(basis, 0.0) + load
    for occ in occurrences:
        if occ.estimated_load is not None:
            tss_by_sport[occ.sport] = tss_by_sport.get(occ.sport, 0.0) + occ.estimated_load
            if occ.estimated_load > 0:
                mix = by_basis.setdefault(occ.sport, {})
                mix["commitment"] = mix.get("commitment", 0.0) + occ.estimated_load
        occurrence_count[occ.sport] = occurrence_count.get(occ.sport, 0) + 1

    flags: list[AuditFlag] = []
    notes: list[str] = []
    sports: list[SportRamp] = []

    for sport in _SPORT_ORDER:
        base = baselines.get(sport)
        split = minutes.get(sport, _Split())
        planned = split.total
        n_authored = authored_count.get(sport, 0)
        n_occurrences = occurrence_count.get(sport, 0)
        if planned == 0.0 and not (base and base.weekly_avg_minutes_28d > 0):
            continue

        prev_split = prev_minutes.get(sport)
        prev = prev_split.total if prev_split is not None else None

        # The one note that explains a total nobody can reconstruct: one authored
        # ride reading as eleven exposures (issue #268). Emitted per sport that
        # actually has occurrences, so an ordinary week says nothing.
        if n_occurrences:
            notes.append(
                f"{sport}: {n_authored + n_occurrences} exposure(s) = {n_authored} authored "
                f"session(s) + {n_occurrences} standing-commitment occurrence(s); "
                f"{planned:.0f} min = {split.authored:.0f} authored + {split.commitment:.0f} "
                "commitment. Commitments count HERE and in the 28d executed baseline, on both "
                "sides of every comparison, because the device records them like any other "
                "activity — and they are the athlete's declaration, not yours to move."
            )

        now = (executed_now or {}).get(sport)
        projected = base is not None and base.planned_days is not None and now is not None

        weeks_higher = None
        if base is not None and base.weekly_minutes_52w:
            weeks_higher = sum(1 for m in base.weekly_minutes_52w if m > planned)

        sports.append(
            SportRamp(
                sport=sport,
                planned_minutes=round(planned, 1),
                planned_tss=round(tss_by_sport.get(sport, 0.0), 1),
                session_count=n_authored + n_occurrences,
                authored_minutes=round(split.authored, 1),
                commitment_minutes=round(split.commitment, 1),
                authored_session_count=n_authored,
                commitment_occurrence_count=n_occurrences,
                commitment_minutes_on_budget=round(split.commitment_on_budget, 1),
                prev_week_minutes=round(prev, 1) if prev is not None else None,
                prev_week_authored_minutes=(
                    round(prev_split.authored, 1) if prev_split is not None else None
                ),
                prev_week_commitment_minutes=(
                    round(prev_split.commitment, 1) if prev_split is not None else None
                ),
                baseline_weekly_minutes_28d=base.weekly_avg_minutes_28d if base else None,
                executed_weekly_minutes_28d=now.weekly_avg_minutes_28d if projected else None,
                longest_planned_minutes=longest.get(sport),
                longest_executed_minutes_30d=(
                    None if base is None
                    else base.longest_executed_minutes_30d if base.planned_days is not None
                    else base.longest_minutes_30d
                ),
                longest_planned_minutes_30d=base.longest_planned_minutes_30d if base else None,
                baseline_planned_days=base.planned_days if base else None,
                weeks_higher_in_52=weeks_higher,
                longest_minutes_30d=_spike_reference(base),
                longest_executed_day_30d=base.longest_executed_day_30d if base else None,
                longest_planned_day_30d=base.longest_planned_day_30d if base else None,
                prev_week_done_minutes=(
                    None if prev_done is None else prev_done.minutes.get(sport, 0.0)
                ),
                planned_load_by_basis={
                    basis: round(load, 1) for basis, load in sorted(by_basis.get(sport, {}).items())
                },
                spike_distance=(
                    _spike_distance(week, run, run_distances, base) if sport == "run" and run_distances is not None
                    else None
                ),
            )
        )

        if sport == "run":
            flags.extend(_long_run_spike(
                longest.get("run"), base, sports[-1].spike_distance,
                longest_run=_Run(run[0].id or None, run[1]) if run is not None else None, basis=spike_basis,
                window_end=week_monday(week.iso_week) - dt.timedelta(days=1),
            ))

    planned_days = {b.planned_days for b in baselines.values() if b.planned_days}
    if planned_days:
        notes.insert(0, (
            f"projected: {max(planned_days)} of 28 days planned, assumes they are done as written "
            "(the 28-day averages and the 30-day longest run)."
        ))

    total_authored = sum(split.authored for split in minutes.values())
    total_commitment = sum(split.commitment for split in minutes.values())
    total_tss = sum(tss_by_sport.values())
    # A previous week with no stored session has no planned total: it is unknown, not 0.0,
    # which read as a ramp from zero after an unplanned week (BH-87).
    prev_total = sum(split.total for split in prev_minutes.values()) if prev_planned else None
    if not prev_planned:
        notes.append(
            f"{prev_week.iso_week} has no stored session, so prev_week_total_minutes is unknown rather than 0; "
            "what was run then is in each sport's 28-day baseline."
        )

    return (
        RampSection(
            total_planned_minutes=round(total_authored + total_commitment, 1),
            total_planned_tss=round(total_tss, 1),
            total_authored_minutes=round(total_authored, 1),
            total_commitment_minutes=round(total_commitment, 1),
            prev_week_total_minutes=round(prev_total, 1) if prev_total is not None else None,
            sports=sports,
            notes=notes,
            prev_week_basis=prev_done.basis if prev_done is not None else None,
            low_confidence_sessions=sum(1 for _, est in estimates if est.doubtful),
            authored_sessions=len(week.sessions),
            low_confidence_reasons=_reason_counts(est for _, est in estimates if est.doubtful),
            flat_rate_swims=sum(1 for _, est in estimates if est.confidence == "low" and est.reason == SWIM_FLAT_RATE),
        ),
        flags,
    )


def _reason_counts(estimates: Iterable[SessionEstimate]) -> dict[str, int]:
    """Each low-confidence reason the estimates name, counted once per session, the swim flat rate
    left out (it is the rule, counted apart as ``flat_rate_swims``)."""
    counts: dict[str, int] = {}
    for est in estimates:
        for reason in {r for r in (est.reason or "").split(",") if r and r != SWIM_FLAT_RATE}:
            counts[reason] = counts.get(reason, 0) + 1
    return counts


def _spike_reference(base: SportBaselines | None) -> float | None:
    """The longest run to compare against: the last 30 days (Frandsen's window), or nothing.
    No older window stands in: after a break it holds an older, longer run, so a spike reads
    low (science pre-review R1 item 9). On a projected baseline it holds the authored planned
    runs after today too (E-S137)."""
    if base is None or not base.longest_minutes_30d:
        return None
    return base.longest_minutes_30d


#: The source of a planned run's place in the week, said once for every spike message.
_PLANNED_RUN = "AUTHORED sessions only — a standing commitment is never the week's long run"

#: What the source measured, said with each warning tier (E-S07, E-S210).
#: The size said in absolute terms beside the ratio, one significant figure per 1,000 runs: traen's arithmetic on
#: the paper's counts (E-S230), and how many of its injuries followed runs that were no spike.
_FRANDSEN = ("Frandsen 2025 measured recorded distance: runs >10-100 % above the 30-day longest had about 1.5-1.6x "
             "the overuse-injury rate of runs at most 10 % above it, roughly 3 against 2 per 1,000 runs (traen's "
             "arithmetic on the paper's counts); 85 % of its overuse injuries (1,117 of 1,311) followed runs at most "
             "10 % above")
_FRANDSEN_SEVERE = ("Frandsen 2025 measured recorded distance: runs over 100 % above the 30-day longest had about 2.3x "
                    "the overuse-injury rate of runs at most 10 % above it, roughly 4-5 against 2 per 1,000 runs "
                    "(traen's arithmetic on the paper's counts); 85 % of its overuse injuries (1,117 of 1,311) "
                    "followed runs at most 10 % above")
_SOURCE = "(observational, and traumatic injuries rose too; adult runners with no problem at the start)."
#: What stands in for the source's recorded distance, by the basis the flag compared on.
_PROXY: dict[str, str] = {
    "minutes": "Minutes are traen's proxy for it.",
    "distance": "The planned distance is traen's estimate of it.",
}


def spike_percent(longest_planned: float, reference: float) -> int:
    """The longest planned run as a whole percent of the 30-day longest (``reference``, above 0),
    rounded up, so a run just past an edge never prints as the edge itself: 88 against 80 is 110,
    88.01 is 111. The one rounding the spike's warning (``1.11x``) and the session write's answer
    (``11 % over``) print, by minutes or by distance alike (E-S07)."""
    return math.ceil(round(longest_planned / reference * 100, 6))


@dataclass(frozen=True)
class _Run:
    """A planned run a spike flag names: its id (None for a drafted one) and date."""

    session_id: str | None
    date: dt.date


def longest_run(week: WeekFile) -> tuple[PlannedSession, dt.date] | None:
    """The week's authored run with the most minutes, of equal ones the earliest (then the first written),
    with its date: the run the spike by minutes is about. The session itself, so a reader matches it by
    identity: two drafted runs on one date have no id to tell them apart."""
    runs = [(session_minutes(s), session_date(week.iso_week, s.day), s) for s in week.sessions
            if s.sport == "run" and session_minutes(s) > 0]
    if not runs:
        return None
    _, day, session = max(runs, key=lambda r: (r[0], -r[1].toordinal()))
    return session, day


def _spike_distance(
    week: WeekFile, longest: tuple[PlannedSession, dt.date] | None,
    run_distances: Sequence[tuple[PlannedSession, DistanceEstimate | None]], base: SportBaselines | None,
) -> SpikeDistance:
    """The spike's distance basis (:class:`SpikeDistance`): the farthest estimate among the week's runs,
    of equal ones the earliest, when the run with the most minutes (``longest``, :func:`longest_run`) has
    one (a farther run than it is then read); else which run has none and why (E-S210, the pre-review's
    must 6). Each estimate is the run's own, matched by the session itself (``run_distances`` holds
    ``week.sessions``' objects)."""
    reference = base.distance_30d if base is not None else DistanceReference()
    if longest is None:
        return SpikeDistance(reference=reference)
    session, day = longest
    estimate = next((e for s, e in run_distances if s is session), None)
    if estimate is None or estimate.metres is None:
        why = estimate.missing if estimate is not None and estimate.missing else "not estimated"
        return SpikeDistance(missing=f"no estimate for the {day.isoformat()} run ({why})", reference=reference)
    read = [(session_date(week.iso_week, s.day), s, e) for s, e in run_distances
            if e is not None and e.metres is not None]
    far_day, farthest, e = max(read, key=lambda r: (r[2].metres, -r[0].toordinal()))
    return SpikeDistance(
        planned=PlannedRunDistance(date=far_day, km=e.metres / 1000.0, method=e.method, window_days=e.window_days,
                                   session_id=farthest.id or None, longest_by_minutes=farthest is session),
        reference=reference,
    )


def km_text(km: float) -> str:
    """A distance as the spike prints it, to the tenth: compared unrounded, shown rounded (E-S210)."""
    return f"{km:.1f} km"


def _window(window_end: dt.date | None) -> str:
    """The reference window in words: ``the 30 days to 2026-07-05`` (the day before the audited week's Monday),
    ``the last 30 days`` with no end handed in."""
    return f"the 30 days to {window_end.isoformat()}" if window_end is not None else "the last 30 days"


def _unread(reference: DistanceReference) -> list[str]:
    """The window's sessions the reference could not read, each side counted apart: recordings with no
    distance (the reference may read short) and, on a projected baseline, planned runs with no estimate."""
    counts = [(reference.without_distance, "recording", "no distance"),
              (reference.without_estimate, "planned run", "no estimate")]
    return [f"{n} {word if n == 1 else word + 's'} with {what}" for n, word, what in counts if n]


def distance_words(distance: SpikeDistance | None, window_end: dt.date | None = None) -> str | None:
    """The spike by distance in words, beside a message by minutes: ``est. 14.2 km (2026-12-13, pace
    target) is 1.24x the 11.5 km recorded 2026-11-20, the longest of the 30 days to 2026-12-06``, the
    window's unread sessions counted (:func:`_unread`); what is missing when a side is, both sides when
    both are; None when the audit read no planned distance or the week plans no run."""
    if distance is None:
        return None
    planned, reference = distance.planned, distance.reference
    head = (distance.missing if planned is None
            else f"est. {km_text(planned.km)} ({planned.date.isoformat()}, {planned.method})")
    if head is None:
        return None
    unread = _unread(reference)
    counted = f" ({', '.join(unread)})" if unread else ""
    if reference.km is None or reference.day is None:
        return f"{head}; no run in {_window(window_end)} recorded a distance{counted}"
    if planned is None:
        return head
    side = "planned" if reference.planned else "recorded"
    return (f"{head} is {spike_percent(planned.km, reference.km) / 100:.2f}x the {km_text(reference.km)} {side} "
            f"{reference.day.isoformat()}, the longest of {_window(window_end)}{counted}")


def _distance_ready(distance: SpikeDistance | None) -> bool:
    """Whether the flag can compare by distance: a planned estimate and a recorded reference. When it
    cannot, the distance words beside the minutes say which side is missing (:func:`distance_words`)."""
    return distance is not None and distance.planned is not None and distance.reference.km is not None


def compared_on(distance: SpikeDistance | None, basis: SpikeBasis | None = None) -> SpikeBasis:
    """The basis the flag compares on: ``basis`` (default :data:`constants.LONG_RUN_SPIKE_BASIS`), but minutes
    on ``distance`` when a side has no distance (:func:`_distance_ready`). The session write's ``run_spike``
    prints it first."""
    return "distance" if (basis or LONG_RUN_SPIKE_BASIS) == "distance" and _distance_ready(distance) else "minutes"


def _long_run_spike(
    longest_planned: float | None, base: SportBaselines | None, distance: SpikeDistance | None = None, *,
    longest_run: _Run | None = None, basis: SpikeBasis = LONG_RUN_SPIKE_BASIS, window_end: dt.date | None = None,
) -> list[AuditFlag]:
    """The running spike check: longest planned run vs the longest run of the last 30 days (E-S07),
    compared on ``basis`` (:data:`constants.LONG_RUN_SPIKE_BASIS`): minutes, the repo's proxy, or the
    farthest planned run's estimated distance against the recorded distance (E-S210), unrounded. On
    ``distance`` with no distance on a side it compares minutes, the distance words beside them saying
    why; an audit handed no distances (``distance`` None) compares minutes alone. The message names
    its basis and prints the other beside it. Each flag names its run by id and date (``longest_run`` for
    minutes, ``distance.planned`` for distance), which the session write's answer prints.

    More than 10 % and up to 100 % above it is one warning; over 100 % is the very large one.
    With no run in the last 30 days there is nothing to compare against: an info says so, thin
    history included, since a return from a break is exactly when one long run is most likely to
    be a spike. On a projected baseline, when the window's executed runs alone (those through
    today; none is no reference) would flag and the projected reference does not, an info names
    the planned run the check depends on. The distance's words name the reference window, which ends
    ``window_end``, the day before the audited week's Monday (:func:`_window`).
    """
    by_distance = compared_on(distance, basis) == "distance"
    flags = (_distance_flags(longest_planned, base, distance, window_end) if by_distance
             else _spike_flags(longest_planned, base, distance, window_end))
    if not flags:
        flags = _depends_on_planned(longest_planned, base, distance, by_distance=by_distance, window_end=window_end)
    run = (_Run(distance.planned.session_id, distance.planned.date) if by_distance and distance and distance.planned
           else longest_run)
    if run is None:
        return flags
    return [f.model_copy(update={"session_ids": [run.session_id] if run.session_id else [], "dates": [run.date]})
            for f in flags]


def _depends_on_planned(
    longest_planned: float | None, base: SportBaselines | None, distance: SpikeDistance | None, *, by_distance: bool,
    window_end: dt.date | None = None,
) -> list[AuditFlag]:
    """The info for a projected reference that a planned run raises: the window's executed runs alone
    would flag on the flag's basis, the projected reference does not."""
    if base is None:
        return []
    if by_distance and distance is not None and distance.planned is not None:
        ref = distance.reference
        if not (ref.planned and ref.day is not None and ref.km is not None):
            return []
        executed = distance.model_copy(update={"reference": ref.model_copy(
            update={"km": ref.done_km, "day": ref.done_day, "planned": False})})
        if executed.reference.km is None or not _distance_flags(longest_planned, base, executed, window_end):
            return []
        return [AuditFlag(code="LONG_RUN_SPIKE", severity="info", message=(
            f"spike check depends on the planned {ref.day.isoformat()} run (est. {km_text(ref.km)}) being done, "
            "by distance."))]
    if base.longest_planned_day_30d is None:
        return []
    executed_base = base.model_copy(update={"longest_minutes_30d": base.longest_executed_minutes_30d,
                                            "planned_days": None})
    if not _spike_flags(longest_planned, executed_base, None, window_end):
        return []
    return [AuditFlag(code="LONG_RUN_SPIKE", severity="info", message=(
        f"spike check depends on the planned {base.longest_planned_day_30d.isoformat()} run "
        f"({base.longest_planned_minutes_30d:.0f} min) being done, by minutes."))]


def _no_reference(longest_planned: float, base: SportBaselines | None) -> list[AuditFlag]:
    """The info for no run in the 30 days: the last run on record, its day and minutes, at any age the history
    read holds (a year and more before the week), or that it holds none. A fact, no instruction (E-S231)."""
    last = (f"the last run on record {base.last_day.isoformat()}, {base.last_minutes:.0f} min"
            if base is not None and base.last_day is not None and base.last_minutes is not None
            else "no run on record in the year before")
    return [AuditFlag(
        code="LONG_RUN_SPIKE",
        severity="info",
        message=(
            f"longest planned run {longest_planned:.0f} min ({_PLANNED_RUN}): no run on record in the last 30 "
            f"days, so the single-session spike check has no reference; {last}."
        ),
    )]


def _warning(ratio: float, head: str, beside: str | None, basis: str) -> list[AuditFlag]:
    """One warning tier from over 10 % to 100 %, its own over 100 % (E-S07), the source said with it."""
    if ratio <= LONG_RUN_SPIKE_SMALL:
        return []
    severe = ratio > LONG_RUN_SPIKE_SEVERE
    over = ": over 100 % above it" if severe else ""
    other = f"; {beside}" if beside else ""
    source = _FRANDSEN_SEVERE if severe else _FRANDSEN
    return [AuditFlag(code="LONG_RUN_SPIKE", severity="warning",
                      message=f"{head}{over}{other}. {source} {_SOURCE} {_PROXY[basis]}")]


def _spike_flags(
    longest_planned: float | None, base: SportBaselines | None, distance: SpikeDistance | None,
    window_end: dt.date | None = None,
) -> list[AuditFlag]:
    """The spike by minutes, the distance beside it (:func:`distance_words`, which says what is missing)."""
    if not longest_planned:
        return []
    reference = _spike_reference(base)
    if reference is None:
        return _no_reference(longest_planned, base)
    projected = ", projected" if base is not None and base.planned_days else ""
    shown = spike_percent(longest_planned, reference) / 100
    head = (
        f"longest planned run {longest_planned:.0f} min ({_PLANNED_RUN}) is {shown:.2f}x the longest run in "
        f"the last 30 days ({reference:.0f} min{projected}), by minutes"
    )
    words = distance_words(distance, window_end)
    return _warning(longest_planned / reference, head, f"by distance, {words}" if words else None, "minutes")


def _distance_flags(
    longest_planned: float | None, base: SportBaselines | None, distance: SpikeDistance,
    window_end: dt.date | None = None,
) -> list[AuditFlag]:
    """The spike by distance (both sides read: :func:`_distance_ready`), the window and its unread sessions
    named (:func:`_window`, :func:`_unread`), the minutes beside it."""
    planned, reference = distance.planned, distance.reference
    if planned is None or reference.km is None or reference.day is None:
        return []
    side = "projected, planned" if reference.planned else "recorded"
    unread = "".join(f"; {words}" for words in _unread(reference))
    head = (
        f"longest planned run by distance, est. {km_text(planned.km)} on {planned.date.isoformat()} "
        f"({planned.method}; {_PLANNED_RUN}), is {spike_percent(planned.km, reference.km) / 100:.2f}x the longest "
        f"run in {_window(window_end)} ({km_text(reference.km)}, {side} {reference.day.isoformat()}{unread}), "
        "by distance"
    )
    minutes = _spike_reference(base)
    beside = (f"by minutes, {longest_planned:.0f} against {minutes:.0f} min, "
              f"{spike_percent(longest_planned, minutes) / 100:.2f}x") if longest_planned and minutes else None
    return _warning(planned.km / reference.km, head, beside, "distance")
