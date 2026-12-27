"""Thresholds and best efforts: "are my thresholds moving?" and "are my best efforts improving?".

Thresholds read ONLY through the selection pipeline — the project's invariant. The pipeline's own
candidate list says which days its evidence changed; the pipeline is replayed on those days and
today, and nowhere else, so the step line is what it selected, never a hand-computed guess, and the
replay costs a handful of reads rather than one per week. The replays span two years, for the AI
zones' tested line (``ai_estimates``); this card draws the last of them. Staleness is the pipeline's
own bands (``STALENESS_BANDS``).

Best efforts are the duration curve for the chosen range (twelve weeks, 6 months, 12 months or two
years) and all time, on a log axis — the same analytic the ``duration_curve`` read serves, with its
artefact filter (GPS spikes, flagged sensor anomalies). The ranges' curves are one read per sport
(``get_duration_curves``), so a range costs no statement of its own. Each also draws what the
athlete could hold now, traen's estimate, on trial (``analytics.ability_curve``, D310, D312): said
as traen's, since the AI agents' estimates have cards of their own (D318).

Both cards have the range row (``_range``): thresholds 3m, 6m and 1y over the year of replays, opening
on the year; best efforts opening on the twelve weeks.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Mapping

import structlog
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from traen.analytics.ability_outings import ability_curve, curve_day
from traen.analytics.duration_curve import get_duration_curve, get_duration_curves
from traen.analytics.threshold_state.candidates import prime_threshold_reads
from traen.analytics.threshold_state.config import (
    DECLARABLE_TEST_PROTOCOLS,
    PROTOCOL_LOOKBACK_DAYS,
    STALENESS_BANDS,
)
from traen.analytics.threshold_state.models import AnchorId, AuthoritativeAnchor, CandidateSourceType
from traen.analytics.threshold_state.service import get_threshold_state
from traen.analytics.threshold_state.status import SELECTED_STATUSES
from traen.analytics.zones_view import normalise_as_of
from traen.clock_text import clock_seconds, clock_text
from traen.db.errors import log_swallowed
from traen.db.models import ActivityResult, RawActivity
from traen.enums import SportType
from traen.pages.dashboard._card import chip_view, nothing_yet
from traen.pages.dashboard._range import RANGE_WORDS, offered, range_row, with_ranges
from traen.pages.dashboard._text import (
    THRESHOLDS_UNREADABLE,
    anchor_words,
    day_label,
    day_span,
    measure_parts,
    no_data,
)
from traen.pages.dashboard.stats_context import StatsContext
from traen.schemas.dashboard import (
    BestCurvePlot,
    CardOption,
    EffortCurve,
    EffortPoint,
    EstimatePoint,
    OptionText,
    ThresholdStep,
    ThresholdStepsPlot,
    ViewPayload,
)

logger = structlog.get_logger(__name__)

HISTORY_WEEKS = 52
RECENT_WEEKS = 12
#: The threshold card's range row, weeks back from today: no further than its year of replays.
_THRESHOLD_RANGE_WEEKS = {"3m": 13, "6m": 26, "1y": HISTORY_WEEKS}
_THRESHOLD_DEFAULT = "1y"
#: The three prescribing thresholds, each on its own chip: they never share an axis.
_ANCHORS: tuple[tuple[AnchorId, str, str, str], ...] = (
    (AnchorId.FTP, "FTP", "bike", "W"),
    (AnchorId.THRESHOLD_PACE, "Threshold pace", "run", "m/s"),
    (AnchorId.CSS, "CSS", "swim", "m/s"),
)
_SOURCE_WORDS = {
    "protocol_test": "test", "lab_test": "lab test", "race_derived": "race",
    "manual_entry": "entry", "vendor_estimate": "device estimate", "workout_derived": "session",
    "submax_model": "estimate",
}


def _state(session: Session, day: dt.date, *, candidates: bool = False):
    """The sanctioned read, with the dashboard's projection settings."""
    return get_threshold_state(
        sports=None, anchor_ids=[a for a, *_ in _ANCHORS], anchor_families=None,
        as_of=normalise_as_of(day), include_candidates=candidates,
        max_candidates_per_anchor=10 if candidates else 5,
        include_stale_candidates=candidates, session=session, include_execution_flags=False,
    )


