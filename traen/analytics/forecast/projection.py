"""Assemble a load forecast from the planned sessions + current fitness state.

assemble_forecast is pure (no DB): it takes the seed EMA state, the resolved
profile/zone_sets, the dated planned sessions and the standing commitments'
occurrences. Its thin DB-backed entry, which lays a draft over the stored sessions with the
write's own parse, sits above the analytics (``traen.coach.forecast_read.build_forecast``).

The projection runs from the day after the anchor date to its HORIZON: the last
planned session after the anchor, stored or drafted (the MCP pivot, WP3b). A draft
(``PlanDraft``, ``put_sessions``' payload without its tokens) is laid over the stored
sessions as that write would leave them (``traen.coach.draft``), writing nothing.
There is one row per ISO week from the first projected day's to the horizon's. The season
plan is not needed and its blocks and races decorate nothing; the standing
commitments' expected load stays (the owner's D1, option B). Every row is numbers only, with
no ratio against a baseline, and no threshold on them raises a flag (``forecast.models``).

Two edges of "today" (the bug hunt's BH-27 and BH-26):

- **A session planned today and not yet done** is projected on today. The seed holds the
  anchor day's executed load, and the projection begins the day after it, so such a session
  was in neither and every projected CTL, ATL and TSB was low by its load. The caller's
  matcher (the week summary's, ``executed_sessions``) says which of today's sessions have no
  activity yet; a done one stays in the seed, counted once.
- **The anchor's own week is part-lived.** Its row holds only what is still to come, so a
  reader comparing it with the next week compared a remainder with a whole week. That row says
  so (``executed_through``, ``executed_tss``).
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence

from sqlalchemy.orm import Session

from traen.analytics.estimate_labels import LOAD_MODEL_KEYS, labels_for
from traen.analytics.executed_sessions import executed_session_ids
from traen.analytics.forecast.estimator import estimate_session_tss
from traen.analytics.forecast.models import (
    SPORTS_LABEL,
    ForecastResult,
    SeedState,
    SessionEstimate,
    SportWeekProjection,
    WeekProjection,
    anchors_only,
)
from traen.analytics.load import DailyLoadPoint, add_to_seed_day, executed_load, load_point, project_load_curve
from traen.analytics.prediction.snapshot import DayInputs
from traen.analytics.threshold_state.status import AnchorStatus, AnchorUse, anchor_statuses
from traen.analytics.threshold_state.view import TARGET_ANCHORS
from traen.analytics.threshold_state.vocabulary import anchor_for
from traen.analytics.zones_view import normalise_as_of
from traen.db.models import ActivityResult
from traen.plan.commitments import CommitmentOccurrence
from traen.plan.dates import iso_week_of, iso_weeks_between, monday_of, week_monday
from traen.plan.schema import PlannedSession


def assemble_forecast(
    *,
    anchor_date: dt.date,
    seed_ctl: float,
    seed_atl: float,
    profile: dict,
    zone_sets: dict,
    sessions: Sequence[tuple[dt.date, PlannedSession]],
    occurrences: Sequence[CommitmentOccurrence] | None = None,
    horizon: dt.date | None = None,
    due_today: Sequence[PlannedSession] = (),
    executed_this_week: float | None = None,
    anchors: Sequence[AnchorUse] = (),
    day_inputs: DayInputs | None = None,
    sport_seeds: Mapping[str, tuple[float, float]] | None = None,
) -> ForecastResult:
    """Project the planned ``sessions`` (each with its date) from ``anchor_date``.

    ``horizon`` is the last day projected; by default the date of the last session
    after the anchor (the anchor itself when only today's session is due). A caller that
    frames its own window (the dashboard projects to the last planned week's Sunday)
    passes it.

    ``due_today`` are the sessions planned on the anchor day that the caller's matcher
    found no activity for: projected on the anchor day, on top of the seed, which has
    already advanced over that day's executed load (BH-27). A session in ``sessions`` is
    projected only when dated after the anchor.

    ``executed_this_week`` is the load executed in the anchor's ISO week through the anchor
    day, when the caller read it: the part-lived week's row reports it beside what is still to
    come (BH-26).

    ``anchors`` are the target anchors' statuses as the caller stated them (``AnchorUse``,
    :func:`forecast_anchor_uses`); they are reported, never read by the arithmetic, which
    takes ``profile``.

    ``day_inputs`` (``zones_view.day_inputs``, its ``later`` being ``profile`` and ``zone_sets``)
    projects each session on the inputs of its own date, as the write stores it: a session due
    on the anchor day on that day's own set (E-S185). Without it every session reads ``profile``.

    ``sport_seeds`` maps each sport to its unrounded ``(ctl, atl)`` on the anchor date
    (``load.seed_state(sport=...)``): with it, ``sports`` gives each week's rows per sport, each
    sport projected over its own sessions and commitments from its own seed
    (:class:`SportWeekProjection`). A sport is shown when its seed or its planned load in the
    window is not nil, so the rows shown sum to the week's within rounding."""
    anchored = not (seed_ctl == 0.0 and seed_atl == 0.0)
    seed = SeedState(
        anchor_date=anchor_date,
        ctl=round(seed_ctl, 1) if anchored else None,
        atl=round(seed_atl, 1) if anchored else None,
        tsb=round(seed_ctl - seed_atl, 1) if anchored else None,
        anchored=anchored,
    )
    due = list(due_today)
    ahead = [(day, s) for day, s in sessions if day > anchor_date]
    # The first projected day: the anchor when a session is still due on it, else the day
    # after, so an anchor on a Sunday with nothing due has no day of its week left.
    first_day = anchor_date if due else anchor_date + dt.timedelta(days=1)
    last_planned = max((day for day, _ in ahead), default=anchor_date if due else None)
    end_proj = horizon if horizon is not None else last_planned
    if end_proj is None or end_proj < first_day:
        return ForecastResult(
            seed=seed,
            coverage=f"nothing planned after {anchor_date.isoformat()}",
            notes=["Nothing to project: no session is planned after the anchor date."],
        )
    notes: list[str] = []
    weeks = iso_weeks_between(first_day, end_proj)

    daily: dict[dt.date, float] = {}
    est_by_week: dict[str, list[SessionEstimate]] = {}
    # The same planned load, by sport: by day for each sport's curve (today's due load apart, as
    # the total's), and by week and basis for its rows.
    sport_daily: dict[str, dict[dt.date, float]] = defaultdict(lambda: defaultdict(float))
    sport_due: dict[str, float] = defaultdict(float)
    sport_week: dict[tuple[str, str], float] = defaultdict(float)
    sport_basis: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))

    def by_sport(sport: str, day: dt.date, load: float, by_basis: Mapping[str, float]) -> None:
        if day == anchor_date:
            sport_due[sport] += load
        else:
            sport_daily[sport][day] += load
        sport_week[(iso_week_of(day), sport)] += load
        for basis, part in by_basis.items():
            sport_basis[(iso_week_of(day), sport)][basis] += part

    def on(day: dt.date) -> tuple[dict, dict]:
        return day_inputs.on(day) if day_inputs is not None else (profile, zone_sets)

    due_tss = 0.0
    for s in due:
        est = estimate_session_tss(s, *on(anchor_date))
        due_tss += est.tss
        est_by_week.setdefault(iso_week_of(anchor_date), []).append(est)
        by_sport(s.sport, anchor_date, est.tss, est.load_by_basis)
    if due:
        notes.append(
            f"{len(due)} session(s) planned today with no activity yet are projected on "
            f"{anchor_date.isoformat()}: " + ", ".join(s.title for s in due)
        )
    for day, s in ahead:
        if day > end_proj:
            continue
        est = estimate_session_tss(s, *on(day))
        daily[day] = daily.get(day, 0.0) + est.tss
        est_by_week.setdefault(iso_week_of(day), []).append(est)
        by_sport(s.sport, day, est.tss, est.load_by_basis)

    # THE DOUBLE-COUNT BOUNDARY, and it is the whole reason an occurrence is never
    # written into a plan. A materialised occurrence PLUS the synced activity
    # is a same-day double count with no single place to catch it.
    #
    # Past days already carry the real `ActivityResult.load_score`, which is
    # already in the seed — so commitment load is added ONLY to future days, on
    # exactly the predicate the session loop uses (`day > anchor_date`). The two
    # loops share the predicate deliberately: two spellings of "the future" is how
    # the boundary day silently ends up in both arms or neither. The anchor day
    # itself takes only `due_today`: sessions a matcher has found no activity for.
    # An occurrence has no such matcher here, so today's stays out of the projection
    # (a commute done this morning is in the seed already).
    commitment_daily: dict[dt.date, float] = {}
    for occ in occurrences or ():
        if occ.day <= anchor_date or occ.day > end_proj:
            continue
        if occ.estimated_load is None:
            continue  # a `none`-basis commitment contributes zero load, everywhere
        commitment_daily[occ.day] = commitment_daily.get(occ.day, 0.0) + occ.estimated_load
        daily[occ.day] = daily.get(occ.day, 0.0) + occ.estimated_load
        by_sport(occ.sport, occ.day, occ.estimated_load,
                 {"commitment": occ.estimated_load} if occ.estimated_load > 0 else {})

    by_date = _projected((seed_ctl, seed_atl), due_tss, daily, anchor_date, end_proj, due=bool(due))
    # Each sport from its own seed, in the caller's order; a sport planned with no seed starts at 0.
    shown = [] if sport_seeds is None else [
        sport for sport in dict.fromkeys([*sport_seeds, *sorted(sport for _, sport in sport_week)])
        if max(sport_seeds.get(sport, (0.0, 0.0))) >= 0.05 or any(
            load for (_, planned), load in sport_week.items() if planned == sport)
    ]
    sport_curves = {
        sport: _projected(sport_seeds.get(sport, (0.0, 0.0)), sport_due[sport], sport_daily[sport],
                          anchor_date, end_proj, due=bool(due))
        for sport in shown
    } if sport_seeds is not None else {}

    anchor_week = iso_week_of(anchor_date)
    week_rows: list[WeekProjection] = []
    sport_rows: list[SportWeekProjection] = []
    for iso in weeks:
        monday = week_monday(iso)
        eow = min(monday + dt.timedelta(days=6), end_proj)
        p = by_date.get(eow)
        stss = round(sum(e.tss for e in est_by_week.get(iso, [])), 1)
        ctss = round(sum(v for d, v in commitment_daily.items() if monday <= d <= eow), 1)
        wtss = round(stss + ctss, 1)
        part_lived = iso == anchor_week
        week_rows.append(WeekProjection(
            iso_week=iso,
            planned_tss=wtss,
            session_tss=stss,
            commitment_tss=ctss,
            end_ctl=p.ctl if p else None,
            end_atl=p.atl if p else None,
            end_tsb=p.tsb if p else None,
            executed_through=anchor_date if part_lived else None,
            executed_tss=round(executed_this_week, 1) if part_lived and executed_this_week is not None else None,
        ))
        for sport, curve in sport_curves.items():
            point = curve.get(eow)
            sport_rows.append(SportWeekProjection(
                iso_week=iso,
                sport=sport,
                planned_tss=round(sport_week[(iso, sport)], 1),
                planned_by_basis={
                    basis: round(part, 1) for basis, part in sorted(sport_basis[(iso, sport)].items())
                    if round(part, 1)
                },
                end_ctl=point.ctl if point else None,
                end_atl=point.atl if point else None,
                end_tsb=point.tsb if point else None,
            ))
    notes += _part_lived_notes(week_rows, anchor_date)

    if not anchored:
        notes.append("Projection unanchored: no executed history to seed CTL/ATL — absolute values unreliable.")

    low = [e for ests in est_by_week.values() for e in ests if e.doubtful]
    if low:
        notes.append(f"{len(low)} session(s) estimated at low confidence: "
                     + ", ".join(sorted({f'{e.title} ({e.reason})' for e in low})))

    return ForecastResult(
        seed=seed,
        anchors=list(anchors),
        weeks=week_rows,
        sports=sport_rows,
        coverage=f"projected {weeks[0]} - {weeks[-1]}, to {end_proj.isoformat()}",
        notes=notes,
        # The labels of the anchors the estimates used: the profile's (FTP, CSS).
        labels={**labels_for([*LOAD_MODEL_KEYS, *anchors_only(profile)]),
                **({"sports": SPORTS_LABEL} if sport_rows else {})},
        days=sorted(by_date.values(), key=lambda point: point.date),
    )


