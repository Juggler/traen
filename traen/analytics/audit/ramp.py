"""Ramp section — per-sport planned load vs the athlete's own history.

This is the check `training_forecast` cannot do: it projects total TSS, so a
run spike hidden inside a flat total is invisible. Each sport's planned minutes
are shown beside the previous stored week (week-over-week change, descriptive
context) and the sport's 28-day executed weekly average (a number, never a
ratio), and running gets the single-session spike rule: the longest planned run
against the longest run of the last 30 days (Frandsen et al. 2025), the one
load-change check the evidence supports (the agent design's card 14, G5).
Constants and rationale: constants.py. A rehab session is counted on its own row, ``rehab``, beside
``strength`` (``common.row_sport``), as the previous week's rehab-linked recordings are
(``baselines.previous_week``); the totals over all rows are unchanged.

For a week after today the baselines are projected (``baselines.py``, E-S137): the section
says how many of the 28 days are planned, adds an info when the spike check holds only
because a planned run raises the reference, and reads the return-from-break note and the
52-week rank on executed history alone.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, replace
from typing import Iterable, Sequence

from traen.analytics.audit.baselines import PreviousWeek, SportBaselines
from traen.analytics.audit.common import REHAB, row_sport, session_minutes
from traen.analytics.audit.constants import (
    LONG_RUN_SPIKE_SEVERE,
    LONG_RUN_SPIKE_SMALL,
    MIN_BASELINE_WEEKLY_MINUTES,
)
from traen.analytics.audit.models import AuditFlag, RampSection, SportRamp
from traen.analytics.forecast.models import SWIM_FLAT_RATE, SessionEstimate
from traen.plan.commitments import CommitmentOccurrence
from traen.plan.schema import PlannedSession, WeekFile

#: The rows, in order: rehab apart from strength (``common.REHAB_TYPES``, WORKLOG D223).
_SPORT_ORDER = ("run", "bike", "swim", "strength", REHAB, "other")


@dataclass(frozen=True)
class _Split:
    """One sport's minutes, kept as the two halves that make them up.

    The TOTAL is what the week-over-week change in this section is computed from —
    that has not changed and must not (gap 22). The halves exist because the total alone
    cannot explain itself: one authored ride plus ten commute occurrences is
    eleven exposures and several hundred minutes, and a reader with only the
    total has no way to see which (issue #268).
    """

    authored: float = 0.0
    commitment: float = 0.0
    #: The part of `commitment` the athlete declared CONSUMES training time.
    #: Availability charges the day for exactly this and no more.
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
    today: dt.date | None = None,
    prev_done: PreviousWeek | None = None,
) -> tuple[RampSection, list[AuditFlag]]:
    """The ramp section and its flags. ``executed_now`` is the executed history alone as of
    ``today``, handed in with a projected ``baselines``: the return-from-break note reads it.
    ``prev_done`` is the previous week as done (``baselines.previous_week``), which the session
    write's answer reads beside the stored plan's ``prev_week_minutes``.

    A ``prev_week`` holding no stored session has no planned figures at all (BH-87): its
    total and every sport's minutes, splits and week-over-week ratio are None, never the
    commitments that fall in it alone, which read as a ramp from a commute-only week."""
    minutes = _minutes_by_sport(week, occurrences)
    # The previous week gets the same treatment, or the week-over-week ratio reads
    # a step change on whichever week the commitment was declared in.
    prev_planned = bool(prev_week.sessions)
    prev_minutes = _minutes_by_sport(prev_week, prev_occurrences) if prev_planned else {}
    longest = _longest_by_sport(week)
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
        wow = round(planned / prev, 2) if prev else None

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
        if base is not None and base.planned_days is not None and now is not None and today is not None:
            if planned > 0 and now.weekly_avg_minutes_28d < MIN_BASELINE_WEEKLY_MINUTES:
                notes.append(
                    f"as of {today.isoformat()}, {sport} 28d avg {now.weekly_avg_minutes_28d:.0f} min/wk "
                    f"< {MIN_BASELINE_WEEKLY_MINUTES:.0f} — treat progression as return-from-break."
                )
        elif base is not None and planned > 0 and base.weekly_avg_minutes_28d < MIN_BASELINE_WEEKLY_MINUTES:
            notes.append(
                f"{sport}: little recent history (28d avg {base.weekly_avg_minutes_28d:.0f} min/wk "
                f"< {MIN_BASELINE_WEEKLY_MINUTES:.0f}) — treat progression as return-from-break."
            )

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
                wow_ratio=wow,
                baseline_weekly_minutes_28d=base.weekly_avg_minutes_28d if base else None,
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
            )
        )

        if sport == "run":
            flags.extend(_long_run_spike(longest.get("run"), base))
            if longest.get("run") and not (base and base.longest_minutes_90d):
                notes.append(
                    "run: no run in the last 90 days, so the single-session spike check has "
                    "no reference — treat every planned run as a return."
                )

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

#: What the source measured, said with each warning tier (E-S07).
_FRANDSEN = "Frandsen 2025 measured distance: runs >10-100 % above the 30-day longest had about 1.5-1.6x the injury"
_SOURCE = "(observational, recreational runners). Minutes are traen's proxy."


def spike_percent(longest_planned: float, reference: float) -> int:
    """The longest planned run as a whole percent of the 30-day longest (``reference``, above 0),
    rounded up, so a run just past an edge never prints as the edge itself: 88 against 80 is 110,
    88.01 is 111. The one rounding the spike's warning (``1.11x``) and the session write's answer
    (``11 % over``) print (E-S07)."""
    return math.ceil(round(longest_planned / reference * 100, 6))


def _long_run_spike(longest_planned: float | None, base: SportBaselines | None) -> list[AuditFlag]:
    """The running spike check: longest planned run vs the longest run of the last 30 days (E-S07),
    in minutes, the repo's proxy for the source's distance (constants.py).

    More than 10 % and up to 100 % above it is one warning; over 100 % is the very large one.
    With no run in the last 30 days there is nothing to compare against: an info says so, thin
    history included, since a return from a break is exactly when one long run is most likely to
    be a spike. On a projected baseline, when the window's executed runs alone (those through
    today; none is no reference) would flag and the projected reference does not, an info names
    the planned run the check depends on.
    """
    flags = _spike_flags(longest_planned, base)
    if flags or base is None or base.longest_planned_day_30d is None:
        return flags
    executed = base.model_copy(update={"longest_minutes_30d": base.longest_executed_minutes_30d, "planned_days": None})
    if _spike_flags(longest_planned, executed):
        return [AuditFlag(
            code="LONG_RUN_SPIKE",
            severity="info",
            message=(
                f"spike check depends on the planned {base.longest_planned_day_30d.isoformat()} run "
                f"({base.longest_planned_minutes_30d:.0f} min) being done."
            ),
        )]
    return []


def _spike_flags(longest_planned: float | None, base: SportBaselines | None) -> list[AuditFlag]:
    if not longest_planned:
        return []
    reference = _spike_reference(base)
    if reference is None:
        return [AuditFlag(
            code="LONG_RUN_SPIKE",
            severity="info",
            message=(
                f"longest planned run {longest_planned:.0f} min ({_PLANNED_RUN}): no run on record in the last 30 "
                "days, so the single-session spike check has no reference."
            ),
        )]
    ratio = longest_planned / reference
    if ratio <= LONG_RUN_SPIKE_SMALL:
        return []
    projected = ", projected" if base is not None and base.planned_days else ""
    shown = spike_percent(longest_planned, reference) / 100
    head = (
        f"longest planned run {longest_planned:.0f} min ({_PLANNED_RUN}) is {shown:.2f}x the longest run in "
        f"the last 30 days ({reference:.0f} min{projected}), by minutes"
    )
    if ratio > LONG_RUN_SPIKE_SEVERE:
        message = (
            f"{head}: over 100 % above it; by distance, about 2.3x the injury rate of runs within 10 % in "
            f"Frandsen 2025 {_SOURCE}"
        )
    else:
        message = f"{head}. {_FRANDSEN} rate of runs within 10 % {_SOURCE}"
    return [AuditFlag(code="LONG_RUN_SPIKE", severity="warning", message=message)]