def _selected(state) -> dict:
    return {
        a.anchor_id: a
        for sport_state in state.sport_states.values()
        for a in sport_state.interpretation.authoritative_anchors
    }


def _evidence(state) -> dict:
    out: dict = {}
    for sport_state in state.sport_states.values():
        sets = sport_state.raw_evidence.candidate_sets if sport_state.raw_evidence else {}
        for anchor_id, candidates in (sets or {}).items():
            out.setdefault(anchor_id, []).extend(candidates)
    return out


def _source_sentence(step: ThresholdStep, *, today: dt.date, fresh_days: int, aging_days: int, test: str) -> str:
    """Where a threshold in use came from, how old that reads on the pipeline's bands, and the next
    drafted test of it. ``test`` is that test's clause, or empty."""
    word = _SOURCE_WORDS.get(step.source_type or "", "entry")
    text = f"From the {day_label(step.source_date)} {word}"
    age = (today - step.source_date).days
    if age > fresh_days:
        text += ", ageing" if age <= aging_days else ", stale"
    return text + test + "."


#: What the pipeline selected on each day its evidence changed, oldest first; None when it could not be read.
Replays = Mapping[dt.date, Mapping[AnchorId, AuthoritativeAnchor]] | None


def threshold_replays(session: Session, today: dt.date, start: dt.date) -> Replays:
    """The pipeline replayed on ``start``, on the days its evidence came or lapsed after it, and today.

    A candidate lapses the day after its last ageing one, and a recorded test nobody stored after
    ``PROTOCOL_LOOKBACK_DAYS``; between the replays the selection holds or ages. (A switch that ageing alone
    causes, to another candidate, shows at the next one.) Which days those are is asked once
    every ``PROTOCOL_LOOKBACK_DAYS``: a recorded test nobody stored is read no further back, and a
    read lists only the newest ten candidates of an anchor. With no evidence at all there is nothing
    it could select, today included, so nothing is replayed."""
    anchors = [anchor for anchor, *_ in _ANCHORS]
    try:
        asked = [today - dt.timedelta(days=back) for back in range(0, (today - start).days, PROTOCOL_LOOKBACK_DAYS)]
        # Every day's sources in one batch, for the three anchors the line selects.
        prime_threshold_reads(session, map(normalise_as_of, asked), anchor_ids=anchors)
        dated = {c.source_date + dt.timedelta(days=after) for day in asked
                 for anchor, found in _evidence(_state(session, day, candidates=True)).items() for c in found
                 for after in (0, PROTOCOL_LOOKBACK_DAYS + 1, STALENESS_BANDS[anchor][1] + 1)}
        days = {start, today} | {day for day in dated if start < day < today} if dated else set()
        prime_threshold_reads(session, map(normalise_as_of, days), anchor_ids=anchors)
        return {day: _selected(_state(session, day)) for day in sorted(days)}
    except SQLAlchemyError:
        raise  # a database failure must surface, not render as "no thresholds"
    except Exception as exc:  # noqa: BLE001 — a threshold failure is never a 500 on the snapshot (m003 ARCH-005)
        log_swallowed(logger, "threshold history: thresholds unavailable", exc)
        return None


def threshold_steps(
    replays: Replays, anchor_id: AnchorId, since: dt.date, sources: frozenset[CandidateSourceType] | None = None,
) -> list[ThresholdStep]:
    """One threshold's step line from ``since``; with ``sources``, only what the pipeline selected from them."""
    steps: list[ThresholdStep] = []
    for day, selected in (replays or {}).items():
        if day < since:
            continue
        a = selected.get(anchor_id)
        usable = (a is not None and a.selection_status in SELECTED_STATUSES and a.value is not None
                  and (sources is None or a.source_type in sources))
        step = ThresholdStep(
            date=day,
            value=a.value if usable else None,
            status=a.selection_status.value if a is not None else "unsupported",
            source_type=a.source_type.value if usable and a.source_type else None,
            source_date=a.source_date if usable else None,
        )
        if not steps or (steps[-1].value, steps[-1].source_date) != (step.value, step.source_date):
            steps.append(step)
    return steps