def _projected(
    seed: tuple[float, float], due_load: float, daily: Mapping[dt.date, float],
    anchor_date: dt.date, end_proj: dt.date, *, due: bool,
) -> dict[dt.date, DailyLoadPoint]:
    """Each projected day's state from ``seed`` (unrounded ``(ctl, atl)`` on the anchor date): the
    load still due today on the anchor day, on top of the seed, which has already advanced over that
    day's executed load (BH-27), then ``daily`` from the day after to ``end_proj``. With ``due`` the
    anchor day has its point too: the anchor's week can end on it (a Sunday, or the horizon)."""
    start_ctl, start_atl = add_to_seed_day(*seed, due_load)
    loads = [daily.get(anchor_date + dt.timedelta(days=1 + i), 0.0) for i in range((end_proj - anchor_date).days)]
    by_date = {p.date: p for p in project_load_curve(start_ctl, start_atl, anchor_date + dt.timedelta(days=1), loads)}
    if due:
        by_date[anchor_date] = load_point(anchor_date, due_load, start_ctl, start_atl)
    return by_date


#: What the forecast's estimates do with an anchor a session target may name, by whether its
#: status is ``current``: only a current anchor is in the profile the estimator reads.
FORECAST_USE: dict[bool, str] = {
    True: "used for the load estimates",
    False: "not used: a bout targeting it is estimated at its prescribed intensity, at low confidence",
}


#: The same for CSS: a swim's estimate is a flat rate on its minutes (``traen/swim_load.py``).
FORECAST_CSS_USE: dict[bool, str] = {
    True: "used to time swim distances with no stored minutes and to check that stored minutes are whole; "
    "a swim's load is a flat rate on its minutes",
    False: "not used: swim distances with no stored minutes stay untimed; a swim's load is a flat rate "
    "on its minutes",
}


def forecast_anchor_uses(session: Session, anchor_date: dt.date) -> list[AnchorUse]:
    """The five target anchors' statuses on ``anchor_date`` (``threshold_state.status``), each
    with what the forecast's estimates do with it."""
    statuses = anchor_statuses(
        session, as_of=normalise_as_of(anchor_date), anchor_ids=[anchor_for(of) for of in TARGET_ANCHORS]
    )
    return [
        standing.use((FORECAST_CSS_USE if of == "css" else FORECAST_USE)[standing.status is AnchorStatus.CURRENT])
        for of in TARGET_ANCHORS
        if (standing := statuses.get(anchor_for(of))) is not None
    ]


def _part_lived_notes(rows: list[WeekProjection], anchor_date: dt.date) -> list[str]:
    """What the anchor's part-lived week holds."""
    week = next((row for row in rows if row.executed_through is not None), None)
    if week is None:
        return []
    if week.executed_tss is not None:
        return [
            f"{week.iso_week} is under way: executed_tss ({week.executed_tss:g}) is its load done through "
            f"{anchor_date.isoformat()}, and planned_tss what is still to come."
        ]
    return [f"{week.iso_week} is under way through {anchor_date.isoformat()} and its executed load was not read: "
            "planned_tss is what is still to come."]


def anchor_day_inputs(
    session: Session,
    anchor_date: dt.date,
    planned_today: Sequence[PlannedSession],
    activities: Iterable[ActivityResult],
) -> tuple[list[PlannedSession], float]:
    """``(due_today, executed_this_week)`` for :func:`assemble_forecast`, read one way for
    every caller (``traen.coach.forecast_read.build_forecast``, which the ``training_forecast`` tool and the CLI call,
    and the dashboard's season view).

    ``due_today`` are those of ``planned_today`` (the sessions planned on the anchor day)
    that the week summary's matcher (``executed_session_ids``, the read ``week_review``
    gives) finds no activity for: a done one is in the seed already (BH-27).
    ``executed_this_week`` is the load executed on the athlete's days from the anchor's
    Monday through the anchor day (BH-26)."""
    todays = list(planned_today)
    done = executed_session_ids(session, {s.id: anchor_date for s in todays if s.id})
    monday = monday_of(anchor_date)
    return [s for s in todays if s.id not in done], executed_load(activities, monday, anchor_date)