def _threshold_history(ctx: StatsContext, replays: Replays) -> ViewPayload:
    today = ctx.today
    start = today - dt.timedelta(weeks=HISTORY_WEEKS)
    if replays is None:
        return nothing_yet(THRESHOLDS_UNREADABLE)

    next_tests: dict[AnchorId, list[dt.date]] = defaultdict(list)
    for p in sorted(ctx.planned, key=lambda p: p.date):
        if p.test and p.date >= today and p.protocol in DECLARABLE_TEST_PROTOCOLS:
            for anchor_id in DECLARABLE_TEST_PROTOCOLS[p.protocol][1]:
                next_tests[anchor_id].append(p.date)

    options: list[CardOption] = []
    first_step: dt.date | None = None
    for anchor_id, _label, sport, unit in _ANCHORS:
        steps = threshold_steps(replays, anchor_id, start)
        if not any(step.value is not None for step in steps):
            continue  # a chip with no data at all is left out

        first = next(step.date for step in steps if step.value is not None)
        first_step = first if first_step is None else min(first_step, first)
        now = steps[-1]
        fresh, aging, _ = STALENESS_BANDS[anchor_id]
        # A test drafted today and already declared is where the value came from, not the next one.
        ahead = next((day for day in next_tests[anchor_id] if day != now.source_date), None)
        test = f", next test {day_label(ahead)}" if ahead else ""
        plot = ThresholdStepsPlot(start=start, end=today, today=today, sport=sport, unit=unit, steps=steps)
        chips = {"threshold": anchor_id.value}
        if now.value is not None and now.source_date is not None:
            value, shown = measure_parts(now.value, unit, sport)
            options.append(CardOption(
                key=anchor_id.value, chips=chips, value=value, unit=shown, caption="In use today",
                takeaway=_source_sentence(now, today=today, fresh_days=fresh, aging_days=aging, test=test),
                plot=plot,
            ))
        else:
            last = next(step for step in reversed(steps) if step.value is not None)
            value, shown = measure_parts(last.value, unit, sport)
            options.append(CardOption(
                key=anchor_id.value, chips=chips, value="—", caption="None in use today", plot=plot,
                takeaway=f"The last was {value} {shown}{test}.",
            ))
    # The range row reaches back through the year's replays; the number and sentence are the
    # selection's today, the same at every range.
    starts = {key: today - dt.timedelta(weeks=n) for key, n in _THRESHOLD_RANGE_WEEKS.items()}
    keys = offered(starts, _THRESHOLD_DEFAULT, first_step)
    return chip_view(
        options, [("threshold", "Threshold", [(a.value, label) for a, label, _s, _u in _ANCHORS])],
        empty=no_data("threshold"),
        ranges=range_row(starts, keys), default_range=_THRESHOLD_DEFAULT if keys else None,
    )


# ─── best efforts ─────────────────────────────────────────────────────────────

_BIKE_SECONDS = {"5s": 5, "30s": 30, "1min": 60, "3min": 180, "5min": 300, "12min": 720, "20min": 1200, "60min": 3600}
_RUN_METRES = {"400m": 400.0, "800m": 800.0, "1km": 1000.0, "1mile": 1609.0, "3km": 3000.0, "5km": 5000.0,
               "10km": 10000.0}
#: What each sport's estimate is drawn at: the half marathon too, which no stored best effort reaches.
_ESTIMATED = {"bike": _BIKE_SECONDS, "run": _RUN_METRES | {"21.1km": 21097.5}}
#: The effort a sport's number speaks for.
LEAD_ANCHOR = {"bike": "20min", "run": "5km"}
_CHIPS = (("bike", "Bike"), ("run", "Run"))
#: The day after the power estimate was frozen: only an all-out effort from then on is a fair test of it.
TRIAL_FROM = dt.date(2026, 12, 25)
#: A range whose top is more than this many times its foot says too little to draw: on the bike under about three
#: minutes, until the athlete has an all-out effort of their own there.
WIDEST_RANGE = 1.5
#: The recent curve's weeks back at each range; it opens on its twelve.
_BEST_RANGE_WEEKS = {"3m": RECENT_WEEKS, "6m": 26, "1y": 52, "2y": 104}
#: A range as the card says it: its twelve weeks are said as twelve weeks.
_BEST_RANGE_WORDS = {**RANGE_WORDS, "3m": f"{RECENT_WEEKS} weeks"}
_BEST_DEFAULT = "3m"


def _points(sport: str, rows: list[dict], keys: dict[str, str]) -> list[EffortPoint]:
    points: list[EffortPoint] = []
    for row in rows:
        if sport == "bike":
            x, value = _BIKE_SECONDS.get(row["anchor"]), float(row["best_power_w"])
        else:
            x = _RUN_METRES.get(row["anchor"])
            seconds = clock_seconds(row["best_time"])
            value = x / seconds if x and seconds else None
        if x is None or value is None:
            continue
        points.append(EffortPoint(
            anchor=row["anchor"], x=x, value=round(value, 3),
            date=dt.date.fromisoformat(row["source_date"]),
            activity_key=keys.get(row["source_activity_id"]),
        ))
    return points


def effort_words(sport: str, size: float) -> str:
    """An all-out effort's size as the card says it: "20 min", "800 m", "3 km", "half marathon"."""
    if sport == "bike":
        return f"{size / 60:g} min"
    named = {1609.0: "1 mile", 21097.5: "half marathon"}
    return named.get(size) or (f"{size / 1000:g} km" if size >= 1000 else f"{size:g} m")


def _estimate(session: Session, sport: str, today: dt.date) -> tuple[list[EstimatePoint], str]:
    """What the athlete could hold now, at the sizes known well enough, and its sentence: with its record since the
    trial began, or until there is one the effort it rests on."""
    sizes = _ESTIMATED.get(sport)
    if not sizes:
        return [], ""
    curve = ability_curve(session, SportType(sport))
    now = {e.size: e for e in curve.on(curve_day(today), sizes.values())}
    if not now:
        return [], ""
    lead = now[sizes[LEAD_ANCHOR[sport]]]
    if sport == "bike":
        said = f"{lead.value:.0f} W (80% range {lead.low:.0f} to {lead.high:.0f})"
    else:  # a runner thinks of an effort in its time, the fastest first
        about, fast, slow = (clock_text(lead.size / v) for v in (lead.value, lead.high, lead.low))
        said = f"{about} (80% range {fast} to {slow})"
    text = f" traen's estimate, on trial: {anchor_words(LEAD_ANCHOR[sport])} all out about {said}."
    judged = [j for j in curve.judged if TRIAL_FROM <= j.day <= today]
    if judged:
        text += (f" In range on {sum(j.inside for j in judged)} of {len(judged)} all-out efforts since "
                 f"{day_label(TRIAL_FROM)}.")
    else:
        last, size = curve.last_effort(curve_day(today))
        text += f" Last all-out effort: {effort_words(sport, size)}, {day_span(last, last, today=today)}."
    # The line is drawn unbroken, so it ends where the range first grows too wide on either side of the lead.
    order = [(name, now[size]) for name, size in sizes.items() if size in now]
    middle = [name for name, _e in order].index(LEAD_ANCHOR[sport])
    known = [e.high <= WIDEST_RANGE * e.low for _name, e in order]
    first = next((i + 1 for i in range(middle, -1, -1) if not known[i]), 0)
    end = next((i for i in range(middle, len(order)) if not known[i]), len(order))
    places = 0 if sport == "bike" else 3
    return [
        EstimatePoint(anchor=name, x=e.size, value=round(e.value, places), low=round(e.low, places),
                      high=round(e.high, places))
        for name, e in order[first:end]
    ], text


def _best_efforts(session: Session, ctx: StatsContext) -> ViewPayload:
    """Each sport's recent curve at the chosen range against all time: the ranges' curves in one read
    per sport (``get_duration_curves``), all time the read the personal bests share."""
    today = ctx.today
    starts = {key: today - dt.timedelta(weeks=n) for key, n in _BEST_RANGE_WEEKS.items()}
    earliest = min((min(days) for sport, _l in _CHIPS if (days := ctx.sport_day_load.get(sport))), default=None)
    keys = offered(starts, _BEST_DEFAULT, earliest)
    ranges = keys or [_BEST_DEFAULT]
    windows = {
        sport: get_duration_curves(session, sport=sport, starts=tuple(starts[key] for key in ranges), end=today)
        for sport, _label in _CHIPS
    }
    ever = {sport: get_duration_curve(session, sport=sport, lookback_weeks=None, start=None, end=None)
            for sport, _label in _CHIPS}
    ids = {row["source_activity_id"] for curves in windows.values() for rows in curves.values() for row in rows}
    ids |= {row["source_activity_id"] for result in ever.values() if result for row in result.rows}
    activity_keys: dict[str, str] = {}
    if ids:
        activity_keys = {
            str(uuid): key for uuid, key in session.execute(
                select(ActivityResult.id, RawActivity.provider_activity_id)
                .join(RawActivity, ActivityResult.raw_activity_id == RawActivity.id)
                .where(ActivityResult.id.in_(ids))
            ).all()
        }

    options: list[CardOption] = []
    for sport, _label in _CHIPS:
        unit = "W" if sport == "bike" else "m/s"
        curves = [
            EffortCurve(period=key, label=f"Last {_BEST_RANGE_WORDS[key]}", start=starts[key], end=today,
                        points=_points(sport, windows[sport].get(starts[key], []), activity_keys))
            for key in ranges
        ]
        curves.append(EffortCurve(period="all", label="All time",
                                  points=_points(sport, ever[sport].rows if ever[sport] else [], activity_keys)))
        if not any(c.points for c in curves):
            continue  # a chip with no data at all is left out

        anchor = LEAD_ANCHOR[sport]
        best = next((p for p in curves[-1].points if p.anchor == anchor), None)
        all_time = ""
        if best is not None:
            shown, shown_unit = measure_parts(best.value, unit, sport)
            all_time = f"all-time {shown} {shown_unit}, {best.date:%b %Y}"

        # The curve leaves a recording flagged as a glitch out; the card says so, only when one is (WP34).
        flagged = ever[sport].flagged if ever[sport] else 0
        left_out = (
            f" {flagged} {'recording' if flagged == 1 else 'recordings'} flagged as a glitch (all time) left out; "
            f"{'its' if flagged == 1 else 'their'} time, distance and load still count."
        ) if flagged else ""

        estimate, estimated = _estimate(session, sport, today)
        after = estimated + left_out

        def text(key: str, curves: list[EffortCurve] = curves, unit: str = unit, all_time: str = all_time,
                 sport: str = sport, anchor: str = anchor, after: str = after) -> OptionText:
            curve = next(c for c in curves if c.period == key)
            recent = next((p for p in curve.points if p.anchor == anchor), None)
            words = _BEST_RANGE_WORDS[key]
            if recent is not None:
                value, shown_unit = measure_parts(recent.value, unit, sport)
                return OptionText(value=value, unit=shown_unit, caption=f"Best {anchor_words(anchor)}, last {words}",
                                  takeaway=all_time[:1].upper() + all_time[1:] + "." + after)
            missing = f"No {anchor_words(anchor)} effort in the last {words}"
            return OptionText(takeaway=(f"{missing}, {all_time}." if all_time else f"{missing}.") + after)

        option = CardOption(key=sport, chips={"sport": sport}, takeaway="",
                            plot=BestCurvePlot(sport=sport, unit=unit, curves=curves, estimate=estimate))
        options.append(with_ranges(option, keys, _BEST_DEFAULT, text))
    return chip_view(
        options, [("sport", "Sport", list(_CHIPS))], empty=no_data("peak effort"),
        ranges=range_row(starts, keys), default_range=_BEST_DEFAULT if keys else None,
    )


def build_progress_views(session: Session, ctx: StatsContext, replays: Replays) -> dict[str, ViewPayload]:
    return {
        "perf.threshold_history": _threshold_history(ctx, replays),
        "perf.best_efforts": _best_efforts(session, ctx),
    }
